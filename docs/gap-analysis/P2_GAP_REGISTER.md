# P2 Gap Register

Originating phase: P2 — Connected Academic Monitoring and Cohort Operations

## Assessment baseline

- Branch: `p2-policy-integration-20261205`
- Reviewed implementation baseline: `b161575c8a3f639ef8cdfefadcf3dbc33661ae09`
- Latest source commit: `9d7a6e069f6c1229f058a1f51b693cad0efae202`
- Status: C01 and C02 corrections implemented and verified; C03 evidence consolidated; supporting identity-recovery and demo-bootstrap source committed; final submission and formal maintainer review pending.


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

- Priority: High — identity governance and production qualification remain unverified.
- Owner: Project maintainer and authorized institution administrator.
- Resolution stage: Post-P2 identity qualification; before any production identity provisioning or reliance on the bootstrap utility.


- Originating phase: P2.
- Expected behavior: An authorized administrator must be able to provision a dedicated demo identity with `configuration_administrator` access restricted to the synthetic demo institution and Learner Success Programme.
- Current implementation: The narrowly scoped demo-configuration bootstrap utility, identity-recovery service, audit model and supporting Alembic migrations are committed in `9d7a6e069f6c1229f058a1f51b693cad0efae202`. The utility remains disabled. The access/bootstrap test group passed 23 tests, and the full backend suite passed 241 tests.
- Approval: The December 16 maintainer decision approves the narrowly scoped bootstrap utility and synthetic Keycloak environment recovery within the stated boundaries. No further approval is required for those approved actions.
- Recovery evidence: Master-realm administrator console access was recovered using a temporary administrator. The original `admin` account was restored and the temporary account deleted.
- Limitation: Master-realm console recovery does not provision a `cohortops` realm user. Exact cohortops Keycloak username-to-database-identity correspondence and authenticated live-demo scope remain unverified.
- Governance impact: Existing target database grants were not changed. No production identity provisioning or authorization bypass is claimed.
- Classification: Identity reconciliation and production qualification limitation.
- Recommended correction: Retain identity reconciliation and production qualification evidence; do not broaden P2 into a general administration framework.
- Decision: Keep the bootstrap utility disabled. Document identity reconciliation, provisioning dependencies and production qualification requirements.

## P2-GAP-002 — Live connector acceptance evidence

- Priority: Medium — technical demonstrations exist, but some live acceptance conditions remain unverified.
- Owner: Project maintainer / P2 acceptance reviewer.
- Resolution stage: P2 closure review; perform further demonstrations only if required by the approved acceptance criteria.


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

- Priority: Low — replay behavior is demonstrated; the remaining concern is evidence traceability.
- Owner: Project maintainer / evidence packager.
- Resolution stage: P2 evidence consolidation and closure review.


- Originating phase: P2.
- Expected behavior: Demonstrate that replaying the same source event does not create duplicate event or case effects.
- Current implementation: The existing connector worker test explicitly performs a second refresh using the exact same source revision and verifies zero newly created records, zero policy evaluations, zero affected records, zero newly created cases, and one remaining active case.
- Evidence: `V-02.2-sync-replay-case-evidence.txt`; test `backend/tests/test_c02_controls.py::test_connector_worker_successfully_ingests_event` passed (1 passed).
- Operational impact: Automated replay and live replay both demonstrate successful replay without duplicate event creation. The live replay run and checkpoint watermark are documented in the December 15 live acceptance evidence.
- Classification: Evidence traceability gap.
- Recommended correction: No further automated test correction required. Retain the passing test output in the P2 evidence bundle.
- Decision: Replay idempotency evidence demonstrated by automated and live checks; retain both evidence records for review.

## P2-GAP-004 — Missing approved phase feeder documents

- Priority: Medium — full requirement-level scope reconciliation cannot be confirmed without the approved source documents.
- Owner: Phase maintainer / document owner.
- Resolution stage: External dependency; obtain the official documents and reconcile requirements before claiming complete P2 scope coverage.


- Originating phase: P2 assessment reconciliation.
- Expected behavior: Reconcile implementation against the approved Set 02 `Integration_and_Admin.md` and Set 03 `Phase_Gates.md` documents.
- Current implementation: These exact documents have not been located in the supplied repository assessment materials. Available P1 feeder documents and the expanded Product Bible do not establish the complete contents of those missing documents.
- Evidence: Repository feeder-document inventory and assessment workspace search.
- Operational impact: Exact requirement-level reconciliation against these two documents remains incomplete.
- Classification: External source-document dependency; scope-reconciliation limitation.
- Recommended correction: Obtain the official approved copies from the maintainer and reconcile their requirements before declaring full P2 scope coverage.
- Decision: Open; no missing requirements should be invented or assumed.

## P2-GAP-005 — Deployment and environment reproducibility

- Originating phase: P2.
- Expected behavior: The approved application and integration workflow should have reproducible environment configuration and deployment evidence appropriate to the intended deployment target.
- Current implementation: The December 15 P2 live acceptance was performed in the local CohortOps application with Keycloak. The available P2 evidence does not establish a reproducible production deployment or production environment qualification.
- Evidence: `docs/phase-evidence/P2/V-02-live-acceptance-2026-12-15.txt`; `docs/phase-evidence/P2/README.md`.
- Operational impact: Local acceptance results cannot independently establish production deployment readiness or reproducibility.
- Classification: Deployment and environment qualification limitation; no deployment failure is asserted.
- Priority: Medium — production deployment qualification has not been established.
- Owner: Project maintainer / deployment and environment owner.
- Recommended correction: Reconcile deployment configuration, environment dependencies and repeatable deployment evidence during the appropriate subsequent deployment-readiness phase.
- Resolution stage: Subsequent deployment-readiness phase, before production deployment.
- Decision: Accepted as a nonblocking limitation for P2. Do not claim production deployment readiness.

