# Step 5 — Customer Demonstration Scenario (`BIA & Knoa Labs Showcase [SYNTHETIC DEMO]`)

- **Scenario Purpose:** Provide a realistic, connected synthetic academic operations demonstration tailored to **BIA (Boston Institute of Analytics)** and **Knoa Labs** across CohortOps' complete operational lifecycle — without altering or mixing into `CohortOps Demonstration Institution` or using live customer data.
- **Reproducible Seeder:** [`docs/commercial-readiness/demo/seed_bia_knoa_showcase.py`](./demo/seed_bia_knoa_showcase.py) *(idempotent PostgreSQL showcase initializer scoped strictly to UUID `b41cac3a-4379-501b-89e7-4a12b101511a`; preserves `CohortOps Demonstration Institution` and all immutable P0–P5 ledgers untouched).*
- **Synthetic Data Safeguard:** All learners (`bia-synth-*@cohortops.example`, `knoa-synth-*@cohortops.example`), staff profiles (`Aarav Mehta · Senior Advisor [SYNTHETIC]`, `Priya Nair · Technical Mentor [SYNTHETIC]`), connectors, and metrics in this institution are **explicitly synthetic** (`BIA & Knoa Labs Showcase [SYNTHETIC DEMO]` + persistent top-bar `Synthetic Demo Data` indicator). Zero live Gemini calls and zero live external outreach sends occur.

---

## 1. Prospective Customer Fit Across Two Realistic Synthetic Programmes

| Programme & Cohort *(Synthetic)* | Target Prospect Profile | Synced Data Source *(Read-Only)* | Operational Concern Addressed |
|---|---|---|---|
| **BIA Data Science & GenAI Diploma** (`BIA Mumbai & Live-Online · Batch 14`) | Multi-campus classroom + live-online institute managing high batch velocity across weekly sessions & DoubtBuster refreshers | `BIA Academic CRM & Attendance Feed` (`CON-B7BAABA0`, **Fresh** sync, watermark `bia-crm-b14-20261224`) | Lab attendance drop & delayed Week 4 capstone submissions (`14` synthetic learners: `12` verified coverage + `2` partial/incomplete coverage) |
| **Knoa Agentic AI & QA Track** (`Knoa Calicut Tech Cohort 04`) | High-intensity technical cohort balancing Playwright/CI labs, Git checkpoints, and mentor follow-ups | `Knoa LMS Lab & Assessment Sync` (`CON-96F3766C`, **Stale** sync: `Upstream Partial Window Timeout`, watermark `knoa-lms-c04-20261220`) | Agentic QA lab submission lag (`8` synthetic learners, **Partial Feed** quality warning) |

---

## 2. End-to-End 8-Stage Connected Customer Walkthrough & Verified Showcase Numbers

Every metric below was reconciled live against CohortOps' API responses (`28/28` HTTP `200`, `0` JS console errors) in Chrome:

