"""One-time, allowlisted recovery of an approved synthetic OIDC identity.

This is an offline maintainer-approved operation, not an authenticated API.
It does not create, change, or revoke access grants.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models.access import UserIdentity
from backend.app.models.identity_recovery import IdentityRecoveryEvent


EXPECTED_ISSUER = 'http://localhost:8180/realms/cohortops'

OPERATOR_ID = uuid.UUID("14f9bbc9-ef9d-5bae-8595-dd70326a6bad")
TARGET_ID = uuid.UUID("dedecf6e-af29-4b1f-8c81-c8347f60fc9a")
RECOVERY_CONTEXT = "maintainer_approved_offline_recovery"

OPERATOR_SUBJECT = "p2-access-administrator"
TARGET_SUBJECT = "bd5d32b6-4297-4bab-b9aa-952b1a38d35e"


def recover_approved_demo_identities(
    session: Session,
    *,
    approval_reference: str,
    reason: str,
    recovery_id: uuid.UUID,
) -> list[uuid.UUID]:
    """Recover the operator identity; verify and preserve the target identity."""

    if not approval_reference or len(approval_reference.strip()) > 500:
        raise ValueError("A real maintainer approval reference is required.")
    if not reason or len(reason.strip()) > 1000:
        raise ValueError("A recovery reason of 1–1000 characters is required.")
    if not isinstance(recovery_id, uuid.UUID):
        raise ValueError("A UUID recovery identifier is required.")

    with session.begin():
        existing_events = session.execute(
            select(IdentityRecoveryEvent).where(
                IdentityRecoveryEvent.recovery_id == recovery_id
            )
        ).scalars().all()

        if existing_events:
            raise ValueError("This recovery identifier has already been used.")

        operator = session.execute(
            select(UserIdentity)
            .where(UserIdentity.id == OPERATOR_ID)
            .with_for_update()
        ).scalar_one_or_none()

        target = session.execute(
            select(UserIdentity)
            .where(UserIdentity.id == TARGET_ID)
            .with_for_update()
        ).scalar_one_or_none()

        if operator is None or operator.status != "active":
            raise ValueError("Approved operator identity is missing or disabled.")

        if target is None or target.status != "active":
            raise ValueError("Approved target identity is missing or disabled.")

        if operator.subject != OPERATOR_SUBJECT:
            raise ValueError("Operator subject mismatch.")

        if target.subject != TARGET_SUBJECT:
            raise ValueError("Target subject mismatch.")

        if operator.issuer != "urn:cohortops:local-demo-service":
            raise ValueError("Unexpected operator issuer; refusing recovery.")

        # Target is already mapped to the expected issuer. Never rewrite it.
        if target.issuer != EXPECTED_ISSUER:
            raise ValueError("Target issuer is not already the expected issuer.")

        collision = session.execute(
            select(UserIdentity).where(
                UserIdentity.issuer == EXPECTED_ISSUER,
                UserIdentity.subject == OPERATOR_SUBJECT,
                UserIdentity.id != OPERATOR_ID,
            )
        ).scalar_one_or_none()

        if collision is not None:
            raise ValueError("Operator mapping already belongs to another identity.")

        old_issuer = operator.issuer

        session.add(
            IdentityRecoveryEvent(
                recovery_id=recovery_id,
                identity_id=operator.id,
                operator_identity_id=OPERATOR_ID,
                old_issuer=old_issuer,
                new_issuer=EXPECTED_ISSUER,
                subject=OPERATOR_SUBJECT,
                approval_reference=approval_reference.strip(),
                reason=reason.strip(),
                execution_context=RECOVERY_CONTEXT,
            )
        )

        operator.issuer = EXPECTED_ISSUER
        session.flush()

    return [OPERATOR_ID]
