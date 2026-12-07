"""Measure paired fixed/rule baselines on five generated demand seeds.

This is explicitly a synthetic-engine benchmark, not a SUMO or held-out RL result.
"""

from __future__ import annotations

import json
import statistics
from dataclasses import asdict
from pathlib import Path

from services.simulation.liferoute_sim.single_junction import Scenario, simulate, summarize

ROOT = Path(__file__).resolve().parents[1]
SEEDS = (101, 202, 303, 404, 505)
POLICIES = ("fixed_time", "rule_adaptive")


def run() -> dict:
    base = Scenario.load(ROOT / "scenarios" / "single_junction.json")
    rows = []
    for seed in SEEDS:
        for policy in POLICIES:
            scenario = Scenario(**{**asdict(base), "seed": seed})
            snapshots, vehicles = simulate(scenario, policy)
            rows.append({"seed": seed, "policy": policy, **summarize(snapshots, vehicles)})

    aggregate = {}
    for policy in POLICIES:
        samples = [row for row in rows if row["policy"] == policy]
        for metric in ("mean_vehicle_wait_s", "maximum_vehicle_wait_s", "mean_queue_vehicles", "maximum_queue_vehicles", "completed_vehicles"):
            values = [float(row[metric]) for row in samples if row[metric] is not None]
            aggregate.setdefault(policy, {})[metric] = {
                "mean": round(statistics.mean(values), 3),
                "sample_std": round(statistics.stdev(values), 3) if len(values) > 1 else 0.0,
            }

    paired = []
    for seed in SEEDS:
        fixed = next(row for row in rows if row["seed"] == seed and row["policy"] == "fixed_time")
        adaptive = next(row for row in rows if row["seed"] == seed and row["policy"] == "rule_adaptive")
        paired.append({"seed": seed,
                       "fixed_mean_wait_s": fixed["mean_vehicle_wait_s"],
                       "adaptive_mean_wait_s": adaptive["mean_vehicle_wait_s"],
                       "fixed_minus_adaptive_wait_s": round(fixed["mean_vehicle_wait_s"] - adaptive["mean_vehicle_wait_s"], 3)})

    result = {
        "label": "DEMO: synthetic single-junction baseline experiment",
        "engine": "LifeRoute synthetic event simulator; not SUMO",
        "scenario": asdict(base),
        "seeds": list(SEEDS),
        "policies": list(POLICIES),
        "summary": aggregate,
        "paired_wait_differences": paired,
        "limitations": [
            "This compares two toy baselines in one synthetic single-approach queue model.",
            "It is not a held-out traffic scenario, RL evaluation, real-world estimate, or safety result.",
        ],
    }
    target = ROOT / "artifacts" / "benchmarks" / "synthetic-baselines.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return result


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
