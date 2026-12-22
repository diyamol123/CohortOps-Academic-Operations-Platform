# P3 Findings, Case Briefs, Agent Runs and AI Configuration — Acceptance Evidence

**Evidence date:** 2026-12-22  
**Branch:** `p3-findings-case-briefs-20261216`  
**Base commit:** `26bde5a4e1f3706f5ad3a77f15aa99d77c22d7b2` (uncommitted P3 changes in working tree)

> This document strictly separates **implemented**, **locally tested (Docker PostgreSQL + mocked provider)**, **browser verified (live local UI)**, **runtime demonstrated (mocked)**, **live provider tested (not performed)**, and **independently reviewed (pending)** status.

## 1. Repository provenance and P2 feeder

- **Authoritative P2 feeder preserved untouched:** `CohortOps-P2-Closure-Source-20261216.xml`
- **P2 feeder SHA-256:** `3f2c9f3d1dcfe64e61e376abfed8b458b87eda170fa3fcc5ebc385031e08df35`
- **Official P2 Maintainer Closure Reference:** https://github.com/FDE-Projects-Infocreon/CohortOps-Academic-Operations-Learner-Success-Platform/discussions/3#discussioncomment-20446179
- **Governance boundary:** P2 closure approval applies strictly to Phase P2 and must **not** be represented as P3 approval.
- **Historical P2 record preservation:** `docs/phase-evidence/P2/README.md` (retained unmodified as historical evidence) recorded P2 closure pending at P2 submission time. No P2 closure artifacts, P2 XML files, or backup archives were modified or deleted.

## 2. Implemented P3 scope

- **Schema & immutability (Alembic head `f7c2a91d6e40`, 33 total migrations):** `case_briefs` (immutable trigger), `p3_trigger_outbox`, `agent_runs` (with deduplication partial unique indexes), `agent_run_quota_reservations`, `agent_run_results` (immutable trigger), `provider_approval_events` (immutable trigger), `finding_revisions` immutability trigger, and `SupportPolicyRun.findings_generation_status`.
- **Cohort Findings & Triggering:** `finding_generation_service.py`, `findings_recovery_worker.py`, `connector_refresh_worker.py` (material evidence updates -> `record_case_evidence_update`, policy runs -> findings + deferred `cohort_investigation` trigger), and `case_service.py` (`assign` and `follow_up_scheduled` -> deferred `learner_case_preparation` trigger; `create_support_case` does not enqueue).
- **LangGraph Runtime, Bounded Read Tools & Citation Validation:**
  - `backend/app/workers/p3_read_tools.py`: budget-bounded (`max_tool_calls`), category-gated (`data_categories`), item-capped (`max_context_items`) read tools (`read_cohort_metrics`, `read_cohort_membership_summary`, `read_case_history`, `read_activity_timeline`, `read_intervention_outcomes`).
  - `backend/app/workers/p3_agent_run_worker.py`: LangGraph `StateGraph` (`prepare_and_reserve` -> `call_provider` -> `verify_and_persist`) with quota reservation/consumption before provider I/O, pre- and post-call scope/approval checks, structured citation & prose UUID validation (`_validate_provider_output`), automatic `CaseBrief` preparation on validated `learner_case_preparation` runs, and fail-closed deterministic fallback.
  - `backend/app/workers/p3_trigger_dispatcher.py`: fail-closed outbox dispatcher requiring one active, approved, published model profile and marking obsolete stale-revision rows `failed` (`stale_subject_revision`) inside a savepoint so they do not poison subsequent dispatches.
  - `backend/app/workers/p3_runtime_worker.py`: bounded sequential runtime cycle (`recover_findings` -> `dispatch_p3_triggers` -> `process_queued_agent_runs`).
- **CaseBrief Service (`case_brief_service.py`):** Accepts `assign`, `evidence_updated`, and `follow_up_scheduled` triggers, resolves `LearningEventRevision` evidence, verifies every `evidence_refs` item against exact DB scope and revision, supports deterministic fallback and provider-assisted brief generation, and enforces immutability.
- **Read, Audit & Admin Lifecycle APIs (`backend/app/api/v1.py`, `configuration_service.py`):** `GET /operations/findings`, `GET /agent-runs`, `GET /agent-runs/{id}` (trace fields restricted to `technical_operator` / `configuration_administrator`), `GET /cases/{id}`, `GET /cases/{id}/briefs`, `POST /configurations/{id}/provider-approval`, `POST /configurations/{id}/provider-revocation`, `GET /configurations/{id}/events` (merged `ConfigurationEvent` + `ProviderApprovalEvent`), `GET /configurations/{id}/revisions` (`has_credential_binding` without secret exposure), and `preserve_credential_binding` on draft updates.
- **Frontend UI (`P1Workspace.tsx`, `P3AdminConfiguration.tsx`):** Operations cohort findings & 1-click drill-down, Case detail & inline `CaseBrief` / citations panel, restricted `Agent Runs & Traces` tab, and `Admin · AI Configuration` lifecycle panel including `Revoke provider` and secret-binding preservation.

