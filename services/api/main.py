"""Local, read-only analytics API for LifeRoute's virtual experiments."""

from __future__ import annotations

import asyncio
import json
import math
import sqlite3
import statistics
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response

from services.api.copilot.graph import run_copilot
from services.api.copilot.rag import ensure_indexed, index_stats, rebuild_index
from services.api.db import db, initialize
from services.api.schemas import AssistantQuery, EmergencyDemo, RunCreate
from services.api.stream import execute_run_background, stream_hub
from services.simulation.liferoute_sim.corridor import (
    CorridorScenario,
    compare_corridor_priority,
    run_reliability_harness,
)
from services.simulation.liferoute_sim.single_junction import Scenario, simulate, summarize

ROOT = Path(__file__).resolve().parents[2]
SCENARIO_DIR = ROOT / "scenarios"
app = FastAPI(title="LifeRoute AI API", version="0.2.0", description="Local-only API for synthetic virtual traffic experiments.")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "X-Request-ID"],
)


@app.middleware("http")
async def request_id_middleware(request: Request, call_next):
    request_id = request.headers.get("X-Request-ID", str(uuid.uuid4()))
    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    return response


@app.exception_handler(Exception)
async def unexpected_error(request: Request, exc: Exception):
    return JSONResponse(status_code=500, content={"error": "internal_error", "request_id": request.headers.get("X-Request-ID")})


@app.on_event("startup")
def startup():
    initialize()


def load_scenario(scenario_id: str, seed: int | None = None) -> Scenario:
    path = SCENARIO_DIR / f"{scenario_id}.json"
    if path.is_file() and "corridor" not in path.name:
        scenario = Scenario.load(path)
    else:
        candidates = [p for p in SCENARIO_DIR.glob("*.json") if "corridor" not in p.name]
        matches = [Scenario.load(candidate) for candidate in candidates]
        scenario = next((item for item in matches if item.name == scenario_id), None)
        if scenario is None:
            raise HTTPException(status_code=404, detail={"error": "unknown_scenario", "scenario_id": scenario_id})
    return Scenario(**{**scenario.__dict__, **({"seed": seed} if seed is not None else {})})


def load_corridor_scenario(seed: int | None = None) -> CorridorScenario:
    path = SCENARIO_DIR / "three_junction_corridor.json"
    scenario = CorridorScenario.load(path)
    if seed is not None:
        return CorridorScenario(**{**scenario.__dict__, "seed": seed})
    return scenario


@app.get("/api/v1/health")
def health():
    initialize()
    return {"status": "ok", "database": "sqlite", "engine": "synthetic", "sumo_available": False, "websocket": True}


@app.get("/api/v1/scenarios")
def scenarios():
    result = []
    for path in sorted(SCENARIO_DIR.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        result.append({"id": data["name"], **data})
    return {"items": result, "total": len(result)}


@app.post("/api/v1/runs", status_code=201)
def create_run(body: RunCreate):
    scenario = load_scenario(body.scenario_id, body.seed)
    frames: list[dict] = []
    snapshots, vehicles = simulate(scenario, body.policy, frames, body.frame_interval_s)
    metrics = summarize(snapshots, vehicles)
    run_id = str(uuid.uuid4())
    created_at = datetime.now(timezone.utc).isoformat()
    config = {**scenario.__dict__, "engine": "synthetic_event_simulator", "label": "DEMO: synthetic demand",
              "frame_interval_s": body.frame_interval_s, "frame_source": "synthetic_queue_state"}
    with db() as conn:
        conn.execute(
            "INSERT INTO runs VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (run_id, body.scenario_id, body.policy, body.seed, "completed", created_at,
             json.dumps(config), json.dumps(metrics)),
        )
        conn.executemany(
            "INSERT INTO snapshots VALUES (?, ?, ?, ?, ?, ?)",
            [(run_id, i, row["sim_time_s"], row["phase"], row["queue_count"], row["mean_wait_s"])
             for i, row in enumerate(snapshots)],
        )
        conn.executemany(
            "INSERT INTO vehicle_frames VALUES (?, ?, ?, ?)",
            [(run_id, frame["sim_time_s"], frame["sim_time_s"], json.dumps(frame["payload"], separators=(",", ":")))
             for frame in frames],
        )
    return {"id": run_id, "scenario_id": body.scenario_id, "policy": body.policy, "seed": body.seed,
            "status": "completed", "created_at": created_at, "config": config, "metrics": metrics}


