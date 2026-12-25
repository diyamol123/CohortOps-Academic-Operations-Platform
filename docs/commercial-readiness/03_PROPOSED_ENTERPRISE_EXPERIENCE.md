# Step 3 — Proposed Enterprise Product Experience Direction

- **Review Gate Deliverable (Stage A — Step 3)**
- **Review Rule:** **Submit this proposed direction for maintainer review and agreement before undertaking UI/UX code changes in Step 4.**
- **Guarantee:** All backend invariants (`749067fad5e98875ff46cf80d404300c21ddc283`), security/RBAC checks, tenant isolation, immutable audit trails, consent verification, non-causal outcome framing, and `409` rollout gating remain **100% preserved**.

---

## 1. Simplified End-to-End Business Product Journey

The redesigned CohortOps experience aligns every navigation path to a natural 8-stage operational story rather than engineering build phases (`P1`–`P5`):

```mermaid
flowchart LR
    S1["1. Academic Data\n(Read-Only CRM & LMS Sync\n+ Feed Health)"]
    S2["2. Operational Visibility\n(Role-Tailored Overview\n& Portfolio Health)"]
    S3["3. Concern Detection\n(Batch & Cohort Alerts\nwith Coverage Status)"]
    S4["4. Grounded Investigation\n(Verified Learner List &\nEvidence Sources)"]
    S5["5. Prioritized Action\n(Manager Review &\nTeam Workload Balance)"]
    S6["6. Coordinated Support\n(Counsellor Queue, Brief,\nConsent & Outreach)"]
    S7["7. Outcome Review\n(Declared Window Funnel\n& Re-Engagement View)"]
    S8["8. Management Intelligence\n(Cross-Programme Trends\n& Audit Trail Story)"]

    S1 --> S2 --> S3 --> S4 --> S5 --> S6 --> S7 --> S8
```

---

## 2. Consolidated Navigation & Role-Based Workspace Architecture

### 2.1 Top Global Shell Redesign
- **Remove permanently from primary product UI:**
  - `ACADEMIC OPERATIONS · P1–P3` header kicker
  - `Open AA004 Demo` header toggle (keep legacy demo isolated only behind a direct `?demo=aa004` URL or developer-only route if needed)
  - Oversized `Institution connection` / `Token remains in memory` card
  - Footer text referencing internal P1–P5 build phases or developer messages (`No synthetic records`)
- **Replace with a compact 64px Enterprise Header + Contextual Scope Bar:**
  - **Brand Identity:** `CohortOps` · `Academic Operations & Learner Success Intelligence` + subtle active institution badge
  - **Inline Scope Filters (Always Sticky & Persistent Across Navigation):** `Institution` ▾ | `Programme` ▾ | `Batch / Cohort` ▾ | `Last Synced` status indicator + User Role Avatar & `Sign out`

### 2.2 Consolidated Navigation Architecture (`6` Business Views + `1` Restricted Admin Console)

Instead of 9 flat developer tabs, staff see **only workflows relevant to their authorized scope**, while technical internals stay strictly behind Admin/Operator permissions:

| Primary Nav Item | Intended Users | Primary Question Answered | Backend APIs Reused (Zero Rewrite) |
|---|---|---|---|
| **1. Overview** *(Landing View)* | **Owners / Leadership**, **Managers**, **Trainers/Coordinators** | *"How healthy are our programmes today, what batches need attention, and are feeds current?"* | `/operations/summary`, `/operations/findings`, `/team-capacity`, `/outcomes`, `/connector-monitoring/health` |
| **2. Batch Alerts** *(Cohort Findings & Drill-Down)* | **Academic Managers**, **Programme Heads**, **Trainers/Coordinators** | *"Why is Cohort X flagged, who is affected, who already has support, and what needs review?"* | `/operations/findings`, `/findings/:id/members`, `/team-capacity`, `/proposals/capacity-actions` |
| **3. Learner Cases** *(Daily Support Queue + Detail)* | **Academic Counsellors**, **Academic Managers** | *"Which learners should I support today, what is their brief & consent, and what follow-up is next?"* | `/cases`, `/cases/:id`, `/cases/:id/follow-ups`, `/learners/:id/consent`, `/proposals/intervention-plans`, `/commands/:id/dispatch`, `/agent-runs/:id/case-brief` |
| **4. Team Workload** *(Capacity & Redistribution)* | **Academic Managers**, **Programme Heads** | *"Who is overloaded, which follow-ups are overdue, what needs approval or delivery reconciliation?"* | `/team-capacity`, `/proposals`, `/proposals/:id/approve`, `/commands`, `/commands/:id/targets/:tid/reconcile` |
| **5. Learner Directory** *(Search & Learner 360 Profile)* | **Counsellors**, **Managers**, **Auditors** | *"What is this learner's full academic signal, attendance, consent, and case history?"* | `/learners`, `/learners/:id`, `/learners/export`, `/cases` |
| **6. Outcomes & Impact** *(Window Funnel & Cross-Program Intelligence)* | **Owners / Leadership**, **Programme Heads**, **Auditors** | *"Across confirmed outreach, responses, and subsequent activity, what outcomes were observed?"* | `/outcomes`, `/outcomes/drilldown`, `/outcomes/trail`, `/outcomes/export`, `/outcome-windows*`, `/outcomes/reviews` |
| **7. Admin & Operations** *(Restricted Role-Gated Console)* | **Access Admins**, **Config Admins**, **Technical Operators**, **Auditors** | *"Are integrations healthy, who has SSO/role access, and are AI/outreach/readiness policies governed?"* | `/connectors`, `/connector-monitoring/*`, `/access-grants/*`, `/access/group-mappings/*`, `/configurations/*`, `/agent-runs`, `/readiness/*` |

