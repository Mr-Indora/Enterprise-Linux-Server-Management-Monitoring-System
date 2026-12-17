import unittest

from benchmarks.monitoring_soak import wait_for_recovery


class RecoveryWaitTests(unittest.TestCase):
    def test_waits_for_periodic_reconciler_to_resolve_incident(self):
        class DelayedRecoveryStore:
            def __init__(self):
                self.calls = 0

            def incidents(self, host_id):
                self.calls += 1
                status = "resolved" if self.calls >= 3 else "open"
                return [{"host_id": host_id, "status": status}]

        store = DelayedRecoveryStore()
        recovered_at = wait_for_recovery(store, "node-a", timeout_seconds=0.5, poll_interval=0.001)
        self.assertIsNotNone(recovered_at)
        self.assertGreaterEqual(store.calls, 3)

    def test_reports_timeout_when_reconciliation_never_resolves(self):
        class StuckStore:
            def incidents(self, host_id):
                return [{"host_id": host_id, "status": "open"}]

        self.assertIsNone(wait_for_recovery(
            StuckStore(), "node-a", timeout_seconds=0.003, poll_interval=0.001
        ))


if __name__ == "__main__":
    unittest.main()
