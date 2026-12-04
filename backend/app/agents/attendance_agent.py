"""Attendance Agent: evaluates attendance against configured thresholds."""

from backend.app.models.schemas import (
    AgentOutput,
    EvidenceItem,
    ValidatedCase,
)

HIGH_CONCERN_THRESHOLD = 75
MODERATE_CONCERN_THRESHOLD = 85

HIGH_CONCERN_SCORE = 30
MODERATE_CONCERN_SCORE = 15


def evaluate_attendance(
    validated_case: ValidatedCase,
    policy: dict | None = None,
) -> AgentOutput:
    """Evaluate attendance using published policy or MVP demo defaults."""

    attendance = validated_case.attendance_rate

    high_threshold = (
        policy["high_below"] if policy is not None
        else HIGH_CONCERN_THRESHOLD
    )
    moderate_threshold = (
        policy["moderate_below"] if policy is not None
        else MODERATE_CONCERN_THRESHOLD
    )
    threshold_type = (
        "published_policy" if policy is not None else "demo_assumption"
    )

    if attendance is None:
        return AgentOutput(
            agent_name="Attendance Agent",
            status="NEEDS_INFORMATION",
            summary="Attendance evidence is unavailable.",
            score=0,
            flag="UNAVAILABLE",
            evidence=[
                EvidenceItem(
                    source="student_case",
                    detail="Attendance rate was not supplied.",
                )
            ],
            output_data={
                "attendance_rate": None,
                "threshold_type": threshold_type,
                "high_threshold": high_threshold,
                "moderate_threshold": moderate_threshold,
            },
        )

    if attendance < high_threshold:
        flag = "HIGH"
        score = HIGH_CONCERN_SCORE
        summary = "Attendance is below the high-concern threshold."
    elif attendance < moderate_threshold:
        flag = "MODERATE"
        score = MODERATE_CONCERN_SCORE
        summary = "Attendance is in the moderate-concern range."
    else:
        flag = "NONE"
        score = 0
        summary = "No attendance concern was identified by the configured thresholds."

    return AgentOutput(
        agent_name="Attendance Agent",
        status="COMPLETED",
        summary=summary,
        score=score,
        flag=flag,
        evidence=[
            EvidenceItem(
                source="student_case.attendance_rate",
                detail=f"Supplied attendance rate: {attendance}%.",
                value=attendance,
            ),
            EvidenceItem(
                source="attendance_thresholds",
                detail=(
                    f"{threshold_type}: below {high_threshold}% is high "
                    f"concern; {high_threshold}% to below "
                    f"{moderate_threshold}% is moderate concern; "
                    f"{moderate_threshold}% or above has no attendance concern."
                ),
            ),
        ],
        output_data={
            "attendance_rate": attendance,
            "threshold_type": threshold_type,
            "high_threshold": high_threshold,
            "moderate_threshold": moderate_threshold,
        },
    )
