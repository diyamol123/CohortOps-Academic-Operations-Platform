# P3 Gap Register

Originating phase: P3 — Deliver Backend Findings and Case Briefs

## Assessment baseline and formal closure

- Branch: `p3-findings-case-briefs-20261216`
- Accepted P3 implementation commit: `c3bc218bd6dd98f23fdeb9de510f8e0e09577adc`
- Accepted P3 Repomix bundle: `CohortOps-P3-Final-Source-20261222.xml` (`SHA-256: cea8f671f2d73764556c7afc188daaeab8dcc4251b90ccab96d9b877fccfca8c`)
- Accepted P2 predecessor commit: `26bde5a4e1f3706f5ad3a77f15aa99d77c22d7b2` (`CohortOps-P2-Closure-Source-20261216.xml`, `SHA-256: 3f2c9f3d1dcfe64e61e376abfed8b458b87eda170fa3fcc5ebc385031e08df35`, closure ref `discussions/3#discussioncomment-20446179`)
- Formal maintainer verdict: **`P3 — CLOSED: PASS WITH ACCEPTED LIMITATIONS`**
- Progression authorization: **`P4 — APPROVED TO PROCEED`**
- Supplemental test/evidence handover: Recorded in a separate commit on top of `c3bc218bd6dd98f23fdeb9de510f8e0e09577adc` without modifying P3 application behavior (`backend/tests/test_p3_read_tools_validation.py`, `docs/phase-evidence/P3/P3_CLOSURE_HANDOVER.md`, and this register).

## Summary Matrix

| Gap ID | Requirement Reference | Actual Verification Status | Operational Impact | Priority | Owner | Recommended Resolution Stage |
|---|---|---|---|---|---|---|
| **P3-GAP-001** | `V-03.3` / Set 01–04 Non-admin RBAC UI | `BLOCKED` live browser (`TestClient` `404`/trace-redaction & live API `401` `PASS`) | Non-admin (`counselor`/`program_owner`-only) browser screens not exercised live (`user_identities` lacks a non-admin Keycloak user); enforcement rests on verified backend API/service checks. | Medium | Institution identity / access administrator | Pre-P4 staging / institutional UAT readiness (do not reopen P3) |
| **P3-GAP-002** | Set 04 `Agent_Evaluation.md` / P3 live provider qualification | `NOT PERFORMED — outside the approved verification scope` | Real third-party Gemini latency, external API errors, and billing unverified live; worker execution, fallback, and citations verified via mocked providers (`310 passed`) and Admin `verification-mock` lifecycle. | High *(before live enablement)* | Maintainer / environment owner | Controlled non-production provider qualification prior to enabling live models |
| **P3-GAP-003** | `V-03.1` / Discussion `#4` live `AgentRun` & `CaseBrief` UI (`Northbridge / Cohort 12`) | `PARTIAL` (automated Docker PG mocked suite `PASS`; live demo DB has `0` `AgentRun` rows) | Read-only Operations findings (`6`), drill-down (`200`), and `CaseDetail` (`200`) pass live; populated live `AgentRun`/`CaseBrief` browser demo remains unseeded (`p3_provider_adapter.py` enforces `gemini` only; `p3_*` quotas kept disabled; UI `assign` omits `assignee_id`). | Medium | Project maintainer / operations administrator | P4 staging fixture & runtime-control setup |
| **P3-GAP-004** | Discussion `#4` Technical Design / ADK vs. LangGraph benchmark replay | `PARTIAL` (`ADK_LANGGRAPH_EXECUTION_RESULTS.txt` & `compare.py` committed; `.venv-p3-runtime-compare` absent on disk) | Local replay requires creating an isolated Python venv with `google-adk==2.17.1` from PyPI; production runtime decision retaining `langgraph==1.2.20` is preserved and unaffected. | Low | AI engineering lead | Optional on-demand independent replay before P4 if requested |
| **P3-GAP-005** | `V-03.2` live browser adversarial citation/scope injection & JS unit tests | `NOT PERFORMED` in browser (`V-03.2` `PASS` in backend suite; `npm run lint && npm run build` `PASS`, no JS unit test runner in `frontend/package.json`) | Adversarial citation/UUID rejection verified via backend integration/unit tests (`test_v03_2_*`, `test_p3_read_tools_validation.py`); frontend verification relies on ESLint, TypeScript build, and 14 Chrome screenshots. | Low | QA / AI engineering / Frontend leads | P4 UI verification & test hardening |
| **P3-GAP-006** | Retained P1 & P2 accepted limitations (`P1-GAP-001`–`007`, `AD-01`–`03`, `P2-GAP-001`–`008`) | `RETAINED — CLOSED WITH ACCEPTED LIMITATIONS` (per `P1_GAP_REGISTER.md` & `P2_GAP_REGISTER.md`) | Preserves all prior approved deferrals and security/deployment gates: `AD-01` IdP group mapping (P5 gate), `AD-02`/`P2-GAP-006` managed secret-store before live institutional connector use, `AD-03` identity reconciliation, deferred P1 UI views, and P2 bootstrap/deployment/admin-scope bounds. | Medium (`High` before live/prod enablement) | Project, security/connector, UI & deployment owners | Respective P4/P5/deployment/identity-qualification gates (`P5` latest for `AD-01`) |
| **P3-GAP-007** | P3 Trigger Outbox Dispatcher global batch limit (`p3_trigger_dispatcher.py` `limit=50` over oldest `deferred` rows) | `OBSERVED DURING SHARED-DB TEST REPLAY` (verified non-issue on clean outbox; `310 passed`) | `dispatch_p3_triggers` selects oldest `50` `pending`/`deferred` rows globally; if `>= 50` orphaned unconfigured `deferred` rows accumulate ahead in shared DB, newer configured triggers stall behind the `50`-row window (causes test flakiness on uncleaned shared DBs without isolated DB truncation). | Medium | AI engineering / runtime worker lead | P4 / runtime scheduler hardening (prioritize `pending` or partition per configured program; do not reopen P3) |

