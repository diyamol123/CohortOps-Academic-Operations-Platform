# P3 Runtime Decision Record: Google ADK vs LangGraph

**Reviewed:** 2026-12-21
**P3 branch:** `p3-findings-case-briefs-20261216`
**P3 base commit:** `26bde5a4e1f3706f5ad3a77f15aa99d77c22d7b2`

## Decision

Retain LangGraph as the existing orchestration framework for this phase.
Do not introduce Google ADK into the production P3 AgentRun/CaseBrief path.

The isolated deterministic benchmark completed successfully. Both
implementations produced equivalent outputs. LangGraph had lower measured
execution times in this local synthetic comparison.

This is a phase-scoped engineering decision, not proof of production
throughput, provider performance, or end-to-end authorization.

## Repository evidence

- `backend/requirements.txt` pins `langgraph==1.2.20`.
- `backend/app/graphs/student_support_graph.py` defines the AA004 conditional
  graph with `StateGraph`, `START`, and `END`.
- `backend/app/services/workflow_service.py` invokes the compiled AA004 graph.
- `backend/tests/test_workflow_service.py` verifies AA004 routing, trace, and
  audit behavior.
- P3 `enqueue_agent_run` and `prepare_case_brief` are application services.
- CaseBrief generation records `provider_executed: false`.
- Google ADK is not a production backend dependency.

## Isolated benchmark

Location: `backend/prototypes/adk_langgraph_comparison/`

Environment:
- Python 3.11
- Google ADK 2.17.1
- LangGraph 1.2.20
- 1 warm-up and 30 measured iterations per implementation

Results:
- Output equivalence: PASS
- Provider calls: 0
- External network calls during benchmark: 0
- Production database writes: 0

| Measure | LangGraph | Google ADK |
|---|---:|---:|
| Median | 0.357 ms | 1.748 ms |
| p95 | 0.497 ms | 2.145 ms |
| Mean | 0.378 ms | 1.788 ms |

ADK median execution time was approximately 4.9 times LangGraph in this run.

## Interpretation and limitations

This is a local deterministic orchestration microbenchmark only. It does not
measure model quality, provider latency, production throughput, concurrency,
durable persistence, or end-to-end authorization. It does not establish that
either framework is integrated into the P3 AgentRun execution path.

The benchmark supports retaining the existing LangGraph choice for this
phase. It does not establish a universal framework performance ranking.

## Guardrails

- Keep prototype dependencies out of production requirements.
- Use synthetic identifiers only in the comparison.
- No live learner data, credentials, provider calls, or production writes.
- Do not claim that AA004 LangGraph tests prove P3 AgentRun runtime execution.
- Do not introduce autonomous learner outreach or case actions.
- Keep provider execution disabled until explicit approval and operational
  controls are available.

## Status

**Executed / output equivalence passed / LangGraph retained for this phase.**

This record is not provider approval, production runtime adoption, or
independent maintainer acceptance.
