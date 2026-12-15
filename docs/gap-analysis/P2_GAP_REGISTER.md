# P2 Gap Register

Originating phase: P2 — Connected Academic Monitoring and Cohort Operations

## Assessment baseline

- Branch: `p2-policy-integration-20261205`
- Reviewed implementation baseline: `b161575c8a3f639ef8cdfefadcf3dbc33661ae09`
- Latest documentation correction: `8d56e65`
- Status: C01 and C02 corrections implemented and verified; C03 evidence consolidated; final submission and formal maintainer review pending.


## C01 — Refresh-history authorization

- Required correction: Authorization must match the programme-wide scope of the refresh-history records returned.
- Implementation: Refresh-history authorization now requires programme-level technical-operator access rather than cohort-restricted access.
- Regression evidence: `backend/tests/test_connector_monitoring_api.py::test_connector_refresh_rejects_cohort_restricted_operator`.
- Validation: Included in the full backend test suite.
- Decision: Correction implemented; regression validation passed.

## C02 — Temporary Keycloak browser hook

- Required correction: Remove temporary browser exposure of the Keycloak object.
- Implementation: `window.__p2Keycloak` exposure removed from `frontend/src/keycloak.ts`.
- Validation: Frontend TypeScript and production build passed.
- Decision: Correction implemented; build passed.

## C03 — Consolidated synthetic acceptance

- Evidence: `docs/phase-evidence/P2/C03-consolidated-synthetic-acceptance-2026-12-16.md`.
- Automated case-effect test: `backend/tests/test_c02_controls.py::test_connector_worker_successfully_ingests_event`.
- Verified: Policy threshold, one affected enrollment, one created support case, cohort mean attendance rate of 73.75, associated case event, and replay with zero additional records or cases.
- Separate stale-feed test: `backend/tests/test_c02_controls.py::test_connector_worker_fails_closed_without_published_configuration`.
- Verified: Failed refresh, stale feed classification, preserved `known-good-watermark`, and preserved previous successful timestamp.
- Live evidence: `docs/phase-evidence/P2/V-02-live-acceptance-2026-12-15.txt`.
- Boundary: Automated case creation and stale-feed preservation are separate test executions. Live case creation and a naturally stopped external feed are not claimed.
- Decision: Consolidated evidence recorded; formal acceptance remains subject to maintainer review.


## P2-GAP-001 — Scoped configuration administrator provisioning

- Originating phase: P2.
- Expected behavior: An authorized administrator must be able to provision a dedicated demo identity with `configuration_administrator` access restricted to the synthetic demo institution and Learner Success Programme.
- Current implementation: A narrowly scoped, auditable bootstrap utility and six focused tests exist in the local working tree. The utility remains disabled and is excluded from the correction submission.
- Approval: The December 16 maintainer decision approves the narrowly scoped bootstrap utility and synthetic Keycloak environment recovery within the stated boundaries. No further approval is required for those approved actions.
- Recovery evidence: Master-realm administrator console access was recovered using a temporary administrator. The original `admin` account was restored and the temporary account deleted.
- Limitation: Master-realm console recovery does not provision a `cohortops` realm user. Exact cohortops Keycloak username-to-database-identity correspondence and authenticated live-demo scope remain unverified.
- Governance impact: Existing target database grants were not changed. No production identity provisioning or authorization bypass is claimed.
- Classification: Identity reconciliation and production qualification limitation.
- Recommended correction: Retain identity reconciliation and production qualification evidence; do not broaden P2 into a general administration framework.
- Decision: Keep the bootstrap utility disabled. Document identity reconciliation, provisioning dependencies and production qualification requirements.

## P2-GAP-002 — Live connector acceptance evidence

