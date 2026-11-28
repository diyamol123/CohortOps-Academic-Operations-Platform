"""Transactional, persistent idempotency for API commands."""

import hashlib
import json

from fastapi.encoders import jsonable_encoder
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from backend.app.models.idempotency import IdempotencyRecord


class IdempotencyConflict(Exception):
    """An idempotency key was reused for a different command."""


def execute_idempotent(
    session: Session,
    *,
    institution_id,
    actor_id: str,
    operation: str,
    key: str,
    request_payload: dict,
    callback,
    precondition=None,
):
    """Run a command once and persist its response in the same transaction."""
    if not key or len(key) > 200:
        raise IdempotencyConflict("Invalid idempotency key.")

    normalized = jsonable_encoder(request_payload)
    canonical = json.dumps(
        normalized, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    request_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    scope = {
        "institution_id": institution_id,
        "actor_id": actor_id,
        "operation": operation,
        "idempotency_key": key,
    }

    try:
        # Earlier authorization/read queries may already have triggered
        # SQLAlchemy autobegin. Reuse that transaction instead of starting
        # a second one.
        if not session.in_transaction():
            session.begin()

        if precondition is not None:
            precondition()

        # PostgreSQL waits for a concurrent insert of the same unique key.
        session.execute(
            insert(IdempotencyRecord)
            .values(
                **scope,
                request_hash=request_hash,
                response_status=0,
                response_body={},
            )
            .on_conflict_do_nothing(
                index_elements=[
                    "institution_id",
                    "actor_id",
                    "operation",
                    "idempotency_key",
                ]
            )
        )

        record = session.execute(
            select(IdempotencyRecord)
            .where(
                IdempotencyRecord.institution_id == institution_id,
                IdempotencyRecord.actor_id == actor_id,
                IdempotencyRecord.operation == operation,
                IdempotencyRecord.idempotency_key == key,
            )
            .with_for_update()
        ).scalar_one()

        if record.request_hash != request_hash:
            raise IdempotencyConflict(
                "This idempotency key was already used for a different request."
            )

        if record.response_status:
            result = (record.response_status, record.response_body, True)
        else:
            status_code, response_body = callback()
            record.response_status = status_code
            record.response_body = jsonable_encoder(response_body)
            session.flush()
            result = (status_code, record.response_body, False)

        # Commit the command and its idempotency response atomically.
        session.commit()
        return result

    except Exception:
        session.rollback()
        raise