> [!NOTE]
> **Role-Adaptive Landing & Progressive Disclosure:**
> - **Counsellors** land directly on **Learner Cases (My Priority Queue)** with overdue follow-ups and assigned cases up front (`Batch Alerts`, `Admin & Operations` hidden unless granted).
> - **Academic Managers / Programme Heads** land on **Overview → Programme & Batch Priorities**, drilling directly into **Batch Alerts** and **Team Workload**.
> - **Institutional Owners / Leadership** land on **Overview (Executive Health & Outcomes Summary)** with cross-programme outcome charts and top escalation risks, without needing case-level navigation.
> - **Technical / Access / Config Administrators** retain full access to **Admin & Operations** sub-tabs (`Data Sources & Health`, `People & SSO Access`, `Support & Outreach Policies`, `AI Profiles & Execution Traces`, `Retention & Rollout Readiness`).

---

## 3. Screen-by-Screen Purpose Check & UX Simplification Plan

| Screen | Intended User | Key Question Answered | Core Decision & Next Action | How Complexity Is Removed vs Current UI |
|---|---|---|---|---|
| **Overview Dashboard** | Leadership & Academic Managers | Which programmes & batches need attention today, and are data feeds current? | Click a KPI card (`Open Cases`, `Overdue Follow-Ups`, `Batches Flagged`) or batch alert card to jump straight into filtered drill-down. | Removes the `Connection` card, makes KPI tiles clickable, adds an overdue metric & feed-freshness pill, adds clean Programme Health & Case-Status distribution charts. |
| **Batch Alerts & Investigation** | Managers, Programme Heads, Trainers | Why is this batch flagged, how many already have active cases, and who needs assignment? | Review grounded summary, switch between `"Unassigned Learners"` and `"Already Supported"` tabs, click `"Plan Team Support"`. | Replaces manual `"Select Finding UUID -> Load Members"` 2-step form with immediate click-through cards and clean human coverage badges (`Complete Data Coverage` vs `Partial Data`). |
| **Learner Cases & Case Workspace** | Counsellors & Managers | Which cases are urgent today, what happened before contact, is consent active, and what do I do next? | Review learner brief & activity timeline → confirm consent → approve/send template check-in OR record follow-up / resolve with disposition. | Eliminates raw `Case UUID`, `Expected Revision`, `Action value`, `Agent Run UUID`, and `CaseBrief UUID` forms! Replaces them with one-click guided status actions, structured `Case Follow-Ups` checklist, and human-named outreach playbook selector. |
| **Learner 360 Profile** *(New UI over Existing API)* | Counsellors, Managers, Auditors | What is the full context behind a learner across enrolments? | Inspect learning signals, activity revisions, outreach history, and open/create scoped support case. | Wires existing `GET /api/v1/learners/{learner_id}` endpoint into a clean slide-over / detail page using non-PII Reference Handles (`Learner #...` / external CRM alias key) to preserve PII minimization. |
| **Team Workload** | Academic Managers | Which teams/counsellors are at capacity and what draft actions or unknown deliveries need human review? | Filter overloaded teams, check suggested balanced owners, review & approve capacity plan in 2 clear steps. | Hides `Finding UUID` / `Playbook key` text boxes behind searchable selectors; renders visual workload bars per team & counsellor; translates `unknown_delivery` into clear `"Delivery Confirmation Needed"` queue. |
| **Outcomes & Impact** | Leadership, Programme Heads, Auditors | How many learners had verified outreach, responded, and showed subsequent re-engagement—and where is data missing? | Compare programmes visually, toggle observation windows, export scoped CSV, inspect a learner's end-to-end connected support story. | Replaces dark raw JSON `<pre>` lifecycle dump with a clean visual 6-stage stepper (`Finding → Approval → Outreach → Delivery → Observation → Learning Activity`), adds an interactive Outreach-to-Reengagement funnel visual, and frames exclusions plainly. |
| **Admin & Operations** *(5 clean sub-tabs)* | Admins, Operators, Auditors | Are connectors fresh, are SSO groups mapped cleanly, and are AI/outreach profiles safe & governed? | Manage user & SSO group permissions (`People & SSO Access`), review AI/outreach forms instead of raw JSON, inspect `Agent Runs` safely when operator-authorized. | Replaces 18-line raw JSON editors with structured form controls (with an optional `"Advanced JSON"` toggle for power operators), wires `People & Access Grants` (`P1-GAP-004`), and isolates `Agent Runs & Traces` here cleanly. |

