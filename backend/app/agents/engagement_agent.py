"""Engagement Agent: evaluates recent participation and inactivity."""

from backend.app.models.schemas import (
    AgentOutput,
    EvidenceItem,
    ValidatedCase,
)

HIGH_CONCERN_DAYS = 14
MODERATE_CONCERN_DAYS = 7

HIGH_CONCERN_SCORE = 20
MODERATE_CONCERN_SCORE = 10


def evaluate_engagement(
    validated_case: ValidatedCase,
    policy: dict | None = None,
) -> AgentOutput:
    """Evaluate engagement using published policy or MVP demo defaults."""

    days = validated_case.days_since_last_activity
    status = validated_case.engagement_status

    high_days = (
        policy["high_days_at_least"]
        if policy is not None else HIGH_CONCERN_DAYS
    )
    moderate_days = (
        policy["moderate_days_at_least"]
        if policy is not None else MODERATE_CONCERN_DAYS
    )
    threshold_type = (
        "published_policy" if policy is not None else "demo_assumption"
    )

    inconsistencies = []

    if (
        days is not None
        and status is not None
        and status.value == "active"
        and days >= high_days
    ):
        inconsistencies.append(
            "Engagement status is active, but the last recorded activity "
            f"was {days} days ago."
        )

    if (
        days is not None
        and status is not None
        and status.value == "inactive"
        and days < moderate_days
    ):
        inconsistencies.append(
            "Engagement status is inactive, but recorded activity was "
            f"only {days} days ago."
        )

    if days is None:
        return AgentOutput(
            agent_name="Engagement Agent",
            status="NEEDS_INFORMATION",
            summary="Days since last activity are unavailable.",
            score=0,
            flag="UNAVAILABLE",
            evidence=[
                EvidenceItem(
                    source="student_case.days_since_last_activity",
                    detail="Inactivity duration was not supplied.",
                ),
                EvidenceItem(
                    source="student_case.engagement_status",
                    detail=(
                        f"Supplied engagement status: {status.value}"
                        if status is not None
                        else "Engagement status was not supplied."
                    ),
                ),
            ],
            output_data={
                "days_since_last_activity": None,
                "engagement_status": status.value if status else None,
                "threshold_type": threshold_type,
                "high_threshold_days": high_days,
                "moderate_threshold_days": moderate_days,
                "inconsistencies": inconsistencies,
            },
        )

    if days >= high_days:
        flag = "HIGH"
        score = HIGH_CONCERN_SCORE
        summary = "Recent activity is at or beyond the high-concern threshold."
    elif days >= moderate_days:
        flag = "MODERATE"
        score = MODERATE_CONCERN_SCORE
        summary = "Recent activity is in the moderate-concern range."
    else:
        flag = "NONE"
        score = 0
        summary = "No inactivity concern was identified by the configured thresholds."

    evidence = [
        EvidenceItem(
            source="student_case.days_since_last_activity",
            detail=f"Days since last recorded activity: {days}.",
            value=days,
        )
    ]

    if status is not None:
        evidence.append(
            EvidenceItem(
                source="student_case.engagement_status",
                detail=f"Supplied engagement status: {status.value}.",
                value=status.value,
            )
        )

    evidence.append(
        EvidenceItem(
            source="engagement_thresholds",
            detail=(
                f"{threshold_type}: {high_days} or more days is high concern; "
                f"{moderate_days} to {high_days - 1} days is moderate concern; "
                f"below {moderate_days} days has no inactivity concern."
            ),
        )
    )

    return AgentOutput(
        agent_name="Engagement Agent",
        status="COMPLETED",
        summary=summary,
        score=score,
        flag=flag,
        evidence=evidence,
        output_data={
            "days_since_last_activity": days,
            "engagement_status": status.value if status else None,
            "threshold_type": threshold_type,
            "high_threshold_days": high_days,
            "moderate_threshold_days": moderate_days,
            "inconsistencies": inconsistencies,
        },
    )