@app.post("/api/v1/runs/async", status_code=202)
async def create_run_async(body: RunCreate):
    """Queue a simulation run and stream snapshot batches over WebSocket."""
    scenario = load_scenario(body.scenario_id, body.seed)
    run_id = str(uuid.uuid4())
    created_at = datetime.now(timezone.utc).isoformat()
    config = {**scenario.__dict__, "engine": "synthetic_event_simulator", "label": "DEMO: synthetic demand",
              "frame_interval_s": body.frame_interval_s, "frame_source": "synthetic_queue_state"}
    empty_metrics = {
        "completed_vehicles": 0,
        "mean_vehicle_wait_s": None,
        "maximum_vehicle_wait_s": None,
        "mean_queue_vehicles": 0.0,
        "maximum_queue_vehicles": 0,
        "queue_sample_count": 0,
    }
    with db() as conn:
        conn.execute(
            "INSERT INTO runs VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (run_id, body.scenario_id, body.policy, body.seed, "queued", created_at,
             json.dumps(config), json.dumps(empty_metrics)),
        )
    asyncio.create_task(execute_run_background(run_id, scenario, body.policy, frame_interval_s=body.frame_interval_s))
    return {"id": run_id, "scenario_id": body.scenario_id, "policy": body.policy, "seed": body.seed,
            "status": "queued", "created_at": created_at, "config": config, "metrics": empty_metrics}


@app.get("/api/v1/runs")
def list_runs(limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0)):
    with db() as conn:
        rows = conn.execute("SELECT * FROM runs ORDER BY created_at DESC LIMIT ? OFFSET ?", (limit, offset)).fetchall()
        total = conn.execute("SELECT count(*) FROM runs").fetchone()[0]
    return {"items": [run_record(row) for row in rows], "total": total, "limit": limit, "offset": offset}


def run_record(row):
    return {"id": row["id"], "scenario_id": row["scenario"], "policy": row["policy"], "seed": row["seed"],
            "status": row["status"], "created_at": row["created_at"], "config": json.loads(row["config_json"]),
            "metrics": json.loads(row["metrics_json"])}


@app.get("/api/v1/runs/{run_id}")
def get_run(run_id: str):
    with db() as conn:
        row = conn.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
    if row is None:
        raise HTTPException(404, detail={"error": "run_not_found", "run_id": run_id})
    return run_record(row)


