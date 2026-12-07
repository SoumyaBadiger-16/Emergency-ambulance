"""Local, read-only analytics API for LifeRoute's virtual experiments."""

from __future__ import annotations

import asyncio
import importlib.util
import json
import logging
import math
import os
import sqlite3
import statistics
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response

from services.api.copilot.graph import run_copilot
from services.api.copilot.rag import ensure_indexed, index_stats, rebuild_index
from services.api.db import db, initialize, log_system_event
from services.api.schemas import AssistantQuery, EmergencyDemo, RunCreate
from services.api.stream import execute_run_background, stream_hub
from services.simulation.liferoute_sim.corridor import (
    CorridorScenario,
    compare_corridor_priority,
    run_reliability_harness,
)
from services.simulation.liferoute_sim.single_junction import Scenario, simulate, summarize

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format='{"time":"%(asctime)s","level":"%(levelname)s","logger":"%(name)s","message":"%(message)s"}',
)
logger = logging.getLogger("liferoute.api")
PROCESS_STARTED_AT = time.monotonic()

ROOT = Path(__file__).resolve().parents[2]
SCENARIO_DIR = ROOT / "scenarios"
CORS_ORIGINS = [
    origin.strip()
    for origin in os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",")
    if origin.strip()
]
app = FastAPI(title="LifeRoute AI API", version="0.3.0", description="Local-only API for synthetic virtual traffic experiments.")
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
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
    log_system_event(
        event_id=f"api-start-{uuid.uuid4().hex[:8]}",
        source_module="api_process",
        category="system",
        explanation="API process started and verified the local SQLite schema.",
        evidence={"database": "sqlite", "engine": "synthetic", "sumo_available": False},
    )


VISION_UNAVAILABLE = {
    "status": "unavailable",
    "reason": "No licensed traffic-footage dataset or trained detector is bundled. No bounding boxes, classifications, confidence scores, or FPS are generated.",
    "detector": None,
    "detections": [],
    "inference_time_ms": None,
    "frames_per_second": None,
    "evaluation": None,
}


