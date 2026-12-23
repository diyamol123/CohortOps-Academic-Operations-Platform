# P4 Acceptance Evidence — Coordinated Interventions, Capacity & Controlled Dispatch

- **Phase:** P4 · Deliver coordinated interventions and capacity management (`discussions/5`)
- **Branch:** `p4-interventions-capacity-20261222`
- **Parent P3 Handover Commit:** `d437df2532045938aa36ceb17d0fa2761b6a32f3`
- **Accepted P3 Implementation Baseline:** `c3bc218bd6dd98f23fdeb9de510f8e0e09577adc` (`CohortOps-P3-Final-Source-20261222.xml`, SHA-256: `cea8f671f2d73764556c7afc188daaeab8dcc4251b90ccab96d9b877fccfca8c`)
- **Official P2 Closure Reference:** https://github.com/FDE-Projects-Infocreon/CohortOps-Academic-Operations-Learner-Success-Platform/discussions/3#discussioncomment-20446179
- **Formal P4 Disposition:** **`PENDING INDEPENDENT MAINTAINER ACCEPTANCE`**

---

## 1. Mandatory Feeder Verification

| Artifact | Verified Reference / Digest | Status |
|---|---|---|
| Accepted P3 implementation XML | `CohortOps-P3-Final-Source-20261222.xml` · SHA-256: `cea8f671f2d73764556c7afc188daaeab8dcc4251b90ccab96d9b877fccfca8c` | `shasum -a 256 -c` **OK** |
| P3 handover baseline XML | `CohortOps-P3-Handover-Baseline-20261222.xml` · SHA-256: `a4d158c3a8696e875488390bf81b8629ff04a53c78e939f4164575bb79431bc0` | `shasum -a 256 -c` **OK** |
| Set 01–04 Feeder Contracts | `AA004_FDE_Set_01_Product_Bible_v1.0.zip`, `Integration_and_Admin.md`, `Agents_and_Actions.md`, `AA004_FDE_Set_04_Validation_v1.0_P3_only_merged.zip` | Verified before P4 edits |

---

## 2. Implemented P4 Architecture & Artifacts

### Schema & Alembic Migration (`08a4c2d9e100`)
- **`backend/alembic/versions/08a4c2d9e100_add_p4_interventions_capacity_dispatch.py`** (`down_revision = "f7c2a91d6e40"`):
  - `learner_consents`: institution/program/enrollment/channel consent tracking, revision, and `.example` / `synthetic:` destination snapshot.
  - `action_commands`: bound `ProposalApproval` snapshot (`command_key`, `content_hash`, pinned `outreach_config_id`, `outreach_config_revision`, `outreach_content_hash`, `playbook_key`, `channel`, `template_version`, `expires_at`).
  - `action_command_targets`: per-target outbox row (`expected_case_revision`, `target_team_id`, `target_assignee_id`, `follow_up_title`, `follow_up_due_at`, `execution_status`, lease lock columns, deterministic `provider_idempotency_key`, `provider_correlation_id`, reconciliation audit columns).
  - `intervention_delivery_attempts`: append-only ledger protected by PostgreSQL trigger `trg_intervention_delivery_attempts_immutable` rejecting `UPDATE`/`DELETE`.
  - Updates `interventions` check constraints (`ck_intervention_consent_status` adds `'revoked'`; `ck_intervention_delivery_status` adds `'in_flight'`, `'unknown'`).
- **ORM Models:** `backend/app/models/p4_coordination.py`, `backend/app/models/interventions.py`, `backend/app/models/__init__.py`.

