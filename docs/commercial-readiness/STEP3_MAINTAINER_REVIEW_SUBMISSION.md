# Step 3 Review Submission — CohortOps Product Experience, Market Study & Commercial Direction

> **Status: Prepared for maintainer review (Step 3 direction gate) — maintainer review and formal acceptance are still pending.** Neither §2 nor Stage A has been formally approved. All application files on P5 baseline `749067fad5e98875ff46cf80d404300c21ddc283` remain unmodified.

---

```markdown
## Commercial Readiness — Stage A (Steps 1–3) Direction Proposal for Review

Following formal P5 completion (`P5 — PASS WITH ACCEPTED LIMITATIONS`), Stage A deliverables (Market Study & Evidence Register, Existing Product UX Audit, Proposed Enterprise Experience Direction & Consolidated Gap Register) have been **prepared for maintainer review** without altering any P0–P5 backend rules, security controls, or source baseline (`749067fad5e98875ff46cf80d404300c21ddc283`).

### 1. Summary of Market Study & Target Customer Positioning (`BIA` & `Knoa Labs`)
- **§2 Market Study Status — Complete with documented limitations (suitable for maintainer review):**
  - **Platforms Researched (`6` / `6`):** Full 10-field comparison dossiers completed in [`COMPETITOR_EVIDENCE_REGISTER.md`](./COMPETITOR_EVIDENCE_REGISTER.md) and [`01_MARKET_STUDY_AND_COMPETITOR_REFERENCE.md`](./01_MARKET_STUDY_AND_COMPETITOR_REFERENCE.md) covering **Salesforce Education Cloud**, **EAB Navigate360**, **Ellucian CRM Advise / Insights**, **Anthology Reach / Blackboard Ultra & Illuminate**, **Civitas Learning**, and **Jisc Learning Analytics**.
  - **Visual References Inspected (`13` Genuine Captures):** `8` original Help/University guide & product-page captures (`Salesforce`, `EAB/UAlbany`, `Ellucian`, `Anthology Reach diagram`, `Blackboard Ultra`) plus `5` newly retrieved public product-page UI captures (`Blackboard Illuminate` `Custom reports` & `Data Q&A`; `Civitas Learning` `Student List` UI + `Advising Profile` & `Platform Spotlight` showcases).
  - **Documented Unavailable Captures (`0` Fake/Placeholder Captures):** **Jisc Learning Analytics Staff Dashboards** & **Jisc Study Goal** (`student.la.jisc.ac.uk` institutional SSO gate + `HTTP 403` bot protection + Chrome permission timeout; covered only by public search/doc summaries with zero inspected screenshots) and **live authenticated customer SaaS portals** across commercial vendors (`Book a demo` / tenant SSO required) remain explicitly separated in the Unavailable Captures table — **100% live-tenant screenshot coverage is not claimed**.
- **Positioning for BIA (`105–107+` campuses / blended + live interactive) & Knoa Labs (tech cohorts, corporate & college add-on tracks):** Positioned CohortOps explicitly as a **read-only operational intelligence & support coordination layer** sitting above an institution's existing Academic CRM — solving post-enrolment batch blind spots, counsellor manual investigation overhead, uncoordinated outreach consent, and window-based outcome visibility without replacing CRM transactions or duplicating systems. Actual CRM schemas/APIs at BIA and Knoa Labs remain marked for separate discovery validation.
- **Role Business-Question Matrix & Value KPIs:** Documented role journeys across all 5 user groups (**Owners/Leadership**, **Academic Managers/Programme Heads**, **Counsellors**, **Trainers/Coordinators**, **Admin/Ops**) paired with 10 business value areas and pilot KPIs explicitly framed as observational (no unverified ROI or causal claims).

### 2. Existing CohortOps UI/UX Audit Findings
Auditing the live screenshots and frontend code against Set 01 `Product_Bible.md` and `Customer_Experience.html` highlighted five concrete barriers to customer demos:
1. **Exposed engineering phase labels & test harness chrome:** Header/footer show `ACADEMIC OPERATIONS · P1–P3` / `CohortOps P1–P5`, `Open AA004 Demo`, `LIVE BACKEND DATA`, `P4 CAPACITY`, `P5`, `AD-01`, `V-05.3`, and a permanent top connection card (`"Token remains in memory"`).
2. **Developer workflows exposed to business users:** `Agent Runs & Traces` and `P2 Monitoring` sit in top-level staff tabs; `Cases` asks counsellors to enter raw `Enrollment UUID`, `Case UUID`, `Expected revision`, `Action value`, `Agent Run UUID`, and `CaseBrief UUID`; `Outcomes` renders raw JSON `<pre>` lifecycle trails; `Admin` stacks 3 long sections with 18-line raw JSON editors and collapsed JSON textareas on `P2 Monitoring`.
3. **Missing charts & visual hierarchy:** Flat numeric tiles and monospace text tables across all screens, contrasting sharply with executive visual clarity on Ellucian Insights, Salesforce Advisor Console, and Blackboard Course Activity.
4. **Deferred P1 UX views (`P1-GAP-001`–`006`):** Backend APIs already exist (`GET /learners/{id}`, `/cases/{id}/follow-ups`, `/access-grants`, `/operations/summary`), yet dashboard KPI drill-downs, Learner 360 Profiles, interactive follow-up checklists, and People & Access UI remain unexposed or fragmented.

### 3. Proposed Step 4 Enterprise UX Direction (Requesting Sign-Off)
1. **Compact Enterprise Shell + Role-Adaptive 6+1 Navigation:** Remove connection chrome and `P1–P5` phase strings; route **Leadership** to Executive Overview, **Managers** to Overview / Batch Alerts / Team Workload, **Counsellors** directly to Priority Learner Cases & Case Workspace, and isolate technical internals (`Data Sources & Health`, `People & SSO Access`, `Support Policies`, `AI Governance & Agent Runs`, `Retention & Rollout Readiness`) strictly inside role-gated **Admin & Operations**.
2. **Wire Existing Backend APIs to Close `P1-GAP-001`–`006` Cleanly:** Clickable Overview KPIs -> filtered Batch Investigation view (`/cohorts/:id`) -> Learner 360 drawer/profile (`GET /learners/{id}`) -> zero-UUID Case Workspace with guided status buttons, interactive follow-up checklist, friendly playbook dropdown, visual 6-step Connected Support Story (replacing `<pre>` JSON dumps), and structured Admin forms + `People & Access` UI (`/access-grants`).
3. **Enterprise Teal Visual Identity & Lightweight SVG Charts:** Align palette with Set 01 `Customer_Experience.html` (`#0E3036` / `#09695E`), adding dependency-free SVG programme health bars, team workload bars, outcome conversion funnels, and learner engagement sparklines.
4. **Strict Engineering Preservation:** Zero backend rule changes, zero weakening of tenant/RBAC/scope/consent/idempotency/non-causal/rollout controls, zero live Gemini calls or external messaging activation.

### 4. Consolidated Gap Register & Customer Validation Queue
Preserved all `P1-GAP-001`–`007`, `AD-01`–`03`, `P2-GAP-001`–`008`, `P3-GAP-001`–`007`, `P4-GAP-001`–`005`, and `P5-GAP-001`–`004` entries plus the 7-item customer validation queue: separating UX enhancements (`P1-GAP-001`–`006`, Step 4) cleanly from external rollout dependencies (`P5-GAP-001`–`003`, `AD-02`, `P4-GAP-002`, etc.).

### Request for Step 3 Approval
Please confirm whether we may proceed to **Stage B** under this UX direction:
- **Step 4:** Implement approved UI/UX simplification & role views on top of P5 baseline `749067f` (with full lint/build, `321` regression tests, browser screenshots & fresh Repomix verification).
- **Step 5:** Prepare the connected realistic synthetic institution demonstration dataset (clearly labeled synthetic).
- **Step 6:** Produce the 5–7 minute customer-facing demonstration video for **BIA** and **Knoa Labs**.
```
