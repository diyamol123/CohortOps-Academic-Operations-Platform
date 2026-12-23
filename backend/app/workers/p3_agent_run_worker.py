"""Fail-closed, at-most-once, LangGraph-orchestrated P3 AgentRun worker."""

from datetime import datetime, timezone
import re
from typing import TypedDict
from uuid import UUID

from langgraph.graph import END, START, StateGraph
from sqlalchemy import select

from backend.app.db.session import get_session_factory
from backend.app.models.academic import Cohort, Program
from backend.app.models.agent_run import AgentRun
from backend.app.models.agent_run_results import AgentRunResult
from backend.app.models.cases import CaseEvent, FollowUp, SupportCase
from backend.app.models.configuration import Configuration, ConfigurationRevision
from backend.app.models.findings import FindingRevision
from backend.app.models.interventions import Intervention, OutcomeObservation
from backend.app.models.learners import Enrollment
from backend.app.models.learning_events import LearningEvent, LearningEventRevision
from backend.app.models.p5_outcomes import OutcomeWindow
from backend.app.models.signals import Signal
from backend.app.services.c02_control_service import (
    consume_agent_run_quota,
    release_agent_run_quota,
    reserve_agent_run_quota,
)
from backend.app.services.case_brief_service import prepare_case_brief
from backend.app.services.configuration_service import (
    _content_hash,
    _latest_provider_approval,
)
from backend.app.services.connector_adapter_service import (
    ConnectorAdapterError,
    resolve_secret_reference,
)
from backend.app.workers.p3_provider_adapter import (
    P3ProviderError,
    generate_p3_explanation,
)
from backend.app.workers.p3_read_tools import (
    ALLOWED_CITATION_SOURCE_TYPES,
    execute_authorized_read_tools,
)


UUID_PATTERN = re.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
)

CAUSAL_DISCLAIMER_PATTERN = re.compile(
    r"\b(?:no|not|never|without|does\s+not|do\s+not)\s+"
    r"(?:(?:prove|claim|establish|imply|assert|indicate)\s+)*"
    r"(?:a\s+|any\s+)?causal(?:\s+impact|\s+link|\s+effect|\s+claim)?\b",
    re.IGNORECASE,
)

CAUSAL_CLAIM_PATTERN = re.compile(
    r"\b(caused\s+by|directly\s+caused|proves?\s+(?:that|causal)|causal\s+impact|"
    r"guarantees?\s+improved?|directly\s+responsible\s+for)\b",
    re.IGNORECASE,
)


def _has_unsupported_causal_claim(text: str) -> bool:
    sanitized = CAUSAL_DISCLAIMER_PATTERN.sub(" ", text)
    return bool(CAUSAL_CLAIM_PATTERN.search(sanitized))


def _now():
    return datetime.now(timezone.utc)


def _fallback(session_factory, run_id, code):
    with session_factory() as session:
        with session.begin():
            run = session.scalar(
                select(AgentRun)
                .where(AgentRun.id == run_id)
                .with_for_update()
            )
            if run is None or run.status != "running":
                return
            try:
                release_agent_run_quota(
                    session, agent_run_id=run.id
                )
            except Exception:
                # A consumed reservation is deliberately never refunded.
                pass
            run.status = "fallback"
            run.failure_code = code[:80]
            run.finished_at = _now()