### Backend Services, Worker & APIs
- **`backend/app/services/p4_outreach_adapter.py`**: schema validation (`channel`, `adapter`, `approved_sender`, `program_scope`, `consent_policy`, `template_version`, `allowed_test_destinations`, `playbooks`, `escalation_policy` with `auto_escalation_enabled == False`), `test_outreach_configuration` (verifies schema, synthetic allowlist, and optional/required `secret-ref:` resolution without live external sends), `dispatch_to_outreach_channel` (`synthetic_controlled` + fail-closed `controlled_http`), and `reconcile_outreach_channel`.
- **`backend/app/services/configuration_service.py`**: added `kind="outreach"` creation, draft editing, configuration test, publish, rollback, and `resolve_active_outreach_configuration`.
- **`backend/app/services/p4_planning_service.py`**: `upsert_learner_consent`, `get_team_capacity_summary` (`ownership_preserved_until_approval: True`, overdue follow-up counts, `unknown_delivery_exceptions`), `create_intervention_plan_proposal`, `create_capacity_action_proposal` (`bulk_assignment`, `team_escalation`), `proposal_json`, `command_summary_json`.
- **`backend/app/services/proposal_approval_service.py`**: atomically binds `ActionCommand` + `ActionCommandTarget` rows inside the `approve_proposal` transaction (`intervention_plan`, `bulk_assignment`, `team_escalation`) after verifying exact revision, expiry, target consent, and active outreach config hash/revision.
- **`backend/app/workers/p4_dispatch_worker.py`**: two-phase transaction dispatcher with `FOR UPDATE SKIP LOCKED`, timed lease acquisition (`_expire_stale_leases` holding abandoned `in_flight` rows in `unknown_delivery` instead of unsafe retry), full dispatch-time guard rechecks (expiry, program active, approver identity/scope grant, expected case revision, team active, counselor cohort/team eligibility, exact outreach config hash/revision, live consent + destination allowlist), non-overwriting follow-up scheduling, timeout-after-acceptance hold (`unknown_delivery`), immutable attempt ledger, and `reconcile_command_target` (`query_provider` / `operator_decision`).
- **`backend/app/api/v1.py`**: wired `/learners/{enrollment_id}/consent` (`GET`, `PUT`), `/team-capacity` (`GET`), `/proposals` (`GET`, `GET /{id}`, `POST /intervention-plans`, `POST /capacity-actions`), `/commands` (`GET`, `GET /{id}`, `POST /{id}/dispatch`, `POST /{id}/targets/{target_id}/reconcile`), enriched `GET /cases/{id}` with `consents`, `interventions`, `action_commands`, and `event_data`, and updated `GET /outcomes` to separate `unknown_deliveries_count` and `unknown_deliveries` from `confirmed_outreach_count`.

### Frontend UI
- **`frontend/src/P3AdminConfiguration.tsx`**: generalized to manage both `model` and `outreach` (`Admin · AI & Integrations`) with default synthetic outreach template, draft/test/publish/rollback, and audit history.
- **`frontend/src/P4TeamCapacity.tsx`**: new `Team Capacity` workspace displaying live team workload, eligible owners, candidate selection (`bulk_assignment` / `team_escalation`, with legacy non-UUID assignee filtering), draft proposal creation, target-subset approval, command dispatch, and inline `unknown_delivery` reconciliation.
- **`frontend/src/P1Workspace.tsx` & `P1Workspace.css`**: added `Team Capacity` tab, Findings -> `Plan capacity` handoff button, Cases detail **Outreach Consent**, **Intervention Planning**, **Interventions & Delivery Status**, and full **Case Timeline (`events`)**, plus separated `Outcomes` outreach KPI cards.

---

## 3. Executed Checks & Quantitative Results

| Check | Exact Command | Executed On | Result |
|---|---|---|---|
| Python compile check | `python3 -m compileall -q backend/app backend/tests` | Final P4 workspace | Exit `0` |
| Frontend ESLint + TypeScript/Vite build | `cd frontend && npm run lint && npm run build` | Final P4 workspace | ESLint clean; `tsc -b && vite build` **`78ms`** (`dist/assets/index-Bgw_Fouh.js 344.25 kB`) |
| Git whitespace hygiene | `git diff --check` | Final P4 workspace | Exit `0` |
| Alembic migration check | `docker compose exec -T backend alembic -c backend/alembic.ini current && heads` | Live Docker stack | **`08a4c2d9e100 (head)`** |
| Focused P4 suite (`V-04.1`–`V-04.3`, outreach lifecycle, capacity, consent, outcomes separation, lease & revocation) | `docker compose exec -T backend pytest -v backend/tests/test_p4_outreach_and_capacity.py backend/tests/test_p4_acceptance_v04.py` | Rebuilt Docker `backend` | **`8 passed in 0.92s`** ([`P4_V04_ACCEPTANCE_TEST_RESULTS.txt`](./P4_V04_ACCEPTANCE_TEST_RESULTS.txt)) |
| Full backend regression (`P0`–`P4`) | `docker compose exec -T backend pytest -q` | Rebuilt Docker `backend` | **`318 passed in 4.46s`** (`310` existing + `8` P4; [`P4_FULL_BACKEND_TEST_RESULTS.txt`](./P4_FULL_BACKEND_TEST_RESULTS.txt)) |
| Unauthenticated API fail-closed verification | Live HTTP `GET` without Bearer token to `http://localhost:8001/api/v1/{team-capacity,proposals,commands}` | Live Docker `backend` | `/health` **`200`**; all 3 P4 routes **`401 Unauthorized`** (`Bearer access token required.`) |

