"""Run three isolated agent client processes against one temporary API instance."""

from __future__ import annotations

import http.client
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import threading
import time
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from elsm.monitoring.api import create_server
from elsm.monitoring.store import MetricsStore

class MultiNodeAgentSmoke(unittest.TestCase):
    def test_three_process_agents_authenticate_persist_and_render_inventory(self):
        with tempfile.TemporaryDirectory() as temporary:
            temp = Path(temporary)
            database = temp / "central.sqlite3"
            store = MetricsStore(str(database))
            token = "central-dashboard-" + secrets.token_urlsafe(32)
            agent_tokens = {f"ci-node-{number}": secrets.token_urlsafe(32) for number in range(1, 4)}
            server = create_server("127.0.0.1", 0, store, token, agent_tokens=agent_tokens)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            endpoint = f"http://127.0.0.1:{server.server_address[1]}/api/agent/metrics"
            config = temp / "agent.json"
            config.write_text(json.dumps({"database": ":memory:", "disk_paths": ["/"]}), encoding="utf-8")
            environment = dict(os.environ)
            environment["PYTHONPATH"] = str(ROOT)
            try:
                for node_id, credential in agent_tokens.items():
                    environment["ELSM_AGENT_TOKEN"] = credential
                    result = subprocess.run(
                        [sys.executable, "-m", "elsm.monitoring.cli", "agent-push",
                         "--config", str(config), "--node-id", node_id, "--endpoint", endpoint],
                        cwd=ROOT, env=environment, capture_output=True, text=True, timeout=15,
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    acknowledgement = json.loads(result.stdout)
                    self.assertEqual(acknowledgement["host_id"], node_id)
                    self.assertEqual(len(store.history(node_id, limit=1)), 1)
                    time.sleep(0.01)

                self.assertEqual(store.host_count(), 3)
                # An unrecognized credential cannot enroll a fourth node.
                environment["ELSM_AGENT_TOKEN"] = secrets.token_urlsafe(32)
                rejected = subprocess.run(
                    [sys.executable, "-m", "elsm.monitoring.cli", "agent-push",
                     "--config", str(config), "--node-id", "unauthorized", "--endpoint", endpoint],
                    cwd=ROOT, env=environment, capture_output=True, text=True, timeout=15,
                )
                self.assertEqual(rejected.returncode, 2)
                self.assertEqual(store.host_count(), 3)

                connection = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=3)
                connection.request("GET", "/api/hosts?limit=20", headers={"Authorization": f"Bearer {token}"})
                response = connection.getresponse()
                dashboard_inventory = json.loads(response.read())
                connection.close()
                self.assertEqual(response.status, 200)
                self.assertEqual({item["host_id"] for item in dashboard_inventory["items"]}, set(agent_tokens))
                print(json.dumps({
                    "verification": "VERIFIED IN ISOLATED INTEGRATION TEST",
                    "agent_processes": 3,
                    "central_api_processes": 1,
                    "physical_hosts": 1,
                    "metrics_samples": 3,
                    "invalid_credential_rejected": True,
                    "dashboard_inventory_nodes": 3,
                    "environment": "three independent local subprocess clients; same hosted Linux machine",
                }))
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=3)


if __name__ == "__main__":
    unittest.main(verbosity=2)
