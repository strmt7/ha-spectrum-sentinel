"""Hosted, synthetic visual checks for the shipped sidebar. No Home Assistant access."""

import argparse
import base64
import json
import os
import shutil
import socket
import struct
import subprocess
import time
from pathlib import Path
from urllib.request import ProxyHandler, Request, build_opener

FIXTURE = Path(__file__).with_name("sidebar_preview.html").resolve()
HTTP = build_opener(ProxyHandler({}))


def request(origin, route, data=None, method=None):
    req = Request(
        origin + route,
        data=json.dumps(data).encode() if data is not None else None,
        headers={"Content-Type": "application/json"},
        method=method,
    )
    with HTTP.open(req, timeout=15) as response:
        raw = response.read(6 * 1024 * 1024 + 1)
    if len(raw) > 6 * 1024 * 1024:
        raise ValueError("WebDriver response exceeded limit")
    return json.loads(raw)["value"]


CHECK = """
const [mode, dark, tab, width, height, narrow] = arguments;
const next = arguments[arguments.length - 1];
const panel = loadFixture(mode, dark);
const root = panel.shadowRoot;
requestAnimationFrame(() => requestAnimationFrame(() => {
  root.querySelector(`#tab-${tab}`).click();
  requestAnimationFrame(async () => {
    await document.fonts.ready;
    const transitions = Array.from(root.querySelectorAll('button, select, .action'))
      .flatMap(node => node.getAnimations().map(animation => animation.finished));
    await Promise.allSettled(transitions);
    requestAnimationFrame(verify);
  });
}));
function verify() {
  const fail = (why) => next({ error: why });
  const visible = target => {
    if (!target) return false;
    const bounds = target.getBoundingClientRect();
    const style = getComputedStyle(target);
    return bounds.width > 0 && bounds.height > 0 && style.visibility === 'visible' && Number(style.opacity) > 0;
  };
  const pathDrawn = (path, attribute) => visible(path) && (path.getAttribute('d') || '').length > 12
    && getComputedStyle(path)[attribute] !== 'none';
  if (root.querySelectorAll('[role=tabpanel]:not([hidden])').length !== 1) return fail('Several workspaces visible');
  if (root.querySelector(`#tab-${tab}`).getAttribute('aria-selected') !== 'true') return fail('Tab is not announced');
  const expectedColumns = narrow ? 1 : 2;
  if (tab === 'overview') {
    const marks = ['#trend .trend-wifi', '#trend .trend-ble'];
    const grid = root.querySelector('.overview-layout');
    if (getComputedStyle(grid).gridTemplateColumns.trim().split(/\\s+/).length !== expectedColumns) return fail('Unexpected overview layout');
    if (mode === 'empty' ? !visible(root.querySelector('#trend-empty')) || root.querySelector('#trend path') !== null :
        !marks.every(sel => pathDrawn(root.querySelector(sel), 'stroke'))) return fail('Wrong activity state');
  }
  if (tab === 'sources') {
    const graph = root.querySelector(mode === 'empty' ? '#wifi-band-viz meter' : '#wifi-channel-viz meter');
    if (!visible(graph) || graph.value !== (mode === 'empty' ? 13 : 11)) return fail('Wrong Wi-Fi chart');
    const busy = root.querySelector('#wifi-busy-viz');
    const meter = root.querySelector('#wifi-busy-meter');
    if (busy.hidden !== (mode === 'empty') || (mode !== 'empty' && (!visible(meter) || meter.value !== 18.2 || meter.max !== 100))) return fail('Wrong busy-time chart');
  }
  if (tab === 'spectrum' && (!pathDrawn(root.querySelector('#trace path.current'), 'stroke') ||
      !Array.from(root.querySelectorAll('#waterfall path.heat')).some(path => pathDrawn(path, 'fill')))) return fail('Missing live traces');
  if (innerWidth !== width || innerHeight !== height || Math.abs(visualViewport.scale - 1) > .01 ||
      document.documentElement.scrollWidth > innerWidth + 1) return fail('Wrong viewport or horizontal overflow');
  if (getComputedStyle(panel).colorScheme !== (dark ? 'dark' : 'light')) return fail('Home Assistant theme not applied');
  next({ view: tab, width, mode });
}
"""

# Remove only a graph's marks without reflowing the page. Screenshots must
# differ, then match the original after restoration, so invisible or clipped
# marks cannot pass solely on DOM geometry. All modifications are fixture-only.
TOGGLE_MARKS = """
const [selector, hidden] = arguments;
const done = arguments[arguments.length - 1];
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
root.getElementById('fixture-mark-mask')?.remove();
if (hidden) {
  // Keep the mask on the shadow root across redraws, not on retired SVG nodes.
  const mask = document.createElement('style');
  mask.id = 'fixture-mark-mask';
  mask.textContent = `${selector} { visibility: hidden !important; }`;
  root.append(mask);
}
requestAnimationFrame(() => requestAnimationFrame(() => {
  const nodes = Array.from(root.querySelectorAll(selector));
  const expected = hidden ? 'hidden' : 'visible';
  done({ count: nodes.length, correct: nodes.every(node => getComputedStyle(node).visibility === expected) });
}));
"""