---

## 4. Business-Friendly Terminology Translation Guide (Step 4 Standard)

| Current Technical / Developer String | Proposed Commercial Business Terminology |
|---|---|
| `ACADEMIC OPERATIONS · P1–P3` / `CohortOps P1–P5` | `CohortOps · Academic Operations & Learner Success` |
| `AgentRun · provider_executed=false · model_profile_unavailable` | *(Hidden from business tabs)* → Shown as `"Summary generated from verified platform data"` (or inside Admin: `"AI Assistant paused — deterministic brief active"`) |
| `coverage_status='complete'` / `partial` / `incomplete` | `Verified Data Coverage` / `Partial Data Coverage (Excluded from Rate)` / `Incomplete Feed` |
| `CaseBrief · Trigger Rev 2` | `Grounded Counsellor Brief · Updated Context` |
| `ActionCommandTarget · execution_status=unknown_delivery` | `Pending Delivery Confirmation` |
| `playbook_key: missed_milestone_check_in` | `Support Playbook: Missed Milestone Check-In` |
| `LearningEventRevision · attendance_rate` | `Learning Activity & Attendance History` |
| `OutcomeWindow · status=reviewed` | `Closed Observation Window · Summary Reviewed` |
| `P2 Monitoring` / `Connector Refresh Runs` | `Data Sources & Feed Health` |

---

## 5. Visual Design & Enterprise UI Direction

### 5.1 Brand & Color Palette (Aligned With Set 01 `Customer_Experience.html`)
Transition away from the purple P1 developer prototype (`#5d58c9` on `#f5f7fb`) to an authoritative, calm **Academic Operations Enterprise Teal & Slate** palette rooted directly in Set 01 `Customer_Experience.html`:
- **Primary Header & Deep Anchor:** `#0E3036` (Deep Slate Teal)
- **Primary Brand Action:** `#09695E` (Executive Emerald Teal) with hover `#075249`
- **Soft Accent / Surface Tint:** `#EDF3F2` background canvas, `#FFFFFF` cards with crisp `1px solid #D7E3DF` borders and `12px` radius
- **Semantic Status Tokens:**
  - Healthy / Verified / Delivered: `#145346` on `#DAF1E7`
  - Attention Needed / Partial Coverage / Pending Confirmation: `#7C4A03` on `#FEF3C7`
  - Critical / Overdue / Failed / Blocked: `#991B1B` on `#FEE2E2`
  - Observational / Informational Note: `#1E40AF` on `#DBEAFE`

### 5.2 Charts & Progressive Visual Clarity (Zero Bloat)
Add lightweight, accessible, dependency-free SVG visualizations directly driven by existing API data:
1. **Overview Programme Health Bar / Stacked Breakdown:** Active vs Open Cases vs Overdue Follow-ups per programme/team.
2. **Team Workload Balance Bars:** Open caseload vs max-capacity threshold per team and counsellor.
3. **Outcome Funnel Progression Bar:** `Complete-Coverage Learners → Confirmed Contacts → Responses → Observed Re-Engagements` alongside a separate amber hold bar for `Pending Delivery Confirmation` and muted callout for `Excluded Incomplete Coverage`.
4. **Learner 360 Activity Sparkline / Timeline:** Visual week-by-week attendance & submission rhythm inside the Learner Profile and Case Detail.

