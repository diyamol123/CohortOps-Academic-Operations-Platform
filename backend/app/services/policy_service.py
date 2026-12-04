"""Strict validation and resolution of published support policies."""

from copy import deepcopy

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models.configuration import (
    Configuration,
    ConfigurationRevision,
)


# Existing MVP assumptions are retained as defaults, not official policy.
DEFAULT_POLICY = {
    "attendance": {
        "high_below": 75,
        "moderate_below": 85,
    },
    "engagement": {
        "high_days_at_least": 14,
        "moderate_days_at_least": 7,
    },
    "support_load": {
        "high_missed_submissions_at_least": 2,
        "high_unresolved_tickets_at_least": 2,
    },
    "decision": {
        "priority_attendance_below": 75,
        "priority_missed_submissions_at_least": 2,
    },
}


def _integer(value, name, minimum, maximum):
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer.")
    if not minimum <= value <= maximum:
        raise ValueError(f"{name} must be between {minimum} and {maximum}.")


def validate_support_policy(content):
    """Reject unknown keys, missing values, invalid types and unsafe ranges."""

    if not isinstance(content, dict):
        raise ValueError("Policy content must be an object.")

    expected = DEFAULT_POLICY
    if set(content) != set(expected):
        raise ValueError("Policy must contain exactly the four supported sections.")

    for section, defaults in expected.items():
        values = content.get(section)
        if not isinstance(values, dict) or set(values) != set(defaults):
            raise ValueError(f"Policy section '{section}' has invalid fields.")

    attendance = content["attendance"]
    _integer(attendance["high_below"], "attendance.high_below", 0, 100)
    _integer(attendance["moderate_below"], "attendance.moderate_below", 1, 100)
    if attendance["high_below"] >= attendance["moderate_below"]:
        raise ValueError("Attendance high_below must be less than moderate_below.")

    engagement = content["engagement"]
    _integer(engagement["high_days_at_least"], "engagement.high_days_at_least", 1, 3650)
    _integer(engagement["moderate_days_at_least"], "engagement.moderate_days_at_least", 0, 3649)
    if engagement["high_days_at_least"] <= engagement["moderate_days_at_least"]:
        raise ValueError("Engagement high threshold must exceed moderate threshold.")

    support = content["support_load"]
    _integer(
        support["high_missed_submissions_at_least"],
        "support_load.high_missed_submissions_at_least", 1, 1000,
    )
    _integer(
        support["high_unresolved_tickets_at_least"],
        "support_load.high_unresolved_tickets_at_least", 1, 1000,
    )

    decision = content["decision"]
    _integer(decision["priority_attendance_below"], "decision.priority_attendance_below", 0, 100)
    _integer(
        decision["priority_missed_submissions_at_least"],
        "decision.priority_missed_submissions_at_least", 1, 1000,
    )

    return deepcopy(content)


def resolve_published_support_policy(
    session: Session,
    *,
    institution_id,
    program_id,
):
    """Return the exact published policy for this scope, or None if absent."""

    row = session.execute(
        select(Configuration, ConfigurationRevision)
        .join(
            ConfigurationRevision,
            ConfigurationRevision.configuration_id == Configuration.id,
        )
        .where(
            Configuration.institution_id == institution_id,
            Configuration.program_id == program_id,
            Configuration.kind == "policy",
            Configuration.published_revision == ConfigurationRevision.revision,
            ConfigurationRevision.status == "published",
        )
        .order_by(Configuration.updated_at.desc())
        .limit(1)
    ).first()

    if row is None:
        return None

    config, revision = row

    # Fail closed: a corrupt or mismatched published policy must not silently
    # fall back to demo defaults.
    from backend.app.services.configuration_service import _content_hash

    if _content_hash(revision.content) != revision.content_hash:
        raise ValueError("Published policy content hash mismatch.")

    policy = validate_support_policy(revision.content)

    return {
        "policy": policy,
        "configuration_id": str(config.id),
        "revision": revision.revision,
        "content_hash": revision.content_hash,
    }
