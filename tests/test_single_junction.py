import unittest

from services.simulation.liferoute_sim.single_junction import Scenario, simulate, summarize


class SingleJunctionTests(unittest.TestCase):
    def setUp(self):
        self.scenario = Scenario(
            name="test", label="DEMO synthetic", duration_s=600,
            arrival_rate_per_minute=12, green_s=30, red_s=30,
            service_headway_s=2.5, seed=4,
        )

    def test_same_seed_produces_identical_records(self):
        self.assertEqual(simulate(self.scenario), simulate(self.scenario))

    def test_vehicle_waits_are_nonnegative_and_metrics_match_records(self):
        snapshots, vehicles = simulate(self.scenario)
        self.assertTrue(all(vehicle["wait_s"] >= 0 for vehicle in vehicles))
        metrics = summarize(snapshots, vehicles)
        self.assertEqual(metrics["completed_vehicles"], len(vehicles))
        self.assertEqual(metrics["queue_sample_count"], self.scenario.duration_s)

    def test_zero_demand_is_supported(self):
        quiet = Scenario(**{**self.scenario.__dict__, "arrival_rate_per_minute": 0})
        snapshots, vehicles = simulate(quiet)
        self.assertEqual(vehicles, [])
        self.assertEqual(summarize(snapshots, vehicles)["maximum_queue_vehicles"], 0)


if __name__ == "__main__":
    unittest.main()
