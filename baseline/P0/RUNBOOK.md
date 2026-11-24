# Reproduce P0

Use synthetic inputs. From source/, create a Python 3.11+ virtual environment and install backend/requirements.txt. Activate it and run:

```bash
python -m pytest backend/tests -q
LLM_ENABLED=false python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

In source/frontend run npm ci, npm run build, npm run lint, then npm run dev. Open the printed local URL. Verify GET /health and use POST /api/workflows/run with the cases below. The submitted Docker Compose definition is another option on a Docker host.

| Case | attendance_rate | missed_submissions | engagement_status | days_since_last_activity | unresolved_support_tickets | Expected action |
|---|---:|---:|---|---:|---:|---|
| P0-NORMAL | 95 | 0 | active | 2 | 0 | NORMAL_FOLLOWUP |
| P0-PRIORITY | 68 | 3 | inactive | 18 | 2 | PRIORITY_OUTREACH |
| P0-INCOMPLETE | null | 0 | active | 2 | 0 | REQUEST_MORE_INFO |

Use the first column as case_id. For P0-PRIORITY assert score 100 and HIGH_SUPPORT_NEED routing. Fetch GET /api/audit/{audit_reference} from a completed result and match its workflow ID and recommendation. Capture API output and the matching browser view. Use a provider-approved synthetic case if validating Gemini separately. Record fallback and model-error behavior with the same deterministic recommendation.

Record runtime versions, commands, exit codes and artifact paths. Close runtime verification only with passing evidence. If dependencies cannot be installed, keep source packaging complete and mark runtime closure blocked.
