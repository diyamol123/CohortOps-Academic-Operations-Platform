"""Runs the AA004 workflow through its compiled LangGraph."""

from uuid import uuid4

from backend.app.graphs.student_support_graph import student_support_graph
from backend.app.models.schemas import StudentCaseInput, WorkflowContext


AGENT_SEQUENCE = [
    "Case Intake Agent",
    "Attendance Agent",
    "Engagement Agent",
    "Support Load Agent",
    "Student Support Decision Agent",
]


def run_student_support_workflow(
    student_case: StudentCaseInput,
    *,
    institution_id: str | None = None,
    program_id: str | None = None,
    model_capability_enabled: bool = False,
    model_configuration_id: str | None = None,
    model_configuration_revision: int | None = None,
    model_configuration_hash: str | None = None,
    support_policy: dict | None = None,
    policy_configuration_id: str | None = None,
    policy_configuration_revision: int | None = None,
    policy_configuration_hash: str | None = None,
) -> WorkflowContext:
    """Execute the conditional LangGraph workflow and return its completed context."""

    workflow_id = str(uuid4())

    initial_context = WorkflowContext(
        workflow_id=workflow_id,
        student_case=student_case,
    )

    result = student_support_graph.invoke(
        {
            "context": initial_context,
            "node_trace": [],
            "model_capability_enabled": model_capability_enabled,
            "institution_id": institution_id,
            "program_id": program_id,
            "model_configuration_id": model_configuration_id,
            "model_configuration_revision": model_configuration_revision,
            "model_configuration_hash": model_configuration_hash,
            "support_policy": support_policy,
            "policy_configuration_id": policy_configuration_id,
            "policy_configuration_revision": policy_configuration_revision,
            "policy_configuration_hash": policy_configuration_hash,
        }
    )

    return result["context"]
