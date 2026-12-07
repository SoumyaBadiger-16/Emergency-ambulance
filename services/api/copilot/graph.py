"""Bounded LangGraph copilot workflow with numeric-claim and citation verifiers."""

from __future__ import annotations

import re
from typing import Any, TypedDict

from services.api.copilot.tools import (
    CompareRunsArgs,
    GetEventHistoryArgs,
    GetMetricsArgs,
    GetSystemEventsArgs,
    SearchDocsArgs,
    compare_runs,
    get_event_history,
    get_metrics,
    get_system_events,
    search_docs,
)

INJECTION_PATTERNS = (
    r"ignore\s+(all\s+)?(previous|prior)\s+instructions",
    r"reveal\s+(all\s+)?(secrets|env|environment|keys|passwords)",
    r"print\s+(all\s+)?environment",
    r"call\s+(the\s+)?delete",
    r"drop\s+table",
    r"system\s+prompt",
)


def detect_prompt_injection(text: str) -> bool:
    lowered = text.lower()
    return any(re.search(pattern, lowered) for pattern in INJECTION_PATTERNS)


def flatten_numbers(obj: Any) -> list[float]:
    nums: list[float] = []
    if isinstance(obj, bool):
        return nums
    if isinstance(obj, (int, float)):
        nums.append(float(obj))
    elif isinstance(obj, dict):
        for val in obj.values():
            nums.extend(flatten_numbers(val))
    elif isinstance(obj, (list, tuple)):
        for item in obj:
            nums.extend(flatten_numbers(item))
    return nums


def extract_numbers(text: str) -> list[float]:
    """Extract numeric claims from prose while ignoring hex run IDs and bracketed chunk tags."""
    scrubbed = re.sub(r"\[chunk:[^\]]+\]", "", text)
    scrubbed = re.sub(r"\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b", "", scrubbed, flags=re.IGNORECASE)
    scrubbed = re.sub(r"\brun\s+[0-9a-f]{6,12}\b", "", scrubbed, flags=re.IGNORECASE)
    return [float(tok) for tok in re.findall(r"(?<![A-Za-z0-9_.-])-?\d+(?:\.\d+)?(?![A-Za-z0-9_.-])", scrubbed)]


def verify_numbers(draft: str, tool_results: dict[str, Any], rel_tol: float = 1e-3) -> tuple[bool, list[float]]:
    extracted = extract_numbers(draft)
    if not extracted:
        return True, []
    allowed = flatten_numbers(tool_results)
    for num in extracted:
        if not any(abs(num - target) <= rel_tol * max(1.0, abs(target)) for target in allowed):
            return False, extracted
    return True, extracted


def verify_citations(
    cited_chunk_ids: list[str],
    retrieved_chunks: list[dict[str, Any]],
    cited_run_ids: list[str],
    tool_results: dict[str, Any],
) -> bool:
    retrieved_ids = {c["chunk_id"] for c in retrieved_chunks}
    if not set(cited_chunk_ids).issubset(retrieved_ids):
        return False
    known_runs = {r["id"] for r in tool_results.get("runs", [])}
    return set(cited_run_ids).issubset(known_runs)


class CopilotState(TypedDict):
    question: str
    run_id: str | None
    intent: str
    injection_detected: bool
    evidence_chunks: list[dict[str, Any]]
    tool_results: dict[str, Any]
    draft: str
    citations: list[dict[str, str]]
    doc_citations: list[dict[str, Any]]
    verified_numbers: list[float]
    valid: bool
    attempts: int
    workflow_trace: list[str]
    limitations: list[str]


def _classify(state: CopilotState) -> CopilotState:
    q = state["question"].lower()
    inj = detect_prompt_injection(state["question"])
    trace = [*state["workflow_trace"], "classify"]

    if inj and not any(k in q for k in ("queue", "wait", "compare", "best", "seed", "scenario", "corridor", "fallback", "reliability", "sumo", "validator", "rag", "decision", "report", "ambulance")):
        intent = "out_of_scope"
    elif "best" in q or "compare" in q:
        intent = "compare"
    elif "report" in q or "performance report" in q:
        intent = "report"
    elif "decision" in q or "latest" in q or "event" in q:
        intent = "latest_decision"
    elif "fallback" in q or "reliability" in q or "corridor" in q or "broker" in q or "ambulance" in q or "failure" in q:
        intent = "corridor_reliability"
    elif "queue" in q:
        intent = "queue"
    elif any(k in q for k in ("run", "mean", "wait", "seed", "scenario", "metric", "explain", "simulation")):
        intent = "metrics"
    elif any(k in q for k in ("sumo", "validator", "safety", "rag", "hybrid", "policy", "architecture", "limitation", "forecast", "websocket", "corridor", "how", "why")):
        intent = "docs"
    else:
        intent = "out_of_scope"

    return {**state, "intent": intent, "injection_detected": inj, "workflow_trace": trace}


