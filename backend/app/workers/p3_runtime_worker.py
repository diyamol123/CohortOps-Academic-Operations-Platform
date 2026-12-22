"""Bounded sequential runtime for P3 recovery, dispatch and execution."""

import logging
import time

from backend.app.db.session import get_session_factory
from backend.app.workers.findings_recovery_worker import recover_findings
from backend.app.workers.p3_trigger_dispatcher import dispatch_p3_triggers
from backend.app.workers.p3_agent_run_worker import process_queued_agent_runs

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("p3-runtime")


def run_cycle():
    factory = get_session_factory()

    recovered = recover_findings(limit=50)

    with factory.begin() as session:
        dispatched = dispatch_p3_triggers(session, limit=50)

    executed = process_queued_agent_runs(limit=20, session_factory=factory)

    summary = {
        "findings_recovery": recovered,
        "triggers_dispatched": dispatched,
        "agent_runs": executed,
    }
    logger.info("P3 cycle completed: %s", summary)
    return summary


def main():
    logger.info("P3 runtime worker started")

    while True:
        try:
            run_cycle()
        except Exception:
            logger.exception("P3 runtime cycle failed")

        time.sleep(15)


if __name__ == "__main__":
    main()