---

## P3-GAP-001 — Non-admin Keycloak browser login & live UI RBAC verification

- Requirement reference: Set 04 `V-03.3` non-admin restriction; Set 01–03 role-scoped staff and configuration visibility rules.
- Originating phase: P3 acceptance verification.
- Expected behavior: Signing in via Keycloak as a non-admin user (`counselor` or `program_owner` without `configuration_administrator`/`technical_operator`) hides admin configuration and technical traces and receives `404` on admin configuration endpoints.
- Current implementation and verification status: **BLOCKED** for live Keycloak browser session (`user_identities` in live demo environment holds only admin `dedecf6e-af29-4b1f-8c81-c8347f60fc9a` and offline `p2-access-administrator` without a Keycloak user). Automated FastAPI `TestClient` + PostgreSQL checks (`test_non_admin_cannot_read_configuration_history`, `test_p3_read_endpoints_enforce_scope_and_restrict_traces`) verify `404` and trace redaction (`PASS`), and live unauthenticated/malformed-token API calls return `401 Unauthorized`.
- Operational impact: Browser-rendered RBAC hiding/error states for non-admin sessions are not directly screenshotted live; server-side authorization guarantees rest on automated API/database checks.
- Priority: Medium (nonblocking for P3 closure; maintainer directed not to reopen identity provisioning).
- Owner: Institution identity / access administrator.
- Recommended resolution stage: Pre-P4 staging / institutional UAT readiness.

## P3-GAP-002 — Live Gemini external provider qualification

- Requirement reference: Set 04 `Agent_Evaluation.md` separate approved live-provider evaluation; Discussion `#4` provider qualification rules.
- Originating phase: P3 verification boundary.
- Expected behavior: Qualify a controlled live provider run for quality, real API latency, error handling, and quota billing in an authorized environment.
- Current implementation and verification status: **`NOT PERFORMED — outside the approved verification scope.`** Runtime orchestration (`p3_agent_run_worker.py`), citation/UUID guards, quota reserve/consume/release, and fallback were exercised via mocked providers (`310 passed`) and Admin UI `verification-mock` lifecycle (`8` browser steps).
- Operational impact: Real third-party Gemini latency, API error behavior, and billing remain unverified live.
- Priority: High before enabling live Gemini execution; nonblocking for P3 closure.
- Owner: Project maintainer / environment owner.
- Recommended resolution stage: Controlled non-production smoke qualification prior to enabling live model execution.