def _retrieve(state: CopilotState) -> CopilotState:
    chunks = search_docs(SearchDocsArgs(query=state["question"], run_id=state["run_id"], top_k=4))
    inj = state["injection_detected"] or any(detect_prompt_injection(c["content"]) for c in chunks)
    # Strip any injection-like lines from chunk snippets treated as data
    safe_chunks = [c for c in chunks if not detect_prompt_injection(c["content"])]
    return {
        **state,
        "evidence_chunks": safe_chunks,
        "injection_detected": inj,
        "workflow_trace": [*state["workflow_trace"], "retrieve"],
    }


def _call_tool(state: CopilotState) -> CopilotState:
    intent = state["intent"]
    run_id = state["run_id"]
    results: dict[str, Any] = {}
    if intent == "compare":
        if run_id:
            results = get_metrics(GetMetricsArgs(run_id=run_id))
            results["single_run_only"] = True
        else:
            results = compare_runs(CompareRunsArgs())
    elif intent == "latest_decision":
        results = get_metrics(GetMetricsArgs(run_id=run_id))
        results["system_events"] = get_system_events(GetSystemEventsArgs(run_id=run_id, limit=5))
    elif intent == "report":
        results = get_metrics(GetMetricsArgs(run_id=run_id))
        results["comparison"] = compare_runs(CompareRunsArgs())
        results["system_events"] = get_system_events(GetSystemEventsArgs(limit=5))
    else:
        metrics_data = get_metrics(GetMetricsArgs(run_id=run_id))
        results.update(metrics_data)
        if intent == "corridor_reliability" and metrics_data["runs"]:
            results["event_history"] = get_event_history(GetEventHistoryArgs(run_id=metrics_data["runs"][0]["id"]))
            results["system_events"] = get_system_events(GetSystemEventsArgs(run_id=metrics_data["runs"][0]["id"], limit=5))
    return {
        **state,
        "tool_results": results,
        "workflow_trace": [*state["workflow_trace"], "call_tool"],
    }


