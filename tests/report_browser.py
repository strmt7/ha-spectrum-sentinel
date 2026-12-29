"""Compare source navigation with the same synthetic reports in hosted Chrome."""

import json
import math
import os
import statistics
import subprocess
import sys
import tempfile
from hashlib import sha256
from pathlib import Path

from installed_browser import PANEL, shell
from sidebar_browser import request, run_hosted_browser

# Last panel before direct navigation put the selected report first.
BEFORE = "7d1884fb553c397a6b48fa8ecdd0d0794972c2ae"
SCRIPT = Path(__file__).with_name("report_timing.js").read_text(encoding="utf-8")
SCRIPT += """
const done = arguments[arguments.length - 1];
measureReports(arguments[0]).then(done, error => done(error.message));
"""


def distribution(samples):
    """Match the nearest-rank percentiles in the Node comparison."""
    if len(samples) != 21 or not all(
        math.isfinite(value) and value >= 0 for value in samples
    ):
        raise ValueError(f"Invalid report samples: {samples}")
    return statistics.median(samples), sorted(samples)[19]


def exercise(origin, session, output):
    def post(path, data):
        return request(origin, session + path, data)

    fixture = json.load(sys.stdin)
    if fixture["mode"] != "reports":
        raise ValueError("Expected the report comparison fixture")
    current = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    if current != os.environ["GITHUB_SHA"]:
        raise ValueError("Unexpected revision")
    pages = {}
    for revision in (BEFORE, current):
        source = subprocess.check_output(["git", "show", f"{revision}:{PANEL}"])
        digest = sha256(source).hexdigest()
        pages[revision] = shell(output, revision, source, digest)
        print(f"Chrome revision {revision} panel SHA256 {digest}")
    for width, height in ((1360, 900), (360, 800)):
        post(
            "/goog/cdp/execute",
            {
                "cmd": "Emulation.setDeviceMetricsOverride",
                "params": {
                    "width": width,
                    "height": height,
                    "mobile": width == 360,
                    "deviceScaleFactor": 1,
                },
            },
        )
        for pair in range(4):
            for revision in reversed(pages) if pair % 2 else pages:
                post("/url", {"url": pages[revision]})
                samples = post(
                    "/execute/async",
                    {"script": SCRIPT, "args": [fixture["payload"]]},
                )
                if isinstance(samples, str):
                    raise AssertionError(samples)
                update, reopen = zip(*samples, strict=True)
                print(
                    f"Chrome {width}px pair {pair + 1} {revision[:7]} "
                    f"refresh {distribution(update)} reopen {distribution(reopen)} "
                    f"ms (median, p95) {json.dumps(samples)}",
                    flush=True,
                )
    logs = post("/se/log", {"type": "browser"})
    if logs:
        raise AssertionError(f"Browser warnings or errors: {logs[:3]}")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        run_hosted_browser(Path(directory) / "comparison", exercise)