## 3. Executed test & build verification (2026-12-22)

- **Python compile check:** `.venv/bin/python -m compileall -q backend/app backend/tests` (and inside `backend` container) -> exit `0`.
- **Git diff whitespace check:** `git diff --check` -> exit `0`.
- **Alembic status (`backend` container):** `alembic -c backend/alembic.ini heads` & `current` -> `f7c2a91d6e40 (head)`.
- **Full backend test suite (Docker PostgreSQL, mocked providers):** `306 passed in 3.60s` final live container run (`P3_FULL_BACKEND_TEST_RESULTS.txt` saved earlier run `306 passed in 3.48s`).
- **Focused P3 security, runtime, API, and config tests:** `87 passed in 1.29s` final live run across `test_agent_run_model.py`, `test_agent_run_service.py`, `test_p3_acceptance_v03.py`, `test_configuration_api.py`, `test_configuration_service.py`, and `test_configuration_validation.py` (`P3_FOCUSED_TEST_RESULTS.txt` saved earlier 93-test run including `test_case_api.py` and `test_c02_controls.py` in `1.75s`).
- **Set 04 acceptance suite (`P3_V03_ACCEPTANCE_TEST_RESULTS.txt` & final live re-run):** `3 passed in 0.65s` (`test_v03_1_34_affected_13_open_cases_21_without_and_case_brief`, `test_v03_2_unsupported_citations_malformed_uuids_stale_and_cross_scope`, `test_v03_3_publish_rollback_disablement_and_in_flight_revocation`).
- **Frontend lint & build:** `npm run lint` (`0` errors, `0` warnings) and `npm run build` (`tsc -b && vite build`, passed in `77ms`).
- **Runtime worker container check (`P3_RUNTIME_CYCLE_OUTPUT.txt`):** `p3-runtime` `run_cycle()` executed with exit `0`; running container continues polling cleanly.
- **Live unauthenticated API checks (`http://localhost:8081/api/v1/*`):** `GET /api/v1/configurations?...` without token returned `401 Unauthorized` (`{"detail":"Bearer access token required."}`); `GET /api/v1/agent-runs?...` with malformed Bearer token returned `401 Unauthorized` (`{"detail":"Invalid or expired access token."}`).

## 4. Live browser verification & screenshots (`http://localhost:8081`)

Verified in an authenticated Keycloak browser session against the running Docker Compose stack (`CohortOps Demonstration Institution` / `Learner Success Programme`), with existing demo configuration `25943c68-9129-456d-9a69-b2b40bb1412f` left untouched at revision `4` and zero external/Gemini calls made:

### 4.1 Read-only operations, drill-down, case detail & initial validation

- `screenshots/p3-operations-findings.png`: Operations metrics + 6 findings cards with `Inspect affected learners ->` buttons (`GET /api/v1/operations/findings` `200`).
- `screenshots/p3-findings-drilldown.png`: Drill-down to `Findings` membership view (`GET /api/v1/findings/{id}/members` `200`, `visible_count: 1`, `scope_rechecked: true`).
- `screenshots/p3-cases-inspect-brief.png`: Cases list + `CASE DETAIL & EVIDENCE-LINKED BRIEF` panel (`GET /api/v1/cases/{id}` `200`).
- `screenshots/p3-agent-runs-traces.png`: Restricted `Agent Runs & Traces` tab (`GET /api/v1/agent-runs` `200`, empty dataset `count: 0`).
- `screenshots/p3-admin-ai-configuration.png`: `Admin · AI Configuration` showing model profile `25943c68-9129-456d-9a69-b2b40bb1412f` rev `4`, `Credential Binding: Configured`, `Revoke provider` form, revisions `1`–`4`, and 10 redacted audit rows (`200`).
- `screenshots/p3-admin-rollback-validation.png`: Client-side rollback validation (`Value must be greater than or equal to 1.`) with `0` invalid HTTP requests emitted.

### 4.2 Interactive Admin · AI Configuration browser lifecycle (profile `eaa17b15-86f6-47be-bcff-48c97c5215c2`, `verification-mock`)