## P3-GAP-003 — Partial live browser populated `AgentRun` & `CaseBrief` demonstration

- Requirement reference: Set 04 `V-03.1` (`Northbridge Learning / Data Analytics / Cohort 12`); Discussion `#4` Operations/Cases UI display.
- Originating phase: P3 live browser demonstration.
- Expected behavior: Observe populated `AgentRun` rows, `AgentRunResult`, and `AgentRun`-generated `CaseBrief` citations interactively in the running web application.
- Current implementation and verification status: **PARTIAL** — automated PostgreSQL integration (`test_v03_1_34_affected_13_open_cases_21_without_and_case_brief`) passes all `34/13/21`, citation, drill-down, and `CaseBrief` assertions with mocked provider, and live Chrome passes read-only `Operations` (`6` findings), `Findings` drill-down, and `CaseDetail` (`200`). Live demo DB has `0` `AgentRun` rows because `Northbridge` exists in isolated pytest/HTML fixtures, production `p3_provider_adapter.py` restricts execution to `provider=="gemini"`, `p3_*` quotas remain disabled against active demo profile `25943c68...`, and `P1Workspace.tsx` case assign omits `assignee_id`.
- Operational impact: End-to-end populated `AgentRun`/`CaseBrief` browser visuals rely on automated API/worker tests + empty-state verified UI panels rather than live seeded runs.
- Priority: Medium (nonblocking for P3 closure).
- Owner: Project maintainer / operations administrator.
- Recommended resolution stage: P4 / staging fixture & runtime-control setup.

## P3-GAP-004 — Independent ADK vs. LangGraph benchmark replay

- Requirement reference: Discussion `#4` technical design expectation (*compare bounded Google ADK flow against baseline LangGraph behavior*).
- Originating phase: P3 architecture prototype.
- Expected behavior: Re-execute `backend/prototypes/adk_langgraph_comparison/compare.py` on demand against pinned `google-adk==2.17.1` and `langgraph==1.2.20`.
- Current implementation and verification status: **PARTIAL** — comparison code, architectural decision (`ADK_LANGGRAPH_RUNTIME_DECISION.md`), and preserved 30-iteration local benchmark (`ADK_LANGGRAPH_EXECUTION_RESULTS.txt`: `PASS` equivalence, LangGraph median `0.357 ms` vs. Google ADK `1.748 ms`) are committed in `c3bc218`. `.venv-p3-runtime-compare` is absent from disk and `google-adk` is intentionally excluded from production `backend/requirements.txt`, so live replay requires recreating the isolated venv with PyPI access.
- Operational impact: Minimal; production architecture selection (`langgraph`) is evidenced and unaffected.
- Priority: Low.
- Owner: AI engineering lead.
- Recommended resolution stage: Optional on-demand independent replay prior to P4 if requested.

## P3-GAP-005 — Live browser adversarial citation/scope injection & frontend unit specs

- Requirement reference: Set 04 `V-03.2` browser path; UI automated regression hygiene.
- Originating phase: P3 verification boundary.
- Expected behavior: Exercise adversarial malformed/cross-scope citation injection via browser forms and execute frontend JS unit tests if configured.
- Current implementation and verification status: **NOT PERFORMED** in browser UI / JS test runner. Automated `V-03.2` and read-tool boundary assertions (`test_v03_2_*`, `test_p3_read_tools_validation.py` — `4 passed`) verify server-side fail-closed rejection, while `cd frontend && npm run lint && npm run build` passes cleanly (`0` errors, `83ms`). `frontend/package.json` configures ESLint/Vite build rather than a JS unit test runner.
- Operational impact: Adversarial protections and UI rendering rely on backend test coverage, TypeScript/ESLint compilation checks, and 14 Chrome browser screenshots.
- Priority: Low.
- Owner: QA / AI engineering / Frontend leads.
- Recommended resolution stage: P4 UI test hardening milestone.

