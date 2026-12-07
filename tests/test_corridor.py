import unittest
from pathlib import Path

from services.simulation.liferoute_sim.corridor import (
    CorridorScenario,
    EmergencyStateMachine,
    InvalidTransitionError,
    SafetyConfig,
    SafetyValidator,
    compare_corridor_priority,
    run_reliability_harness,
)


class CorridorTests(unittest.TestCase):
    def setUp(self):
        self.scenario = CorridorScenario.load(Path("scenarios/three_junction_corridor.json"))

    def test_safety_validator_enforces_min_green_clearance_and_max_hold(self):
        validator = SafetyValidator(SafetyConfig(min_green_s=10, yellow_s=3, max_priority_hold_s=35))
        self.assertFalse(validator.validate("main_green", "main_yellow", time_in_phase_s=4).accepted)
        self.assertFalse(validator.validate("main_green", "cross_green", time_in_phase_s=15).accepted)
        self.assertFalse(validator.validate("main_yellow", "cross_green", time_in_phase_s=1).accepted)
        self.assertTrue(validator.validate("main_yellow", "cross_green", time_in_phase_s=3).accepted)
        max_hold = validator.validate(
            "main_green",
            "main_green",
            time_in_phase_s=35,
            priority_hold_s=35,
            is_priority_request=True,
        )
        self.assertFalse(max_hold.accepted)
        self.assertEqual(max_hold.next_phase, "main_yellow")

    def test_emergency_state_machine_rejects_illegal_stale_and_out_of_order(self):
        with self.assertRaises(InvalidTransitionError):
            EmergencyStateMachine().apply("completed", sim_time_s=1.0, seq=1)

        sm = EmergencyStateMachine(max_age_s=20.0)
        self.assertTrue(sm.apply("validated", sim_time_s=5.0, seq=2, issued_at_s=0.0))
        self.assertFalse(sm.apply("active", sim_time_s=6.0, seq=1, issued_at_s=0.0))
        self.assertFalse(sm.apply("active", sim_time_s=35.0, seq=3, issued_at_s=0.0))
        self.assertEqual(sm.state, "expired")

    def test_corridor_comparison_is_deterministic_and_reports_cross_street_tradeoff(self):
        first = compare_corridor_priority(self.scenario)
        second = compare_corridor_priority(self.scenario)
        self.assertEqual(first["tradeoff"], second["tradeoff"])
        base_em = first["no_priority"]["emergency_travel_time_s"]
        prio_em = first["coordinated_priority"]["emergency_travel_time_s"]
        self.assertIsNotNone(base_em)
        self.assertIsNotNone(prio_em)
        self.assertLessEqual(prio_em, base_em)
        self.assertIsNotNone(first["coordinated_priority"]["metrics"]["cross_street_mean_wait_s"])

    def test_reliability_harness_passes_all_checks(self):
        result = run_reliability_harness(self.scenario)
        self.assertTrue(all(result["checks"].values()), msg=f"Failed checks: {result['checks']}")


if __name__ == "__main__":
    unittest.main()