def screenshot(root, session, width, height):
    raw = base64.b64decode(request(root, session + "/screenshot"), validate=True)
    if (
        len(raw) < 5000
        or raw[:8] != b"\x89PNG\r\n\x1a\n"
        or struct.unpack_from(">II", raw, 16) != (width, height)
    ):
        raise ValueError("Invalid viewport capture")
    return raw


def exercise(root, session, output):
    def post(route, data):
        return request(root, session + route, data)

    post("/url", {"url": FIXTURE.as_uri()})
    if (
        post("/execute/sync", {"script": "return typeof loadFixture", "args": []})
        != "function"
    ):
        raise AssertionError("The shipped panel fixture did not load")
    cases = (
        ("overview-desktop", "activity", False, "overview", 1360, 880),
        ("wifi-desktop", "activity", False, "sources", 1360, 1050),
        ("spectrum-desktop", "live", True, "spectrum", 1360, 1080),
        ("overview-phone", "activity", True, "overview", 390, 920),
        ("overview-empty-phone", "empty", False, "overview", 390, 920),
        ("wifi-no-cache-phone", "empty", True, "sources", 390, 1040),
    )
    marks = {
        ("overview", "activity"): ("#trend .trend-wifi", "#trend .trend-ble"),
        ("sources", "activity"): ("#wifi-channel-viz meter", "#wifi-busy-meter"),
        ("sources", "empty"): ("#wifi-band-viz meter",),
        ("spectrum", "live"): ("#trace path.current", "#waterfall path.heat"),
    }
    for name, mode, dark, page, width, height in cases:
        post(
            "/goog/cdp/execute",
            {
                "cmd": "Emulation.setDeviceMetricsOverride",
                "params": {
                    "width": width,
                    "height": height,
                    "deviceScaleFactor": 1,
                    "mobile": width < 700,
                },
            },
        )
        result = post(
            "/execute/async",
            {"script": CHECK, "args": [mode, dark, page, width, height, width < 700]},
        )
        if result != {"view": page, "mode": mode, "width": width}:
            raise AssertionError((name, result))
        raw = screenshot(root, session, width, height)
        for selector in marks.get((page, mode), ()):
            masked = post(
                "/execute/async", {"script": TOGGLE_MARKS, "args": [selector, True]}
            )
            try:
                if not masked["count"] or not masked["correct"]:
                    raise AssertionError(f"{name}: could not mask {selector}")
                hidden = screenshot(root, session, width, height)
            finally:
                restored = post(
                    "/execute/async",
                    {"script": TOGGLE_MARKS, "args": [selector, False]},
                )
            if restored["count"] != masked["count"] or not restored["correct"]:
                raise AssertionError(f"{name}: could not restore {selector}")
            if hidden == raw:
                raise AssertionError(
                    f"{name}: {selector} contributed no visible pixels"
                )
            if screenshot(root, session, width, height) != raw:
                raise AssertionError(
                    f"{name}: unstable capture after restoring {selector}"
                )
        (output / f"{name}.png").write_bytes(raw)
        print(f"PASS: {name} at {width}×{height}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if (
        os.environ.get("GITHUB_ACTIONS") != "true"
        or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted"
    ):
        parser.error("This check launches a browser only on a GitHub-hosted runner")
    driver = shutil.which("chromedriver")
    if driver is None:
        parser.error("The runner must provide ChromeDriver on PATH")
    args.output.mkdir(parents=True, exist_ok=False)
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    origin = f"http://127.0.0.1:{port}"
    with subprocess.Popen(
        [driver, f"--port={port}"], stdin=subprocess.DEVNULL
    ) as process:
        session = None
        try:
            for _ in range(40):
                if process.poll() is not None:
                    raise RuntimeError("ChromeDriver exited")
                try:
                    if request(origin, "/status")["ready"]:
                        break
                except OSError:
                    pass
                time.sleep(0.125)
            else:
                raise TimeoutError("ChromeDriver did not start")
            result = request(
                origin,
                "/session",
                {
                    "capabilities": {
                        "alwaysMatch": {
                            "browserName": "chrome",
                            "timeouts": {"script": 8000, "pageLoad": 8000},
                            "goog:chromeOptions": {
                                "args": [
                                    "--headless",
                                    "--disable-background-networking",
                                    "--disable-dev-shm-usage",
                                    "--no-first-run",
                                    "--hide-scrollbars",
                                ]
                            },
                        }
                    }
                },
            )
            session_id = result["sessionId"]
            if not session_id.isalnum() or len(session_id) > 64:
                raise ValueError("Unexpected WebDriver session ID")
            session = "/session/" + session_id
            exercise(origin, session, args.output)
        finally:
            try:
                if session is not None:
                    request(origin, session, method="DELETE")
            finally:
                process.terminate()
                try:
                    process.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=4)


if __name__ == "__main__":
    main()
