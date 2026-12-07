import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

import services.api.db as database
from services.api.main import app


class ConsoleApiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.original_path = database.DB_PATH
        database.DB_PATH = Path(self.temp.name) / "console.sqlite3"
        self.client_context = TestClient(app)
        self.client = self.client_context.__enter__()

    def tearDown(self):
        self.client_context.__exit__(None, None, None)
        database.DB_PATH = self.original_path
        self.temp.cleanup()

    def test_startup_records_a_real_system_event(self):
        items = self.client.get("/api/v1/system-events?category=system").json()["items"]
        self.assertTrue(any(item["source_module"] == "api_process" for item in items))

    def test_run_creation_records_simulation_events_for_that_run(self):
        run = self.client.post("/api/v1/runs", json={"seed": 21}).json()
        items = self.client.get(f"/api/v1/system-events?category=simulation&run_id={run['id']}").json()["items"]
        self.assertTrue(items)
        self.assertTrue(all(item["category"] == "simulation" and item["run_id"] == run["id"] for item in items))

    def test_category_filter_excludes_other_categories(self):
        self.client.post("/api/v1/runs", json={"seed": 22})
        items = self.client.get("/api/v1/system-events?category=simulation").json()["items"]
        self.assertTrue(items)
        self.assertTrue(all(item["category"] == "simulation" for item in items))

    def test_ai_filter_is_empty_without_ai_activity(self):
        items = self.client.get("/api/v1/system-events?category=AI").json()["items"]
        self.assertEqual(items, [])

    def test_system_events_reject_invalid_limit(self):
        self.assertEqual(self.client.get("/api/v1/system-events?limit=0").status_code, 422)

    def test_vision_status_reports_unavailable_without_detections(self):
        body = self.client.get("/api/v1/vision/status").json()
        self.assertEqual(body["status"], "unavailable")
        self.assertEqual(body["detections"], [])
        self.assertIsNone(body["frames_per_second"])


if __name__ == "__main__":
    unittest.main()
