# P5 Gap Register

Originating phase: P5 — Deliver Outcome Intelligence and Rollout Readiness

## Assessment Baseline

- Branch: `p5-outcomes-readiness-20261223` (branched cleanly from accepted P4 commit `a652eacee616a248e71c563f4c104486240c5f0f`)
- Accepted P4 Baseline Commit: `a652eacee616a248e71c563f4c104486240c5f0f` (`CohortOps-P4-Source-20261223.xml`, SHA-256: `8b668561e1392611a9669c939e48a916527891c08c5403c37b1add83069fac21`)
- Accepted P3 Implementation Commit: `c3bc218bd6dd98f23fdeb9de510f8e0e09577adc` (`CohortOps-P3-Final-Source-20261222.xml`, SHA-256: `cea8f671f2d73764556c7afc188daaeab8dcc4251b90ccab96d9b877fccfca8c`)
- Official P2 Maintainer Closure Reference: https://github.com/FDE-Projects-Infocreon/CohortOps-Academic-Operations-Learner-Success-Platform/discussions/3#discussioncomment-20446179
- Alembic Migration Head: `f1b8c3d7e200` (`down_revision = 08a4c2d9e100`)
- Formal P5 Status: **`PENDING INDEPENDENT MAINTAINER ACCEPTANCE`**

## Summary Matrix

| Gap ID | Requirement Reference | Actual Verification Status | Operational Impact | Priority | Owner | Recommended Resolution Stage |
|---|---|---|---|---|---|---|
| **P5-GAP-001** | `V-05.3`, Discussion `#6`, Customer SLA / RTO / RPO / Retention Target Sign-Off | `OPEN DEPENDENCY` (Backup/restore drill `0.33s`/`0.54s` `PASS`; load benchmark `p95=180.94ms`, `0` errors `PASS`; retention enforcement `PASS`; rollout `approved` blocked with HTTP `409` while customer targets remain unapproved) | Rollout disposition cannot be set to `approved` (`POST /readiness/rollout-disposition` enforces `409` gate) until the institution approves numeric SLA, peak concurrency, RTO/RPO, and retention-window targets. Current rollout disposition remains **`open`**. | High *(before production rollout)* | Accountable institutional reviewer & operations sponsor | Pre-production go-live review / customer SLA sign-off |
| **P5-GAP-002** | `V-05.1` / `V-05.2` / `V-05.3` Live Browser Populated Data & Governance Admin Identity | `PARTIAL` (Automated PostgreSQL `RS256` OIDC + 60-learner `V-05.1` + retention/disposition tests `PASS` (`3 passed`); live Chrome `Outcomes` `200 OK`, CSV export `200 OK`, and `Admin` P5 `403` RBAC verified; live demo DB has `0` seeded outcomes & demo user lacks institution-wide `access_administrator` / `technical_operator` grant) | Interactive browser verification of populated `60`-learner tables, clickable lifecycle trail modals, and IdP group publish/revoke buttons was exercised cleanly in PostgreSQL HTTP integration tests, while live Chrome confirmed UI rendering, CSV download (`0` rows), and fail-closed `HTTP 403` enforcement cleanly without fabricating users or mutating demo grants. | Medium | Institutional identity administrator & QA owner | Staging UAT environment verification with institution-issued non-admin / admin test identities |
| **P5-GAP-003** | Outcome Review Live Gemini Provider Qualification (`outcome_review`) | `NOT PERFORMED — outside approved verification scope` (Automated `outcome_review` worker: AI-disabled `model_profile_unavailable`, mocked validated `reviewed` window, `causal_claim_not_allowed`, and `unsupported_or_out_of_scope_citation` fallbacks `PASS`; [`Agent_Evaluation.md`](../phase-evidence/P5/Agent_Evaluation.md)) | Live external Gemini execution was intentionally excluded; deterministic outcome metrics and drill-downs are fully preserved when AI is disabled or in fallback mode, and live Gemini qualification stays gated pending credential/environment sign-off. | Medium *(High before live Gemini activation)* | Environment / AI governance owner | Staging live-provider qualification gate |
| **P5-GAP-004** | Carried-Forward P1–P4 Accepted Limitations (`P1-GAP-001`–`007`, `AD-01`–`03`, `P2-GAP-001`–`008`, `P3-GAP-001`–`007`, `P4-GAP-001`–`004`) | `RETAINED — WITH AD-01 SOFTWARE IMPLEMENTATION DELIVERED IN P5` | **`AD-01`** versioned IdP group-to-role/scope mapping (preview/publish/revoke + request-scoped verified `groups` propagation across P1–P5 APIs and immediate revocation on mapping/group/team changes) is implemented and PostgreSQL-verified in P5 (`test_v05_2_sso_group_mapping_cross_program_export_and_revocation`), leaving institutional Keycloak group assignment in staging (`P5-GAP-002`) as environment configuration. Remaining P1–P4 items (including `AD-02` managed secrets, `AD-03` async worker tier, `P4-GAP-002` `controlled_http` gateway) stay tracked cleanly under their existing owners. | Medium (`High` before external production rollout) | Security, identity, integrations & platform owners | Staging / pre-production qualification gates |

