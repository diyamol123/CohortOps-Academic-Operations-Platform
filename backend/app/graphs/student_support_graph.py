"""Conditional LangGraph orchestration for the AA004 support workflow."""

from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from backend.app.agents.case_intake_agent import run_case_intake
from backend.app.agents.attendance_agent import evaluate_attendance
from backend.app.agents.engagement_agent import evaluate_engagement
from backend.app.agents.support_load_agent import evaluate_support_load
from backend.app.agents.student_support_decision_agent import make_decision
from backend.app.models.schemas import (
    AgentOutput,
    LLMTraceMetadata,
    RecommendationAction,
    WorkflowContext,
)
from backend.app.services.audit_service import record_workflow
from backend.app.services.llm_service import generate_explanation


AGENT_SEQUENCE = [
    "Case Intake Agent",
    "Attendance Agent",
    "Engagement Agent",
    "Support Load Agent",
    "Student Support Decision Agent",
]


class StudentSupportGraphState(TypedDict):

    """State passed between nodes during one workflow execution."""

    context: WorkflowContext
    node_trace: list[str]
    model_capability_enabled: bool
    institution_id: str | None
    program_id: str | None
    model_configuration_id: str | None
    model_configuration_revision: int | None
    model_configuration_hash: str | None
    support_policy: dict | None
    policy_configuration_id: str | None
    policy_configuration_revision: int | None
    policy_configuration_hash: str | None

def _with_trace(
    state: StudentSupportGraphState,
    context: WorkflowContext,
    node_name: str,
) -> dict:
    trace = [*state["node_trace"], node_name]
    updated_context = context.model_copy(update={"node_trace": trace})
    return {
        "context": updated_context,
        "node_trace": trace,
    }


def _get_output(context: WorkflowContext, agent_name: str) -> AgentOutput:
    for output in context.agent_outputs:
        if output.agent_name == agent_name:
            return output
    raise ValueError(f"Missing workflow output: {agent_name}")


def case_intake_node(state: StudentSupportGraphState) -> dict:
    context = state["context"]
    validated_case, intake_output = run_case_intake(context.student_case)
    updated = context.model_copy(
        update={
            "validated_case": validated_case,
            "agent_outputs": [*context.agent_outputs, intake_output],
        }
    )
    return _with_trace(state, updated, "Case Intake Agent")


def attendance_node(state: StudentSupportGraphState) -> dict:
    context = state["context"]
    if context.validated_case is None:
        raise ValueError("Case Intake must run before Attendance.")
    policy = state.get('support_policy')
    output = evaluate_attendance(
        context.validated_case,
        policy.get('attendance') if policy else None,
    )
    updated = context.model_copy(
        update={
            "attendance_flag": output.flag,
            "scores": {**context.scores, "attendance": output.score},
            "agent_outputs": [*context.agent_outputs, output],
        }
    )
    return _with_trace(state, updated, "Attendance Agent")


def engagement_node(state: StudentSupportGraphState) -> dict:
    context = state["context"]
    if context.validated_case is None:
        raise ValueError("Case Intake must run before Engagement.")
    policy = state.get('support_policy')
    output = evaluate_engagement(
        context.validated_case,
        policy.get('engagement') if policy else None,
    )
    updated = context.model_copy(
        update={
            "engagement_flag": output.flag,
            "scores": {**context.scores, "engagement": output.score},
            "agent_outputs": [*context.agent_outputs, output],
        }
    )
    return _with_trace(state, updated, "Engagement Agent")


def support_load_node(state: StudentSupportGraphState) -> dict:
    context = state["context"]
    if context.validated_case is None:
        raise ValueError("Case Intake must run before Support Load.")
    policy = state.get('support_policy')
    output = evaluate_support_load(
        context.validated_case,
        policy.get('support_load') if policy else None,
    )
    updated = context.model_copy(
        update={
            "support_load_flag": output.flag,
            "scores": {**context.scores, "support_load": output.score},
            "agent_outputs": [*context.agent_outputs, output],
        }
    )
    return _with_trace(state, updated, "Support Load Agent")