- Originating phase: P2.
- Expected behavior: Demonstrate a registered synthetic connector, tested and published configuration, synchronization, replay behavior, intended case effect, and visibly stale feed state through the authenticated application.
- Live evidence: `V-02-live-acceptance-2026-12-15.txt` records synthetic connector synchronization, published configuration use, one policy evaluation, replay without duplicate ingestion, and stale-feed classification through the monitoring API.
- Additional evidence: `docs/phase-evidence/P2/C03-consolidated-synthetic-acceptance-2026-12-16.md`.
- Automated case effect: The synthetic integration test verifies the policy threshold, affected enrollment, support-case creation, cohort metric reconciliation and replay without duplicate case creation.
- Stale-feed evidence: A separate automated test verifies fail-closed behavior and preservation of the last valid checkpoint and previous successful timestamp.
- Operational impact: Live synchronization, policy evaluation, replay and controlled API freshness classification have been demonstrated. Automated case creation and stale-feed checkpoint preservation are established in separate test executions.
- Limitations: Live case creation, a naturally stopped external feed, exact live identity-to-scope correspondence and complete authenticated dashboard screenshot evidence are not established.
- Classification: Live technical acceptance demonstrated with remaining evidence and review limitations.
- Recommended correction: Retain the consolidated evidence and distinguish automated synthetic behavior from live demonstrations. Do not claim unverified live behavior.
- Decision: Evidence consolidated; formal maintainer review remains pending.

## P2-GAP-003 — Replay-specific evidence clarity

- Originating phase: P2.
- Expected behavior: Demonstrate that replaying the same source event does not create duplicate event or case effects.
- Current implementation: The existing connector worker test explicitly performs a second refresh using the exact same source revision and verifies zero newly created records, zero policy evaluations, zero affected records, zero newly created cases, and one remaining active case.
- Evidence: `V-02.2-sync-replay-case-evidence.txt`; test `backend/tests/test_c02_controls.py::test_connector_worker_successfully_ingests_event` passed (1 passed).
- Operational impact: Automated replay and live replay both demonstrate successful replay without duplicate event creation. The live replay run and checkpoint watermark are documented in the December 15 live acceptance evidence.
- Classification: Evidence traceability gap.
- Recommended correction: No further automated test correction required. Retain the passing test output in the P2 evidence bundle.
- Decision: Replay idempotency evidence demonstrated by automated and live checks; retain both evidence records for review.

## P2-GAP-004 — Missing approved phase feeder documents

- Originating phase: P2 assessment reconciliation.
- Expected behavior: Reconcile implementation against the approved Set 02 `Integration_and_Admin.md` and Set 03 `Phase_Gates.md` documents.
- Current implementation: These exact documents have not been located in the supplied repository assessment materials. Available P1 feeder documents and the expanded Product Bible do not establish the complete contents of those missing documents.
- Evidence: Repository feeder-document inventory and assessment workspace search.
- Operational impact: Exact requirement-level reconciliation against these two documents remains incomplete.
- Classification: External source-document dependency; scope-reconciliation limitation.
- Recommended correction: Obtain the official approved copies from the maintainer and reconcile their requirements before declaring full P2 scope coverage.
- Decision: Open; no missing requirements should be invented or assumed.

## Automated validation confirmed

The supplied test outputs establish:

- Mapping change after test requires retesting before publication: PASS.
- Connector worker event ingestion: PASS.
- Worker fails closed without published configuration: PASS.
- Ambiguous identity stops processing without advancing checkpoint: PASS.
- Monitoring health calculates effective freshness: PASS.

These automated and live results do not replace outstanding screenshot evidence, any remaining approved acceptance criteria, or the formal maintainer closure decision.


## Identity verification and recovery record — 2026-12-16

- The `cohortops` realm and `cohortops-frontend` client were previously verified enabled; the realm had zero users at the time of the December 13 read-only verification.
- The December 13 identity observations are historical and do not describe the later master-realm administrator recovery.
- A temporary master-realm recovery administrator was created, used and deleted.
- The original master-realm `admin` account was restored.
- No `cohortops` realm user was provisioned through this recovery.
- The target database identity and its existing grants were not modified during master-realm administrator recovery.
- This recovery does not establish a cohortops realm operator identity or its correspondence to a database subject.
- The narrow bootstrap utility remains disabled.
- Production identity qualification remains an accepted limitation requiring separate evidence.

## Scope reconciliation — additional local artifacts

- Local working-tree artifacts include an access-grant creation API, quota bootstrap audit model and related migrations/services.
- Their purpose, approval boundary, migration implications and inclusion in the approved P2 scope require explicit reconciliation against authoritative phase materials.
- The December 16 approval for the narrowly scoped bootstrap utility and synthetic Keycloak recovery is not blanket approval for every additional endpoint, model or migration.
- These additional artifacts are not included in the limited correction submission.
- No broader administration framework or additional product scope is being undertaken.