@app.get("/api/v1/vision/status")
def vision_status():
    """Report the computer-vision capability honestly; no detector is bundled."""
    return VISION_UNAVAILABLE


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
    log_system_event(
        event_id=f"sim-{run_id[:8]}",
        source_module="single_junction_sim",
        category="simulation",
        explanation=f"Completed {body.policy} run on {body.scenario_id} (seed {body.seed}, mean wait {metrics['mean_vehicle_wait_s']} s).",
        run_id=run_id,
        sim_time_s=float(scenario.duration_s),
        evidence={"seed": body.seed, "policy": body.policy, **metrics},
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
    log_system_event(
        event_id=f"corridor-{run_id[:8]}",
        source_module="corridor_sim",
        category="simulation",
        explanation=f"Completed 3-junction corridor counterfactual (priority travel {priority_data['emergency_travel_time_s']} s, saved {comparison['tradeoff']['emergency_time_saved_s']} s).",
        run_id=run_id,
        sim_time_s=float(corridor_scenario.duration_s),
        evidence={"priority_travel_s": priority_data["emergency_travel_time_s"], "saved_s": comparison["tradeoff"]["emergency_time_saved_s"], "validator_rejections": priority_data["validator_rejections_count"]},
    )
    log_system_event(
        event_id=f"validator-{run_id[:8]}",
        source_module="safety_validator",
        category="validation",
        explanation=f"SafetyValidator enforced min_green and yellow clearance with {priority_data['validator_rejections_count']} bounded rejections.",
        run_id=run_id,
        sim_time_s=float(corridor_scenario.duration_s),
        evidence={"validator_rejections": priority_data["validator_rejections_count"]},
    )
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
    result = run_reliability_harness(corridor_scenario)
    passed_count = sum(1 for v in result["checks"].values() if v)
    log_system_event(
        event_id=f"harness-{body.seed}-{passed_count}",
        source_module="reliability_harness",
        category="networking",
        explanation=f"Executed local fault-injection harness for seed {body.seed}: {passed_count}/{len(result['checks'])} checks passed.",
        sim_time_s=0.0,
        evidence={"seed": body.seed, "passed": passed_count, "total": len(result["checks"]), **result["checks"]},
    )
    return result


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
            log_system_event(
                event_id=f"forecast-{run_id[:8]}-{horizon_s}",
                source_module="forecast_engine",
                category="AI",
                explanation=f"Evaluated {horizon_s}s horizon on run {run_id[:8]}: Persistence MAE {result['evaluation']['persistence']['mae']} vs HistGradientBoosting MAE {result['evaluation']['hist_gradient_boosting']['mae']}.",
                run_id=run_id,
                sim_time_s=float(last["sim_time_s"]),
                evidence={"horizon_s": horizon_s, **result["evaluation"]["persistence"], "hgb_mae": result["evaluation"]["hist_gradient_boosting"]["mae"], "hgb_rmse": result["evaluation"]["hist_gradient_boosting"]["rmse"]},
            )
    return result


@app.get("/api/v1/system-events")
def list_system_events(
    category: str | None = Query(None),
    run_id: str | None = Query(None),
    limit: int = Query(100, ge=1, le=500),
):
    """Return actual persisted chronological backend events without manufactured logs."""
    clauses: list[str] = []
    values: list[Any] = []
    if category and category.lower() != "all":
        clauses.append("category=?")
        values.append(category)
    if run_id:
        clauses.append("run_id=?")
        values.append(run_id)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    values.append(limit)
    with db() as conn:
        rows = conn.execute(
            f"SELECT id, event_id, run_id, sim_time_s, source_module, category, explanation, evidence_json, created_at "
            f"FROM system_events {where} ORDER BY id DESC LIMIT ?",
            values,
        ).fetchall()
    return {
        "items": [
            {
                "id": r["id"],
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
        "total": len(rows),
    }


@app.get("/api/v1/vision/status")
def vision_status():
    """Report actual offline CV runtime availability without fabricating detections."""
    onnx_ready = importlib.util.find_spec("onnxruntime") is not None
    return {
        "model_status": "unavailable",
        "onnxruntime_installed": onnx_ready,
        "trained_weights_present": False,
        "licensed_dataset_present": False,
        "supported_upload_formats": ["image/png", "image/jpeg", "image/webp", "video/mp4", "video/webm"],
        "metrics": {
            "mAP_50": None,
            "precision": None,
            "recall": None,
            "inference_ms": None,
            "fps": None,
        },
        "note": "No trained ONNX/YOLO detector weights or licensed traffic footage are present in this repository. Local uploads inspect media metadata only.",
    }


@app.get("/api/v1/metrics/runtime")
def runtime_metrics():
    """Local observability counters from SQLite and process uptime."""
    with db() as conn:
        runs_count = conn.execute("SELECT count(*) FROM runs").fetchone()[0]
        snapshots_count = conn.execute("SELECT count(*) FROM snapshots").fetchone()[0]
        frames_count = conn.execute("SELECT count(*) FROM vehicle_frames").fetchone()[0]
        events_count = conn.execute("SELECT count(*) FROM system_events").fetchone()[0]
        chunks_count = conn.execute("SELECT count(*) FROM doc_chunks").fetchone()[0]
    return {
        "uptime_s": round(time.monotonic() - PROCESS_STARTED_AT, 2),
        "database": "sqlite",
        "counts": {
            "runs": int(runs_count),
            "snapshots": int(snapshots_count),
            "vehicle_frames": int(frames_count),
            "system_events": int(events_count),
            "doc_chunks": int(chunks_count),
        },
    }


@app.get("/api/v1/assistant/index")
def assistant_index_status():
    ensure_indexed()
    return index_stats()


@app.post("/api/v1/assistant/reindex")
def assistant_reindex():
    result = rebuild_index()
    log_system_event(
        event_id=f"reindex-{result['indexed_chunks']}",
        source_module="hybrid_rag_indexer",
        category="AI",
        explanation=f"Rebuilt hybrid FTS5 + TF-IDF index across {result['indexed_chunks']} chunks.",
        evidence=result,
    )
    return {**result, **index_stats()}


@app.post("/api/v1/assistant/query")
def assistant_query(body: AssistantQuery):
    """Hybrid-RAG + LangGraph grounded assistant with numeric and citation verification."""
    response = run_copilot(body.question, body.run_id)
    log_system_event(
        event_id=f"copilot-{uuid.uuid4().hex[:8]}",
        source_module="langgraph_copilot",
        category="AI",
        explanation=f"Copilot executed {' -> '.join(response['workflow_trace'])} (injection_detected={response['injection_detected']}).",
        run_id=body.run_id,
        evidence={"verified_numbers": response["verified_numbers"], "injection_detected": response["injection_detected"]},
    )
    return response
