# Step 2 — Existing CohortOps UI/UX Audit (Customer & Buyer Perspective)

- **Audited Source Baseline:** Commit `749067fad5e98875ff46cf80d404300c21ddc283`
- **Audited Frontend Files:** `frontend/src/App.tsx`, `frontend/src/P1Workspace.tsx`, `frontend/src/P2Monitoring.tsx`, `frontend/src/P3AdminConfiguration.tsx`, `frontend/src/P4TeamCapacity.tsx`, `frontend/src/P5OutcomeIntelligence.tsx`, `frontend/src/P5GovernanceAndReadiness.tsx`, `frontend/src/P1Workspace.css`
- **Audited Reference Screenshots (Every Workspace Tab Visually Inspected):**
  - `docs/phase-evidence/P2/screenshots/Screenshot 2026-12-15 at 17.41.25.png`, `Screenshot 2026-12-15 at 17.41.31.png` (`P2 Monitoring`)
  - `docs/phase-evidence/P3/screenshots/p3-operations-findings.png`, `p3-cases-inspect-brief.png`, `p3-agent-runs-traces.png`, `p3-admin-ai-configuration.png`
  - `docs/phase-evidence/P4/screenshots/p4-admin-outreach-published.png`, `p4-team-capacity-overview.png`, `p4-case-detail-planning-timeline.png`
  - `docs/phase-evidence/P5/screenshots/p5-outcomes-overview.png`, `p5-admin-idp-group-mapping.png`, `p5-admin-readiness-retention.png`
- **Governing Benchmark:** Set 01 `Product_Bible.md`, `Customer_Experience.html`, and commercial expectations of **BIA** & **Knoa Labs**

---

## 1. Executive Summary of Findings

CohortOps already possesses a **rock-solid backend engine** (verified P0–P5 APIs, strict tenant isolation, immutable audit ledgers, `AD-01` IdP group mapping, consent/dispatch safety, and deterministic outcome denominators). However, the current React workspace was built phase-by-phase (`P1` → `P5`) as an **engineering verification harness** rather than a cohesive commercial product:

- **Top-bar & Footer Expose Internal Development Phasing:** Every page shows `ACADEMIC OPERATIONS · P1–P3` at top-left, a prominent header button labeled `Open AA004 Demo`, and footer text `CohortOps P1–P5 · Authenticated API workspace · No synthetic records`.
- **Developer Tools Sit Alongside Business Navigation:** A leadership user or counsellor sees `Agent Runs & Traces`, `P2 Monitoring`, and `Admin · AI & Integrations` right next to `Operations` and `Cases`.
- **Oversized Auth/Connection Card Wastes ~25% of Every Screen:** A static `"SECURE API CONNECTION / Institution connection"` block claiming `"Token remains in memory and is not saved"` sits permanently above all navigation tabs.
- **UUID Inputs, Snake-Case Flags & JSON Dumps Leak Into Daily Staff Workflows:** Counsellors and managers are presented with raw inputs for `Enrollment UUID`, `Case UUID`, `Expected revision`, `Action value`, `Agent Run UUID`, `CaseBrief UUID`, raw JSON `<pre>` blocks, and strings like `coverage=complete`, `provider_executed=false`, and `Initial demonstration record · { "demo_record": true }`.
- **Key Product Bible Experiences (`P1-GAP-001`–`006`) Exist in Backend APIs But Remain Unwired or Fragmented in UI:** Metrics do not drill down (`P1-GAP-001`), there is no dedicated Learner 360 Profile screen despite `GET /api/v1/learners/{id}` existing (`P1-GAP-002`), follow-ups exist in API yet lack interactive management inside the Counsellor workspace (`P1-GAP-005`), and there is no People & Access UI for user grants (`P1-GAP-004`).

---

## 2. Screen-by-Screen Detailed UX Audit

