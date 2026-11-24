# AA004 Phase 0 · Extracted architecture baseline

## Execution path

React/Vite (frontend/src/App.tsx) submits a student scenario to POST /api/workflows/run. The FastAPI entry point (backend/main.py) validates StudentCaseInput and calls workflow_service.py. In development, Vite proxies API and health requests to port 8000. The Docker frontend uses Nginx.

The LangGraph graph (backend/app/graphs/student_support_graph.py) runs intake, attendance, engagement, support load and decision in sequence. Shared typed workflow context lives in backend/app/models/schemas.py. After the decision, a conditional branch records the route. The explanation step optionally uses Gemini through llm_service.py. The audit step records the final context, retrievable through GET /api/audit/{audit_reference}. Audit records live in process memory.

## Reuse decisions

| Source | Reuse in the enterprise build | Adaptation |
|---|---|---|
| backend/app/agents/ | Attendance, engagement, support-load evaluation and recommendation behavior | Port to deterministic domain services. Version thresholds by program and validate them with institutional policy. |
| backend/app/models/schemas.py | Baseline signal, rule, evidence and recommendation shapes | Add enrollment scope, source identity, freshness and versioned policy references. |
| backend/tests/ | Normal follow-up, priority outreach, incomplete data, routing and explanation regression cases | Preserve expected behavior while adapting inputs. Add scope, persistence and replay coverage in the relevant build phases. |
| backend/app/graphs/student_support_graph.py | Reference for sequencing, routing and traceability | Connect the enterprise workflow to durable events and cases. Keep the deterministic sequence available when AI is disabled. |
| backend/app/services/llm_service.py | Optional provider call and deterministic fallback pattern | Put provider configuration under administrator control. Add validated evidence links and program-scoped permissions for backend investigations. |
| backend/app/services/audit_service.py | Audit lookup and trace shape | Implement durable, access-controlled audit and correlation across background jobs. |
| frontend/src/ | Reference scenario and result fields | Redesign around Operations Dashboard, dedicated drill-down pages, Counselor Workspace and Admin & Integrations. |

This baseline runs individual prioritization scenarios. Cohort ingestion, institution-scoped access, durable case ownership, interventions and outcomes belong to the enterprise product.