@app.get("/api/v1/runs/{run_id}/snapshots")
def get_snapshots(
    run_id: str,
    limit: int = Query(500, ge=1, le=5000),
    offset: int = Query(0, ge=0),
    after_seq: int | None = Query(None, ge=-1),
):
    with db() as conn:
        exists = conn.execute("SELECT 1 FROM runs WHERE id=?", (run_id,)).fetchone()
        if not exists:
            raise HTTPException(404, detail={"error": "run_not_found", "run_id": run_id})
        if after_seq is not None:
            rows = conn.execute(
                "SELECT seq,sim_time_s,phase,queue_count,mean_wait_s FROM snapshots "
                "WHERE run_id=? AND seq > ? ORDER BY seq LIMIT ?",
                (run_id, after_seq, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT seq,sim_time_s,phase,queue_count,mean_wait_s FROM snapshots "
                "WHERE run_id=? ORDER BY seq LIMIT ? OFFSET ?",
                (run_id, limit, offset),
            ).fetchall()
        total = conn.execute("SELECT count(*) FROM snapshots WHERE run_id=?", (run_id,)).fetchone()[0]
    return {"items": [dict(row) for row in rows], "total": total, "limit": limit, "offset": offset, "after_seq": after_seq}


@app.get("/api/v1/runs/{run_id}/frames")
def get_frames(
    run_id: str,
    limit: int = Query(500, ge=1, le=5000),
    after_seq: int = Query(-1, ge=-1),
    from_s: int | None = Query(None, alias="from", ge=0),
    to_s: int | None = Query(None, alias="to", ge=0),
):
    """Read stored compact synthetic vehicle frames by sequence or virtual-time range."""
    get_run(run_id)
    clauses = ["run_id=?", "seq>?"]
    values: list[Any] = [run_id, after_seq]
    if from_s is not None:
        clauses.append("sim_time_s>=?")
        values.append(from_s)
    if to_s is not None:
        clauses.append("sim_time_s<=?")
        values.append(to_s)
    values.append(limit)
    with db() as conn:
        rows = conn.execute(
            f"SELECT seq,sim_time_s,frame_json FROM vehicle_frames WHERE {' AND '.join(clauses)} ORDER BY seq LIMIT ?",
            values,
        ).fetchall()
        total = conn.execute("SELECT count(*) FROM vehicle_frames WHERE run_id=?", (run_id,)).fetchone()[0]
    return {"items": [{"sequence": row["seq"], "sim_time_s": row["sim_time_s"], "payload": json.loads(row["frame_json"])} for row in rows],
            "total": total, "limit": limit, "after_seq": after_seq, "from": from_s, "to": to_s}


@app.websocket("/api/v1/ws/runs/{run_id}")
async def ws_run_stream(
    websocket: WebSocket,
    run_id: str,
    last_seq: int = Query(-1, ge=-1),
    last_frame_seq: int | None = Query(None, ge=-1),
    replay: bool = Query(False),
    speed: float = Query(5.0, ge=0.5, le=50.0),
):
    """Stream snapshots with sequence resync and optionally replay vehicle frames.

    ``last_frame_seq`` is optional so snapshot-only consumers receive the next
    snapshot batch followed by the terminal status without a frame replay.
    The browser supplies it explicitly when the digital-twin view needs frames.
    """
    await websocket.accept()
    with db() as conn:
        run_row = conn.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
        if run_row is None:
            await websocket.send_json({"type": "error", "error": "run_not_found", "run_id": run_id})
            await websocket.close(code=4404)
            return
        existing = conn.execute(
            "SELECT seq,sim_time_s,phase,queue_count,mean_wait_s FROM snapshots WHERE run_id=? AND seq > ? ORDER BY seq",
            (run_id, last_seq),
        ).fetchall()
        existing_frames = []
        if last_frame_seq is not None:
            existing_frames = conn.execute(
                "SELECT seq,sim_time_s,frame_json FROM vehicle_frames WHERE run_id=? AND seq>? ORDER BY seq",
                (run_id, last_frame_seq),
            ).fetchall()

    queue = stream_hub.subscribe(run_id)
    frames_enabled = last_frame_seq is not None
    seen_seq = last_seq
    seen_frame_seq = last_frame_seq if last_frame_seq is not None else -1
    try:
        batch_size = 60 if replay else 240
        existing_dicts = [dict(row) for row in existing]
        for start in range(0, len(existing_dicts), batch_size):
            chunk = existing_dicts[start : start + batch_size]
            await websocket.send_json({"type": "snapshots", "run_id": run_id, "items": chunk, "replay": replay})
            seen_seq = chunk[-1]["seq"]
            if replay:
                await asyncio.sleep(max(0.01, 0.15 / speed))

        frame_batch_size = 120 if replay else 240
        for start in range(0, len(existing_frames), frame_batch_size):
            for row in existing_frames[start:start + frame_batch_size]:
                await websocket.send_json({
                    "type": "frame", "run_id": run_id, "sequence": row["seq"],
                    "sim_time_s": row["sim_time_s"], "payload": json.loads(row["frame_json"]),
                })
                seen_frame_seq = row["seq"]
            if replay:
                await asyncio.sleep(max(0.01, 0.15 / speed))

        run_info = run_record(run_row)
        if run_info["status"] in {"completed", "failed"}:
            await websocket.send_json(
                {"type": "status", "run_id": run_id, "status": run_info["status"], "metrics": run_info["metrics"]}
            )
            return

        while True:
            event = await queue.get()
            if event.get("type") == "snapshots":
                fresh = [item for item in event["items"] if item["seq"] > seen_seq]
                if fresh:
                    seen_seq = fresh[-1]["seq"]
                    await websocket.send_json({"type": "snapshots", "run_id": run_id, "items": fresh, "replay": False})
            elif frames_enabled and event.get("type") == "frame" and event.get("sequence", -1) > seen_frame_seq:
                seen_frame_seq = event["sequence"]
                await websocket.send_json(event)
            elif event.get("type") == "status":
                await websocket.send_json(event)
                if event.get("status") in {"completed", "failed"}:
                    break
    except WebSocketDisconnect:
        pass
    finally:
        stream_hub.unsubscribe(run_id, queue)


@app.get("/api/v1/runs/{run_id}/metrics")
def get_metrics(run_id: str):
    return get_run(run_id)["metrics"]


@app.get("/api/v1/runs/{run_id}/snapshots.csv")
def export_snapshots(run_id: str):
    from io import StringIO
    import csv
    snapshots = get_snapshots(run_id, limit=5000, offset=0, after_seq=None)
    buffer = StringIO()
    writer = csv.DictWriter(buffer, fieldnames=["sim_time_s", "phase", "queue_count", "mean_wait_s"])
    writer.writeheader()
    writer.writerows(
        {k: row[k] for k in ("sim_time_s", "phase", "queue_count", "mean_wait_s")}
        for row in snapshots["items"]
    )
    return Response(content=buffer.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f"attachment; filename=liferoute-{run_id[:8]}-snapshots.csv"})