def _load_authorized_context(session, run):
    """Revalidate all execution scope and run bounded authorized read tools."""
    program = session.scalar(
        select(Program).where(
            Program.id == run.program_id,
            Program.institution_id == run.institution_id,
            Program.status == "active",
        )
    )
    if program is None:
        raise ValueError("program_inactive")

    if run.configuration_id is None:
        raise ValueError("model_profile_unavailable")

    pair = session.execute(
        select(Configuration, ConfigurationRevision)
        .join(
            ConfigurationRevision,
            (ConfigurationRevision.configuration_id == Configuration.id)
            & (ConfigurationRevision.institution_id == Configuration.institution_id)
            & (ConfigurationRevision.program_id == Configuration.program_id)
            & (ConfigurationRevision.revision == Configuration.published_revision),
        )
        .where(
            Configuration.id == run.configuration_id,
            Configuration.institution_id == run.institution_id,
            Configuration.program_id == run.program_id,
            Configuration.kind == "model",
            Configuration.published_revision == run.configuration_revision,
            ConfigurationRevision.status == "published",
        )
        .with_for_update()
    ).first()

    if pair is None:
        raise ValueError("model_profile_unavailable")

    config, revision = pair
    content = revision.content

    if not isinstance(content, dict):
        raise ValueError("invalid_model_profile")

    if (
        revision.content_hash != run.configuration_hash
        or _content_hash(content) != run.configuration_hash
    ):
        raise ValueError("model_profile_hash_mismatch")

    if content.get("enabled") is not True:
        raise ValueError("model_profile_disabled")

    if run.capability not in content.get("allowed_capabilities", []):
        raise ValueError("capability_not_allowed")

    if content.get("program_scope") != str(run.program_id):
        raise ValueError("program_scope_mismatch")

    provider = content.get("provider")
    deployment = content.get("deployment")
    timeout = content.get("timeout_seconds")
    max_tools = content.get("max_tool_calls")
    max_items = content.get("max_context_items")

    if not isinstance(provider, str) or not isinstance(deployment, str):
        raise ValueError("invalid_model_profile")

    if (
        isinstance(timeout, bool) or not isinstance(timeout, int)
        or not 1 <= timeout <= 30
    ):
        raise ValueError("invalid_timeout")

    if (
        isinstance(max_tools, bool) or not isinstance(max_tools, int)
        or not 1 <= max_tools <= 5
    ):
        raise ValueError("invalid_tool_limit")

    if (
        isinstance(max_items, bool) or not isinstance(max_items, int)
        or not 1 <= max_items <= 100
    ):
        raise ValueError("invalid_context_limit")

    approval = _latest_provider_approval(
        session, config, run.configuration_revision
    )
    now = _now()

    if (
        approval is None
        or approval.action != "approved"
        or approval.content_hash != run.configuration_hash
        or approval.provider != provider
        or approval.deployment != deployment
        or (approval.expires_at is not None and approval.expires_at <= now)
    ):
        raise ValueError("provider_approval_missing_or_revoked")

    categories = set(content.get("data_categories", []))
    facts, allowed_refs, tool_trace = execute_authorized_read_tools(
        session,
        run,
        categories=categories,
        max_tool_calls=max_tools,
        max_context_items=max_items,
    )

    credential = resolve_secret_reference(
        revision.credential_binding, run.institution_id
    )
    if not credential:
        raise ValueError("credential_unavailable")

    return {
        "provider": provider,
        "deployment": deployment,
        "timeout": timeout,
        "credential": credential,
        "facts": facts,
        "allowed_refs": allowed_refs,
        "tool_trace": tool_trace,
    }