### 2.1 Global Shell, Header & Scope Filters (`P1Workspace.tsx`, `P1Workspace.css`, `App.tsx`)
| Aspect | What Currently Renders (Observed) | Commercial Buyer Impact |
|---|---|---|
| **App Header** | `ACADEMIC OPERATIONS · P1–P3` kicker, `CohortOps`, `Open AA004 Demo` button, `Sign out` button (`P1Workspace.tsx:557-565`). | Immediately signals an internal prototype rather than a finished enterprise SaaS product; `Open AA004 Demo` diverts buyers into a P0 rule-sandbox UI. |
| **Connection Panel** | Full-width white card (`Institution connection` / `Identity provider: Signed in. Access tokens renew automatically` / `Token remains in memory...` / `Connect / Refresh`). | Consumes primary above-the-fold real estate on every page and surfaces low-level OIDC token mechanics to non-technical academic staff. |
| **Navigation Bar** | 9 flat pill buttons wrapping onto 2 rows (`Operations`, `Learners`, `Findings`, `Cases`, `Team Capacity`, `Outcomes`, `Agent Runs & Traces`, `P2 Monitoring`, `Admin · AI & Integrations`). | Lacks role hierarchy or logical grouping; wraps onto two rows even at desktop width (`p3-operations-findings.png`); exposes `P2 Monitoring` and `Agent Runs & Traces` to business roles. |
| **Visual Language** | Pale indigo accent `#5d58c9` on `#f5f7fb`, uniform thin bordered boxes, **0 charts/visualizations** across the entire application. | Feels like a generic admin CRUD form rather than the purposeful executive teal visual identity modeled in Set 01 `Customer_Experience.html` (`#0e3036` / `#09695e`). |

### 2.2 Operations Tab (`P1Workspace.tsx:788-873`, `p3-operations-findings.png`)
- **Observed strengths:** Displays live counts (`Learners`, `Active Enrollments`, `Open Cases`, `Signals`, `Open Follow Ups`), findings list with open-case vs unassigned breakdown, and `"Inspect affected learners →"` button.
- **Observed gaps:**
  1. Panel header says `LIVE BACKEND DATA / Operations`.
  2. None of the 5 top KPI cards are clickable/drillable (`P1-GAP-001`)—no overdue-followup card exists (only `Open Follow Ups`), and no data freshness/source-health summary appears on Operations as specified by `Product_Bible.md`.
  3. Finding cards display `COHORT — · POLICY REV 1` (`cohort_name` missing on demo row, exposing `POLICY REV`), `coverage=complete` / `coverage=partial` snake-case pill badges, and `Investigation: fallback · provider_executed=false`.
  4. Clicking `"Inspect affected learners →"` jumps tabs to `Findings` instead of opening a dedicated Cohort Investigation Detail view (`/cohorts/:id`) showing batch trend context + segmented learners (`Already Supported` vs `Needs Review` — Section 2 of `Business_Process_and_Demo.md`).

### 2.3 Learners & Findings Tabs (`P1Workspace.tsx:876-942, 1249-1260`)
- **Observed gaps:**
  1. `Learners` renders a raw API table (`learner_id` UUID, `enrollment_id` UUID, `program_id` UUID, `cohort_id` UUID, `enrollment_revision`, raw ISO timestamps) with **zero row click** to open a **Learner Profile** (`GET /api/v1/learners/{learner_id}` is implemented in `v1.py:1168` but completely unwired in frontend!).
  2. `Findings` requires clicking `"Select"` (which copies UUID into a bottom form `"Load members"`) before loading affected learners, and displays raw member rows without showing case assignment readiness or eligibility status clearly.

### 2.4 Cases & Case Detail (`P1Workspace.tsx:962-1248`, `p3-cases-inspect-brief.png`, `p4-case-detail-planning-timeline.png`)
- **Observed strengths:** Detail view loads briefs, consents, interventions, bound commands, and chronological event timeline; `BriefDisplay` separates non-authoritative summary, timeline, learning evidence, citations, and limitations.
- **Observed gaps:**
  1. Table clips columns horizontally (`Team Id` → `am Id` in `p3-cases-inspect-brief.png`), prints `demo-counselor` across 4 narrow wrapped lines, displays raw UTC strings `2026-11-28T03:48:25.507949+00:00`, and labels every row action `"Inspect brief"` instead of `"Open Case"`.
  2. Case header displays full raw UUID (`Case 8a48b016-e2e2-5b4c-873a-76a7a3276676`) and section heading `"Outreach Consent & Intervention Planning (P4)"`.
  3. **Follow-ups gap (`P1-GAP-005`):** Although backend `/cases/{case_id}/follow-ups` (`list_case_follow_ups` and `patch_follow_up`) exists in `v1.py:2186`, there is no interactive follow-ups task checklist/schedule widget inside Case Detail.
  4. **Raw Developer Forms Exposed at Bottom of Cases:** Renders manual text forms requiring `Enrollment UUID`, `Case UUID`, `Expected revision`, `Action value` (`start`), `Agent Run UUID`, and `CaseBrief UUID`. Counsellors should move a case forward via clean workflow buttons (`Start Review`, `Schedule Follow-Up`, `Draft Support Outreach`, `Resolve with Disposition`), never by typing raw state machine tokens or UUIDs.
  5. **Playbook Selection:** `"Outreach playbook key"` is a plain free-text input defaulted to `missed_milestone_check_in` instead of selecting from published human-titled playbooks (`"Missed Milestone Check-In"`).
  6. **Timeline Rendering:** Displays raw JSON fragments in `"Reason / Detail"` (`Initial demonstration record · { "demo_record": true }`).