@app.get("/api/v1/comparisons")
def comparisons():
    with db() as conn:
        rows = conn.execute("SELECT * FROM runs WHERE status='completed' ORDER BY created_at DESC").fetchall()
    records = [run_record(row) for row in rows]
    groups: dict[tuple[str, int], list[dict]] = {}
    for record in records:
        groups.setdefault((record["scenario_id"], record["seed"]), []).append(record)
    result = []
    for (scenario_id, seed), group in groups.items():
        by_policy = {run["policy"]: run for run in group}
        policies = {policy: {"run_id": run["id"], "mean_wait_s": run["metrics"]["mean_vehicle_wait_s"],
                             "mean_queue_vehicles": run["metrics"]["mean_queue_vehicles"]} for policy, run in by_policy.items()}
        paired = None
        if "fixed_time" in by_policy and "rule_adaptive" in by_policy:
            fixed_wait = by_policy["fixed_time"]["metrics"]["mean_vehicle_wait_s"]
            adaptive_wait = by_policy["rule_adaptive"]["metrics"]["mean_vehicle_wait_s"]
            if fixed_wait is not None and fixed_wait != 0 and adaptive_wait is not None:
                paired = {"fixed_time_minus_rule_adaptive_wait_s": round(fixed_wait - adaptive_wait, 3),
                          "lower_wait_policy": "rule_adaptive" if adaptive_wait < fixed_wait else "fixed_time"}
        result.append({"scenario_id": scenario_id, "seed": seed, "policies": policies, "paired_comparison": paired})
    return {"items": result, "note": "Runs are paired only when scenario and seed match. Missing policies are left unpaired."}


