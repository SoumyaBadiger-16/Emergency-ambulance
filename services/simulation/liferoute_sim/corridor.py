"""Deterministic 3-junction synthetic corridor, safety validator, and emergency state machine.

Simulation-only prototype: models J1 -> J2 -> J3 queue propagation, an independent
signal safety validator, emergency event state transitions, and reliability fault checks.
"""

from __future__ import annotations

import json
import random
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any


PHASES = ("main_green", "main_yellow", "cross_green", "cross_yellow")

# Only valid sequential phase transitions (clearance yellow always sits between greens).
ALLOWED_PHASE_TRANSITIONS: set[tuple[str, str]] = {
    ("main_green", "main_yellow"),
    ("main_yellow", "cross_green"),
    ("cross_green", "cross_yellow"),
    ("cross_yellow", "main_green"),
}

ALLOWED_EVENT_TRANSITIONS: dict[str, set[str]] = {
    "requested": {"validated", "expired"},
    "validated": {"active", "expired"},
    "active": {"completed", "expired", "fallback"},
    "completed": set(),
    "expired": set(),
    "fallback": set(),
}


class InvalidTransitionError(ValueError):
    """Raised when an emergency event attempts an illegal state transition."""


@dataclass(frozen=True)
class CorridorScenario:
    name: str
    label: str
    duration_s: int
    main_arrival_rate_per_minute: float
    cross_arrival_rate_per_minute: float
    green_s: int
    yellow_s: int
    red_s: int
    min_green_s: int
    max_priority_hold_s: int
    service_headway_s: float
    link_travel_s: int
    emergency_spawn_s: int
    seed: int

    @classmethod
    def load(cls, path: Path) -> "CorridorScenario":
        data = json.loads(path.read_text(encoding="utf-8"))
        scenario = cls(**data)
        if scenario.duration_s <= 0 or scenario.green_s <= 0 or scenario.yellow_s <= 0 or scenario.red_s <= 0:
            raise ValueError("duration and signal durations must be positive")
        if scenario.min_green_s <= 0 or scenario.max_priority_hold_s < scenario.min_green_s:
            raise ValueError("min_green_s must be positive and <= max_priority_hold_s")
        if scenario.link_travel_s <= 0 or scenario.service_headway_s <= 0:
            raise ValueError("link_travel_s and service_headway_s must be positive")
        return scenario


@dataclass(frozen=True)
class SafetyConfig:
    min_green_s: int = 10
    yellow_s: int = 3
    max_priority_hold_s: int = 35


@dataclass(frozen=True)
class ValidationDecision:
    accepted: bool
    next_phase: str
    reason: str


class SafetyValidator:
    """Independent deterministic validator enforcing min-green, clearance, and max hold."""

    def __init__(self, cfg: SafetyConfig):
        self.cfg = cfg

    def validate(
        self,
        cur_phase: str,
        proposed_phase: str,
        time_in_phase_s: int,
        priority_hold_s: int = 0,
        is_priority_request: bool = False,
    ) -> ValidationDecision:
        if proposed_phase not in PHASES:
            return ValidationDecision(False, cur_phase, "unknown_phase")

        if is_priority_request and cur_phase == "main_green" and priority_hold_s >= self.cfg.max_priority_hold_s:
            return ValidationDecision(False, "main_yellow", "max_priority_hold_exceeded")

        if proposed_phase == cur_phase:
            return ValidationDecision(True, cur_phase, "hold_current")

        if (cur_phase, proposed_phase) not in ALLOWED_PHASE_TRANSITIONS:
            return ValidationDecision(False, cur_phase, "illegal_transition")

        if cur_phase in {"main_green", "cross_green"} and time_in_phase_s < self.cfg.min_green_s:
            return ValidationDecision(False, cur_phase, "min_green_enforced")

        if cur_phase in {"main_yellow", "cross_yellow"} and time_in_phase_s < self.cfg.yellow_s:
            return ValidationDecision(False, cur_phase, "yellow_clearance_enforced")

        return ValidationDecision(True, proposed_phase, "accepted")


