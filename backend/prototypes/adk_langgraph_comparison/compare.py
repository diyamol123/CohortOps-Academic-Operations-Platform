"""Isolated deterministic ADK-vs-LangGraph comparison; no model/provider calls.

Run only in the prototype virtual environment. This module is not imported by
production application code and intentionally uses synthetic fixture data.
"""
from __future__ import annotations

import asyncio
import json
import statistics
import time
from typing import TypedDict

from google.adk.apps import App
from google.adk.runners import InMemoryRunner
from google.adk.workflow import START, Workflow
from google.genai import types
from langgraph.graph import END, START as LG_START, StateGraph

APP_NAME = "cohortops_p3_runtime_comparison"
USER_ID = "synthetic-reviewer"
ITERATIONS = 30
FIXTURE = {
    "institution_id": "institution-demo",
    "program_id": "program-demo",
    "case_id": "case-demo-001",
    "case_revision": 3,
    "trigger_event_id": "event-demo-003",
    "evidence_ids": ["event-demo-001", "event-demo-002", "event-demo-003"],
}


def _validate_and_trace(payload: dict) -> dict:
    required = ("institution_id", "program_id", "case_id", "case_revision", "trigger_event_id", "evidence_ids")
    if any(key not in payload for key in required):
        raise ValueError("Required fixture field missing")
    for key in ("institution_id", "program_id", "case_id", "trigger_event_id"):
        if not isinstance(payload[key], str) or not payload[key]:
            raise ValueError("Scope and trigger identifiers must be non-empty strings")
    revision = payload["case_revision"]
    if isinstance(revision, bool) or not isinstance(revision, int) or revision < 1:
        raise ValueError("case_revision must be a positive integer")
    evidence = payload["evidence_ids"]
    if not isinstance(evidence, list) or not evidence or not all(isinstance(item, str) and item for item in evidence):
        raise ValueError("evidence_ids must be a non-empty list of identifiers")
    return {**payload, "node_trace": ["validate_scope_and_revision"]}


def _prepare_deterministic_summary(payload: dict) -> dict:
    if payload["trigger_event_id"] not in payload["evidence_ids"]:
        raise ValueError("Trigger event must be present in the evidence set")
    return {
        "institution_id": payload["institution_id"],
        "program_id": payload["program_id"],
        "case_id": payload["case_id"],
        "case_revision": payload["case_revision"],
        "trigger_event_id": payload["trigger_event_id"],
        "evidence_count": len(payload["evidence_ids"]),
        "generation_mode": "deterministic_prototype",
        "provider_executed": False,
        "node_trace": [*payload["node_trace"], "prepare_evidence_summary"],
    }


def _audit_result(payload: dict) -> str:
    return json.dumps({**payload, "node_trace": [*payload["node_trace"], "emit_audit_result"]}, sort_keys=True, separators=(",", ":"))


class GraphState(TypedDict):
    payload: dict
    output: str


def _langgraph_validate(state: GraphState) -> dict:
    return {"payload": _validate_and_trace(state["payload"])}


def _langgraph_prepare(state: GraphState) -> dict:
    return {"payload": _prepare_deterministic_summary(state["payload"])}


def _langgraph_audit(state: GraphState) -> dict:
    return {"output": _audit_result(state["payload"])}


def build_langgraph():
    graph = StateGraph(GraphState)
    graph.add_node("validate", _langgraph_validate)
    graph.add_node("prepare", _langgraph_prepare)
    graph.add_node("audit", _langgraph_audit)
    graph.add_edge(LG_START, "validate")
    graph.add_edge("validate", "prepare")
    graph.add_edge("prepare", "audit")
    graph.add_edge("audit", END)
    return graph.compile()


def _adk_validate(node_input: str) -> str:
    return json.dumps(_validate_and_trace(json.loads(node_input)), sort_keys=True)


def _adk_prepare(node_input: str) -> str:
    return json.dumps(_prepare_deterministic_summary(json.loads(node_input)), sort_keys=True)


def _adk_audit(node_input: str) -> str:
    return _audit_result(json.loads(node_input))


def build_adk_workflow():
    return Workflow(name="cohortops_p3_deterministic_comparison", edges=[(START, _adk_validate, _adk_prepare, _adk_audit)])


async def run_adk_once(runner: InMemoryRunner, session_id: str, fixture: dict) -> str:
    final_output = None
    async for event in runner.run_async(
        user_id=USER_ID,
        session_id=session_id,
        new_message=types.Content(role="user", parts=[types.Part.from_text(text=json.dumps(fixture, sort_keys=True))]),
    ):
        if event.output is not None:
            final_output = event.output
    if not isinstance(final_output, str) or not final_output:
        raise RuntimeError("ADK workflow did not emit a final string output")
    return final_output


def percentile(values: list[float], percent: float) -> float:
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, round((percent / 100) * (len(ordered) - 1))))
    return ordered[index]


async def main() -> None:
    langgraph = build_langgraph()
    runner = InMemoryRunner(app=App(name=APP_NAME, root_agent=build_adk_workflow()))
    session = await runner.session_service.create_session(app_name=APP_NAME, user_id=USER_ID)
    lg_first = langgraph.invoke({"payload": FIXTURE, "output": ""})["output"]
    adk_first = await run_adk_once(runner, session.id, FIXTURE)
    if json.loads(lg_first) != json.loads(adk_first):
        raise AssertionError("ADK and LangGraph outputs are not equivalent")

    lg_times: list[float] = []
    adk_times: list[float] = []
    for _ in range(ITERATIONS):
        start = time.perf_counter()
        lg_result = langgraph.invoke({"payload": FIXTURE, "output": ""})["output"]
        lg_times.append((time.perf_counter() - start) * 1000)
        start = time.perf_counter()
        adk_result = await run_adk_once(runner, session.id, FIXTURE)
        adk_times.append((time.perf_counter() - start) * 1000)
        if json.loads(lg_result) != json.loads(adk_result):
            raise AssertionError("ADK and LangGraph outputs diverged during benchmark")

    print("P3 deterministic ADK vs LangGraph comparison")
    print(f"Iterations: {ITERATIONS}; warm-up: 1 each")
    print("Provider calls: 0; external network calls: 0; production database writes: 0")
    print("Output equivalence: PASS")
    for name, values in (("LangGraph", lg_times), ("ADK", adk_times)):
        print(f"{name}: median={statistics.median(values):.3f} ms; p95={percentile(values, 95):.3f} ms; mean={statistics.mean(values):.3f} ms")
    print("Microbenchmark only: local deterministic orchestration overhead, not production capacity or model quality.")
    await runner.close()


if __name__ == "__main__":
    asyncio.run(main())