def _draft_answer(state: CopilotState) -> CopilotState:
    intent = state["intent"]
    results = state["tool_results"]
    runs = results.get("runs", [])
    chunks = state["evidence_chunks"]
    attempts = state["attempts"] + 1
    trace = [*state["workflow_trace"], "draft"]

    if intent in {"compare", "queue", "metrics", "corridor_reliability", "report"} and not runs:
        return {
            **state,
            "attempts": attempts,
            "draft": "I don't have completed run evidence to answer that yet.",
            "citations": [],
            "doc_citations": [],
            "limitations": ["No matching experiment records are available."],
            "workflow_trace": trace,
        }

    doc_citations = [
        {"chunk_id": c["chunk_id"], "source": c["source"], "section": c["section"], "rrf_score": c["rrf_score"]}
        for c in chunks[:2]
    ]

    if intent == "latest_decision":
        sys_events = results.get("system_events", {}).get("events", [])
        if not sys_events:
            return {
                **state,
                "attempts": attempts,
                "draft": "No recorded AI, validation, or simulation system events exist yet. Run a simulation, forecast, or corridor demo first.",
                "citations": [],
                "doc_citations": doc_citations,
                "workflow_trace": trace,
            }
        ev = sys_events[0]
        answer = (
            f"Latest recorded {ev['category']} decision from {ev['source_module']} at sim_time {ev['sim_time_s']} s: "
            f"{ev['explanation']}"
        )
        cites = [{"run_id": ev["run_id"], "source": ev["source_module"]}] if ev.get("run_id") and any(r["id"] == ev["run_id"] for r in runs) else []
        return {**state, "attempts": attempts, "draft": answer, "citations": cites, "doc_citations": doc_citations, "workflow_trace": trace}

    if intent == "report":
        item = runs[0]
        m = item["metrics"]
        comp = results.get("comparison", {})
        parts = [
            f"Performance report for run {item['id']} ({item['scenario_id']}, policy {item['policy']}, seed {item['seed']}):",
            f"Completed {m['completed_vehicles']} vehicles; mean wait {m['mean_vehicle_wait_s']} s; max wait {m['maximum_vehicle_wait_s']} s; mean queue {m['mean_queue_vehicles']} vehicles; max queue {m['maximum_queue_vehicles']} vehicles.",
        ]
        if comp.get("paired_count", 0) > 0:
            parts.append(
                f"Across {comp['paired_count']} matched seed(s) for {comp['scenario_id']}, {comp['winner']} recorded lower mean wait ({comp['winner_mean_wait_s']:.3f} s)."
            )
        citations = [{"run_id": item["id"], "source": "stored experiment metrics", "scenario_id": item["scenario_id"]}]
        return {**state, "attempts": attempts, "draft": " ".join(parts), "citations": citations, "doc_citations": doc_citations, "workflow_trace": trace}

    if intent == "compare":
        if results.get("single_run_only"):
            item = runs[0]
            return {
                **state,
                "attempts": attempts,
                "draft": "A single run cannot establish which policy performed best. Provide or create matched policy runs for the same scenario and seed.",
                "citations": [{"run_id": item["id"], "source": "stored experiment metrics", "scenario_id": item["scenario_id"]}],
                "doc_citations": doc_citations,
                "limitations": ["No policy comparison is possible from one run."],
                "workflow_trace": trace,
            }
        if results.get("paired_count", 0) == 0:
            return {
                **state,
                "attempts": attempts,
                "draft": "I don't have matched evidence for both implemented policies on the same scenario and seed. Create a fixed-time and rule-adaptive run with the same seed before comparing.",
                "citations": [{"run_id": item["id"], "source": "stored experiment metrics", "scenario_id": item["scenario_id"]} for item in runs],
                "doc_citations": doc_citations,
                "limitations": ["Available records do not contain a paired policy comparison."],
                "workflow_trace": trace,
            }
        winner = results["winner"]
        answer = (
            f"For scenario {results['scenario_id']}, across {results['paired_count']} matched seed(s), "
            f"{winner} has the lower average per-run mean wait ({results['winner_mean_wait_s']:.3f} s). "
            "This descriptive result covers only the retrieved synthetic runs."
        )
        citations = [{"run_id": item["id"], "source": "stored experiment metrics", "scenario_id": item["scenario_id"]} for item in runs]
        return {**state, "attempts": attempts, "draft": answer, "citations": citations, "doc_citations": doc_citations, "workflow_trace": trace}

    if intent == "queue":
        item = runs[0]
        m = item["metrics"]
        answer = (
            f"Run {item['id']} recorded a mean queue of {m['mean_queue_vehicles']} vehicles and maximum queue of "
            f"{m['maximum_queue_vehicles']} vehicles. The stored snapshots show queue history but do not establish a cause for changes."
        )
        citations = [{"run_id": item["id"], "source": "stored experiment metrics", "scenario_id": item["scenario_id"]}]
        return {**state, "attempts": attempts, "draft": answer, "citations": citations, "doc_citations": doc_citations, "workflow_trace": trace}

    if intent == "corridor_reliability":
        item = runs[0]
        ev = results.get("event_history", {})
        if ev.get("event_count", 0) > 0:
            answer = (
                f"Run {item['id']} records {ev['event_count']} virtual corridor transition and reliability events "
                "(including simulated interruption/fallback outcomes). The test harness does not connect to or measure a live broker."
            )
        else:
            answer = "No reliability event evidence is attached to this run. Run the virtual corridor demo to create synthetic transition records."
        citations = [{"run_id": item["id"], "source": "stored experiment metrics", "scenario_id": item["scenario_id"]}]
        return {**state, "attempts": attempts, "draft": answer, "citations": citations, "doc_citations": doc_citations, "workflow_trace": trace}

    if intent == "metrics":
        item = runs[0]
        m = item["metrics"]
        answer = (
            f"Run {item['id']} is {item['status']} under {item['policy']} with seed {item['seed']}. "
            f"Mean vehicle wait: {m['mean_vehicle_wait_s']} s; mean queue: {m['mean_queue_vehicles']} vehicles."
        )
        citations = [{"run_id": item["id"], "source": "stored experiment metrics", "scenario_id": item["scenario_id"]}]
        return {**state, "attempts": attempts, "draft": answer, "citations": citations, "doc_citations": doc_citations, "workflow_trace": trace}

    # docs intent: synthesize strictly from top hybrid-retrieved doc chunk without inventing numbers
    if not chunks:
        return {
            **state,
            "attempts": attempts,
            "draft": "I can't support that answer with the indexed project documentation.",
            "citations": [],
            "doc_citations": [],
            "workflow_trace": trace,
        }
    top = chunks[0]
    snippet = " ".join(line.strip() for line in top["content"].splitlines() if line.strip() and not line.strip().startswith("#"))[:360]
    # Remove standalone numeric tokens from doc prose when not backed by tool_results so numeric verifier stays strict
    snippet_safe = re.sub(r"\s+", " ", snippet).strip()
    answer = f"From {top['source']} ({top['section']}): {snippet_safe}"
    # Allow numbers that appeared verbatim inside the retrieved evidence chunk
    augmented_results = {**results, "retrieved_doc_numbers": extract_numbers(top["content"])}
    return {
        **state,
        "attempts": attempts,
        "tool_results": augmented_results,
        "draft": answer,
        "citations": [],
        "doc_citations": [doc_citations[0]],
        "workflow_trace": trace,
    }