class EmergencyStateMachine:
    """State machine with TTL staleness checks, sequence ordering, and fallback."""

    def __init__(self, max_age_s: float = 30.0):
        self.state = "requested"
        self.max_age_s = max_age_s
        self.last_seq = -1
        self.history: list[tuple[str, float, dict[str, Any]]] = []

    def apply(
        self,
        next_state: str,
        sim_time_s: float,
        seq: int,
        issued_at_s: float | None = None,
        details: dict[str, Any] | None = None,
    ) -> bool:
        if seq <= self.last_seq:
            return False  # Out-of-order / duplicate sequence ignored

        if issued_at_s is not None and (sim_time_s - issued_at_s) > self.max_age_s and next_state != "expired":
            if "expired" in ALLOWED_EVENT_TRANSITIONS[self.state]:
                self.state = "expired"
                self.last_seq = seq
                self.history.append(("expired", sim_time_s, {"reason": "stale_ttl_exceeded", **(details or {})}))
            return False

        if next_state not in ALLOWED_EVENT_TRANSITIONS[self.state]:
            raise InvalidTransitionError(f"Cannot transition from {self.state} to {next_state}")

        self.state = next_state
        self.last_seq = seq
        self.history.append((next_state, sim_time_s, details or {}))
        return True


def _generate_arrivals(rng: random.Random, rate_per_min: float, duration_s: int) -> list[float]:
    arrivals: list[float] = []
    t = 0.0
    rate_per_s = rate_per_min / 60.0
    if rate_per_s <= 0:
        return arrivals
    while True:
        t += rng.expovariate(rate_per_s)
        if t >= duration_s:
            break
        arrivals.append(t)
    return arrivals


