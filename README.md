# CohortOps — Academic Operations and Learner Success Platform

## Project overview

CohortOps is an academic operations platform designed to help institutions monitor learner activity, identify cohort-level risks, and coordinate appropriate student support.

The P2 phase extends the existing student-support workflow with connector integration, normalized learning events, policy-controlled evaluation, and cohort monitoring.

## P2 objective

Connect trusted activity sources and turn their updates into actionable cohort monitoring information.

## Implemented capabilities

### Connector management
- Scoped connector registration.
- Connector configuration drafts.
- Field mapping revisions.
- Configuration testing and publication controls.
- Fixture-based connector adapter.
- Refresh requests and synchronization history.

### Learning event processing
- Normalized learning events.
- Source-identity deduplication.
- Cursor and checkpoint handling.
- Invalid and ambiguous input quarantine.
- Replay protection.
- Policy-version-bound event evaluation.

### Cohort monitoring
- Program and cohort scoped monitoring.
- Connector health and freshness information.
- Checkpoint visibility.
- Quarantine visibility.
- Monitoring API and frontend workspace integration.

## Architecture

Backend:
- Python
- FastAPI
- SQLAlchemy
- Alembic
- PostgreSQL
- Pytest

Frontend:
- React
- TypeScript
- Vite

Runtime:
- Docker Compose
- Keycloak authentication

## Security and operational controls

- Connector registration requires scoped configuration-administrator authorization.
- Monitoring endpoints enforce institution, program, and cohort scope.
- Connector refresh operations require technical-operator authorization.
- Invalid and ambiguous source records are not silently accepted.
- Authorization checks have not been bypassed to produce demonstration evidence.

## Validation evidence

P2 automated evidence is maintained in:

`docs/phase-evidence/P2/`

Recorded validation includes:
- V-02.1 mapping revision and test-before-publish checks.
- V-02.2 synchronization, replay, and case-effect checks.
- V-02.3 ambiguous identity, checkpoint, and stale-state checks.
- Backend regression tests.
- Frontend production build.
- Git whitespace and patch validation.

See `docs/phase-evidence/P2/README.md` for the recorded results and limitations.

## Current phase status

P2 implementation and automated evidence have been submitted on branch:

`p2-policy-integration-20261205`

The live connector demonstration is not yet complete. The current demo identity does not have an approved scoped `configuration_administrator` grant.

The following remain pending:
- Approved administrator provisioning.
- Live connector configuration and publication.
- Live synchronization and replay demonstration.
- Physical stopped-feed and stale-coverage dashboard evidence.
- Formal P1 feeder approval confirmation.
- Maintainer review and P2 closure decision.

No production-readiness or formal phase-acceptance claim is made.

## Repository structure

- `backend/` — API, services, models, workers and tests.
- `frontend/` — academic operations workspace and monitoring UI.
- `docs/phase-evidence/P2/` — P2 acceptance evidence and review record.
- `baseline/` — prior phase baseline material.