### 2.5 Team Capacity & Escalation (`P4TeamCapacity.tsx`, `p4-team-capacity-overview.png`)
- **Observed strengths:** Clearly displays `Ownership guard: Preserved`, team workload table (`open_cases`, `due_follow_ups`, `overdue_follow_ups`), eligible owner workload balance, reviewable proposal creation, explicit human approval target checkboxes, and `unknown_delivery` reconciliation controls.
- **Observed gaps:**
  1. Kicker reads `P4 CAPACITY & ESCALATION`.
  2. Candidate table prints shortened case UUID (`92902ac5... rev 1`, `overdue_follow_up · overdue=1`) and asks managers to type `"Optional Finding UUID"` and `"Optional Outreach Playbook key"`.
  3. `"Propose & Approve"` flow mixes proposal JSON terminology (`bulk_assignment`, `team_escalation`, `ActionCommand`, `outreach_config_revision`) with business review actions.

### 2.6 Outcome Intelligence (`P5OutcomeIntelligence.tsx`, `p5-outcomes-overview.png`)
- **Observed strengths:** Cleanly implements separated metrics (`Attempted Contacts`, `Confirmed Contacts`, `Unknown Deliveries (Held)`, `Responses Recorded`, `Observed Re-Engagements`, `Inadequate Coverage (Excluded)`), non-causal reminder banner, Cross-Program Summary table, Observation Windows workflow, Drill-Down, Connected Trail button, and scoped CSV export.
- **Observed gaps:**
  1. Kicker exposes `P5 · OUTCOME INTELLIGENCE & CROSS-PROGRAM REPORTING`; helper copy exposes raw schema expression `Only coverage_status='complete' observations enter...`.
  2. **Raw JSON Dump in Lifecycle Trail:** Clicking `"Inspect trail"` prints a scrollable dark terminal block (`<pre className="p1-json">{JSON.stringify(trail, null, 2)}</pre>`) instead of a clean visual horizontal/vertical **Connected Support Story** (`Finding → Approval → Support Sent → Delivery Confirmed → Follow-Up Activity`).
  3. **Right-Edge Table Clipping:** In `p5-outcomes-overview.png` (`Cross-Program Summary`), 9 columns squeeze slightly (`Observ... Rate` wrapped/clipped cleanly only inside horizontal scroll without subtle card-width optimization).
  4. **Zero Charts:** Funnel drop-off (`Attempted → Confirmed → Responded → Re-engaged`) and Cross-Program comparisons rely on 7 flat grey metric boxes and HTML tables instead of crisp comparative bar/funnel visuals.

