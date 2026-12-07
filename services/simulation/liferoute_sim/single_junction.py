"""A deterministic, synthetic single-junction queue simulation.

This is a lightweight prototype, not SUMO and not a road-control system.
Generated vehicles have synthetic IDs and are served only in virtual time.
"""

from __future__ import annotations

import csv
import json
import random
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class Scenario:
    name: str
    label: str
    duration_s: int
    arrival_rate_per_minute: float
    green_s: int
    red_s: int
    service_headway_s: float
    seed: int

    @classmethod
    def load(cls, path: Path) -> "Scenario":
        data = json.loads(path.read_text(encoding="utf-8"))
        scenario = cls(**data)
        if scenario.duration_s <= 0 or scenario.green_s <= 0 or scenario.red_s <= 0:
            raise ValueError("duration and phase durations must be positive")
        if scenario.arrival_rate_per_minute < 0 or scenario.service_headway_s <= 0:
            raise ValueError("arrival rate must be non-negative and service headway positive")
        return scenario


def simulate(
    scenario: Scenario,
    policy: str = "fixed_time",
    frames_out: list[dict[str, Any]] | None = None,
    frame_interval_s: int = 1,
    frame_vehicle_limit: int = 48,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return per-second snapshots and per-vehicle records from synthetic demand."""
    if policy not in {"fixed_time", "rule_adaptive"}:
        raise ValueError(f"unsupported policy: {policy}")
    if frame_interval_s < 1 or frame_vehicle_limit < 1:
        raise ValueError("frame interval and vehicle limit must be positive")
    rng = random.Random(scenario.seed)
    arrivals: list[float] = []
    t = 0.0
    rate_per_second = scenario.arrival_rate_per_minute / 60.0
    if rate_per_second:
        while True:
            t += rng.expovariate(rate_per_second)
            if t >= scenario.duration_s:
                break
            arrivals.append(t)

    vehicles: list[dict[str, Any]] = []
    snapshots: list[dict[str, Any]] = []
    next_arrival = 0
    next_departure = 0.0
    queued: list[tuple[int, float]] = []
    cycle_s = scenario.green_s + scenario.red_s
    adaptive_phase = "green"
    phase_elapsed = 0
    phase_duration = scenario.green_s
    for second in range(scenario.duration_s):
        while next_arrival < len(arrivals) and arrivals[next_arrival] < second + 1:
            queued.append((next_arrival, arrivals[next_arrival]))
            next_arrival += 1

        if policy == "fixed_time":
            phase = "green" if second % cycle_s < scenario.green_s else "red"
        else:
            if phase_elapsed >= phase_duration:
                adaptive_phase = "red" if adaptive_phase == "green" else "green"
                phase_elapsed = 0
                # A deliberately simple virtual queue-responsive rule, capped
                # at 15 extra green seconds. This is not a timing recommendation.
                phase_duration = (scenario.red_s if adaptive_phase == "red" else
                                  scenario.green_s + min(15, int(len(queued) * 0.25)))
            phase = adaptive_phase
        if phase == "green" and queued and queued[0][1] <= second and next_departure <= second:
            vehicle_index, arrival_time = queued.pop(0)
            departure_time = float(second)
            wait_s = departure_time - arrival_time
            vehicles.append({
                "vehicle_id": f"SYN-{vehicle_index:06d}",
                "arrival_s": round(arrival_time, 3),
                "departure_s": departure_time,
                "wait_s": round(wait_s, 3),
            })
            next_departure = departure_time + scenario.service_headway_s

        snapshots.append({
            "sim_time_s": second,
            "phase": phase,
            "queue_count": len(queued),
            "mean_wait_s": round(sum(max(0.0, second - item[1]) for item in queued) / len(queued), 3) if queued else 0.0,
        })
        if frames_out is not None and second % frame_interval_s == 0:
            # These are real queued simulator entities placed in an explicitly
            # synthetic lane coordinate system; the engine has no free-flow model.
            frame_vehicles = [
                [f"SYN-{vehicle_index:06d}", -8 - rank * 8, 0, 0, 0, "car"]
                for rank, (vehicle_index, _arrival_time) in enumerate(queued[:frame_vehicle_limit])
            ]
            frames_out.append({
                "sim_time_s": second,
                "payload": {
                    "vehicles": frame_vehicles,
                    "truncated_count": max(0, len(queued) - len(frame_vehicles)),
                    "coordinate_system": "synthetic_single_lane_meters",
                },
            })
        if policy == "rule_adaptive":
            phase_elapsed += 1

    if snapshots:
        snapshots[-1]["inserted_count"] = len(arrivals)
    return snapshots, vehicles


def summarize(snapshots: list[dict[str, Any]], vehicles: list[dict[str, Any]]) -> dict[str, Any]:
    waits = [float(vehicle["wait_s"]) for vehicle in vehicles]
    remaining = snapshots[-1]["queue_count"] if snapshots else 0
    inserted = snapshots[-1].get("inserted_count", len(vehicles) + remaining) if snapshots else 0
    remaining_pct = round(100 * remaining / inserted, 2) if inserted else 0.0
    saturation_threshold_pct = 10.0
    return {
        "inserted_vehicles": inserted,
        "completed_vehicles": len(vehicles),
        "vehicles_remaining_at_end": remaining,
        "unserved_vehicle_pct": remaining_pct,
        "saturation_threshold_pct": saturation_threshold_pct,
        "saturated": remaining_pct > saturation_threshold_pct,
        "vehicle_balance_valid": inserted == len(vehicles) + remaining,
        "mean_vehicle_wait_s": round(sum(waits) / len(waits), 3) if waits else None,
        "maximum_vehicle_wait_s": max(waits) if waits else None,
        "mean_queue_vehicles": round(sum(row["queue_count"] for row in snapshots) / len(snapshots), 3) if snapshots else 0.0,
        "maximum_queue_vehicles": max((row["queue_count"] for row in snapshots), default=0),
        "queue_sample_count": len(snapshots),
    }


def write_outputs(scenario: Scenario, out_dir: Path) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    snapshots, vehicles = simulate(scenario)
    with (out_dir / "snapshots.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=["sim_time_s", "phase", "queue_count", "mean_wait_s"])
        writer.writeheader()
        writer.writerows(snapshots)
    with (out_dir / "vehicles.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=["vehicle_id", "arrival_s", "departure_s", "wait_s"])
        writer.writeheader()
        writer.writerows(vehicles)
    result = {
        "label": scenario.label,
        "engine": "LifeRoute synthetic event simulator (not SUMO)",
        "scenario": asdict(scenario),
        "metrics": summarize(snapshots, vehicles),
    }
    (out_dir / "summary.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return result


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", type=Path, default=Path("scenarios/single_junction.json"))
    parser.add_argument("--out", type=Path, default=Path("artifacts/demo-run"))
    args = parser.parse_args()
    result = write_outputs(Scenario.load(args.scenario), args.out)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
