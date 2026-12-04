"""Persistent, scope-aware audit storage for workflow executions."""

from copy import deepcopy
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import delete, select

from backend.app.db.session import get_session_factory
from backend.app.models.workflow_audit import WorkflowAuditRecord


def record_workflow(
    workflow_id: str,
    student_case: dict,
    agent_sequence: list[str],
    agent_outputs: list[dict],
    triggered_rules: list[str],
    final_recommendation: dict,
    errors: list[str],
    node_trace: list[str] | None = None,
    llm_metadata: dict | None = None,
    institution_id: str | None = None,
    program_id: str | None = None,
    model_configuration_id: str | None = None,
    model_configuration_revision: int | None = None,
    model_configuration_hash: str | None = None,
    policy_configuration_id: str | None = None,
    policy_configuration_revision: int | None = None,
    policy_configuration_hash: str | None = None,
) -> str:
    """Persist a workflow execution and its traceable evidence."""

    audit_reference = f"AUDIT-{workflow_id}"

    institution = UUID(str(institution_id)) if institution_id else None
    program = UUID(str(program_id)) if program_id else None

    if (institution is None) != (program is None):
        raise ValueError("Institution and program scope must be supplied together.")

    with get_session_factory().begin() as session:
        if institution is not None:
            from backend.app.models.academic import Program

            valid_program = session.scalar(
                select(Program.id).where(
                    Program.institution_id == institution,
                    Program.id == program,
                )
            )
            if valid_program is None:
                return audit_reference

        record = WorkflowAuditRecord(
            audit_reference=audit_reference,
            workflow_id=workflow_id,
            institution_id=institution,
            program_id=program,
            model_configuration_id=(
                UUID(str(model_configuration_id))
                if model_configuration_id else None
            ),
            model_configuration_revision=model_configuration_revision,
            model_configuration_hash=model_configuration_hash,
            policy_configuration_id=(
                UUID(str(policy_configuration_id))
                if policy_configuration_id else None
            ),
            policy_configuration_revision=policy_configuration_revision,
            policy_configuration_hash=policy_configuration_hash,
            timestamp=datetime.now(timezone.utc),
            input_reference=student_case.get("case_id"),
            agent_sequence=deepcopy(agent_sequence),
            agent_outputs=deepcopy(agent_outputs),
            triggered_rules=deepcopy(triggered_rules),
            final_recommendation=deepcopy(final_recommendation),
            errors=deepcopy(errors),
            node_trace=deepcopy(node_trace or []),
            llm_metadata=deepcopy(llm_metadata or {}),
        )
        session.add(record)

    return audit_reference


def get_audit_record(audit_reference: str) -> dict | None:
    """Retrieve a detached audit record from persistent storage."""

    with get_session_factory()() as session:
        record = session.scalar(
            select(WorkflowAuditRecord).where(
                WorkflowAuditRecord.audit_reference == audit_reference
            )
        )
        if record is None:
            return None

        return {
            "audit_reference": record.audit_reference,
            "workflow_id": record.workflow_id,
            "timestamp": record.timestamp.isoformat(),
            "institution_id": (
                str(record.institution_id) if record.institution_id else None
            ),
            "program_id": str(record.program_id) if record.program_id else None,
            "model_configuration_id": (
                str(record.model_configuration_id)
                if record.model_configuration_id else None
            ),
            "model_configuration_revision": record.model_configuration_revision,
            "model_configuration_hash": record.model_configuration_hash,
            "policy_configuration_id": (
                str(record.policy_configuration_id)
                if record.policy_configuration_id else None
            ),
            "policy_configuration_revision": record.policy_configuration_revision,
            "policy_configuration_hash": record.policy_configuration_hash,
            "input_reference": record.input_reference,
            "agent_sequence": deepcopy(record.agent_sequence),
            "agent_outputs": deepcopy(record.agent_outputs),
            "triggered_rules": deepcopy(record.triggered_rules),
            "final_recommendation": deepcopy(record.final_recommendation),
            "errors": deepcopy(record.errors),
            "node_trace": deepcopy(record.node_trace),
            "llm_metadata": deepcopy(record.llm_metadata),
        }


def clear_audit_records() -> None:
    """Clear audit rows for isolated workflow tests."""

    with get_session_factory().begin() as session:
        session.execute(delete(WorkflowAuditRecord))