### 2.7 Agent Runs, Monitoring & Admin Console (`P1Workspace.tsx:944-960`, `P2Monitoring.tsx`, `P3AdminConfiguration.tsx`, `P5GovernanceAndReadiness.tsx`)
- **Observed visual defects from inspected P2/P3/P4/P5 screenshots (`Screenshot 2026-12-15 at 17.41.25.png`, `17.41.31.png`, `p3-agent-runs-traces.png`, `p3-admin-ai-configuration.png`, `p4-admin-outreach-published.png`, `p5-admin-idp-group-mapping.png`, `p5-admin-readiness-retention.png`):**
  1. **Agent Runs Promoted to Main Nav (`p3-agent-runs-traces.png`):** `Agent Runs & Traces` sits as a top-level business tab (`LIVE BACKEND DATA / Agent Runs & Traces`), violating `Product_Bible.md` (`"Agent internals stay behind administrator/operator access"`).
  2. **Broken Input / Layout Alignment in `P2 Monitoring` (`17.41.25.png`, `17.41.31.png`):** `"Connector[P2 Synthetic...]"` has zero gap between label and select; step 2 (`Synthetic fixture configuration`) collapses the `<textarea>` into a narrow ~22-character strip next to action buttons; `Feed health` and `Synchronization checkpoints` render raw UUID columns and `Freshness Limit Seconds = 86400` instead of `24h`.
  3. **Giant Unwieldy Stacked Admin Page (`p3-admin-ai-configuration.png` + `p5-admin-idp-group-mapping.png` + `p5-admin-readiness-retention.png`):** Clicking `Admin · AI & Integrations` renders three long stacked sections (`AI & Outreach`, `AD-01 IdP Group Mapping`, `V-05.3 Operational Readiness`) in one multi-thousand-pixel scroll instead of clean sub-navigation tabs modeled in `Customer_Experience.html`.
  4. **Raw JSON Editors & Acceptance-Case Jargon:** Admins edit 18-line raw JSON blobs (`"allowed_capabilities"`, `"escalation_policy"`), pick configurations labeled `model · 25943c68-9129-456d-9a69-b2b40bb1412f · revision 4`, and read headings carrying internal test IDs (`AD-01 · IDP GROUP MAPPING LIFECYCLE`, `V-05.3 · OPERATIONAL READINESS`).
  5. **Unaligned Form Widths & Missing User-Grant UI:** On `p5-admin-idp-group-mapping.png`, `Role (non-escalating)` `<select>` sits awkwardly narrow next to full-width inputs; **People & Access Management UI for user grants (`P1-GAP-004`)** is completely missing despite `/access-grants` existing in backend API.
  6. **Silent Initial Load Error Handling:** On `P5GovernanceAndReadiness.tsx`, `Promise.allSettled` suppresses `403` errors silently on initial page mount rather than gating unauthorized admin tabs cleanly by user role with clear permission notices.

---

## 3. Summary Audit Matrix Against Set 01 Product Bible

| Product Bible Requirement | Backend State | Current UI State | Step 4 Action Needed |
|---|---|---|---|
| **Operations Dashboard (`/operations`) with clickable drill-downs, due work & freshness summary** (`P1-GAP-001`) | Ready (`/operations/summary`, `/operations/findings`, `/team-capacity`, `/connector-monitoring/health`) | Summary KPIs non-clickable; no freshness card or overdue highlight on landing | Replace `"Connection"` chrome with compact workspace bar; add clickable KPI tiles + batch alert cards + freshness indicator + charts |
| **Dedicated Cohort Detail (`/cohorts/:id`)** | Ready (`/operations/findings`, `/findings/:id/members`) | Split awkwardly between `Operations` and UUID form on `Findings` | Unified Batch Investigation view separating `In Active Support` vs `Needs Assignment Review` |
| **Dedicated Learner 360 Profile (`/learners/:id`)** (`P1-GAP-002`) | Ready (`GET /api/v1/learners/:id`) | Unwired; only raw UUID table | Dedicated Learner 360 drawer/page showing engagement history, signals, consent, and linked cases |
| **Consolidated Counsellor Workspace (`/cases`, `/cases/:id`) + Follow-ups (`P1-GAP-003`, `P1-GAP-005`)** | Ready (`/cases`, `/cases/:id`, `/cases/:id/follow-ups`, `PATCH /follow-ups/:id`, briefs, consent, proposals) | Fragmented; manual UUID/revision/action-key forms & JSON timeline | Priority daily queue, step-by-step case card, interactive follow-up checklist, friendly playbook dropdown, clean timeline |
| **Team Capacity & Reassignment (`/teams/:id/capacity`)** (`P4` + `P1-GAP-006`) | Ready (`/team-capacity`, `/proposals/capacity-actions`, `/commands`) | Functional but exposes raw UUIDs, internal action slugs, and `P4` labels | Visual team load bars, human-friendly candidate list, guided approval & command status badges |
| **Outcome Intelligence (`/outcomes`)** (`P1-GAP-006`, `P5`) | Ready (`/outcomes`, `/outcomes/drilldown`, `/outcomes/trail`, `/outcomes/export`, `/outcome-windows`) | Flat tiles + `<pre>` JSON trail dump + `P5` kicker | Funnel & cross-program comparison charts, visual connected-trail stepper, clean coverage exclusion callout |
| **Unified Admin & Ops Workspace (`/admin/...` + `People & Access`)** (`P1-GAP-004`) | Ready (`/access-grants`, `/access/group-mappings`, `/configurations`, `/connectors`, `/connector-monitoring`, `/readiness`, `/agent-runs`) | Split across 3 developer tabs with raw JSON textareas & missing user-grant UI | Consolidated **Admin & Control Center** with sub-tabs: `People & SSO Access`, `Source Health & Sync`, `Support Policies & Outreach`, `AI Governance & Runs`, `Retention & Rollout Readiness` |
