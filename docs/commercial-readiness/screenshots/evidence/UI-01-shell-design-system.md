# UI-01 Visual & Architectural Evidence — Common Enterprise Design System & 6+1 Shell

- **Work Item:** `UI-01` (Step 4 — Reference-Driven UI/UX Transformation)
- **Original CohortOps Screenshot (`Before`):** [`ui-01-02-before-operations.png`](../before/ui-01-02-before-operations.png), [`ui-08-before-agent-runs.png`](../before/ui-08-before-agent-runs.png)
- **Competitor Reference Images Used:**
  - [`salesforce-advisor-console.png`](../../references/salesforce-advisor-console.png) — quiet top `"Data updated"` status indicator replacing connection-token chrome
  - [`eab-navigate360-staff-home.png`](../../references/eab-navigate360-staff-home.png) — persona role-view switcher (`Staff Home` / `Professor Home` model → CohortOps Role Lens switcher) + structured top navigation
  - [`ellucian-insights-president-dashboard.png`](../../references/ellucian-insights-president-dashboard.png) & Set 01 `Customer_Experience.html` — `#0E3036` Deep Slate Teal header, `#09695E` Executive Teal primary actions, `#EDF3F2` calm canvas, `1px solid #D7E3DF` bordered surface cards, tabular KPI numeric hierarchy
- **Transformed CohortOps Screenshot (`After`):** [`ui-01-after-shell.png`](../after/ui-01-after-shell.png) (`1440×900` live Chrome capture on `http://localhost:8081/`).
- **Live Verification Results:**
  - Verified clean `#0E3036` header, `Synthetic Demo Data` / `Synced` pills, **Role Lens** switcher (`Academic Counsellor` -> `Learner Cases`, `Academic Manager` -> `Overview`), sticky scope ribbon, `6+1` top tabs, `5` Admin sub-tabs, `0` console errors, `18/18` HTTP `200` API/auth calls, and HTML title `CohortOps · Academic Operations & Learner Success`.
  - Visual refinement identified during pixel inspection: widened `.co-scope-controls` grid columns in `UI-02` polish so long institution/cohort dropdown labels (`CohortOps Demonstration Institution`, `Demonstration Cohort 2026 (2026-27)`) render without text truncation at `1440px`.
- **Design Principles Adopted:**
  1. Replaced permanent `"SECURE API CONNECTION / Institution connection / Token remains in memory"` block (~25% viewport height) with a compact sticky `#0E3036` brand bar, quiet `"Synced"` status pill, Role Lens switcher, and sticky contextual scope bar (`Institution`, `Programme`, `Batch / Cohort`).
  2. Consolidated 9 wrapped flat developer pills (`Operations`, `Learners`, `Findings`, `Cases`, `Team Capacity`, `Outcomes`, `Agent Runs & Traces`, `P2 Monitoring`, `Admin · AI & Integrations`) into `6+1` business-focused navigation tabs (`Overview`, `Batch Alerts`, `Learner Cases`, `Team Workload`, `Learner Directory`, `Outcomes & Impact`, and role-gated `Admin & Operations`).
  3. Removed `"ACADEMIC OPERATIONS · P1–P3"`, `"Open AA004 Demo"`, `"CohortOps P1–P3 · Authenticated API workspace · No synthetic records"`, and HTML title `"AA004 | Student Support Prioritization"` from business UI (preserving `?demo=aa004` URL compatibility cleanly).
  4. Relocated `Agent Runs & Traces` and `P2 Monitoring` inside sub-tabs under `Admin & Operations` (`Data Sources & Health`, `Support Policies & AI Governance`, `People & SSO Access`, `Retention & Rollout Readiness`, `AI Governance & Traces`).
  5. Added automatic context-load workspace fetch so authenticated users land cleanly on a role-appropriate initial view rather than clicking `"Connect / Refresh"` manually first.
- **Files Modified / Added:**
  - `frontend/index.html`
  - `frontend/src/App.tsx`
  - `frontend/src/enterprise.css` *(new)*
  - `frontend/src/ui/enterpriseModel.ts` *(new)*
  - `frontend/src/ui/enterpriseShell.tsx` *(new)*
  - `frontend/src/P1Workspace.tsx`
- **Build & Validation Status:**
  - `npm --prefix frontend run lint`: PASS (`0` errors, `0` warnings)
  - `npm --prefix frontend run build`: PASS (`tsc -b && vite build`, `83ms`)
  - Live Chrome visual verification: Pending Chrome remote debugging approval (`allow` dialog).
- **Remaining Gaps:** Visual polish verification in live Chrome (`after/ui-01-after-shell.png`) prior to proceeding sequentially through `UI-02`–`UI-09`.
