# P3 Source Coverage Manifest

**Phase:** P3 — Deliver backend findings and case briefs
**Repository:** `FDE-Projects-Infocreon/CohortOps-Academic-Operations-Learner-Success-Platform`
**Branch:** `p3-findings-case-briefs-20261216`
**Reviewed / Tested P3 Commit:** `c3bc218bd6dd98f23fdeb9de510f8e0e09577adc`
**Prior Closed P2 Baseline Commit:** `26bde5a4e1f3706f5ad3a77f15aa99d77c22d7b2`
**Repomix Bundle Filename:** `CohortOps-P3-Final-Source-20261222.xml`
**Repomix Version:** `1.19.0`
**Repomix Byte Size / Metrics:** `1,709,164` bytes (`239` files, `376,096` tokens, `1,708,384` characters)
**Repomix SHA-256:** `cea8f671f2d73764556c7afc188daaeab8dcc4251b90ccab96d9b877fccfca8c`
**Checksum Sidecar:** `CohortOps-P3-Final-Source-20261222.sha256.txt`

---

## 1. Coverage Reconciliation Summary

| Metric | Count | Verification Source |
|---|---:|---|
| Git-tracked files at commit `c3bc218bd6dd98f23fdeb9de510f8e0e09577adc` | **266** | `git ls-files` |
| Files packed into `CohortOps-P3-Final-Source-20261222.xml` | **239** | `<file path="...">` entries in XML |
| Explicitly excluded Git-tracked files | **27** | `git ls-files` set difference vs. XML `<file path>` |
| Untracked workspace files leaked into XML | **0** | `packed - tracked` set difference |
| **Reconciliation Check (`239 + 27 = 266`)** | **266** | **Exact match** |

---

## 2. Packed Coverage by Top-Level Directory (`239` Files)

| Directory / Scope | Git-Tracked | Packed in XML | Excluded Tracked | Notes |
|---|---:|---:|---:|---|
| `<repo-root>` | 7 | 5 | 2 | Packed: `.env.example`, `.gitignore`, `README.md`, `docker-compose.keycloak.yml`, `docker-compose.yml` |
| `backend/` | 137 | 137 | 0 | 100% of tracked backend source, Alembic migrations (`f7c2a91d6e40`), ADK comparison prototype, and tests packed |
| `baseline/` | 46 | 40 | 6 | Excludes binary baseline archives, historical P0 XML, and P0 screenshots |
| `docs/` | 49 | 32 | 17 | Excludes P2 and P3 PNG screenshots; all Markdown specs and P3 verification logs packed |
| `frontend/` | 27 | 25 | 2 | Excludes binary asset `hero.png` and `package-lock.json` |
| **Total** | **266** | **239** | **27** | **`239 + 27 = 266`** |

---

## 3. Explicitly Excluded Git-Tracked Files (`27` Files Across `7` Categories)

> **Explicit Exclusion Statement:** None of the `27` excluded Git-tracked files listed below are included in `CohortOps-P3-Final-Source-20261222.xml`. Likewise, untracked local environment files (`.env`, `.env.keycloak`), virtual environments (`.venv/`, `.venv-p1-baseline/`), Compose/Keycloak backups, historical P2/root Repomix XML bundles (`CohortOps-P2-*.xml`, `repomix-output.xml`), and external Set 04/submission files are excluded from the XML.

### Category A — P3 UI Verification Screenshots (`14` PNG files)
1. `docs/phase-evidence/P3/screenshots/p3-admin-ai-configuration.png`
2. `docs/phase-evidence/P3/screenshots/p3-admin-rollback-validation.png`
3. `docs/phase-evidence/P3/screenshots/p3-admin-wf-1-create.png`
4. `docs/phase-evidence/P3/screenshots/p3-admin-wf-2-edit.png`
5. `docs/phase-evidence/P3/screenshots/p3-admin-wf-3-test.png`
6. `docs/phase-evidence/P3/screenshots/p3-admin-wf-4-approve.png`
7. `docs/phase-evidence/P3/screenshots/p3-admin-wf-5-publish.png`
8. `docs/phase-evidence/P3/screenshots/p3-admin-wf-6-revoke.png`
9. `docs/phase-evidence/P3/screenshots/p3-admin-wf-7-rollback.png`
10. `docs/phase-evidence/P3/screenshots/p3-admin-wf-8-rollback-guardrail.png`
11. `docs/phase-evidence/P3/screenshots/p3-agent-runs-traces.png`
12. `docs/phase-evidence/P3/screenshots/p3-cases-inspect-brief.png`
13. `docs/phase-evidence/P3/screenshots/p3-findings-drilldown.png`
14. `docs/phase-evidence/P3/screenshots/p3-operations-findings.png`