All seven admin browser workflows plus the post-rollback publish guardrail passed end-to-end against PostgreSQL without invoking Gemini (using `"provider": "verification-mock"`, `"deployment": "local-test-only"`). *(Note: An earlier automation draft `03164ac5-9c19-48ae-ade4-89ec578b6a73` updated the DOM textarea without firing React `onChange`, leaving an unpublished `unconfigured` rev `2` draft; a clean profile `eaa17b15-86f6-47be-bcff-48c97c5215c2` completed every workflow cleanly via React input updates.)*

- **Create (`screenshots/p3-admin-wf-1-create.png`):** `POST /api/v1/configurations` -> `201`; created disabled draft rev `1` (`Disabled model profile created.`).
- **Edit (`screenshots/p3-admin-wf-2-edit.png`):** `PATCH /api/v1/configurations/eaa17b15-86f6-47be-bcff-48c97c5215c2/draft` -> `200`; updated JSON to `"enabled": true`, `"provider": "verification-mock"`, `"deployment": "local-test-only"`, saved `secret-ref:9ff310b8-e9ec-5065-8e91-2728d2150b06:VERIFY_MOCK_REF`, creating rev `2` (`draft`), rev `1` `superseded`, `Credential Binding: Configured`, and `Keep existing stored credential binding when input is blank` checked.
- **Test (`screenshots/p3-admin-wf-3-test.png`):** `POST /api/v1/configurations/eaa17b15-86f6-47be-bcff-48c97c5215c2/test` -> `200`; rev `2` became `tested` (`test_result.passed: true`, `"provider_execution": false`, `"Model profile validation passed; no provider was contacted."`).
- **Approve (`screenshots/p3-admin-wf-4-approve.png`):** `POST /api/v1/configurations/eaa17b15-86f6-47be-bcff-48c97c5215c2/provider-approval` -> `200`; recorded `provider_approved` audit entry at rev `2`.
- **Publish (`screenshots/p3-admin-wf-5-publish.png`):** `POST /api/v1/configurations/eaa17b15-86f6-47be-bcff-48c97c5215c2/publish` -> `200`; promoted rev `2` to `published` (`Published Revision: 2`), recorded `published` audit entry.
- **Revoke provider (`screenshots/p3-admin-wf-6-revoke.png`):** `POST /api/v1/configurations/eaa17b15-86f6-47be-bcff-48c97c5215c2/provider-revocation` (`reason: "P3 verification revocation test"`) -> `200`; recorded `provider_revoked` audit entry at rev `2` (`Provider approval revoked immediately.`).
- **Rollback (`screenshots/p3-admin-wf-7-rollback.png`):** `POST /api/v1/configurations/eaa17b15-86f6-47be-bcff-48c97c5215c2/rollback` (`target_revision: 1`, `expected_revision: 2`) -> `200`; created draft rev `3` (`unconfigured`, `enabled: false`, `Published Revision: 2`), recorded `rollback` audit entry at rev `3`.
- **Untested rollback publish guardrail (`screenshots/p3-admin-wf-8-rollback-guardrail.png`):** `POST /api/v1/configurations/eaa17b15-86f6-47be-bcff-48c97c5215c2/publish` (`expected_revision: 3`) -> `409`; UI alert displayed `HTTP 409: The exact current revision must pass testing before publication.` (plus expected browser HTTP `409` console log; zero JS runtime errors).

## 5. ADK vs. LangGraph benchmark

Retained LangGraph per `ADK_LANGGRAPH_RUNTIME_DECISION.md` and `ADK_LANGGRAPH_EXECUTION_RESULTS.txt` (Developer Mac Python 3.11 synthetic benchmark: 30 iterations, output equivalence `PASS`, LangGraph median `0.357 ms` vs. Google ADK `1.748 ms`, zero provider/network/DB writes). `p3_agent_run_worker.py` orchestrates claimed runs via a compiled LangGraph `StateGraph`, while Google ADK stays excluded from production `backend/requirements.txt`.

## 6. Incomplete, blocked, or unverified items (status, owner, impact, closure condition)

No item below is claimed as PASS; formal P3 closure remains **`PENDING EXTERNAL REVIEW`**.

