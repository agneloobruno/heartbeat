import unittest

from fastapi.testclient import TestClient

from monitor import main
from monitor.detector import FailureDetector


class ApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.original_detector = main.detector
        main.detector = FailureDetector(timeout=6)
        self.client = TestClient(main.app)

    def tearDown(self) -> None:
        self.client.close()
        main.detector = self.original_detector

    def test_health_and_heartbeat_flow(self) -> None:
        self.assertEqual(self.client.get("/health").json(), {"status": "ok"})
        response = self.client.post("/heartbeat", json={"node_id": "node-test"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["node"]["status"], "ONLINE")
        self.assertEqual(self.client.get("/nodes").json()[0]["node_id"], "node-test")
        self.assertEqual(len(self.client.get("/events").json()), 1)
        node_health = self.client.get("/nodes/node-test/health")
        self.assertEqual(node_health.status_code, 200)
        self.assertEqual(node_health.json()["status"], "ONLINE")

    def test_unknown_node_health_is_not_found(self) -> None:
        response = self.client.get("/nodes/missing/health")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["status"], "UNKNOWN")

    def test_root_redirects_to_uptime_kuma(self) -> None:
        response = self.client.get("/", follow_redirects=False)
        self.assertEqual(response.status_code, 307)
        self.assertEqual(response.headers["location"], main.KUMA_PUBLIC_URL)

    def test_invalid_node_id_is_rejected(self) -> None:
        response = self.client.post("/heartbeat", json={"node_id": "invalid node"})
        self.assertEqual(response.status_code, 422)


if __name__ == "__main__":
    unittest.main()