@app.get("/api/v1/runs/{run_id}/events")
def events(run_id: str):
    get_run(run_id)
    with db() as conn:
        rows = conn.execute("SELECT event_key,synthetic_vehicle_id,status,sim_time_s,details_json FROM emergency_events WHERE run_id=? ORDER BY id", (run_id,)).fetchall()
    return {"items": [{**dict(row), "details": json.loads(row["details_json"])} for row in rows]}


@app.post("/api/v1/virtual-corridor/demo", status_code=201)
def corridor_demo(body: EmergencyDemo):
    """Simulate a 3-junction corridor with safety-validated priority and reliability checks."""
    corridor_scenario = load_corridor_scenario(body.seed)
    comparison = compare_corridor_priority(corridor_scenario, body.frame_interval_s)
    harness = run_reliability_harness(corridor_scenario)

    priority_data = comparison["coordinated_priority"]
    snapshots = comparison["priority_snapshots"]
    metrics = priority_data["metrics"]

    run_id = str(uuid.uuid4())
    created_at = datetime.now(timezone.utc).isoformat()
    config = {
        **corridor_scenario.__dict__,
        "engine": "synthetic_3_junction_corridor",
        "label": "DEMO: synthetic 3-junction corridor",
        "corridor_junctions": 3,
        "frame_interval_s": body.frame_interval_s,
        "frame_source": "synthetic_corridor_ambulance_state",
    }
    event_key = f"corridor-{body.seed}-ambulance-1"
    transitions = list(priority_data["event_history"])
    transitions.append(("expired", float(corridor_scenario.duration_s), {"reason": "stale_ttl_replay_rejected"}))
    transitions.append(("fallback", float(corridor_scenario.duration_s), {"test": "broker_drop_resumed_normal_policy"}))

    with db() as conn:
        conn.execute(
            "INSERT INTO runs VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (run_id, corridor_scenario.name, "corridor_priority", body.seed, "completed", created_at,
             json.dumps(config), json.dumps(metrics)),
        )
        conn.executemany(
            "INSERT INTO snapshots VALUES (?, ?, ?, ?, ?, ?)",
            [(run_id, i, row["sim_time_s"], row["phase"], row["queue_count"], row["mean_wait_s"])
             for i, row in enumerate(snapshots)],
        )
        conn.executemany(
            "INSERT INTO vehicle_frames VALUES (?, ?, ?, ?)",
            [(run_id, frame["sim_time_s"], frame["sim_time_s"], json.dumps(frame["payload"], separators=(",", ":")))
             for frame in comparison["priority_frames"]],
        )
        conn.executemany(
            "INSERT INTO emergency_events(run_id,event_key,synthetic_vehicle_id,status,sim_time_s,details_json) VALUES (?,?,?,?,?,?)",
            [(run_id, f"{event_key}-{idx}-{state}", "SYN-AMB-001", state, sim_time, json.dumps(details))
             for idx, (state, sim_time, details) in enumerate(transitions)],
        )
        duplicate_suppressed = False
        try:
            first_state, first_t, _ = transitions[0]
            conn.execute(
                "INSERT INTO emergency_events(run_id,event_key,synthetic_vehicle_id,status,sim_time_s,details_json) VALUES (?,?,?,?,?,?)",
                (run_id, f"{event_key}-0-{first_state}", "SYN-AMB-001", first_state, first_t, "{}"),
            )
        except sqlite3.IntegrityError:
            duplicate_suppressed = True

    checks = harness["checks"]
    return {
        "run_id": run_id,
        "label": "DEMO: 3-junction virtual corridor; safety-validated priority",
        "junctions": ["J1", "J2", "J3"],
        "vehicle_id": "SYN-AMB-001",
        "event_key": event_key,
        "transitions": [state for state, _, _ in priority_data["event_history"]],
        "comparison": {
            "no_priority": comparison["no_priority"],
            "coordinated_priority": comparison["coordinated_priority"],
            "tradeoff": comparison["tradeoff"],
        },
        "reliability_tests": {
            "duplicate_suppressed": duplicate_suppressed and checks["duplicate_sequence_ignored"],
            "stale_event_rejected": checks["stale_event_ttl_rejected"],
            "simulated_broker_interruption_fallback_recorded": checks["broker_drop_fallback_resumed"],
            "out_of_order_sequence_ignored": checks["out_of_order_sequence_ignored"],
            "illegal_state_transition_rejected": checks["illegal_state_transition_rejected"],
            "conflicting_phase_validator_rejected": checks["conflicting_phase_validator_rejected"],
        },
        "metrics": metrics,
    }


