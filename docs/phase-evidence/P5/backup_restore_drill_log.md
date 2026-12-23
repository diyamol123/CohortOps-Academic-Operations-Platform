# CohortOps P5 — Timed PostgreSQL Backup & Restore Drill Log

- **Executed:** 2026-12-23 UTC inside `cohortops-academic-operations-learner-success-platform-db-1` (`postgres:16-alpine`)
- **Source Database:** `cohortops_p1` (Alembic head `f1b8c3d7e200`)
- **Target Isolated Temporary Database:** `cohortops_p5_restore_drill` (dropped immediately after parity check)
- **Provisional Engineering Target:** `restore_rto_seconds <= 60s` *(pending formal customer SLA/RTO/RPO approval)*

## Measured Execution

| Metric | Value |
|---|---|
| `pg_dump` custom archive (`-Fc`) duration | `0.33 s` |
| Backup archive size (`DUMP_BYTES`) | `4,464,694` bytes |
| `pg_restore` into isolated DB (`--no-owner`) duration | `0.54 s` |
| Restored Alembic head (`alembic_version`) | `f1b8c3d7e200` |
| Cleanup status | Temp dump removed (`/tmp/cohortops_p5_drill.dump`) and `cohortops_p5_restore_drill` dropped (`DROP DATABASE`) |

## Row Parity Verification (`Source` vs `Restored`)

| Table | Source Rows (`cohortops_p1`) | Restored Rows (`cohortops_p5_restore_drill`) | Status |
|---|---|---|---|
| `institutions` | `1,689` | `1,689` | Exact match |
| `programs` | `1,661` | `1,661` | Exact match |
| `cohorts` | `973` | `973` | Exact match |
| `support_cases` | `1,385` | `1,385` | Exact match |
| `case_events` | `1,527` | `1,527` | Exact match |
| `outcome_windows` | `10` | `10` | Exact match |
| `idp_group_mappings` | `12` | `12` | Exact match |
| `retention_policies` | `8` | `8` | Exact match |
| `operational_readiness_records` | `40` | `40` | Exact match |

## Outcome

- Restored isolated database matched source schema revision `f1b8c3d7e200` and 100% of checked entity and ledger counts within `0.54 s` against the current container dataset.
- Formal production rollout disposition remains **`open`** until the customer confirms formal production SLA, RTO/RPO, peak dataset sizing, and retention schedule targets.
