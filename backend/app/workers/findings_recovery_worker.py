"""Bounded recovery for failed or pending P3 findings generation."""

import sys
import traceback
from uuid import UUID

from sqlalchemy import select

from backend.app.db.session import get_session_factory
from backend.app.models.p2_monitoring import SupportPolicyRun
from backend.app.services.finding_generation_service import (
    generate_findings_from_policy_run,
)


def recover_findings(limit: int = 50):
    if not 1 <= limit <= 500:
        raise ValueError("limit must be between 1 and 500")

    factory = get_session_factory()

    with factory() as session:
        candidate_ids = session.scalars(
            select(SupportPolicyRun.id)
            .where(
                SupportPolicyRun.status == "completed",
                SupportPolicyRun.findings_generation_status.in_(
                    ("pending", "failed")
                ),
            )
            .order_by(SupportPolicyRun.started_at, SupportPolicyRun.id)
            .limit(limit)
        ).all()

    results = {
        "selected": len(candidate_ids),
        "completed": 0,
        "failed": 0,
        "skipped": 0,
    }

    for policy_run_id in candidate_ids:
        try:
            with factory.begin() as session:
                run = session.scalar(
                    select(SupportPolicyRun)
                    .where(SupportPolicyRun.id == policy_run_id)
                    .with_for_update(skip_locked=True)
                )

                if (
                    run is None
                    or run.status != "completed"
                    or run.findings_generation_status
                    not in ("pending", "failed")
                ):
                    results["skipped"] += 1
                    continue

                generate_findings_from_policy_run(
                    session,
                    institution_id=run.institution_id,
                    program_id=run.program_id,
                    policy_run_id=run.id,
                )

                run.findings_generation_status = "completed"
                run.findings_generation_failure_code = None

            results["completed"] += 1

        except Exception:
            traceback.print_exc()
            try:
                with factory.begin() as session:
                    run = session.scalar(
                        select(SupportPolicyRun)
                        .where(SupportPolicyRun.id == policy_run_id)
                        .with_for_update()
                    )
                    if run is not None:
                        run.findings_generation_status = "failed"
                        run.findings_generation_failure_code = (
                            "findings_generation_failed"
                        )
            except Exception:
                traceback.print_exc()

            results["failed"] += 1

    return results


if __name__ == "__main__":
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 50
    print(recover_findings(limit))