def _verify_db_citation(session, run, source_type: str, source_id: UUID, revision: int | None) -> bool:
    """Confirm a citation resolves inside the exact authorized DB scope."""
    if source_type == "cohort":
        return session.scalar(
            select(Cohort.id).where(
                Cohort.id == source_id,
                Cohort.institution_id == run.institution_id,
                Cohort.program_id == run.program_id,
                Cohort.id == run.cohort_id,
                Cohort.revision == revision,
            )
        ) is not None
    if source_type == "signal":
        q = select(Signal.id).where(
            Signal.id == source_id,
            Signal.institution_id == run.institution_id,
            Signal.program_id == run.program_id,
            Signal.cohort_id == run.cohort_id,
        )
        if revision is not None:
            q = q.where(Signal.policy_revision == revision)
        return session.scalar(q) is not None
    if source_type == "finding_revision":
        return session.scalar(
            select(FindingRevision.id).where(
                FindingRevision.finding_id == source_id,
                FindingRevision.institution_id == run.institution_id,
                FindingRevision.program_id == run.program_id,
                FindingRevision.cohort_id == run.cohort_id,
                FindingRevision.revision == revision,
            )
        ) is not None
    if source_type == "support_case":
        return session.scalar(
            select(SupportCase.id).where(
                SupportCase.id == source_id,
                SupportCase.institution_id == run.institution_id,
                SupportCase.program_id == run.program_id,
                SupportCase.id == run.case_id,
                SupportCase.revision == revision,
            )
        ) is not None
    if source_type == "case_event":
        return session.scalar(
            select(CaseEvent.id).where(
                CaseEvent.id == source_id,
                CaseEvent.institution_id == run.institution_id,
                CaseEvent.program_id == run.program_id,
                CaseEvent.case_id == run.case_id,
                CaseEvent.revision == revision,
            )
        ) is not None
    if source_type == "follow_up":
        return session.scalar(
            select(FollowUp.id).where(
                FollowUp.id == source_id,
                FollowUp.institution_id == run.institution_id,
                FollowUp.program_id == run.program_id,
                FollowUp.case_id == run.case_id,
                FollowUp.revision == revision,
            )
        ) is not None
    if source_type == "learning_event_revision":
        case = session.get(SupportCase, run.case_id)
        if case is None:
            return False
        return session.scalar(
            select(LearningEventRevision.id)
            .join(
                LearningEvent,
                (LearningEvent.id == LearningEventRevision.learning_event_id)
                & (LearningEvent.institution_id == LearningEventRevision.institution_id),
            )
            .where(
                LearningEventRevision.id == source_id,
                LearningEventRevision.institution_id == run.institution_id,
                LearningEvent.institution_id == run.institution_id,
                LearningEvent.program_id == run.program_id,
                LearningEvent.enrollment_id == case.enrollment_id,
                LearningEventRevision.revision == revision,
            )
        ) is not None
    if source_type == "outcome_window":
        q = select(OutcomeWindow.id).where(
            OutcomeWindow.id == source_id,
            OutcomeWindow.institution_id == run.institution_id,
            OutcomeWindow.program_id == run.program_id,
            OutcomeWindow.id == UUID(run.trigger_reference),
        )
        if revision is not None:
            q = q.where(OutcomeWindow.revision == revision)
        return session.scalar(q) is not None
    if source_type == "intervention":
        if run.capability == "outcome_review":
            q = (
                select(Intervention.id)
                .join(
                    Enrollment,
                    (Enrollment.id == Intervention.enrollment_id)
                    & (Enrollment.institution_id == Intervention.institution_id)
                    & (Enrollment.program_id == Intervention.program_id),
                )
                .where(
                    Intervention.id == source_id,
                    Intervention.institution_id == run.institution_id,
                    Intervention.program_id == run.program_id,
                )
            )
            if run.cohort_id is not None:
                q = q.where(Enrollment.cohort_id == run.cohort_id)
            return session.scalar(q) is not None
        return session.scalar(
            select(Intervention.id).where(
                Intervention.id == source_id,
                Intervention.institution_id == run.institution_id,
                Intervention.program_id == run.program_id,
                Intervention.case_id == run.case_id,
            )
        ) is not None
    if source_type == "outcome_observation":
        if run.capability == "outcome_review":
            q = (
                select(OutcomeObservation.id)
                .join(
                    Intervention,
                    (Intervention.id == OutcomeObservation.intervention_id)
                    & (Intervention.institution_id == OutcomeObservation.institution_id)
                    & (Intervention.program_id == OutcomeObservation.program_id),
                )
                .join(
                    Enrollment,
                    (Enrollment.id == Intervention.enrollment_id)
                    & (Enrollment.institution_id == Intervention.institution_id)
                    & (Enrollment.program_id == Intervention.program_id),
                )
                .where(
                    OutcomeObservation.id == source_id,
                    OutcomeObservation.institution_id == run.institution_id,
                    OutcomeObservation.program_id == run.program_id,
                )
            )
            if run.cohort_id is not None:
                q = q.where(Enrollment.cohort_id == run.cohort_id)
            return session.scalar(q) is not None
        return session.scalar(
            select(OutcomeObservation.id)
            .join(
                Intervention,
                (Intervention.id == OutcomeObservation.intervention_id)
                & (Intervention.institution_id == OutcomeObservation.institution_id)
                & (Intervention.program_id == OutcomeObservation.program_id),
            )
            .where(
                OutcomeObservation.id == source_id,
                OutcomeObservation.institution_id == run.institution_id,
                OutcomeObservation.program_id == run.program_id,
                Intervention.case_id == run.case_id,
            )
        ) is not None
    return False


