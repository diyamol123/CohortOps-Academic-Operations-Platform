# Isolated ADK vs LangGraph prototype

This synthetic deterministic workflow compares orchestration overhead and output equivalence. It is not imported by production code and does not use learner data.

## Safety boundaries

- No LLM agent, API key, provider call, external service call or production database write.
- Synthetic institution/program/case/event identifiers only.
- Both frameworks run the same three stages: validate identifiers/revision/evidence, prepare a deterministic evidence summary, emit an audit trace.
- Does not implement automatic P3 triggers, case actions, or production AgentRun execution.
- Do not add these packages to `backend/requirements.txt`.

## Run on the developer Mac (Python 3.11+)

```bash
python3 -m venv .venv-p3-runtime-compare
source .venv-p3-runtime-compare/bin/activate
python -m pip install --upgrade pip
python -m pip install -r backend/prototypes/adk_langgraph_comparison/requirements.txt
python backend/prototypes/adk_langgraph_comparison/compare.py
```

The script warms up both frameworks, executes 30 identical fixtures, checks output equivalence on every iteration, and prints median/p95/mean timings. Save the complete output in `docs/phase-evidence/P3/ADK_LANGGRAPH_EXECUTION_RESULTS.txt`. A benchmark result must not be claimed until this script runs successfully in the target environment.

## Interpretation

This is a small local function-node microbenchmark. It does not compare model quality, provider latency, production throughput, concurrency, durable persistence, or end-to-end authorization. P3 production AgentRun and CaseBrief behavior remains unchanged.