## P2-GAP-006 — Real institutional connector qualification

- Originating phase: P2, with earlier approved P1 limitations.
- Expected behavior: Qualify an external institutional connector using approved secret management, environment configuration, identity controls and operational validation before enabling institutional production use.
- Current implementation: P2 demonstrated synthetic connector synchronization, policy evaluation, replay and monitoring in the local Keycloak environment. The P1 architecture decision AD-02 deferred managed secret-store integration and prohibits treating the sample/demo secret-reference approach as approval for live institutional connector use.
- Evidence: `docs/P1_Architecture_Decisions_and_Execution_Tracker.md` (AD-02); `docs/P1_Phase_Closure_Report.md`; `docs/phase-evidence/P2/V-02-live-acceptance-2026-12-15.txt`.
- Operational impact: Real institutional connector use cannot be considered qualified or production-ready.
- Classification: External integration and managed-secret-store qualification limitation.
- Priority: High before any live institutional connector enablement; nonblocking while only synthetic/demo integrations are used.
- Owner: Connector / security implementation owner.
- Recommended correction: Complete managed secret-store integration and qualify an explicitly approved external connector using authorized non-production credentials and acceptance evidence.
- Resolution stage: Subsequent integration/security qualification phase; before enabling live institutional connector use.
- Decision: Synthetic P2 acceptance is retained. No production credentials or live institutional connector readiness are claimed.

## P2-GAP-007 — Additional administrative functionality and migration scope

- Originating phase: P2 scope and implementation reconciliation.
- Expected behavior: Administrative endpoints, access-grant operations, bootstrap/audit models and schema migrations must be explicitly reconciled against approved phase requirements and authorization boundaries.
- Current implementation: The tracked source contains access-grant functionality and additional identity-recovery and quota-bootstrap audit artifacts. Commit `9d7a6e069f6c1229f058a1f51b693cad0efae202` adds identity-recovery and demo-bootstrap services, an audit model and two Alembic migrations. The narrow December 16 approval does not constitute blanket approval for every administrative endpoint or migration.
- Evidence: `git show --stat 9d7a6e0`; `git show --stat 718c88d`; tracked API, service, model and Alembic source; December 16 maintainer closure instruction.
- Operational impact: Unreconciled administrative scope could introduce unapproved product behavior or schema changes if treated as generally authorized.
- Classification: Administrative scope and migration-governance limitation.
- Priority: High before enabling or extending unverified privileged functionality; otherwise nonblocking for the accepted P2 submission.
- Owner: Project maintainer / architecture and database migration owner.
- Recommended correction: Reconcile each administrative capability and migration with the approved feeder requirements. Preserve existing authorization boundaries and keep unverified privileged provisioning disabled.
- Resolution stage: Scope review during P2 closure; any additional implementation only in an explicitly approved subsequent phase.
- Decision: No broader administration framework or additional functionality is authorized by the narrow bootstrap/recovery approval.

## P2-GAP-008 — Previously accepted P1 limitations

- Originating phase: P1 — UI/UX and Product Experience Assessment.
- Expected behavior: Preserve the original P1 experience requirements and accepted architecture limitations until they are addressed through their approved remediation gates.
- Current implementation: P1-GAP-001 through P1-GAP-006 record incomplete dashboard drill-down, Student Profile, Counsellor Workspace, People and Access management UI, follow-up lifecycle UI and intervention/outcome UI coverage. P1-GAP-007 records application-level Priority Outreach regression evidence and the separate live identity-provider testing limitation.
- Additional accepted architecture limitations: AD-01 identity-provider group mapping is deferred to the P5 latest closure gate; AD-02 managed secret-store integration is required before live institutional connector use; AD-03 identity merging and reconciliation were deferred from P1 into subsequent identity-reconciliation work.
- Evidence: `docs/gap-analysis/P1_GAP_REGISTER.md`; `docs/gap-analysis/P1_Assessment_Followup.md`; `docs/P1_Architecture_Decisions_and_Execution_Tracker.md`; `docs/P1_Phase_Closure_Report.md`.
- Operational impact: Some staff experiences remain incomplete, local access administration still relies on explicit scoped grants, managed secret-store integration is outstanding, and identity merging remains subject to proposal/approval controls.
- Classification: Previously accepted P1 scope and architecture limitations; not newly discovered P2 failures.
- Priority: Medium for deferred user-facing experiences; high before live institutional connector enablement for AD-02; AD-01 retains its approved P5 gate.
- Owner: Project / architecture owner; relevant UI/UX, connector/security and identity/reconciliation owners.
- Recommended correction: Retain all original P1 findings and remediate at their approved consolidated correction or architecture gates. Do not weaken authorization, consent, tenant isolation or identity controls.
- Resolution stage: Subsequent consolidated UI/UX correction and the individual approved architecture gates, including P5 for AD-01.
- Decision: P1 remains closed with accepted limitations according to the December 4 mentor acceptance follow-up. These limitations are not represented as completed P2 functionality.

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
- The committed source snapshot includes the identity-recovery and demo-bootstrap files listed in commit `9d7a6e069f6c1229f058a1f51b693cad0efae202`. Their presence in the source does not establish blanket approval for broader administrative functionality or production provisioning. The access-grant API and other administrative capabilities must be assessed separately against the authoritative phase requirements.
- No broader administration framework or additional product scope is being undertaken.
