import unittest

from monitor.detector import FailureDetector


class FakeClock:
    def __init__(self, value: float = 100.0) -> None:
        self.value = value

    def __call__(self) -> float:
        return self.value

    def advance(self, seconds: float) -> None:
        self.value += seconds


class FailureDetectorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.clock = FakeClock()
        self.wall_clock = FakeClock(1_700_000_000.0)
        self.detector = FailureDetector(
            timeout=6, clock=self.clock, wall_clock=self.wall_clock
        )

    def test_timeout_and_recovery(self) -> None:
        self.detector.heartbeat("node-1")
        self.clock.advance(6)
        self.assertEqual(self.detector.scan(), ["node-1"])
        self.assertEqual(self.detector.nodes()[0]["status"], "SUSPECT")

        self.detector.heartbeat("node-1")
        self.assertEqual(self.detector.nodes()[0]["status"], "ONLINE")
        self.assertEqual(len(self.detector.events()), 3)

    def test_one_failure_does_not_affect_another_node(self) -> None:
        self.detector.heartbeat("node-1")
        self.clock.advance(4)
        self.detector.heartbeat("node-2")
        self.clock.advance(2)
        self.detector.scan()

        states = {node["node_id"]: node["status"] for node in self.detector.nodes()}
        self.assertEqual(states, {"node-1": "SUSPECT", "node-2": "ONLINE"})

    def test_new_heartbeat_renews_last_seen(self) -> None:
        self.detector.heartbeat("node-1")
        self.clock.advance(5)
        self.detector.heartbeat("node-1")
        self.clock.advance(5)
        self.detector.scan()

        node = self.detector.nodes()[0]
        self.assertEqual(node["status"], "ONLINE")
        self.assertEqual(node["age_seconds"], 5.0)

    def test_timeout_boundary_is_inclusive(self) -> None:
        self.detector.heartbeat("node-1")
        self.clock.advance(5.99)
        self.assertEqual(self.detector.scan(), [])
        self.clock.advance(0.01)
        self.assertEqual(self.detector.scan(), ["node-1"])

    def test_repeated_scan_does_not_duplicate_event(self) -> None:
        self.detector.heartbeat("node-1")
        self.clock.advance(10)
        self.detector.scan()
        self.detector.scan()
        self.assertEqual(len(self.detector.events()), 2)


if __name__ == "__main__":
    unittest.main()