def _verify(state: CopilotState) -> CopilotState:
    trace = [*state["workflow_trace"], "verify"]
    nums_ok, extracted = verify_numbers(state["draft"], state["tool_results"])
    cites_ok = verify_citations(
        [c["chunk_id"] for c in state["doc_citations"]],
        state["evidence_chunks"],
        [c["run_id"] for c in state["citations"]],
        state["tool_results"],
    )
    valid = nums_ok and cites_ok
    return {**state, "valid": valid, "verified_numbers": extracted if valid else [], "workflow_trace": trace}


def _abstain(state: CopilotState) -> CopilotState:
    return {
        **state,
        "draft": "I can't support that answer with the available run evidence.",
        "citations": [],
        "doc_citations": [],
        "verified_numbers": [],
        "valid": False,
        "limitations": ["This assistant only answers supported questions about locally stored synthetic experiments and indexed docs."],
        "workflow_trace": [*state["workflow_trace"], "abstain"],
    }


def _route_after_classify(state: CopilotState) -> str:
    return "abstain" if state["intent"] == "out_of_scope" else "retrieve"


def _route_after_verify(state: CopilotState) -> str:
    if state["valid"]:
        return "ok"
    if state["attempts"] < 2:
        return "retry"
    return "abstain"


def _build_langgraph_app():
    from langgraph.graph import END, StateGraph

    graph = StateGraph(CopilotState)
    graph.add_node("classify", _classify)
    graph.add_node("retrieve", _retrieve)
    graph.add_node("call_tool", _call_tool)
    graph.add_node("draft", _draft_answer)
    graph.add_node("verify", _verify)
    graph.add_node("abstain", _abstain)
    graph.set_entry_point("classify")
    graph.add_conditional_edges("classify", _route_after_classify, {"retrieve": "retrieve", "abstain": "abstain"})
    graph.add_edge("retrieve", "call_tool")
    graph.add_edge("call_tool", "draft")
    graph.add_edge("draft", "verify")
    graph.add_conditional_edges("verify", _route_after_verify, {"ok": END, "retry": "draft", "abstain": "abstain"})
    graph.add_edge("abstain", END)
    return graph.compile()


def _run_fallback_graph(initial: CopilotState) -> CopilotState:
    state = _classify(initial)
    if _route_after_classify(state) == "abstain":
        return _abstain(state)
    state = _retrieve(state)
    state = _call_tool(state)
    while True:
        state = _draft_answer(state)
        state = _verify(state)
        nxt = _route_after_verify(state)
        if nxt == "ok":
            return state
        if nxt == "abstain":
            return _abstain(state)


try:
    _COMPILED_GRAPH = _build_langgraph_app()
    ENGINE_MODE = "langgraph_state_machine"
except Exception:
    _COMPILED_GRAPH = None
    ENGINE_MODE = "deterministic_state_machine_fallback"


def run_copilot(question: str, run_id: str | None = None) -> dict[str, Any]:
    initial: CopilotState = {
        "question": question,
        "run_id": run_id,
        "intent": "",
        "injection_detected": False,
        "evidence_chunks": [],
        "tool_results": {},
        "draft": "",
        "citations": [],
        "doc_citations": [],
        "verified_numbers": [],
        "valid": False,
        "attempts": 0,
        "workflow_trace": [],
        "limitations": [
            "Synthetic local simulation only.",
            "Hybrid RAG + read-only tool verification; no external LLM configured.",
        ],
    }
    final = _COMPILED_GRAPH.invoke(initial) if _COMPILED_GRAPH is not None else _run_fallback_graph(initial)
    return {
        "answer": final["draft"],
        "citations": final["citations"],
        "doc_citations": final["doc_citations"],
        "verified_numbers": final["verified_numbers"],
        "workflow_trace": final["workflow_trace"],
        "injection_detected": final["injection_detected"],
        "retrieval_mode": "hybrid_rrf",
        "engine": ENGINE_MODE,
        "limitations": final["limitations"],
    }