| Journey Stage | Workspace Screen | Verified Showcase Demonstration Flow & Reconciled Numbers | Captured Proof |
|---|---|---|---|
| **1. Academic Signals & Integrity Check** | `Overview` (`All permitted programmes`) | Displays `22` Active Learners in Scope, `6` Open Support Cases, `4` Open Follow-Up Tasks, and `3` Active Batch Alerts (`11 learner(s) needing review`). Surfaces the amber **Data Coverage Notice** warning that 1 of 3 concern groups (`Knoa`) relies on a partial feed before leaders assume disengagement. | [`step5-01-overview-bia-knoa.png`](./screenshots/showcase/step5-01-overview-bia-knoa.png) |
| **2. Batch Triage & Caution Flagging** | `Batch Alerts` (`All permitted programmes`) | Separates `Verified Data (2)` from `Partial / Incomplete (1)`. Inspecting **`Lab attendance & capstone velocity drop`** (`FND-5F5EE857`) shows `8` affected learners (`4` in active support, `4` needing assignment review, including resolved prior case `LRN-A0336AC5` surfaced cleanly with `Plan Support →`). Selecting **`Agentic QA lab submission lag`** triggers the amber **Data Completeness Caution** banner (`Visible Affected: 5`, `2` in support, `3` needing review). | [`step5-02-batch-alerts.png`](./screenshots/showcase/step5-02-batch-alerts.png) |
| **3. Learner 360 Evidence View** | `Learner Directory` → `Learner 360` (`LRN-68065059`) | Shows Enrolment `ENR-B115154D` (`BIA Data Science & GenAI Diploma`), **Synthetic Outreach Consent (`Granted · bia-synth-01@cohortops.example`)**, Surfaced Signal (`Consecutive lab absences before capstone week` · `Verified Data`), Case `CASE-8FB5628B` (`In Progress`), `3` Activity Events across `4 Dec`, `15 Dec`, and `24 Dec`, and direct **`Open Case Workspace →`** routing. | [`step5-03-learner-360.png`](./screenshots/showcase/step5-03-learner-360.png) |
| **4. Grounded Brief & Counsellor Actions** | `Learner Cases` (`CASE-8FB5628B`) | Resolves human names cleanly (`BIA Campus & Online Success Team`, `Aarav Mehta · Senior Advisor [SYNTHETIC]`). Shows immutable **`Counsellor Case Brief` (`BRF-009CF5B8`, `AI-Assisted · Verified`)** summarizing attendance recovery (`42.0% -> 64.0%`) with `3` verified citation chips (`Learning Event Revision · Rev 1 / 2 / 3`), **`Follow-Up Tasks (2)`** (`1` Completed, `1` Open due `28 Dec 2026`), Consent Guardrail, `Missed Milestone Check-In` Playbook, `CMD-8BABC33F` (`Completed`), and chronological audit timeline. | [`step5-04-learner-case-brief.png`](./screenshots/showcase/step5-04-learner-case-brief.png) |
| **5. Caseload Balance & Human Approval Gate** | `Team Workload` (`BIA` & `Knoa`) | Under **BIA**: `4` Open Support Cases, `2` Overdue Follow-Ups, `0` Pending Delivery Confirmation, **`Approved Outreach Policy: Published & Active`**, load bar for `BIA Campus & Online Success Team`, `Aarav Mehta` (`3 active`), `Reassignment & Escalation Candidates (3)`, pending human sign-off **`Proposal PROP-D78C903B` (`Awaiting Approval`)**, and executed **`Command CMD-8BABC33F` (`Confirmed: 4`)**. Switching to **Knoa** demonstrates **`Pending Delivery Confirmation: 1`** (`webhook_delivery_ack_timeout` reconciliation queue). | [`step5-05-team-workload-bia.png`](./screenshots/showcase/step5-05-team-workload-bia.png) |
| **6. Observed Outcomes & Lifecycle Trail** | `Outcomes & Impact` (`All permitted programmes`) | Reports `20` Verified-Coverage Learners, `14` Confirmed Outreach Contacts (**`70.0%` reach rate**, `22` attempted), `11` Responses Recorded, and `9` Observed Re-Engagements (**`45.0%` observed rate, strictly non-causal**). Independently excludes `2` inadequate-coverage rows (`Partial` + `Incomplete`) and holds `1` ambiguous delivery (`INT-AECBED5A` / `CASE-A461E8DE`). Compares **`BIA` (`75.0%` reach / `50.0%` re-engaged) vs `Knoa` (`62.5%` / `37.5%`)**, displays closed Window Review (`REV-268EB3A0`), and expands **`Connected Support Lifecycle`** for `ENR-B115154D` (`42% -> 64% -> 94%`, missed submissions `3 -> 1 -> 0`). | [`step5-06-outcomes-trail.png`](./screenshots/showcase/step5-06-outcomes-trail.png) |
| **7. Restricted AI & Data Governance** | `Admin & Operations` | `AI Governance & Traces` displays the `3` validated mocked executions (`RUN-493EDE8D` Cohort Investigation, `RUN-22043FB1` Case Preparation, `RUN-268EB3A0` Outcome Review) cleanly gated from non-operator views; `Data Sources & Health` separates healthy `BIA` feed vs stale `Knoa` sync diagnostics. | [`step5-07-ai-traces.png`](./screenshots/showcase/step5-07-ai-traces.png) |

---

## 3. Running or Resetting the Showcase Seeder Safely

```bash
docker compose -f docker-compose.yml -f docker-compose.keycloak.yml exec -T backend python - \
  < docs/commercial-readiness/demo/seed_bia_knoa_showcase.py
```

- Running the script when the showcase already exists reconciles grants, configuration hashes, and showcase alignment idempotently without modifying immutable `case_briefs` / `finding_revisions` / `agent_run_results` audit records or affecting `CohortOps Demonstration Institution`.
