# P3 Remaining Gaps — Reconciled Review

**Updated:** 2026-12-22  
**Branch:** `p3-findings-case-briefs-20261216`  
**Base commit:** `26bde5a4e1f3706f5ad3a77f15aa99d77c22d7b2`

## Previously identified gaps — now resolved in working tree

| Item | Resolution implemented & verified | Evidence |
|---|---|---|
| CaseBrief support for `evidence_updated` & `follow_up_scheduled` | Updated `case_brief_service.py` to accept `assign`, `evidence_updated`, and `follow_up_scheduled`, resolve `LearningEventRevision`s, and validate them against enrollment scope. | `test_worker_executes_read_tools_and_prepares_brief_for_evidence_update` (`PASSED`) |
| Bounded authorized read tools & LangGraph runtime integration | Added `p3_read_tools.py` (`max_tool_calls`, `data_categories`, `max_context_items`) and compiled LangGraph `StateGraph` inside `p3_agent_run_worker.py`. | `test_v03_1_34_affected_13_open_cases_21_without_and_case_brief` (`PASSED`) |
| Provider citation & out-of-scope UUID verification (`V-03.2`) | Added structured `EvidenceCitation` schema and `_validate_provider_output` verifying both structured citations and prose UUIDs against authorized DB scope. | `test_worker_rejects_fabricated_citation_and_out_of_scope_uuid`, `test_v03_2_*` (`PASSED`) |
| Poison-pill stale trigger handling | Fixed `p3_trigger_dispatcher.py` to catch `AgentRunRevisionConflict` / `AgentRunSubjectNotFound` / `AgentRunTriggerConflict` in a savepoint and mark the obsolete outbox row `failed`. | `test_v03_2_unsupported_citations_malformed_uuids_stale_and_cross_scope` (`PASSED`) |
| Read APIs, trace gating & UI views | Added `GET /operations/findings`, `GET /agent-runs`, `GET /agent-runs/{id}`, `GET /cases/{id}`, `GET /cases/{id}/briefs` and updated `P1Workspace.tsx` & `P3AdminConfiguration.tsx` (`Revoke provider`, `preserve_credential_binding`, merged approval/revocation audit history). | `test_p3_read_endpoints_enforce_scope_and_restrict_traces`, `test_model_lifecycle_audit_includes_provider_approval_and_revocation`, `npm run lint && npm run build`, live read-only + admin workflow screenshots (`14` PNGs) |
| `34 / 13 / 21` V-03.1 & V-03.3 in-flight revocation proof | Implemented and executed `test_p3_acceptance_v03.py` (`3 passed`) and `test_p3_runtime_worker_end_to_end_quota_revocation_and_brief_fallback`. | `P3_V03_ACCEPTANCE_TEST_RESULTS.txt`, `P3_FOCUSED_TEST_RESULTS.txt` |
| Interactive Admin · AI Configuration browser workflows | Executed Create (`201`), Edit (`200`), Test (`200`, `provider_execution=false`), Approve (`200`), Publish (`200`), Revoke provider (`200`), Rollback (`200`), and untested-rollback Publish guardrail (`409`) on `eaa17b15-86f6-47be-bcff-48c97c5215c2` (`verification-mock`) in live Chrome (`http://localhost:8081`). | `screenshots/p3-admin-wf-1-create.png` through `p3-admin-wf-8-rollback-guardrail.png` |

## Open limitations / qualifications for maintainer review

- **Official P2 closure reference confirmed:** https://github.com/FDE-Projects-Infocreon/CohortOps-Academic-Operations-Learner-Success-Platform/discussions/3#discussioncomment-20446179 *(Does not grant P3 approval; historical `docs/phase-evidence/P2/README.md` retained unmodified.)*

| Item | Status | Owner | Operational impact | Closure condition |
|---|---|---|---|---|
| **Live non-admin Keycloak browser login** | `BLOCKED` | Identity / access administrator | Non-admin (`counselor`/`program_owner`-only) browser UI screens and HTTP `404` / trace-redaction UX were not exercised with a second Keycloak session (`user_identities` only has admin `dedecf6e...` and offline `p2-access-administrator`). Automated `TestClient` + live unauthenticated `401` checks pass. | Provision an authorized non-admin Keycloak user + `access_grants`, test login at `http://localhost:8081`, and capture UI evidence. |
| **Live browser populated `AgentRun` & `CaseBrief` (`Northbridge Learning / Cohort 12`)** | `PARTIAL` | Project maintainer / env owner | Automated `V-03.1` (`Northbridge Acceptance Institution / Data Analytics / Cohort 12`, mocked provider) passed; live UI showed `0` `AgentRun` rows in `CohortOps Demonstration Institution`. Live mocked runtime run blocked by: (1) `Northbridge` fixture not in live DB, (2) `p3_provider_adapter.py` supporting `gemini` only, (3) `COHORTOPS_SECRET_..._GEMINI_API_KEY` set against `25943c68...` while `p3_*` quotas are disabled, (4) `P1Workspace.tsx` lacking `assignee_id` on `assign`. | Authorize staging/sandbox verification with approved runtime controls or UI/staging fixture support. |
| **Live Gemini / external provider execution** | `NOT PERFORMED — outside the approved verification scope.` | Project maintainer / env owner | Live third-party model outputs, latency, and API quota behavior have not been run against Gemini; worker behavior uses mocked providers. | Explicit maintainer approval and controlled non-production smoke validation. |
| **External `AA004_FDE_Set_04_Validation_v1.0` tracker transfer** | `PENDING EXTERNAL REVIEW` | Project maintainer | External Set 04 files reside outside this workspace and remain unmodified; mapped matrix is ready in `P3_SET04_ACCEPTANCE_MATRIX.md`. | Copy `P3_SET04_ACCEPTANCE_MATRIX.md` entries into external `AA004_FDE_Set_04_Validation_v1.0`. |
| **Git persistence, GitHub Discussion #4 comment & independent review** | `PENDING EXTERNAL REVIEW` | Independent maintainer / reviewer | P3 code, tests, docs, screenshots, and Repomix remain uncommitted on `p3-findings-case-briefs-20261216`; Discussion #4 closure draft (`P3_GITHUB_CLOSURE_COMMENT_DRAFT.md`) is unpublished. | Authorize commit/push, review evidence & Repomix, post Discussion #4 comment, and record formal decision. |
