# CohortOps — Product Experience, Market Study & Commercial Readiness (Stages A & B Package)

- **Baseline Source Commit (Accepted P5):** `749067fad5e98875ff46cf80d404300c21ddc283` (Branch: `p5-outcomes-readiness-20261223`, untouched)
- **Approved Stage A Baseline:** `e20912d197510f71207657237bf3698cd6c3cb56` (Branch: `commercial-readiness-stage-a-20261225`)
- **Active Stage B Branch:** `commercial-readiness-stage-b-20261225` (Steps 4–6 complete — UI/UX transformation, BIA & Knoa showcase scenario, and customer demonstration video)
- **Accepted P5 Maintainer Disposition:** `P5 — PASS WITH ACCEPTED LIMITATIONS — FUNCTIONAL DEVELOPMENT ACCEPTED.` (`Production rollout — OPEN / NOT APPROVED`)
- **Target Commercial Prospects:** **BIA (Boston Institute of Analytics)** & **Knoa Labs**
- **Current Stage Status:** **STAGE A APPROVED; STAGE B (STEPS 4–6) COMPLETE & VERIFIED FOR SUBMISSION REVIEW**

---

## Governance & Preservation Boundaries

1. **Zero P0–P5 engineering contract weakening:** Backend RBAC, tenant isolation, approval gates, consent guardrails, fail-closed external messaging/live Gemini defaults, immutable ledgers, and read-only Academic CRM ingestion remain preserved (`321 passed in 4.86s` on fresh DB at `f1b8c3d7e200 (head)`).
2. **Synthetic customer data clarity:** All Step 5 showcase records use `BIA & Knoa Labs Showcase [SYNTHETIC DEMO]` (`@cohortops.example`) without altering `CohortOps Demonstration Institution` or real institutional data.
3. **No unverified claims:** Causal outcome claims remain strictly excluded, and external pilot/production dependencies remain tracked openly in [`04_CONSOLIDATED_PRODUCT_GAP_REGISTER.md`](./04_CONSOLIDATED_PRODUCT_GAP_REGISTER.md).

---

## Stage B Deliverable Index (Steps 4–6)

| Document / Artifact | Steps Covered | Contents Summary |
|---|---|---|
| [`screenshots/STEP4_VISUAL_EVIDENCE.md`](./screenshots/STEP4_VISUAL_EVIDENCE.md) | **Step 4 (`UI-01`–`UI-09`)** | Master visual & architectural matrix (`before/` -> public `references/` -> live Chrome `after/` across all `6+1` screens, `5` Role Lenses, `5` Admin sub-tabs, `390×844` mobile & `evidence/UI-01..09.md`). |
| [`STEP5_CUSTOMER_DEMO_SCENARIO.md`](./STEP5_CUSTOMER_DEMO_SCENARIO.md) | **Step 5 (`BIA & Knoa`)** | Reproducible idempotent showcase guide (`22` synthetic learners, `3` signals, `7` cases, `CaseBrief`, draft proposal, `1` ambiguous delivery, `20` verified outcomes, `42% -> 64% -> 94%` trail) + `7` live showcase captures (`screenshots/showcase/`). |
| [`demo/seed_bia_knoa_showcase.py`](./demo/seed_bia_knoa_showcase.py) | **Step 5 Seeder** | Idempotent PostgreSQL showcase script strictly scoped to `b41cac3a-4379-501b-89e7-4a12b101511a`. |
| [`STEP6_CUSTOMER_DEMO_AND_SUBMISSION.md`](./STEP6_CUSTOMER_DEMO_AND_SUBMISSION.md) | **Step 6 Package** | Customer presentation guide, full time-coded video narration (`0:00–5:53`), final verification results, gap register disposition, and draft Stage B maintainer submission comment. |
| [`demo/CohortOps-Product-Demonstration-20261226.mp4`](./demo/CohortOps-Product-Demonstration-20261226.mp4) | **Step 6 Video** | Narrated `1920×1080` (`24fps`, `352.62s` / `5m 53s`, `66 MB`, SHA-256 `cba5d1b1...`) customer demonstration tailored to BIA & Knoa Labs. |
| `STAGE_B_SOURCE_COVERAGE_MANIFEST.md` *(attached externally)* | **Stage B Bundle** | Commit-pinned Repomix file-count reconciliation, SHA-256 checksum, and explicit exclusion manifest. |

