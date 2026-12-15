# P2 Gap Register

Originating phase: P2 — Connected Academic Monitoring and Cohort Operations

## Assessment baseline

- Branch: `p2-policy-integration-20261205`
- Reviewed implementation baseline: `b161575c8a3f639ef8cdfefadcf3dbc33661ae09`
- Latest documentation correction: `8d56e65`
- Status: Implementation submitted; live acceptance and formal closure pending.

## P2-GAP-001 — Scoped configuration administrator provisioning

- Originating phase: P2.
- Expected behavior: An authorized administrator must be able to provision a dedicated demo identity with `configuration_administrator` access restricted to the synthetic demo institution and Learner Success Programme.
- Current implementation: A one-time, auditable demo bootstrap utility and six focused passing tests exist in the local working tree. They are excluded from this documentation commit pending maintainer verification of identity provisioning and approval. The utility remains disabled.
- Evidence: The bootstrap utility and focused tests are local working-tree artifacts excluded from this commit. Maintainer approval for the narrow demo bootstrap approach remains unverified.
- Governance impact: Authenticated live connector operations have now been demonstrated in the local environment. However, the approved identity provisioning route, Keycloak account correspondence and P2 maintainer approval reference remain unverified. The operator database identity retains its synthetic issuer. No issuer or grants were changed.
- Classification: Maintainer-dependent identity provisioning and approval verification.
- Recommended correction: Obtain the approved identity provisioning details and P2 maintainer approval reference. Restore or provision identities only through the maintainer-approved process. Verify their subjects and issuer claims, then perform audited recovery and scoped bootstrap only after authorization checks pass. Keep the bootstrap disabled until then.
- Decision: Utility implementation and focused tests complete; bootstrap remains disabled. Obtain maintainer confirmation of the approved identity and provisioning route before any recovery or bootstrap execution. No authorization bypass, role weakening or direct database grant permitted.

## P2-GAP-002 — Live connector acceptance evidence

- Originating phase: P2.
- Expected behavior: Demonstrate a registered synthetic connector, tested and published configuration, synchronization, replay behavior, intended case effect, and visibly stale feed state through the authenticated application.
- Current implementation: Automated validation has passed. Live authenticated demonstrations have also established synthetic connector synchronization, published configuration use, one policy evaluation, replay without duplicate ingestion, and stale-feed classification through the monitoring API. Detailed run identifiers and results are recorded in `V-02-live-acceptance-2026-12-15.txt`.
- Evidence:
  - `V-02.1-V-02.2-test-evidence.txt`
  - `V-02.2-sync-replay-case-evidence.txt`
  - `V-02.3-test-evidence.txt`
  - `docs/phase-evidence/P2/README.md`

  - `docs/phase-evidence/P2/V-02-live-acceptance-2026-12-15.txt`
- Operational impact: Core live synchronization, policy evaluation, replay and API freshness classification have been demonstrated. Authenticated dashboard screenshots and a naturally stopped external feed demonstration remain outstanding. Automated case creation and replay behavior are verified by the isolated integration test; a live authenticated case-effect demonstration remains outstanding if required by the approved acceptance criteria.
- Classification: Live technical acceptance partially demonstrated; remaining evidence and review requirements are open. Identity governance under P2-GAP-001 remains a separate dependency for formal closure.
- Recommended correction: Capture authenticated dashboard and audit screenshots; perform a naturally stopped-feed demonstration if required by the approved acceptance criteria; verify and document the intended case-effect scenario; retain the live evidence file and obtain maintainer review.
- Decision: Partially demonstrated. Close only after remaining screenshots, case-effect/stopped-feed requirements and maintainer review are addressed.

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


## Latest live identity verification — 2026-12-13

Read-only verification confirms that the `cohortops` realm and
`cohortops-frontend` client are enabled, but the realm currently returns
zero users.

The operator database identity remains active with its original synthetic
issuer. The target database identity remains active with the expected
plain-text realm issuer. Its existing `program_owner` and
`technical_operator` grants remain active.

The recovery service's expected issuer matches the configured realm URL.
No identity recovery or grant modification has been performed.

**P2-GAP-001 remains open:** approved Keycloak account provisioning details
and a maintainer approval reference are required before any identity recovery
or bootstrap execution. Live technical acceptance under P2-GAP-002 has been
partially demonstrated; its remaining evidence and review requirements are
tracked independently.