def decision_node(state: StudentSupportGraphState) -> dict:
    context = state["context"]
    if context.validated_case is None:
        raise ValueError("Case Intake must run before the Decision node.")

    intake = _get_output(context, "Case Intake Agent")
    attendance = _get_output(context, "Attendance Agent")
    engagement = _get_output(context, "Engagement Agent")
    support = _get_output(context, "Support Load Agent")

    recommendation = make_decision(
        validated_case=context.validated_case,
        attendance_output=attendance,
        engagement_output=engagement,
        support_output=support,
        inconsistencies=engagement.output_data.get("inconsistencies", []),
        intake_output=intake,
        policy=(state.get('support_policy') or {}).get('decision'),
    )

    decision_output = AgentOutput(
        agent_name="Student Support Decision Agent",
        status="COMPLETED",
        summary=(
            f"Recommendation: {recommendation.action.value}; "
            f"priority score: {recommendation.priority_score}."
        ),
        score=recommendation.priority_score,
        flag=recommendation.priority_band,
        evidence=recommendation.evidence,
        output_data={
            "action": recommendation.action.value,
            "priority_band": recommendation.priority_band,
            "reasons": recommendation.reasons,
            "triggered_rules": recommendation.triggered_rules,
        },
    )

    updated = context.model_copy(
        update={
            "final_recommendation": recommendation,
            "agent_outputs": [*context.agent_outputs, decision_output],
        }
    )
    return _with_trace(state, updated, "Student Support Decision Agent")


def route_after_decision(state: StudentSupportGraphState) -> str:
    """Select a route using only the existing deterministic decision result."""
    recommendation = state["context"].final_recommendation

    if recommendation is None:
        raise ValueError("Decision must run before conditional routing.")

    rules = recommendation.triggered_rules
    action = recommendation.action

    if (
        "RULE-01-INCOMPLETE-EVIDENCE" in rules
        and action == RecommendationAction.REQUEST_MORE_INFO
    ):
        return "INCOMPLETE"

    if (
        "RULE-02-INCONSISTENT-EVIDENCE" in rules
        and action == RecommendationAction.TUTOR_REVIEW
    ):
        return "CONFLICTING"

    if (
        "RULE-03-LOW-ATTENDANCE-AND-MISSED-WORK" in rules
        and action == RecommendationAction.PRIORITY_OUTREACH
    ):
        return "HIGH_SUPPORT_NEED"

    if (
        "RULE-04-MULTIPLE-OR-HIGH-CONCERNS" in rules
        and action == RecommendationAction.TUTOR_REVIEW
    ):
        return "TUTOR_REVIEW"

    if (
        "RULE-05-NORMAL-FOLLOWUP" in rules
        and action == RecommendationAction.NORMAL_FOLLOWUP
    ):
        return "LOW_RISK"

    raise ValueError(
        "No conditional route matches the existing decision result: "
        f"{action.value}, rules={rules}"
    )


def _route_node(
    state: StudentSupportGraphState,
    route_name: str,
) -> dict:
    """Record the selected business route without changing the decision."""
    return _with_trace(
        state,
        state["context"],
        f"Route: {route_name}",
    )


def low_risk_route_node(state: StudentSupportGraphState) -> dict:
    return _route_node(state, "LOW_RISK")


def high_support_need_route_node(state: StudentSupportGraphState) -> dict:
    return _route_node(state, "HIGH_SUPPORT_NEED")


def incomplete_route_node(state: StudentSupportGraphState) -> dict:
    return _route_node(state, "INCOMPLETE")


def conflicting_route_node(state: StudentSupportGraphState) -> dict:
    return _route_node(state, "CONFLICTING")


def tutor_review_route_node(state: StudentSupportGraphState) -> dict:
    return _route_node(state, "TUTOR_REVIEW")