### 5.3 Standardized UI States
Every page will enforce consistent, enterprise-grade handling for all five required states:
- **Loading:** Clean skeleton cards/rows matching card layout rather than sudden empty flashes.
- **Empty:** Actionable guidance (`"No open observation windows yet — create a window for an active cohort to track subsequent outcomes"`).
- **Stale / Partial Data:** Top contextual alert banner when feeds are stale or coverage is incomplete so users never mistake missing CRM/LMS feeds for student inactivity.
- **Restricted / Permission Boundary (`403`):** Calm card explaining which institutional role is required (`"Outcome governance requires Access Administrator or Operational Reviewer permissions"`), instead of raw HTTP JSON error dumps (`HTTP 403: {"detail": ...}`).
- **Non-Causal Guardrail Banner:** Permanent clean footer/callout on Outcomes: `"Observational intelligence only — compares subsequent activity against declared baselines without claiming causal impact."`

---

## 6. Screen Architecture & Dashboard Wireframes (Step 3 Review Concepts)

### 6.1 Persistent Enterprise Top Shell (All Role Views)

```text
+---------------------------------------------------------------------------------------------------+
| [CohortOps Logo] Academic Operations & Learner Success       [Inst v] [Programme v] [Batch v] [RO]|
|   Role Pill: Operations Manager   |   Feed Status: Synced Today 08:45 AM   |  [Sign Out]          |
+---------------------------------------------------------------------------------------------------+
|  [ Overview ]  [ Batch Alerts ]  [ Learner Cases ]  [ Team Workload ]  [ Learners ]  [ Outcomes ] |
|                                                          [ Admin & Ops Control (Role-Gated) ]     |
+---------------------------------------------------------------------------------------------------+
```

### 6.2 Screen A · Leadership & Manager Overview (`/operations`)

```text
+---------------------------------------------------------------------------------------------------+
| Academic Operations Overview · All Programmes (Last Verified Sync: Today 08:45 AM)               |
+---------------------------------------------------------------------------------------------------+
| +--------------------+  +--------------------+  +--------------------+  +--------------------+     |
| | Active Learners    |  | Open Support Cases |  | Overdue Follow-Ups |  | Batches Needing    |     |
| |  180  (Click ->)   |  |   13  (Click ->)   |  |    8  (Click ->)   |  | Attention: 2 (->)  |     |
| +--------------------+  +--------------------+  +--------------------+  +--------------------+     |
|                                                                                                   |
| [ Needs Attention Today ]                                 [ Programme Health & Caseload Chart ]   |
| +-------------------------------------------------------+ +-------------------------------------+ |
| | WARN · Data Analytics · Cohort 12                     | | Data Analytics   [====== 13 / 8 ]   | |
| | 34 learners missed 2 assignment milestones            | | Cloud Eng.       [=== 4 / 1 ]       | |
| | [13 Active Cases]  [21 Need Assignment Review]        | | AI Engineering   [== 2 / 0 ]        | |
| | Common signal: LMS upload issues noted in 4 briefs    | | (Active Cases vs Overdue Follow-Up) | |
| |                   [ Open Batch Investigation -> ]     | +-------------------------------------+ |
| +-------------------------------------------------------+                                         |
|                                                                                                   |
| [ Team Capacity Snapshot ]      [ Observation Outcomes ]        [ Source Data Freshness ]         |
| Evening Team: 19 due, 8 overdue Observed 27/60 re-engaged      Milestone feed: Current           |
| [ Review Workload -> ]          [ View Outcomes Funnel -> ]     Attendance feed: 1 stale cohort   |
+---------------------------------------------------------------------------------------------------+
```

### 6.3 Screen B · Batch Investigation Detail (`/cohorts/:id`)

```text
+---------------------------------------------------------------------------------------------------+
| Overview / Batch Alerts / Data Analytics · Cohort 12                         [ Verified Coverage ] |
+---------------------------------------------------------------------------------------------------+
| Batch Finding Summary: 34 of 180 learners missed 2 consecutive milestones.                        |
| Grounded Context: Cluster began after Graded Lab 3; 4 notes mention assignment upload errors.     |
| Supporting Sources: LMS Milestones (Refreshed 08:45 AM) · Counsellor Notes · Rule: Two Milestones |
|                                                                                                   |
| Tabs: [ Needs Assignment Review (21) ]  [ Already In Support (13) ]  [ Data Gaps / Excluded (0) ] |
| +-----------------------------------------------------------------------------------------------+ |
| | [x] Learner #DA-1204   | Missed 2 milestones | No active case | Eligible for support          | |
| | [x] Learner #DA-1209   | Missed 2 milestones | No active case | Consent: Granted (Email)      | |
| | [ ] Learner #DA-1215   | Incomplete LMS feed | Excluded automatically from bulk queue        | |
| +-----------------------------------------------------------------------------------------------+ |
|                                      [ Plan Team Assignment & Support Check-In (Selected: 20) ]   |
+---------------------------------------------------------------------------------------------------+
```