### Category B — P0 & P2 Baseline / Prior-Phase Screenshots (`6` PNG files)
15. `baseline/P0/evidence/P0-INCOMPLETE-screenshot.png`
16. `baseline/P0/evidence/P0-NORMAL-screenshot.png`
17. `baseline/P0/evidence/P0-PRIORITY-screenshot.png`
18. `docs/phase-evidence/P2/screenshots/Screenshot 2026-12-15 at 17.41.25.png`
19. `docs/phase-evidence/P2/screenshots/Screenshot 2026-12-15 at 17.41.31.png`
20. `docs/phase-evidence/P2/screenshots/Screenshot 2026-12-15 at 17.41.51.png`

### Category C — Frontend Binary Image Asset (`1` PNG file)
21. `frontend/src/assets/hero.png`

### Category D — Prior-Phase Repomix XML Bundles (`2` XML files)
22. `CohortOps-P2-Policy-Integration-Final-Reviewed-Source.xml`
23. `baseline/P0/P0_Fresh_Repomix.xml`

### Category E — Baseline Feeder ZIP Archives (`2` ZIP files)
24. `baseline/P0/AA004_Phase_0_Extracted_Baseline_v1.0.zip`
25. `baseline/P1/P1_Feeder_Documents.zip`

### Category F — Pre-P1 Compose Backup File (`1` file)
26. `docker-compose.yml.pre-p1-database`

### Category G — Frontend Lockfile (`1` file, Repomix default lockfile ignore)
27. `frontend/package-lock.json`

---

## 4. Repomix Exclusion Patterns Recorded in XML Header

Per the `<notes>` metadata inside `CohortOps-P3-Final-Source-20261222.xml`, generation applied `.gitignore`, Repomix default ignore/binary rules, and the explicit exclude list:

```text
.git, .venv*, .pytest_cache, **/__pycache__, **/*.pyc, frontend/node_modules, frontend/dist,
.env, .env.keycloak, .env.local, .env.*.local, *.sqlite, **/*.sqlite, *.sqlite3, **/*.sqlite3,
*.db, **/*.db, *.bak*, **/*.bak*, *.before-*, **/*.before-*, *.backup, **/*.backup, *.pre-*,
**/*.pre-*, *.tar.gz, **/*.tar.gz, repomix-output.xml, CohortOps-P2-*.xml, CohortOps-P3-*.xml,
CohortOps-P3-*.sha256.txt, baseline/P0/P0_Fresh_Repomix.xml, baseline/P0/*.zip, baseline/P1/*.zip,
docs/phase-evidence/P2/screenshots/**, docs/phase-evidence/P3/screenshots/**
```

---

## 5. Companion Submission Artifacts

1. `CohortOps-P3-Final-Source-20261222.xml` — Final P3 Repomix bundle matching tested commit `c3bc218bd6dd98f23fdeb9de510f8e0e09577adc`
2. `CohortOps-P3-Final-Source-20261222.sha256.txt` — SHA-256 sidecar (`cea8f671f2d73764556c7afc188daaeab8dcc4251b90ccab96d9b877fccfca8c`)
3. `AA004_FDE_Set_04_Validation_v1.0_P3_only_merged.zip` — Reconciled Set 04 archive referencing `cea8f671f2d73764556c7afc188daaeab8dcc4251b90ccab96d9b877fccfca8c`
4. `P3_SOURCE_COVERAGE_MANIFEST.md` — This manifest