@app.post("/api/v1/reliability/harness")
def reliability_harness_endpoint(body: EmergencyDemo):
    """Run the local fault-injection harness across all 6 messaging & safety checks."""
    corridor_scenario = load_corridor_scenario(body.seed)
    return run_reliability_harness(corridor_scenario)


@app.get("/api/v1/forecasts/{run_id}")
def forecast(run_id: str, horizon_s: int = Query(60, ge=1, le=600), evaluate: bool = False):
    """Persistence baseline: repeat the last observed queue; no learned accuracy implied."""
    with db() as conn:
        rows = conn.execute("SELECT sim_time_s,queue_count FROM snapshots WHERE run_id=? ORDER BY seq", (run_id,)).fetchall()
    if not rows:
        raise HTTPException(404, detail={"error": "run_not_found_or_empty"})
    last = dict(rows[-1])
    result = {"run_id": run_id, "method": "persistence baseline", "horizon_s": horizon_s,
              "origin_sim_time_s": last["sim_time_s"], "predicted_queue": last["queue_count"],
              "evaluation": None, "note": "Forecast is a baseline; no held-out forecast error has been computed."}
    if evaluate:
        values = [int(row["queue_count"]) for row in rows]
        lag = 3
        end = len(values) - horizon_s
        samples = [(index, values[index - lag + 1:index + 1], values[index + horizon_s]) for index in range(lag - 1, end)]
        split = int(len(samples) * 0.7)
        train, test = samples[:split], samples[split:]
        if len(train) < 30 or not test:
            result["evaluation"] = {"status": "insufficient_samples", "sample_count": len(samples), "train_count": len(train), "test_count": len(test)}
        else:
            from sklearn.ensemble import HistGradientBoostingRegressor
            model = HistGradientBoostingRegressor(max_iter=50, max_leaf_nodes=8, min_samples_leaf=20, random_state=0)
            model.fit([sample[1] for sample in train], [sample[2] for sample in train])
            tree_predictions = model.predict([sample[1] for sample in test])
            baseline_predictions = [sample[1][-1] for sample in test]
            actual = [sample[2] for sample in test]

            def errors(predictions):
                residuals = [float(prediction) - observed for prediction, observed in zip(predictions, actual)]
                return {"mae": round(statistics.mean(abs(error) for error in residuals), 3),
                        "rmse": round(math.sqrt(statistics.mean(error * error for error in residuals)), 3)}

            result["evaluation"] = {"status": "evaluated", "split": "chronological 70/30", "lag_steps": lag,
                                    "train_count": len(train), "test_count": len(test),
                                    "persistence": errors(baseline_predictions), "hist_gradient_boosting": errors(tree_predictions)}
            result["note"] = "Evaluation uses only this run's chronological queue series; it is not a held-out scenario benchmark."
    return result


@app.get("/api/v1/assistant/index")
def assistant_index_status():
    ensure_indexed()
    return index_stats()


@app.post("/api/v1/assistant/reindex")
def assistant_reindex():
    result = rebuild_index()
    return {**result, **index_stats()}


@app.post("/api/v1/assistant/query")
def assistant_query(body: AssistantQuery):
    """Hybrid-RAG + LangGraph grounded assistant with numeric and citation verification."""
    return run_copilot(body.question, body.run_id)