def _validate_provider_output(session, run, allowed_refs: dict[str, set[tuple[str, int | None]]], explanation):
    """Reject fabricated citations or out-of-scope UUIDs returned by a provider."""
    if not isinstance(explanation, dict):
        raise ValueError("provider_output_invalid")

    summary = explanation.get("summary")
    reasons = explanation.get("reasons", [])
    confidence_note = explanation.get("confidence_note")

    if not isinstance(summary, str) or not summary.strip():
        raise ValueError("provider_output_invalid")
    if not isinstance(reasons, list) or len(reasons) > 5:
        raise ValueError("provider_output_invalid")
    if not isinstance(confidence_note, str) or not confidence_note.strip():
        raise ValueError("provider_output_invalid")

    # Verify structured citations against both supplied facts and DB scope.
    citations = explanation.get("citations", [])
    if not isinstance(citations, list):
        raise ValueError("provider_output_invalid")

    for item in citations:
        if not isinstance(item, dict):
            raise ValueError("unsupported_or_out_of_scope_citation")
        source_type = item.get("source_type")
        source_id_raw = item.get("source_id")
        revision = item.get("revision")

        if source_type not in ALLOWED_CITATION_SOURCE_TYPES:
            raise ValueError("unsupported_or_out_of_scope_citation")
        if isinstance(revision, bool) or (revision is not None and not isinstance(revision, int)):
            raise ValueError("unsupported_or_out_of_scope_citation")

        try:
            source_id = UUID(str(source_id_raw))
        except (TypeError, ValueError, AttributeError):
            raise ValueError("unsupported_or_out_of_scope_citation") from None

        norm_id = str(source_id).lower()
        allowed_pairs = allowed_refs.get(norm_id)
        if not allowed_pairs or (source_type, revision) not in allowed_pairs:
            raise ValueError("unsupported_or_out_of_scope_citation")

        if not _verify_db_citation(session, run, source_type, source_id, revision):
            raise ValueError("unsupported_or_out_of_scope_citation")

    # Reject any fabricated or cross-scope UUID mentioned in generated prose,
    # and enforce non-causal observational framing for outcome_review.
    prose_segments = [summary, confidence_note, *(str(r) for r in reasons)]
    for text in prose_segments:
        for match in UUID_PATTERN.findall(text):
            if match.lower() not in allowed_refs:
                raise ValueError("unsupported_or_out_of_scope_citation")
        if run.capability == "outcome_review" and _has_unsupported_causal_claim(text):
            raise ValueError("causal_claim_not_allowed")


class WorkerState(TypedDict):
    run_id: UUID
    capability: str
    context: dict | None
    explanation: dict | None
    result_status: str
    halted: bool