def simulate_corridor(
    scenario: CorridorScenario,
    priority_enabled: bool = True,
    simulate_broker_drop: bool = False,
    frame_interval_s: int = 1,
) -> dict[str, Any]:
    """Simulate J1 -> J2 -> J3 with optional safety-validated emergency green wave."""
    if frame_interval_s < 1:
        raise ValueError("frame_interval_s must be positive")
    rng = random.Random(scenario.seed)
    validator = SafetyValidator(
        SafetyConfig(
            min_green_s=scenario.min_green_s,
            yellow_s=scenario.yellow_s,
            max_priority_hold_s=scenario.max_priority_hold_s,
        )
    )

    main_arrivals = [_generate_arrivals(rng, scenario.main_arrival_rate_per_minute, scenario.duration_s) for _ in range(3)]
    cross_arrivals = [_generate_arrivals(rng, scenario.cross_arrival_rate_per_minute, scenario.duration_s) for _ in range(3)]

    main_idx = [0, 0, 0]
    cross_idx = [0, 0, 0]
    main_queues: list[list[float]] = [[], [], []]
    cross_queues: list[list[float]] = [[], [], []]
    # Vehicles traveling between junctions: (arrival_at_next_junction_s)
    in_transit: list[list[float]] = [[], []]  # 0: J1->J2, 1: J2->J3

    phases = ["main_green", "main_green", "main_green"]
    phase_elapsed = [0, 0, 0]
    priority_hold = [0, 0, 0]
    next_service_s = [0.0, 0.0, 0.0]

    non_em_main_waits: list[float] = []
    non_em_cross_waits: list[float] = []
    validator_rejections: list[dict[str, Any]] = []

    # Virtual ambulance state across J1 -> J2 -> J3
    amb_stage = -1  # -1 not spawned, 0..2 waiting/crossing J1..J3, 3 traveling link, 4 completed
    amb_transit_until = -1.0
    amb_next_junction = 0
    amb_exit_s: float | None = None
    amb_junction_times: dict[str, float] = {}

    sm = EmergencyStateMachine(max_age_s=30.0)
    event_seq = 0
    snapshots: list[dict[str, Any]] = []
    frames: list[dict[str, Any]] = []

    def desired_normal_phase(cur: str, elapsed: int) -> str:
        if cur == "main_green" and elapsed >= scenario.green_s:
            return "main_yellow"
        if cur == "main_yellow" and elapsed >= scenario.yellow_s:
            return "cross_green"
        if cur == "cross_green" and elapsed >= scenario.red_s:
            return "cross_yellow"
        if cur == "cross_yellow" and elapsed >= scenario.yellow_s:
            return "main_green"
        return cur

    for second in range(scenario.duration_s):
        # 1. External arrivals and upstream platoon arrivals
        for j in range(3):
            while main_idx[j] < len(main_arrivals[j]) and main_arrivals[j][main_idx[j]] <= second:
                main_queues[j].append(main_arrivals[j][main_idx[j]])
                main_idx[j] += 1
            while cross_idx[j] < len(cross_arrivals[j]) and cross_arrivals[j][cross_idx[j]] <= second:
                cross_queues[j].append(cross_arrivals[j][cross_idx[j]])
                cross_idx[j] += 1

        for link_i in (0, 1):
            remaining = []
            for arr_t in in_transit[link_i]:
                if arr_t <= second:
                    main_queues[link_i + 1].append(arr_t)
                else:
                    remaining.append(arr_t)
            in_transit[link_i] = remaining

        # 2. Emergency vehicle spawn & link progression
        if second == scenario.emergency_spawn_s and amb_stage == -1:
            amb_stage = 0
            amb_next_junction = 0
            amb_junction_times["spawn_s"] = float(second)
            event_seq += 1
            sm.apply("validated", float(second), event_seq, float(second), {"junction": "J1"})
            event_seq += 1
            if simulate_broker_drop:
                sm.apply("active", float(second), event_seq, float(second), {"junctions": ["J1", "J2", "J3"]})
            else:
                sm.apply("active", float(second), event_seq, float(second), {"junctions": ["J1", "J2", "J3"], "priority": priority_enabled})

        if amb_stage == 3 and second >= amb_transit_until:
            amb_stage = amb_next_junction

        if simulate_broker_drop and sm.state == "active" and second >= scenario.emergency_spawn_s + 12:
            event_seq += 1
            sm.apply("fallback", float(second), event_seq, float(second), {"reason": "heartbeat_missed_resuming_normal"})

        # 3. Signal control per junction (normal vs safety-validated priority)
        priority_active_now = priority_enabled and sm.state == "active" and 0 <= amb_stage <= 3
        for j in range(3):
            cur = phases[j]
            wants_priority = priority_active_now and (
                j == amb_next_junction or (j == amb_next_junction + 1 and amb_stage in {j - 1, 3})
            )
            if wants_priority:
                if cur == "main_green":
                    proposed = "main_green"
                elif cur == "main_yellow":
                    proposed = "cross_green"
                elif cur == "cross_green":
                    proposed = "cross_yellow"
                else:  # cross_yellow
                    proposed = "main_green"
            else:
                proposed = desired_normal_phase(cur, phase_elapsed[j])

            decision = validator.validate(
                cur_phase=cur,
                proposed_phase=proposed,
                time_in_phase_s=phase_elapsed[j],
                priority_hold_s=priority_hold[j],
                is_priority_request=wants_priority,
            )
            if not decision.accepted and decision.reason not in {"hold_current"}:
                validator_rejections.append(
                    {"sim_time_s": second, "junction": f"J{j+1}", "cur": cur, "proposed": proposed, "reason": decision.reason}
                )

            if decision.next_phase != cur:
                phases[j] = decision.next_phase
                phase_elapsed[j] = 0
                if decision.next_phase != "main_green":
                    priority_hold[j] = 0
            else:
                phase_elapsed[j] += 1
                if cur == "main_green" and wants_priority:
                    priority_hold[j] += 1

        # 4. Serve vehicles (ambulance gets head-of-line on main_green at its current junction)
        for j in range(3):
            if phases[j] == "main_green" and next_service_s[j] <= second:
                if amb_stage == j:
                    amb_junction_times[f"J{j+1}_cleared_s"] = float(second)
                    next_service_s[j] = second + scenario.service_headway_s
                    if j < 2:
                        amb_stage = 3
                        amb_next_junction = j + 1
                        amb_transit_until = float(second + scenario.link_travel_s)
                    else:
                        amb_stage = 4
                        amb_exit_s = float(second)
                        if sm.state == "active":
                            event_seq += 1
                            sm.apply("completed", float(second), event_seq, float(second), {"cleared": "J3"})
                elif main_queues[j]:
                    arr_t = main_queues[j].pop(0)
                    non_em_main_waits.append(max(0.0, second - arr_t))
                    next_service_s[j] = second + scenario.service_headway_s
                    if j < 2:
                        in_transit[j].append(float(second + scenario.link_travel_s))
            elif phases[j] == "cross_green" and cross_queues[j] and next_service_s[j] <= second:
                arr_t = cross_queues[j].pop(0)
                non_em_cross_waits.append(max(0.0, second - arr_t))
                next_service_s[j] = second + scenario.service_headway_s

        total_q = sum(len(main_queues[j]) + len(cross_queues[j]) for j in range(3))
        all_waits_now = [max(0.0, second - arr_t) for j in range(3) for arr_t in (main_queues[j] + cross_queues[j])]
        snapshots.append(
            {
                "sim_time_s": second,
                "phase": ",".join(f"J{j+1}:{phases[j]}" for j in range(3)),
                "queue_count": total_q,
                "mean_wait_s": round(sum(all_waits_now) / len(all_waits_now), 3) if all_waits_now else 0.0,
                "j1_phase": phases[0],
                "j2_phase": phases[1],
                "j3_phase": phases[2],
                "emergency_state": sm.state,
            }
        )
        if second % frame_interval_s == 0 and 0 <= amb_stage <= 3:
            if amb_stage == 3:
                link_start = (amb_next_junction - 1) * 100
                remaining = max(0.0, amb_transit_until - second)
                progress = min(1.0, max(0.0, (scenario.link_travel_s - remaining) / scenario.link_travel_s))
                ambulance_x = round(link_start + progress * 100)
                ambulance_speed = round(100 / scenario.link_travel_s, 2)
            else:
                ambulance_x = amb_stage * 100
                ambulance_speed = 0
            frames.append({
                "sim_time_s": second,
                "payload": {
                    "vehicles": [["SYN-AMB-001", ambulance_x, 0, 0, ambulance_speed, "ambulance"]],
                    "truncated_count": 0,
                    "coordinate_system": "synthetic_corridor_meters",
                },
            })

    amb_travel_s = round(amb_exit_s - scenario.emergency_spawn_s, 3) if amb_exit_s is not None else None
    all_non_em = non_em_main_waits + non_em_cross_waits
    return {
        "scenario": asdict(scenario),
        "priority_enabled": priority_enabled,
        "emergency_vehicle_id": "SYN-AMB-001",
        "emergency_travel_time_s": amb_travel_s,
        "emergency_cleared": amb_exit_s is not None,
        "junction_clear_times_s": amb_junction_times,
        "emergency_state_final": sm.state,
        "event_history": sm.history,
        "validator_rejections_count": len(validator_rejections),
        "validator_rejections_sample": validator_rejections[:10],
        "metrics": {
            "completed_vehicles": len(all_non_em),
            "mean_vehicle_wait_s": round(sum(all_non_em) / len(all_non_em), 3) if all_non_em else None,
            "maximum_vehicle_wait_s": round(max(all_non_em), 3) if all_non_em else None,
            "main_mean_wait_s": round(sum(non_em_main_waits) / len(non_em_main_waits), 3) if non_em_main_waits else None,
            "cross_street_mean_wait_s": round(sum(non_em_cross_waits) / len(non_em_cross_waits), 3) if non_em_cross_waits else None,
            "cross_street_max_wait_s": round(max(non_em_cross_waits), 3) if non_em_cross_waits else None,
            "mean_queue_vehicles": round(sum(s["queue_count"] for s in snapshots) / len(snapshots), 3) if snapshots else 0.0,
            "maximum_queue_vehicles": max((s["queue_count"] for s in snapshots), default=0),
            "queue_sample_count": len(snapshots),
        },
        "snapshots": snapshots,
        "frames": frames,
    }