## Stage A Deliverable Index (Steps 1–3, Approved Baseline)

| Document | Steps Covered | Contents Summary |
|---|---|---|
| [`01_MARKET_STUDY_AND_COMPETITOR_REFERENCE.md`](./01_MARKET_STUDY_AND_COMPETITOR_REFERENCE.md) | **Step 1 (§2)** | Comparative study across `6` platforms with verified canonical URLs, `13` inspected visual references ([`references/`](./references/)), separate unavailable-captures limitation register (`Jisc` / live customer portals), verified profiles for **BIA** & **Knoa Labs**, 5-role Business-Question Matrix, read-only Academic CRM Integration Concept, and non-causal Pilot KPI Matrix. **Status:** *Complete with documented limitations — suitable for maintainer review.* |
| [`COMPETITOR_EVIDENCE_REGISTER.md`](./COMPETITOR_EVIDENCE_REGISTER.md) | **Step 1 (§2 Register)** | Complete 10-field per-platform comparison dossiers across all `6` competitors, verified inspected vs unavailable visual evidence tables, explicit evidence taxonomy (`Verified Fact` vs `Observed Visual` vs `Vendor Claim` vs `Analysis` vs `Recommendation`), and 8-stage mapping. |
| [`02_EXISTING_PRODUCT_UX_AUDIT.md`](./02_EXISTING_PRODUCT_UX_AUDIT.md) | **Step 2** | Full visual + code audit of CohortOps (`App.tsx`, `P1Workspace.tsx`–`P5GovernanceAndReadiness.tsx`, `P1Workspace.css`, and all P2/P3/P4/P5 live Chrome screenshots including Monitoring, Operations, Cases, Capacity, Outcomes, Agent Runs & Admin) against Set 01 `Product_Bible.md` & `Customer_Experience.html`. |
| [`03_PROPOSED_ENTERPRISE_EXPERIENCE.md`](./03_PROPOSED_ENTERPRISE_EXPERIENCE.md) | **Step 3** | Simplified 8-stage business journey, 6+1 role-based navigation, business terminology guide, concrete visual layout wireframes (Leadership Overview, Batch Investigation, Counsellor Case Workspace, Learner 360, Outcomes Funnel, Admin Console), Set 01 `#0E3036`/`#09695E` visual system, and guardrail preservation rules. |
| [`04_CONSOLIDATED_PRODUCT_GAP_REGISTER.md`](./04_CONSOLIDATED_PRODUCT_GAP_REGISTER.md) | **Step 3** | Unified P1–P5 Consolidated Gap Register (`P1-GAP-001`–`007`, `AD-01`–`03`, `P2-GAP-001`–`008`, `P3-GAP-001`–`007`, `P4-GAP-001`–`005`, `P5-GAP-001`–`004`), separation of Step 4 UI remediation vs external rollout dependencies, and the 7-item Customer Validation Queue. |
| [`STEP3_MAINTAINER_REVIEW_SUBMISSION.md`](./STEP3_MAINTAINER_REVIEW_SUBMISSION.md) | **Step 3 Review Gate** | Draft submission package prepared for maintainer review and sign-off before beginning Step 4 UI/UX code changes (not yet externally published; maintainer acceptance pending). |
| [`references/`](./references/) | **Step 1 Visuals** | `13` visually inspected public product/documentation UI references (`8` original Chrome/docs captures across Salesforce, EAB/UAlbany, Ellucian, Anthology/Encoura Reach, and Blackboard Ultra + `5` newly retrieved HTTP `200` public captures from Blackboard Illuminate & Civitas Learning; Jisc & live customer SSO tenants remain unavailable and documented separately). |
