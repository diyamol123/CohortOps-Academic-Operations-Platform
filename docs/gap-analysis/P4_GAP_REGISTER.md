# P4 Gap Register

Originating phase: P4 — Deliver Coordinated Interventions and Capacity Management

## Assessment Baseline

- Branch: `p4-interventions-capacity-20261222`
- Parent P3 Handover Commit: `d437df2532045938aa36ceb17d0fa2761b6a32f3`
- Accepted P3 Implementation Commit: `c3bc218bd6dd98f23fdeb9de510f8e0e09577adc` (`CohortOps-P3-Final-Source-20261222.xml`, SHA-256: `cea8f671f2d73764556c7afc188daaeab8dcc4251b90ccab96d9b877fccfca8c`)
- Accepted P2 Predecessor Commit: `26bde5a4e1f3706f5ad3a77f15aa99d77c22d7b2` (`discussions/3#discussioncomment-20446179`)
- Formal P4 Status: **`PENDING INDEPENDENT MAINTAINER ACCEPTANCE`** *(working tree uncommitted per workspace review rule until explicit commit authorization)*

## Summary Matrix

| Gap ID | Requirement Reference | Actual Verification Status | Operational Impact | Priority | Owner | Recommended Resolution Stage |
|---|---|---|---|---|---|---|
| **P4-GAP-001** | `V-04.1`, `V-04.3`, Set 01–03 Delegated Capacity & Counselor Browser Workflows | `PARTIAL / BLOCKED LIVE BROWSER WRITE` (Automated FastAPI + PostgreSQL `TestClient` suite `PASS` (`8 passed`); live browser RBAC `403` `PASS`; live browser manager/counselor execution `BLOCKED`) | Active demo Keycloak identity (`dedecf6e...`) holds `configuration_administrator`, `technical_operator`, and `program_owner` only—it lacks `academic_operations_manager` and `counselor` grants (`POST /proposals/capacity-actions` returned `403` in live Chrome as designed). Per policy, no synthetic Keycloak users or unauthorized role grants were created. | Medium | Institution identity / access administrator | Pre-P5 staging / institutional UAT readiness |
| **P4-GAP-002** | Discussion `#5` Controlled Channel / External Messaging Qualification (`controlled_http`) | `NOT PERFORMED — outside approved P4 verification scope` | External live SMS/email delivery via `controlled_http` (`COHORTOPS_LIVE_OUTREACH_ENABLED`) is intentionally disabled and unverified against third-party messaging gateways; controlled outreach is verified strictly via `synthetic_controlled` with `.example` / `synthetic:` allowlists. | High *(before external rollout)* | Maintainer / integrations & environment owner | Controlled non-production integration smoke test prior to live channel enablement |
| **P4-GAP-003** | `V-04.2` & `Outcomes` Live Browser Populated `Unknown Delivery` Reconciliation UI | `PARTIAL` (Automated concurrent PostgreSQL workers + HTTP reconciliation + DB trigger immutability `PASS`; live demo DB has `0` live `unknown` deliveries) | Live `Outcomes` and `Team Capacity` tabs cleanly render separated `unknown_deliveries_count` (`0`) and reconciliation UI forms when `unknown_delivery` targets exist; end-to-end populated unknown-delivery reconciliation was verified via PostgreSQL integration tests rather than mutating live demo DB rows directly. | Medium | QA / operations owner | Staging UAT fault-injection walkthrough |
| **P4-GAP-004** | Seeded P1 Demo Data Compatibility (`assignee_id: "demo-counselor"`) | `MITIGATED IN UI / EXISTING DATA RETAINED` | Three seeded P1 demonstration cases in `CohortOps Demonstration Institution` carry string `"demo-counselor"` instead of an active counselor UUID (`UserIdentity`). `P4TeamCapacity.tsx` filters default prefill against active UUID `eligible_owners` so non-UUID legacy labels are not forwarded unless selected; historical P1 demo rows were preserved untouched. | Low | Demo seed / operations maintainer | Clean UUID demo seed alignment during staging reset |
| **P4-GAP-005** | Retained P1, P2 & P3 Accepted Limitations (`P1-GAP-001`–`007`, `AD-01`–`03`, `P2-GAP-001`–`008`, `P3-GAP-001`–`007`) | `RETAINED — CARRIED FORWARD UNCHANGED` | Preserves existing security, IdP (`AD-01` due by P5 latest closure gate), managed secret-store (`AD-02` / `P2-GAP-006`), Set 02/03 reconciliation history (`P2-GAP-004`), P3 non-admin Keycloak login (`P3-GAP-001`), live Gemini qualification (`P3-GAP-002`), and global outbox dispatcher batching (`P3-GAP-007`). | Medium (`High` before live enablement) | Project, security, identity & deployment owners | Respective P5 / staging / deployment qualification gates |

---

## P4-GAP-001 — Live Browser Manager/Counselor Capacity & Consent Execution

