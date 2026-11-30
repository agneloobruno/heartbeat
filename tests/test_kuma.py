import unittest

from monitor.kuma import KumaNotifier, parse_push_urls


class KumaIntegrationTests(unittest.TestCase):
    def test_parse_push_urls_ignores_empty_values(self) -> None:
        urls = parse_push_urls(
            '{"node-1":"http://uptime-kuma:3001/api/push/token", "node-2":""}'
        )
        self.assertEqual(
            urls, {"node-1": "http://uptime-kuma:3001/api/push/token"}
        )

    def test_external_kuma_url_is_normalized_for_compose(self) -> None:
        urls = parse_push_urls(
            '{"node-1":"http://localhost:3001/api/push/real-token?status=up&msg=OK&ping="}',
            internal_base_url="http://uptime-kuma:3001",
        )
        self.assertEqual(
            urls, {"node-1": "http://uptime-kuma:3001/api/push/real-token"}
        )

    def test_invalid_configuration_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            parse_push_urls("not-json")
        with self.assertRaises(ValueError):
            parse_push_urls('{"node-1":"ftp://invalid"}')

    def test_only_configured_nodes_are_enqueued(self) -> None:
        notifier = KumaNotifier({"node-1": "http://kuma/api/push/token"})
        self.assertTrue(notifier.enqueue("node-1", "up", "ok"))
        self.assertFalse(notifier.enqueue("node-2", "up", "ok"))
        notification = notifier.queue.get_nowait()
        self.assertEqual(notification.node_id, "node-1")
        self.assertEqual(notification.status, "up")


if __name__ == "__main__":
    unittest.main()