1. **Non-admin Keycloak browser login & live UI denial — Status: `BLOCKED`**
   - **Verified state:** Live unauthenticated / invalid-token API checks returned `401 Unauthorized` on `http://localhost:8081/api/v1/configurations` and `/api/v1/agent-runs`. Automated `TestClient` + PostgreSQL checks verified non-admin configuration history `404` (`test_non_admin_cannot_read_configuration_history`) and trace redaction (`test_p3_read_endpoints_enforce_scope_and_restrict_traces`).
   - **Exact technical blocker:** In PostgreSQL `user_identities` (`http://localhost:8180/realms/cohortops`), only one active Keycloak user is provisioned (`dedecf6e-af29-4b1f-8c81-c8347f60fc9a`, holding `configuration_administrator`, `technical_operator`, and `program_owner`), alongside offline `p2-access-administrator` (`14f9bbc9-ef9d-5bae-8595-dd70326a6bad`, `access_administrator` only, no Keycloak user). No authorized non-admin Keycloak test identity exists; policy prohibits fabricating accounts or role grants.
   - **Owner:** Institution identity / access administrator.
   - **Operational impact:** Browser-rendered RBAC hiding/error flows for a non-admin (`counselor` / `program_owner`-only) Keycloak login are not demonstrated live; API authorization guarantees rest on automated tests and fail-closed `401`/`403`/`404` handlers.
   - **Closure condition:** Provision an authorized non-admin test user via Keycloak + `access_grants`, sign in at `http://localhost:8081`, verify `Admin · AI Configuration` `404` and redacted traces, and capture screenshots.

2. **Live browser populated `AgentRun` & `CaseBrief` (`Northbridge Learning / Data Analytics / Cohort 12`) — Status: `PARTIAL` (`PASS` in automated mocked suite)**
   - **Verified state:** Automated `V-03.1` (`test_v03_1_34_affected_13_open_cases_21_without_and_case_brief` against `Northbridge Acceptance Institution` / `Data Analytics` / `Cohort 12`, mocked provider) passed all `34/13/21`, citation, revision, drill-down, and `CaseBrief` checks; live browser verified `Operations` (`6` findings), `Findings` drill-down, `Cases -> Inspect brief`, and empty `Agent Runs & Traces` (`0` runs) in `CohortOps Demonstration Institution`.
   - **Exact technical blockers preventing full live mocked `AgentRunResult` + quota lifecycle in Docker:**
     1. `"Northbridge Learning / Data Analytics / Cohort 12"` exists only in static prototype HTML (`baseline/P1/feeder-documents/Customer_Experience.html`) and isolated pytest fixture data (`test_p3_acceptance_v03.py`), not in live demo DB `cohortops_p1`, and the active Keycloak user holds grants only in `CohortOps Demonstration Institution`.
     2. Production `backend/app/workers/p3_provider_adapter.py` enforces `if provider != "gemini": raise P3ProviderError("provider_not_supported")` (no runtime mock-provider execution path exists outside `pytest`).
     3. Active demo profile `25943c68-9129-456d-9a69-b2b40bb1412f` rev `4` (`provider: "gemini"`) must remain unaltered and `COHORTOPS_SECRET_9FF310B8E9EC50658E912728D2150B06_GEMINI_API_KEY` is present in `p3-runtime` env while `workload_quota_policies` lacks `p3_*` keys — enabling P3 quotas without changing code or config would risk an unauthorized live Gemini call.
     4. Frontend `Cases` intake (`P1Workspace.tsx`) omits `assignee_id`/`team_id` on `assign` (`422`), `follow_up` creation, and `AgentRun` enqueue forms.
   - **Owner:** Project maintainer / operations administrator.
   - **Operational impact:** Automated end-to-end `AgentRunResult`, quota reservation/consumption, citation rejection, and `CaseBrief` evidence rendering are verified in Docker PostgreSQL `TestClient`/worker tests; live browser UI populated run/brief rendering remains unseeded in the live demo DB.
   - **Closure condition:** Run an authorized sandboxed/staging demonstration once approved runtime provider controls or an explicit staging fixture are sanctioned by maintainer review.

3. **Live Gemini / external provider execution — Status: `NOT PERFORMED — outside the approved verification scope.`**
   - **Owner:** Maintainer / environment owner.
   - **Operational impact:** Real third-party Gemini latency, API error behavior, and quota billing have not been exercised live; runtime safety/citation validation uses mocked providers.
   - **Closure condition:** Explicit maintainer approval for controlled live provider verification in an approved non-production environment.

4. **External `AA004_FDE_Set_04_Validation_v1.0` archive transfer & formal P3 review — Status: `PENDING EXTERNAL REVIEW`**
   - **Owner:** Project maintainer / independent reviewer.
   - **Operational impact:** External Set 04 workbook sits outside this repo (`P3_SET04_ACCEPTANCE_MATRIX.md` holds the transfer-ready table); draft GitHub closure comment is prepared in `P3_GITHUB_CLOSURE_COMMENT_DRAFT.md` (not published) and branch `p3-findings-case-briefs-20261216` remains uncommitted per user instruction.
   - **Closure condition:** Transfer Set 04 results into `AA004_FDE_Set_04_Validation_v1.0`, authorize git commit/push + Discussion #4 comment posting, and record independent maintainer approval.