def build_p3_agent_run_graph(session_factory):
    """Compile the bounded LangGraph workflow for one claimed AgentRun."""

    def prepare_and_reserve(state: WorkerState) -> dict:
        run_id = state["run_id"]
        try:
            with session_factory() as session:
                with session.begin():
                    run = session.scalar(
                        select(AgentRun)
                        .where(AgentRun.id == run_id)
                        .with_for_update()
                    )
                    if run is None or run.status != "running":
                        return {"halted": True, "result_status": "not_running"}

                    context = _load_authorized_context(session, run)
                    workload_key = {
                        "cohort_investigation": "p3_cohort_investigation",
                        "learner_case_preparation": "p3_learner_case_preparation",
                        "outcome_review": "p5_outcome_review",
                    }.get(run.capability, "p5_outcome_review")
                    reserve_agent_run_quota(
                        session,
                        institution_id=run.institution_id,
                        agent_run_id=run.id,
                        workload_key=workload_key,
                        units=1,
                    )
                    # Commit consumption before external I/O: no duplicate
                    # provider call can be made after a worker crash.
                    consume_agent_run_quota(session, agent_run_id=run.id)

            return {"context": context, "halted": False}

        except ConnectorAdapterError as exc:
            _fallback(session_factory, run_id, str(exc))
            return {"halted": True, "result_status": "fallback"}
        except Exception as exc:
            code = str(exc) if isinstance(exc, ValueError) else "pre_execution_failed"
            _fallback(session_factory, run_id, code)
            return {"halted": True, "result_status": "fallback"}

    def route_after_prepare(state: WorkerState) -> str:
        return "halt" if state.get("halted") else "call_provider"

    def call_provider(state: WorkerState) -> dict:
        run_id = state["run_id"]
        context = state["context"]
        try:
            explanation = generate_p3_explanation(
                provider=context["provider"],
                deployment=context["deployment"],
                credential=context["credential"],
                timeout_seconds=context["timeout"],
                capability=state["capability"],
                facts=context["facts"],
            )
            return {"explanation": explanation, "halted": False}
        except P3ProviderError as exc:
            _fallback(session_factory, run_id, exc.code)
            return {"halted": True, "result_status": "fallback"}
        except Exception:
            _fallback(session_factory, run_id, "provider_execution_failed")
            return {"halted": True, "result_status": "fallback"}

    def route_after_provider(state: WorkerState) -> str:
        return "halt" if state.get("halted") else "verify_and_persist"

    def verify_and_persist(state: WorkerState) -> dict:
        run_id = state["run_id"]
        context = state["context"]
        explanation = state["explanation"]
        try:
            with session_factory() as session:
                with session.begin():
                    run = session.scalar(
                        select(AgentRun)
                        .where(AgentRun.id == run_id)
                        .with_for_update()
                    )
                    if run is None or run.status != "running":
                        return {"halted": True, "result_status": "not_running"}

                    rechecked = _load_authorized_context(session, run)
                    _validate_provider_output(
                        session,
                        run,
                        rechecked["allowed_refs"],
                        explanation,
                    )

                    existing = session.scalar(
                        select(AgentRunResult).where(
                            AgentRunResult.agent_run_id == run.id
                        )
                    )
                    if existing is None:
                        session.add(
                            AgentRunResult(
                                institution_id=run.institution_id,
                                agent_run_id=run.id,
                                provider=context["provider"],
                                deployment=context["deployment"],
                                explanation=explanation,
                            )
                        )

                    run.status = "validated"
                    run.failure_code = None
                    run.finished_at = _now()
                    session.flush()

                    if run.capability == "learner_case_preparation":
                        prepare_case_brief(
                            session,
                            agent_run_id=run.id,
                            institution_id=run.institution_id,
                            program_id=run.program_id,
                        )
                    elif run.capability == "outcome_review":
                        win = session.scalar(
                            select(OutcomeWindow)
                            .where(
                                OutcomeWindow.id == UUID(run.trigger_reference),
                                OutcomeWindow.institution_id == run.institution_id,
                                OutcomeWindow.program_id == run.program_id,
                            )
                            .with_for_update()
                        )
                        if win is not None and win.status == "closed":
                            win.status = "reviewed"
                            win.updated_at = _now()

            return {"halted": False, "result_status": "validated"}

        except Exception as exc:
            code = (
                str(exc)
                if isinstance(exc, ValueError)
                else "result_persistence_failed"
            )
            _fallback(session_factory, run_id, code)
            return {"halted": True, "result_status": "fallback"}

    builder = StateGraph(WorkerState)
    builder.add_node("prepare_and_reserve", prepare_and_reserve)
    builder.add_node("call_provider", call_provider)
    builder.add_node("verify_and_persist", verify_and_persist)

    builder.add_edge(START, "prepare_and_reserve")
    builder.add_conditional_edges(
        "prepare_and_reserve",
        route_after_prepare,
        {"call_provider": "call_provider", "halt": END},
    )
    builder.add_conditional_edges(
        "call_provider",
        route_after_provider,
        {"verify_and_persist": "verify_and_persist", "halt": END},
    )
    builder.add_edge("verify_and_persist", END)

    return builder.compile()


def execute_agent_run(agent_run_id, session_factory=None):
    """Execute one queued run at most once; returns its terminal/current status."""
    session_factory = session_factory or get_session_factory()
    run_id = UUID(str(agent_run_id))

    # Claim the run. Concurrent workers cannot claim the same queued row.
    with session_factory() as session:
        with session.begin():
            run = session.scalar(
                select(AgentRun)
                .where(AgentRun.id == run_id)
                .with_for_update(skip_locked=True)
            )
            if run is None:
                return "not_found"
            if run.status != "queued":
                return run.status

            run.status = "running"
            run.started_at = _now()
            run.failure_code = None
            capability = run.capability

    graph = build_p3_agent_run_graph(session_factory)
    final_state = graph.invoke({
        "run_id": run_id,
        "capability": capability,
        "context": None,
        "explanation": None,
        "result_status": "fallback",
        "halted": False,
    })
    return final_state["result_status"]


def process_queued_agent_runs(limit=20, session_factory=None):
    """Process a bounded batch of queued runs."""
    session_factory = session_factory or get_session_factory()

    with session_factory() as session:
        run_ids = session.scalars(
            select(AgentRun.id)
            .where(AgentRun.status == "queued")
            .order_by(AgentRun.queued_at, AgentRun.id)
            .limit(limit)
        ).all()

    results = []
    for run_id in run_ids:
        results.append(
            (str(run_id), execute_agent_run(run_id, session_factory))
        )
    return results
