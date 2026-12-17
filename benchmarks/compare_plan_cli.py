"""Alternating same-runner benchmark for the safe, read-only ELSM plan command."""

from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import random
import statistics
import subprocess
import sys
import tempfile
import time


def summarize(values: list[float]) -> dict[str, float]:
    ordered = sorted(values)
    p95 = ordered[max(0, math.ceil(0.95 * len(ordered)) - 1)]
    return {"runs": len(values), "median_ms": round(statistics.median(values), 2),
            "p95_ms": round(p95, 2), "min_ms": round(ordered[0], 2),
            "max_ms": round(ordered[-1], 2)}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=25)
    parser.add_argument("--base-ref", default="origin/main")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if not 10 <= args.runs <= 100:
        parser.error("--runs must be from 10 to 100")

    repo = Path(__file__).resolve().parents[1]
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, check=True,
                          capture_output=True, text=True).stdout.strip()
    baseline = subprocess.run(["git", "rev-parse", args.base_ref], cwd=repo, check=True,
                              capture_output=True, text=True).stdout.strip()
    with tempfile.TemporaryDirectory(prefix="elsm-plan-benchmark-") as temporary:
        root = Path(temporary)
        archive = subprocess.run(["git", "archive", baseline], cwd=repo, check=True,
                                 capture_output=True).stdout
        import io
        import tarfile
        with tarfile.open(fileobj=io.BytesIO(archive), mode="r:") as bundle:
            bundle.extractall(root / "baseline", filter="data")
        revisions = {"main": root / "baseline", "feature": repo}
        output_dirs = {name: root / name for name in revisions}
        for path in output_dirs.values():
            (path / "reports").mkdir(parents=True)
            (path / "logs").mkdir(parents=True)
        order = ["main", "feature"] * args.runs
        random.Random(20261213).shuffle(order)
        measurements = {"main": [], "feature": []}
        for name in order:
            cwd = revisions[name]
            write_root = output_dirs[name]
            command = [sys.executable, str(cwd / "bin" / "elsm"), "plan",
                       "--report-dir", str(write_root / "reports"),
                       "--log-file", str(write_root / "logs" / "automation.log")]
            started = time.perf_counter()
            subprocess.run(command, cwd=cwd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           check=True, timeout=15, env={**os.environ, "PYTHONUTF8": "1"})
            measurements[name].append((time.perf_counter() - started) * 1000)

    result = {
        "workload": "elsm plan; 10 static plan entries; report and log writes enabled",
        "method": "alternating randomized revision order; one Python interpreter; isolated temporary output directories",
        "runtime": {"platform": sys.platform, "python": sys.version.split()[0]},
        "revisions": {"main": baseline, "feature": head},
        "results": {name: summarize(values) for name, values in measurements.items()},
        "limitations": ["single GitHub-hosted runner; runner variance applies",
                        "does not benchmark monitoring, backup/restore, or multi-host capacity"],
    }
    encoded = json.dumps(result, indent=2, sort_keys=True)
    print(encoded)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(encoded + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