---

## Detailed Notes & Closure Conditions

### `P5-GAP-001` — Customer-Approved Operational Targets & Rollout Approval Gate
- Discussion `#6` explicitly directs: *"Treat missing approved targets or missing recovery proof as rollout dependencies. Obtain rollout disposition from the accountable reviewer."*
- Measured P5 operational evidence on the local Docker PostgreSQL stack:
  - Timed backup/restore (`docs/phase-evidence/P5/backup_restore_drill_log.md`): `pg_dump -Fc` = `0.33 s` (`4,464,694` bytes), `pg_restore` into isolated temporary DB `cohortops_p5_restore_drill` = `0.54 s`, `alembic_version = f1b8c3d7e200`, 1:1 row parity verified across core and P5 tables.
  - Peak HTTP load & tenant isolation (`docs/phase-evidence/P5/load_benchmark_results.json`): `139.56 RPS`, `p50 = 108.4 ms`, `p95 = 180.94 ms`, `p99 = 226.51 ms`, `error_count = 0` across `160` authenticated requests (`16` concurrent clients), `40 / 40` cross-tenant `404` probes isolated (`0` leaks); live Docker `/health` achieved `3,037.18 RPS`, `p95 = 7.69 ms`, `0` errors across `200` requests (`20` concurrent workers).
  - Retention enforcement (`test_v05_3_retention_policy_immutability_and_rollout_readiness_gating`): dry-run & selective purge cleaned only expired ephemeral `IdempotencyRecord` rows (`>30` days), preserving fresh cache rows and 100% of immutable `CaseEvent`, `InterventionDeliveryAttempt`, and `IdpGroupMappingEvent` records.
- Closure condition: Accountable institutional sponsor confirms target production peak concurrency, dataset size, SLA latency, RTO/RPO, and statutory retention years; re-run benchmark and restore drill against production-scale sizing before flipping `targets_customer_approved=true` and recording `disposition="approved"`.

### `P5-GAP-002` — Live Chrome Populated Dataset & Multi-Role SSO Realm Testing
- Live Chrome (`http://localhost:8081/`) verified all P5 views (`Outcomes`, `Admin · AI & Integrations`), `GET /outcomes` (`200`), `GET /outcomes/drilldown` (`200`), `GET /outcomes/reviews` (`200`), `GET /outcomes/export` CSV download (`200`), and fail-closed `403` RBAC on `/access/group-mappings` and `/readiness` (`docs/phase-evidence/P5/screenshots/`).
- Closure condition: Provision staging Keycloak test identities holding institution-wide `access_administrator`, `auditor`, and `academic_operations_manager` roles and seeded demo outcomes to complete UAT browser walkthroughs.

### `P5-GAP-003` — Live Gemini Provider Qualification
- Automated `outcome_review` worker tests ([`Agent_Evaluation.md`](../phase-evidence/P5/Agent_Evaluation.md)) verified AI-disabled auto-trigger fallback (`model_profile_unavailable` with trace redaction for non-operators), mocked validated `outcome_review` execution (`OutcomeWindow.status -> reviewed`), unsupported causal impact rejection (`causal_claim_not_allowed`), and fabricated/out-of-scope citation fallback (`unsupported_or_out_of_scope_citation`) while preserving quantitative metrics.
- Closure condition: Authorized API credential & staging approval before enabling live `outcome_review` or P3 model execution.

### `P5-GAP-004` — Retained P1–P4 Limitations
- All earlier phase registers remain preserved without altering historical evidence:
  - [`P1_GAP_REGISTER.md`](./P1_GAP_REGISTER.md)
  - [`P2_GAP_REGISTER.md`](./P2_GAP_REGISTER.md)
  - [`P3_GAP_REGISTER.md`](./P3_GAP_REGISTER.md)
  - [`P4_GAP_REGISTER.md`](./P4_GAP_REGISTER.md)