---

## 4. Live Chrome Browser Verification (`http://localhost:8081`)

Verified in Chrome against the rebuilt frontend and backend (`CohortOps Demonstration Institution` `9ff310b8...` / `Learner Success Programme` `988f84f9...` / `Demonstration Cohort 2026` `6b6b92f9...`, Keycloak subject `bd5d32b6...` / identity `dedecf6e...` holding `configuration_administrator`, `technical_operator`, and `program_owner`):

1. **Admin Outreach Channel Lifecycle (`kind: outreach`, UUID `06a98bb6-9423-4278-b479-4554588ea948`):**
   - Created disabled outreach draft rev 1 (`POST /api/v1/configurations` -> `201`), edited draft to rev 3 (`"enabled": true`, `"eligible_teams": ["demo-success-team"]`, synthetic local mode, `PATCH .../draft` -> `200`), tested (`POST .../test` -> `200`, `passed: true`, `external_send_executed: false`, `credential_mode: "synthetic_local"`), published rev 3 (`POST .../publish` -> `200`), rolled back target rev 1 -> draft rev 4 (`POST .../rollback` -> `200`), and confirmed publishing untested rev 4 fails cleanly with **`HTTP 409`** (`The exact current revision must pass testing before publication.`).
   - Existing `kind: model` configurations remained untouched.
2. **Team Capacity & RBAC Fail-Closed Proof:**
   - Verified `GET /api/v1/team-capacity`, `/proposals`, and `/commands` return `200 OK` (`Open Cases: 6`, `Overdue Follow-Ups: 3`, `Unknown Deliveries: 0`, `Outreach Channel: Published`, `Ownership Guard: Preserved`, `demo-success-team`, `5` candidates).
   - After fixing legacy `"demo-counselor"` prefill handling in `P4TeamCapacity.tsx` and hard-reloading rebuilt `assets/index-Bgw_Fouh.js`, submitting the default selection on `Create reviewable proposal` went directly to **`HTTP 403`** (`Capacity proposal requires delegated academic_operations_manager access.`) with zero `422` errors.
3. **Case Detail Consent, Intervention Planning & Timeline:**
   - Loaded `GET /api/v1/cases/1014ca4b-8c96-443e-bf1e-53130dd0531d` (`200 OK`), confirming **Outreach Consent & Intervention Planning (P4)**, **Interventions, Delivery Status**, and full **Timeline (`events`)** panel visibility.
4. **Outcomes Unknown Delivery Separation:**
   - Loaded `GET /api/v1/outcomes` (`200 OK`), confirming separate **Confirmed Outreach Count** (`0`) and **Unknown Deliveries Count** (`0`) KPI cards alongside `unknown_deliveries: []`.

### Captured Browser Screenshots (`docs/phase-evidence/P4/screenshots/`)
- `p4-admin-outreach-draft.png` — Disabled `kind: outreach` draft rev 1 (`201`).
- `p4-admin-outreach-test-pass.png` — Rev 3 synthetic validation test passed (`200`, `external_send_executed: false`).
- `p4-admin-outreach-published.png` — Published rev 3 with Revision and Redacted Audit History tables (`200`).
- `p4-admin-outreach-rollback-guardrail.png` — Rollback draft rev 4 blocked from publication without testing (`HTTP 409`).
- `p4-team-capacity-overview.png` — Live Team Capacity KPIs, active teams, eligible owners, and candidates (`200`).
- `p4-team-capacity-rbac-403.png` — Rebuilt UI direct default submission blocked cleanly with `HTTP 403` RBAC alert (zero `422`).
- `p4-case-detail-planning-timeline.png` — Case detail Outreach Consent, Intervention Planning, Delivery Status, and Timeline (`200`).
- `p4-outcomes-unknown-separation.png` — Outcomes view with separated Confirmed Outreach vs. Unknown Deliveries KPIs (`200`).