def compare_corridor_priority(scenario: CorridorScenario, frame_interval_s: int = 1) -> dict[str, Any]:
    """Compare no-priority vs safety-validated priority on identical synthetic demand."""
    baseline = simulate_corridor(scenario, priority_enabled=False, simulate_broker_drop=False, frame_interval_s=frame_interval_s)
    priority = simulate_corridor(scenario, priority_enabled=True, simulate_broker_drop=False, frame_interval_s=frame_interval_s)
    em_base = baseline["emergency_travel_time_s"]
    em_prio = priority["emergency_travel_time_s"]
    em_saved = round(em_base - em_prio, 3) if em_base is not None and em_prio is not None else None
    cross_base = baseline["metrics"]["cross_street_mean_wait_s"]
    cross_prio = priority["metrics"]["cross_street_mean_wait_s"]
    cross_delta = round(cross_prio - cross_base, 3) if cross_base is not None and cross_prio is not None else None
    return {
        "scenario_id": scenario.name,
        "seed": scenario.seed,
        "no_priority": {k: v for k, v in baseline.items() if k != "snapshots"},
        "coordinated_priority": {k: v for k, v in priority.items() if k != "snapshots"},
        "tradeoff": {
            "emergency_time_saved_s": em_saved,
            "cross_street_wait_delta_s": cross_delta,
        },
        "priority_snapshots": priority["snapshots"],
        "priority_frames": priority["frames"],
    }