- Requirement reference: Discussion `#5` UI & Validation checklist; Set 04 `V-04.1`, `V-04.3`.
- Expected behavior: Authorized `academic_operations_manager` and `counselor` browser sessions create, approve, dispatch, and reconcile capacity/outreach proposals interactively in the browser.
- Current verification status:
  - **Automated PostgreSQL HTTP Integration (`PASS`):** `backend/tests/test_p4_outreach_and_capacity.py` (`4 passed`) and `backend/tests/test_p4_acceptance_v04.py` (`4 passed`) exercise `academic_operations_manager`, `counselor`, `auditor`, and `configuration_administrator` principals end-to-end across `POST /proposals/intervention-plans`, `POST /proposals/capacity-actions`, `POST /proposals/{id}/approve`, `POST /commands/{id}/dispatch`, `POST /commands/{id}/targets/{tid}/reconcile`, and `PUT /learners/{id}/consent`.
  - **Live Chrome RBAC Enforcement (`PASS`):** Signed-in `program_owner` (`dedecf6e...`) can inspect `Team Capacity` (`200 OK`) and attempting `POST /api/v1/proposals/capacity-actions` in Chrome cleanly returns `HTTP 403` (`Capacity proposal requires delegated academic_operations_manager access.`).
  - **Live Browser Write Execution (`BLOCKED`):** No authorized `academic_operations_manager` or `counselor` Keycloak credential exists in the local demo realm (`user_identities`).
- Operational impact: Browser rendering of post-approval command rows and post-dispatch `Outcomes` counts rests on empty-state live checks + full automated backend/DB verification rather than interactive non-admin Keycloak clicks.
- Priority: Medium (nonblocking with explicit limitation).
- Owner: Institution identity / access administrator.
- Recommended resolution stage: Pre-P5 staging / institutional UAT readiness (`AD-01`).

## P4-GAP-002 — External Messaging Gateway (`controlled_http`) Qualification

- Requirement reference: Discussion `#5` Excluded scope (*Autonomous sending and production rollout claims*); Set 02 `Integration_and_Admin.md`.
- Expected behavior: Any future third-party HTTPS outreach connector requires institutional secret-store credential resolution, domain allowlisting, and non-production smoke validation before activation.
- Current verification status: **`NOT PERFORMED — outside approved P4 verification scope.`** `p4_outreach_adapter.py` enforces `COHORTOPS_LIVE_OUTREACH_ENABLED` fail-closed (`live_outreach_execution_disabled`), synthetic domain restrictions (`.example`, `.test`, `.invalid`, `.local`, `synthetic:`), `auto_escalation_enabled == False`, and institution-bound `secret-ref:<inst>:<name>` lookup.
- Priority: High prior to enabling any non-synthetic external messaging adapter.
- Owner: Project maintainer / integrations owner.
- Recommended resolution stage: Dedicated non-production integration qualification milestone.

## P4-GAP-003 — Live Browser Populated `Unknown Delivery` Reconciliation Demonstration

- Requirement reference: Discussion `#5` & `Product_Bible.md` (`Display unknown deliveries separately`; reconcile ambiguous delivery).
- Current verification status: **PARTIAL** — automated PostgreSQL worker & HTTP API suite (`test_v04_2_concurrent_workers_timeout_and_reconciliation_ledger`) verifies `Barrier(2)` concurrent worker locking, `P4OutreachTimeoutError` after adapter acceptance holding `unknown_delivery`, `0` unsafe auto-retries, `outcomes.unknown_deliveries_count == 1` separation, `query_provider` and `operator_decision` reconciliation, idempotency replay, and PostgreSQL trigger immutability on `intervention_delivery_attempts`. Live Chrome verifies the `Outcomes` tab separates `Confirmed Outreach Count` and `Unknown Deliveries Count` KPIs cleanly (`p4-outcomes-unknown-separation.png`).
- Owner: QA / operations owner.
- Recommended resolution stage: Staging UAT fault-injection walkthrough.

## P4-GAP-004 — Seeded P1 Demo Assignee Label Compatibility

- Current verification status: Observed during live Chrome testing against `CohortOps Demonstration Institution`: seeded P1 demo cases `83a2f2a9...`, `92902ac5...`, `1014ca4b...` store `assignee_id = "demo-counselor"`, whereas `ActionCommandTarget` / `CapacityProposalTargetItem.target_assignee_id` expects an active counselor `UUID` present in `eligible_owners`. `P4TeamCapacity.tsx` now filters initial target-counselor prefill against active `eligible_owners` UUIDs (`Keep / unassigned` default for legacy labels) and verified clean `HTTP 403` submission with zero `HTTP 422` errors.
- Owner: Demo seed / operations maintainer.
- Recommended resolution stage: Next staging seed refresh.

## P4-GAP-005 — Retained P1, P2, and P3 Limitations

- All prior accepted limitations remain open under their original phase registers without modification:
  - [`P1_GAP_REGISTER.md`](./P1_GAP_REGISTER.md) (`P1-GAP-001`–`007`, `AD-01`–`03`)
  - [`P2_GAP_REGISTER.md`](./P2_GAP_REGISTER.md) (`P2-GAP-001`–`008`)
  - [`P3_GAP_REGISTER.md`](./P3_GAP_REGISTER.md) (`P3-GAP-001`–`007`)
