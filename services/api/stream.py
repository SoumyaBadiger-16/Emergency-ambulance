"""In-process async run worker and WebSocket snapshot broadcaster."""

from __future__ import annotations

import asyncio
import json
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any

from services.api.db import db, log_system_event
from services.simulation.liferoute_sim.single_junction import Scenario, simulate, summarize


class RunStreamHub:
    """Broadcasts persisted snapshot batches to active WebSocket subscribers."""

    def __init__(self) -> None:
        self._subscribers: dict[str, set[asyncio.Queue[dict[str, Any]]]] = defaultdict(set)

    def subscribe(self, run_id: str) -> asyncio.Queue[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=256)
        self._subscribers[run_id].add(queue)
        return queue

    def unsubscribe(self, run_id: str, queue: asyncio.Queue[dict[str, Any]]) -> None:
        subs = self._subscribers.get(run_id)
        if subs:
            subs.discard(queue)
            if not subs:
                self._subscribers.pop(run_id, None)

    async def publish(self, run_id: str, event: dict[str, Any]) -> None:
        for queue in list(self._subscribers.get(run_id, ())):
            if queue.full():
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            await queue.put(event)


stream_hub = RunStreamHub()


async def execute_run_background(
    run_id: str,
    scenario: Scenario,
    policy: str,
    batch_size: int = 120,
    delay_s: float = 0.03,
    frame_interval_s: int = 1,
) -> None:
    """Run simulation in chunks, persist snapshots, and stream over WebSocket."""
    try:
        with db() as conn:
            conn.execute("UPDATE runs SET status=? WHERE id=?", ("running", run_id))
        await stream_hub.publish(run_id, {"type": "status", "run_id": run_id, "status": "running"})

        frames: list[dict[str, Any]] = []
        snapshots, vehicles = simulate(scenario, policy, frames, frame_interval_s)
        frame_by_time = {frame["sim_time_s"]: frame for frame in frames}
        for start in range(0, len(snapshots), batch_size):
            batch = snapshots[start : start + batch_size]
            rows = [
                (run_id, start + offset, row["sim_time_s"], row["phase"], row["queue_count"], row["mean_wait_s"])
                for offset, row in enumerate(batch)
            ]
            with db() as conn:
                conn.executemany(
                    "INSERT OR IGNORE INTO snapshots VALUES (?, ?, ?, ?, ?, ?)",
                    rows,
                )
                frame_rows = [
                    (run_id, frame["sim_time_s"], frame["sim_time_s"], json.dumps(frame["payload"], separators=(",", ":")))
                    for sim_time in range(start, start + len(batch))
                    if (frame := frame_by_time.get(sim_time)) is not None
                ]
                conn.executemany("INSERT OR IGNORE INTO vehicle_frames VALUES (?, ?, ?, ?)", frame_rows)
            items = [
                {"seq": start + offset, **row}
                for offset, row in enumerate(batch)
            ]
            await stream_hub.publish(run_id, {"type": "snapshots", "run_id": run_id, "items": items})
            for frame in frame_rows:
                await stream_hub.publish(run_id, {
                    "type": "frame", "run_id": run_id,
                    "sequence": frame[1], "sim_time_s": frame[2], "payload": json.loads(frame[3]),
                })
            await asyncio.sleep(delay_s)

        metrics = summarize(snapshots, vehicles)
        with db() as conn:
            conn.execute(
                "UPDATE runs SET status=?, metrics_json=? WHERE id=?",
                ("completed", json.dumps(metrics), run_id),
            )
        log_system_event(
            event_id=f"stream-{run_id[:8]}-done",
            source_module="stream_worker",
            category="networking",
            explanation=f"Completed streamed simulation for policy {policy} with seed {scenario.seed}.",
            run_id=run_id,
            sim_time_s=float(scenario.duration_s),
            evidence={"seed": scenario.seed, "duration_s": scenario.duration_s, **metrics},
        )
        await stream_hub.publish(
            run_id,
            {"type": "status", "run_id": run_id, "status": "completed", "metrics": metrics},
        )
    except Exception as exc:
        with db() as conn:
            conn.execute(
                "UPDATE runs SET status=?, metrics_json=? WHERE id=?",
                ("failed", json.dumps({"error": str(exc), "failed_at": datetime.now(timezone.utc).isoformat()}), run_id),
            )
        await stream_hub.publish(run_id, {"type": "status", "run_id": run_id, "status": "failed"})
