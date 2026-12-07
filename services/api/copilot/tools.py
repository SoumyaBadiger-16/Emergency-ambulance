"""Allowlisted read-only tools with strict Pydantic input schemas."""

from __future__ import annotations

import json
import statistics
from typing import Any

from pydantic import BaseModel, Field

from services.api.copilot.rag import search_hybrid
from services.api.db import db


class GetMetricsArgs(BaseModel):
    run_id: str | None = Field(default=None, max_length=128)


class CompareRunsArgs(BaseModel):
    scenario_id: str | None = Field(default=None, max_length=128)
    limit: int = Field(default=20, ge=1, le=100)


class GetEventHistoryArgs(BaseModel):
    run_id: str = Field(min_length=1, max_length=128)


class SearchDocsArgs(BaseModel):
    query: str = Field(min_length=1, max_length=400)
    run_id: str | None = Field(default=None, max_length=128)
    top_k: int = Field(default=5, ge=1, le=10)


class GetSystemEventsArgs(BaseModel):
    category: str | None = Field(default=None, max_length=32)
    run_id: str | None = Field(default=None, max_length=128)
    limit: int = Field(default=10, ge=1, le=50)


def get_metrics(args: GetMetricsArgs) -> dict[str, Any]:
    with db() as conn:
        if args.run_id:
            rows = conn.execute("SELECT * FROM runs WHERE id=?", (args.run_id,)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM runs ORDER BY created_at DESC LIMIT 5").fetchall()
    runs = [
        {
            "id": r["id"],
            "scenario_id": r["scenario"],
            "policy": r["policy"],
            "seed": r["seed"],
            "status": r["status"],
            "metrics": json.loads(r["metrics_json"]),
        }
        for r in rows
    ]
    return {"runs": runs}


def compare_runs(args: CompareRunsArgs) -> dict[str, Any]:
    with db() as conn:
        rows = conn.execute(
            "SELECT * FROM runs WHERE status='completed' ORDER BY created_at DESC LIMIT ?",
            (args.limit,),
        ).fetchall()
    records = [
        {
            "id": r["id"],
            "scenario_id": r["scenario"],
            "policy": r["policy"],
            "seed": r["seed"],
            "metrics": json.loads(r["metrics_json"]),
        }
        for r in rows
    ]
    if not records:
        return {"paired_count": 0, "scenario_id": None, "runs": []}

    target_scenario = args.scenario_id or max(
        {item["scenario_id"] for item in records},
        key=lambda name: sum(item["scenario_id"] == name for item in records),
    )
    compatible = [item for item in records if item["scenario_id"] == target_scenario]
    by_seed: dict[int, dict[str, dict[str, Any]]] = {}
    for item in compatible:
        by_seed.setdefault(item["seed"], {})[item["policy"]] = item
    paired = [p for p in by_seed.values() if "fixed_time" in p and "rule_adaptive" in p]
    if not paired:
        return {"paired_count": 0, "scenario_id": target_scenario, "runs": compatible}

    means = {
        policy: round(statistics.mean([p[policy]["metrics"]["mean_vehicle_wait_s"] for p in paired]), 3)
        for policy in ("fixed_time", "rule_adaptive")
    }
    winner = min(means, key=lambda k: means[k])
    cited_runs = [item for p in paired for item in p.values()]
    return {
        "paired_count": len(paired),
        "scenario_id": target_scenario,
        "means": means,
        "winner": winner,
        "winner_mean_wait_s": means[winner],
        "runs": cited_runs,
    }


def get_event_history(args: GetEventHistoryArgs) -> dict[str, Any]:
    with db() as conn:
        rows = conn.execute(
            "SELECT event_key, synthetic_vehicle_id, status, sim_time_s, details_json "
            "FROM emergency_events WHERE run_id=? ORDER BY id",
            (args.run_id,),
        ).fetchall()
    return {
        "run_id": args.run_id,
        "event_count": len(rows),
        "events": [
            {
                "event_key": r["event_key"],
                "vehicle_id": r["synthetic_vehicle_id"],
                "status": r["status"],
                "sim_time_s": r["sim_time_s"],
                "details": json.loads(r["details_json"]),
            }
            for r in rows
        ],
    }


def search_docs(args: SearchDocsArgs) -> list[dict[str, Any]]:
    chunks = search_hybrid(args.query, run_id=args.run_id, top_k=args.top_k)
    return [
        {
            "chunk_id": c.id,
            "source": c.source,
            "section": c.section,
            "run_id": c.run_id,
            "rrf_score": c.rrf_score,
            "dense_rank": c.dense_rank,
            "sparse_rank": c.sparse_rank,
            "content": c.content,
        }
        for c in chunks
    ]


def get_system_events(args: GetSystemEventsArgs) -> dict[str, Any]:
    clauses: list[str] = []
    values: list[Any] = []
    if args.category:
        clauses.append("category=?")
        values.append(args.category)
    if args.run_id:
        clauses.append("run_id=?")
        values.append(args.run_id)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    values.append(args.limit)
    with db() as conn:
        rows = conn.execute(
            f"SELECT event_id, run_id, sim_time_s, source_module, category, explanation, evidence_json, created_at "
            f"FROM system_events {where} ORDER BY id DESC LIMIT ?",
            values,
        ).fetchall()
    return {
        "count": len(rows),
        "events": [
            {
                "event_id": r["event_id"],
                "run_id": r["run_id"],
                "sim_time_s": r["sim_time_s"],
                "source_module": r["source_module"],
                "category": r["category"],
                "explanation": r["explanation"],
                "evidence": json.loads(r["evidence_json"]),
                "created_at": r["created_at"],
            }
            for r in rows
        ],
    }


ALLOWED_TOOLS = {
    "get_metrics": (GetMetricsArgs, get_metrics),
    "compare_runs": (CompareRunsArgs, compare_runs),
    "get_event_history": (GetEventHistoryArgs, get_event_history),
    "search_docs": (SearchDocsArgs, search_docs),
    "get_system_events": (GetSystemEventsArgs, get_system_events),
}
