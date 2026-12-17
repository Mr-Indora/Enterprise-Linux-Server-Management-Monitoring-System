"""Launch the real local ELSM API and capture its live-data dashboard in Chromium."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import time
from urllib.request import urlopen

from playwright.sync_api import sync_playwright


ROOT = Path(__file__).resolve().parents[2]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="elsm-dashboard-") as temporary:
        database = Path(temporary) / "metrics.sqlite3"
        subprocess.run([sys.executable, "-m", "elsm.monitoring.cli", "collect",
                        "--config", str(ROOT / "config" / "monitoring.json"),
                        "--database", str(database)], cwd=ROOT, check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20)
        token = secrets.token_urlsafe(32)
        environment = {**os.environ, "ELSM_API_TOKEN": token}
        server = subprocess.Popen([sys.executable, "-m", "elsm.monitoring.cli", "serve",
                                   "--database", str(database), "--host", "127.0.0.1", "--port", "18765"],
                                  cwd=ROOT, env=environment, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL)
        try:
            deadline = time.monotonic() + 15
            while True:
                if server.poll() is not None:
                    raise RuntimeError("monitoring API exited before becoming ready")
                try:
                    with urlopen("http://127.0.0.1:18765/healthz", timeout=1) as response:
                        if response.status == 200:
                            break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise RuntimeError("monitoring API did not become ready")
                    time.sleep(0.2)
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(headless=True)
                page = browser.new_page(viewport={"width": 1440, "height": 1100}, device_scale_factor=1)
                page.goto("http://127.0.0.1:18765/", wait_until="networkidle", timeout=10000)
                page.locator("#token").fill(token)
                page.locator("#connect").click()
                page.locator("#memory").wait_for()
                deadline = time.monotonic() + 10
                while page.locator("#memory").inner_text() == "Unavailable" and time.monotonic() < deadline:
                    page.wait_for_timeout(100)
                if page.locator("#memory").inner_text() == "Unavailable":
                    raise RuntimeError("dashboard did not render live API memory data")
                page.screenshot(path=str(args.output), full_page=True)
                browser.close()
        finally:
            server.terminate()
            try:
                server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait(timeout=5)
    print("Captured the authenticated dashboard with live Linux collector data.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