## P3-GAP-006 — Previously accepted P1 and P2 limitations

- Requirement reference: Prior closed P1 (`e16c66eb0c2ff50e2c976f54a9179ea8cd016396`) & P2 (`26bde5a4e1f3706f5ad3a77f15aa99d77c22d7b2`) baselines (`P1_GAP_REGISTER.md`, `P2_GAP_REGISTER.md`, `P1_Architecture_Decisions_and_Execution_Tracker.md`).
- Originating phases: P1 and P2 (retained unchanged; not reopened in P3).
- Preserved open items carried forward:
  - **P1 Scope & Architecture Gates:** `P1-GAP-001`–`P1-GAP-007` (consolidated UI views & separate live IdP testing); `AD-01` IdP group mapping (deferred to **P5 latest closure gate**); `AD-02` managed secret-store integration (required before live institutional connector use); `AD-03` identity merging/reconciliation proposal controls.
  - **P2 Limitations (`P2-GAP-001`–`P2-GAP-008`):** Disabled scoped configuration bootstrap utility and master/realm correspondence (`P2-GAP-001`), live synthetic connector acceptance qualifications (`P2-GAP-002`, `P2-GAP-003`), missing external Set 02 `Integration_and_Admin.md` / Set 03 `Phase_Gates.md` reconciliation (`P2-GAP-004`), deployment/environment reproducibility (`P2-GAP-005`), real institutional connector qualification (`P2-GAP-006`), and narrow admin/migration scope bounds (`P2-GAP-007`).
- Operational impact: Preserves strict security, secret-store, deployment, and UI remediation boundaries across P3 handover without weakening any invariant.
- Priority: Medium overall; **High** for `AD-02`/`P2-GAP-001`/`P2-GAP-006`/`P2-GAP-007` prior to enabling any live production connector or privileged provisioning.
- Owner: Project maintainer, security/connector, UI/UX, identity, and deployment owners.
- Recommended resolution stage: Respective P4/P5/deployment/identity-qualification gates (`P5` latest for `AD-01`).

## P3-GAP-007 — Global `limit=50` dispatcher starvation across unconfigured deferred outbox rows

- Requirement reference: P3 bounded trigger dispatcher (`backend/app/workers/p3_trigger_dispatcher.py`); multi-tenant outbox scheduling reliability.
- Originating phase: P3 handover regression verification (observed against reused shared Docker PostgreSQL test database).
- Expected behavior: Deferred outbox rows belonging to institutions/programs without an approved model profile should not block dispatch of triggers belonging to configured programs.
- Current implementation and verification status: **OBSERVED DURING SHARED-DB TEST REPLAY** — `dispatch_p3_triggers(session, limit=50)` queries `WHERE status IN ('pending', 'deferred') ORDER BY created_at ASC, id ASC LIMIT 50` across all institutions. When `>= 50` unconfigured `deferred` rows accumulate from earlier tests in a persistent shared database, newly queued triggers in `test_p3_acceptance_v03.py` fall past the `50`-row window until old synthetic `deferred` rows are purged or processed (`test_p3_read_tools_validation.py` cleans its own unused outbox rows so it adds zero queue buildup). With clean outbox state, `test_p3_acceptance_v03.py` (`3 passed`) and full suite (`310 passed`) pass deterministically.
- Operational impact: Low in isolated fresh databases or when all active programs configure profiles; Medium in multi-tenant production if an unconfigured program generates `>= 50` persistent `deferred` triggers, creating head-of-line delay for other programs.
- Priority: Medium (recorded without altering accepted `c3bc218` P3 application code).
- Owner: AI engineering / runtime worker lead.
- Recommended resolution stage: P4 / runtime scheduler hardening (prioritize `pending` rows, back off `no_approved_model_profile` polling, or scope per configured program).