def run_reliability_harness(scenario: CorridorScenario) -> dict[str, Any]:
    """Exercise all 5 fault modes locally without claiming live MQTT broker connectivity."""
    validator = SafetyValidator(
        SafetyConfig(
            min_green_s=scenario.min_green_s,
            yellow_s=scenario.yellow_s,
            max_priority_hold_s=scenario.max_priority_hold_s,
        )
    )
    # 1. Duplicate & out-of-order sequence
    sm = EmergencyStateMachine(max_age_s=30.0)
    first_ok = sm.apply("validated", 1.0, seq=1, issued_at_s=0.0)
    dup_ignored = not sm.apply("active", 2.0, seq=1, issued_at_s=0.0)
    out_of_order_ignored = not sm.apply("active", 3.0, seq=0, issued_at_s=0.0)

    # 2. Stale TTL rejection
    sm_stale = EmergencyStateMachine(max_age_s=30.0)
    stale_accepted = sm_stale.apply("validated", sim_time_s=95.0, seq=1, issued_at_s=0.0)
    stale_rejected = (not stale_accepted) and sm_stale.state == "expired"

    # 3. Illegal state transition rejected
    illegal_event_rejected = False
    try:
        EmergencyStateMachine().apply("completed", sim_time_s=5.0, seq=1, issued_at_s=0.0)
    except InvalidTransitionError:
        illegal_event_rejected = True

    # 4. Broker interruption triggers fallback & resumes normal fixed-time control
    drop_run = simulate_corridor(scenario, priority_enabled=True, simulate_broker_drop=True)
    broker_fallback_resumed = drop_run["emergency_state_final"] == "fallback"

    # 5. Conflicting / unsafe phase request rejected by SafetyValidator
    min_green_rej = validator.validate("cross_green", "cross_yellow", time_in_phase_s=4)
    illegal_phase_rej = validator.validate("cross_green", "main_green", time_in_phase_s=15)
    conflicting_phase_rejected = (not min_green_rej.accepted) and (not illegal_phase_rej.accepted)

    return {
        "harness": "local_fault_injection (no live MQTT broker)",
        "checks": {
            "duplicate_sequence_ignored": first_ok and dup_ignored,
            "out_of_order_sequence_ignored": out_of_order_ignored,
            "stale_event_ttl_rejected": stale_rejected,
            "illegal_state_transition_rejected": illegal_event_rejected,
            "broker_drop_fallback_resumed": broker_fallback_resumed,
            "conflicting_phase_validator_rejected": conflicting_phase_rejected,
        },
        "details": {
            "min_green_decision": asdict(min_green_rej),
            "illegal_phase_decision": asdict(illegal_phase_rej),
            "broker_drop_event_history": drop_run["event_history"],
        },
    }