### 6.4 Screen C · Counsellor Daily Queue & Grounded Case Workspace (`/cases` & `/cases/:id`)

```text
+-----------------------------------------------+---------------------------------------------------+
| MY PRIORITY QUEUE (Sort: Overdue First)       | CASE WORKSPACE · Learner #DA-1204                 |
| Filter: [All Open] [Overdue (3)] [New]        | Status: [In Progress] | Owner: Priya S. (Evening) |
|-----------------------------------------------|---------------------------------------------------|
| > Learner #DA-1204 · Missed 2 milestones     | 1. Grounded Counsellor Brief                      |
|   URGENT · Follow-up overdue 2 days           |    Two missed labs after Week 3. 14d no login.    |
|                                               |    Evidence: Attendance rev 2 · Lab upload log    |
|   Learner #DA-1188 · Low attendance           |                                                   |
|   Due today · Support check-in pending        | 2. Consent & Next Intervention                   |
|                                               |    Consent: [Granted · Synthetic Email] [Edit]    |
|   Learner #DA-1192 · Missed milestone         |    Playbook: [Missed Milestone Check-In v]        |
|   Active · Outreach delivered Oct 14          |    [ Draft & Approve Check-In ]  [ Send Approved ]|
|                                               |                                                   |
|                                               | 3. Follow-Up Tasks & Resolution                   |
|                                               |    [x] Initial triage completed                   |
|                                               |    [ ] Verify lab submission (Due: Tomorrow)      |
|                                               |    Disposition: [Support Provided v] [ Resolve ]  |
|                                               |                                                   |
|                                               | 4. Connected Activity Timeline (Clean, No JSON)   |
|                                               |    Oct 14 · Outreach Approved · Oct 12 · Assigned |
+-----------------------------------------------+---------------------------------------------------+
```

### 6.5 Screen D · Learner 360 Profile (`/learners/:id`) & Screen E · Outcomes Funnel (`/outcomes`)

- **Learner 360 Profile (Drawer or Full View over `GET /api/v1/learners/{id}`):** Clean header with pseudonymized handle & CRM alias badge (preserving PII minimization), multi-enrolment pills, inline SVG attendance/activity rhythm sparkline, support signal flags, outreach consent table, and active/historical cases.
- **Outcomes & Impact (`/outcomes`):** Replaces JSON `<pre>` trail dumps with a crisp horizontal SVG funnel (`60 Complete Coverage -> 44 Confirmed Contact -> 27 Responses -> 27 Observed Re-Engagements`) + separate Amber Card (`1 Pending Delivery Confirmation — Held`) + Muted Card (`5 Partial/Incomplete Coverage — Excluded from Rate`) + interactive **6-Step Connected Story Trail** for any selected learner (`Finding -> Approval -> Check-In -> Confirmed Delivery -> Follow-Up -> Later Activity`).
- **Admin & Operations Console (`/admin`):** Tabbed switcher mirroring Set 01 `Customer_Experience.html` (`Data Sources & Health` | `People & SSO Access` | `Support & Outreach Policies` | `AI Governance & Traces` | `Retention & Rollout Readiness`) with structured form fields above an optional `"Advanced JSON View"` drawer.

---

## 7. Guardrails Preserved & Step 3 Sign-Off Gate

Step 4 implementation will **not**:
- Alter any P0–P5 backend business rules, database schemas, migration head `f1b8c3d7e200`, authorization policies, scope filtering, consent enforcement, idempotency, worker bounds, or `409` rollout approval gating.
- Expose restricted operator traces (`failure_code`, `configuration_id`) or raw secret references to non-admin roles.
- Fabricate customer metrics, live Gemini outputs, external messaging sends, or institutional targets.

### Step 3 Maintainer Review Checklist (Approve Before Step 4)
1. Approve consolidated 6+1 navigation layout and role-adaptive landing views.
2. Approve semantic teal enterprise palette (`#0E3036` / `#09695E`), SVG funnel/workload visuals, and hiding `AgentRuns` / JSON editors / phase labels inside restricted Admin views.
3. Approve wiring existing backend APIs (`/learners/{id}`, `/cases/{id}/follow-ups`, `/access-grants`) in frontend to close `P1-GAP-001`–`006` cleanly without unnecessary backend rewrites.
4. Confirm synthetic institution storyline parameters (**Northbridge / BIA-style multi-campus & Knoa-style tech cohort showcase**, clearly labeled synthetic) for Steps 5–6.