def explanation_node(state: StudentSupportGraphState) -> dict:
    """Generate a bounded LLM explanation with deterministic fallback."""

    context = state["context"]
    recommendation = context.final_recommendation

    if recommendation is None:
        raise ValueError("Decision must run before Explanation.")

    selected_route = next(
        (
            entry.removeprefix("Route: ")
            for entry in reversed(state["node_trace"])
            if entry.startswith("Route: ")
        ),
        None,
    )

    if selected_route is None:
        raise ValueError("A conditional route must be selected before Explanation.")

    fallback_explanation = [
        f"{output.agent_name}: {output.summary}"
        for output in context.agent_outputs
    ]
    fallback_explanation.append(
        f"Conditional route selected: {selected_route}"
    )
    fallback_explanation.extend(
        f"Decision rule triggered: {rule}"
        for rule in recommendation.triggered_rules
    )
    fallback_explanation.extend(recommendation.reasons)

    facts = [
        f"Recommendation action: {recommendation.action.value}",
        f"Priority score: {recommendation.priority_score}",
        f"Priority band: {recommendation.priority_band}",
        f"Selected route: {selected_route}",
        *[
            f"Triggered rule: {rule}"
            for rule in recommendation.triggered_rules
        ],
        *[
            f"Existing reason: {reason}"
            for reason in recommendation.reasons
        ],
        *[
            f"{output.agent_name}: {output.summary}"
            for output in context.agent_outputs
        ],
    ]

    configuration_args = {
        "configuration_id": state.get("model_configuration_id"),
        "revision_number": state.get("model_configuration_revision"),
        "content_hash": state.get("model_configuration_hash"),
        "institution_id": state.get("institution_id"),
        "program_id": state.get("program_id"),
    }

    authorized_before = (
        state.get("model_capability_enabled", False) is True
        and all(value is not None for value in configuration_args.values())
        and is_model_configuration_active(**configuration_args)
    )

    if authorized_before:
        explanation, metadata = generate_explanation(
            facts=facts,
            fallback_explanation=fallback_explanation,
        )

        # Re-check after the provider returns. Discard model output if the
        # capability or its exact published scope was withdrawn meanwhile.
        authorized_after = is_model_configuration_active(**configuration_args)
        if not authorized_after:
            explanation = fallback_explanation
            metadata = LLMTraceMetadata(
                status="DISABLED",
                fallback_used=True,
            )
    else:
        explanation = fallback_explanation
        metadata = LLMTraceMetadata(
            status="DISABLED",
            fallback_used=True,
        )

    updated = context.model_copy(
        update={
            "explanation": explanation,
            "llm_metadata": metadata,
        }
    )
    return _with_trace(state, updated, "Explanation Node")


def audit_node(state: StudentSupportGraphState) -> dict:
    context = state["context"]
    recommendation = context.final_recommendation

    if recommendation is None:
        raise ValueError("Decision must run before Audit.")

    traced = _with_trace(state, context, "Audit Node")
    context = traced["context"]

    audit_reference = record_workflow(
        workflow_id=context.workflow_id,
        student_case=context.student_case.model_dump(mode="json"),
        agent_sequence=AGENT_SEQUENCE,
        agent_outputs=[
            output.model_dump(mode="json")
            for output in context.agent_outputs
        ],
        triggered_rules=recommendation.triggered_rules,
        final_recommendation=recommendation.model_dump(mode="json"),
        errors=context.errors,
        node_trace=context.node_trace,
        llm_metadata=context.llm_metadata.model_dump(mode="json"),
        institution_id=state.get("institution_id"),
        program_id=state.get("program_id"),
        model_configuration_id=state.get("model_configuration_id"),
        model_configuration_revision=state.get("model_configuration_revision"),
        model_configuration_hash=state.get("model_configuration_hash"),
        policy_configuration_id=state.get("policy_configuration_id"),
        policy_configuration_revision=state.get("policy_configuration_revision"),
        policy_configuration_hash=state.get("policy_configuration_hash"),
    )

    completed = context.model_copy(
        update={"audit_reference": audit_reference}
    )
    traced["context"] = completed
    return traced


def build_student_support_graph():
    """Build and compile the conditional student support workflow."""
    builder = StateGraph(StudentSupportGraphState)

    builder.add_node("case_intake", case_intake_node)
    builder.add_node("attendance", attendance_node)
    builder.add_node("engagement", engagement_node)
    builder.add_node("support_load", support_load_node)
    builder.add_node("decision", decision_node)

    builder.add_node("low_risk_route", low_risk_route_node)
    builder.add_node("high_support_need_route", high_support_need_route_node)
    builder.add_node("incomplete_route", incomplete_route_node)
    builder.add_node("conflicting_route", conflicting_route_node)
    builder.add_node("tutor_review_route", tutor_review_route_node)

    builder.add_node("explanation", explanation_node)
    builder.add_node("audit", audit_node)

    builder.add_edge(START, "case_intake")
    builder.add_edge("case_intake", "attendance")
    builder.add_edge("attendance", "engagement")
    builder.add_edge("engagement", "support_load")
    builder.add_edge("support_load", "decision")

    builder.add_conditional_edges(
        "decision",
        route_after_decision,
        {
            "LOW_RISK": "low_risk_route",
            "HIGH_SUPPORT_NEED": "high_support_need_route",
            "INCOMPLETE": "incomplete_route",
            "CONFLICTING": "conflicting_route",
            "TUTOR_REVIEW": "tutor_review_route",
        },
    )

    builder.add_edge("low_risk_route", "explanation")
    builder.add_edge("high_support_need_route", "explanation")
    builder.add_edge("incomplete_route", "explanation")
    builder.add_edge("conflicting_route", "explanation")
    builder.add_edge("tutor_review_route", "explanation")

    builder.add_edge("explanation", "audit")
    builder.add_edge("audit", END)

    return builder.compile()


student_support_graph = build_student_support_graph()
