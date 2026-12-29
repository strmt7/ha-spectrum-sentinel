"""Walk real Home Assistant menus in hosted Chrome with a disposable Core."""

import argparse
import os
import re
import secrets
import select
import socket
import subprocess
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

from sidebar_browser import (
    capture_viewport,
    request,
    run_hosted_browser,
    save_capture,
    select_at,
)

SCRIPT = Path(__file__).with_name("frontend_controls.js").read_text(encoding="utf-8")
ROOT = Path(__file__).resolve().parents[1]


def checkpoint(core, command, expected):
    core.stdin.write(command + b"\n")
    core.stdin.flush()
    if not select.select([core.stdout], [], [], 40)[0]:
        raise TimeoutError(f"Core did not reach {expected}")
    if core.stdout.readline(80).strip() != expected.encode("ascii"):
        raise AssertionError(f"Core did not confirm {expected}")


@contextmanager
def test_home():
    """Only the disposable socket directory is writable by the test UID."""
    image = os.environ["HA_IMAGE"]
    if not re.fullmatch(
        r"ghcr.io/home-assistant/home-assistant@sha256:[0-9a-f]{64}", image
    ):
        raise ValueError("A pinned Core image is required")
    candidate = Path(os.environ["RUNNER_TEMP"]) / "spectrum-release/current"
    with tempfile.TemporaryDirectory(prefix="spectrum-", dir="/tmp") as directory:
        name = "spectrum-frontend-" + secrets.token_hex(8)
        command = [
            "docker",
            "run",
            "--pull=never",
            "--rm",
            "--init",
            "-i",
            "--name",
            name,
            "--network",
            "none",
            "--memory=768m",
            "--memory-swap=768m",
            "--cpus=1",
            "--pids-limit=96",
            "--cap-drop=ALL",
            "--security-opt",
            "no-new-privileges",
            "--user",
            f"{os.getuid()}:{os.getgid()}",
            "--read-only",
            "--tmpfs",
            "/tmp:rw,nosuid,nodev,size=96m",
            "--env",
            "HOME=/tmp",
            "--mount",
            f"type=bind,source={ROOT}/tests,target=/src/tests,readonly",
            "--mount",
            f"type=bind,source={ROOT}/custom_components,target=/src/custom_components,readonly",
            "--mount",
            f"type=bind,source={candidate},target=/candidate,readonly",
            "--mount",
            f"type=bind,source={directory},target=/fixture",
            "--env",
            "EXPECTED_CORE",
            "--entrypoint",
            "python3",
            image,
            "-B",
            "/src/tests/ha_frontend.py",
        ]
        password = secrets.token_urlsafe(32)
        with subprocess.Popen(
            command, stdin=subprocess.PIPE, stdout=subprocess.PIPE
        ) as core:
            try:
                checkpoint(core, password.encode("ascii"), "READY")
                with loopback_page(Path(directory) / "frontend.sock") as url:
                    yield core, password, url
                core.stdin.write(b"finished\n")
                core.stdin.flush()
                if core.wait(timeout=20):
                    raise AssertionError("Test home did not shut down cleanly")
            finally:
                if core.poll() is None:
                    core.stdin.close()
                    try:
                        core.wait(timeout=8)
                    except subprocess.TimeoutExpired:
                        subprocess.run(
                            ["docker", "stop", "-t", "3", name], check=True, timeout=12
                        )


@contextmanager
def loopback_page(path):
    """Linux socket activation, owned by this process. No system service."""
    assert path.is_socket() and path.stat().st_uid == os.getuid()
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    command = [
        "systemd-socket-activate",
        f"--listen=127.0.0.1:{port}",
        "--",
        "/usr/lib/systemd/systemd-socket-proxyd",
        "--connections-max=24",
        str(path),
    ]
    with subprocess.Popen(command, stdin=subprocess.DEVNULL) as forwarder:
        try:
            for _ in range(50):
                if forwarder.poll() is not None:
                    raise RuntimeError("The test listener exited")
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=0.25):
                        break
                except ConnectionRefusedError:
                    time.sleep(0.1)
            else:
                raise TimeoutError("The test listener never became ready")
            yield f"http://127.0.0.1:{port}/spectrum-observatory"
        finally:
            forwarder.terminate()
            try:
                forwarder.wait(timeout=4)
            except subprocess.TimeoutExpired:
                forwarder.kill()


def exercise(origin, session, output):
    def post(path, data):
        return request(origin, session + path, data)

    def js(script, *args):
        return post("/execute/sync", {"script": script, "args": args})

    def locate(step, action="ready"):
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            value = js(
                SCRIPT + "\nreturn frontendControl(...arguments);", step, action, width
            )
            if isinstance(value, dict) and "failure" in value:
                raise AssertionError(value["failure"])
            if value:
                return value
            time.sleep(0.15)
        stages = js(SCRIPT + "\nreturn frontendControl(null, 'diagnose');")
        raise TimeoutError(f"Could not reach {step} at {width}px. Page {stages}")

    def press(step):
        point = locate(step, "point")
        # A drawer or expansion can move a visible control during a transition.
        for _ in range(10):
            time.sleep(0.1)
            updated = locate(step, "point")
            if updated == point:
                select_at(post, width, *point)
                return
            point = updated
        raise AssertionError(f"Control still moving at {step}")

    def capture(step):
        # Wait for the shell as well as the panel. Do not retain login screens.
        settled = post(
            "/execute/async",
            {
                "script": """
              const done = arguments[0];
              const tick = () => new Promise(resolve => requestAnimationFrame(resolve));
              (async () => {
                await document.fonts.ready;
                for (let i = 0; i < 80; i++) {
                  await tick();
                  if (document.getAnimations().some(item => item.playState === 'running' &&
                      Number.isFinite(item.effect?.getComputedTiming().endTime))) continue;
                  await tick();
                  done(!document.querySelector('ha-authorize'));
                  return;
                }
                done(false);
              })();
            """,
                "args": [],
            },
        )
        if not settled:
            raise AssertionError("Home Assistant is still animating")
        save_capture(
            output / f"{step}-{width}.png",
            capture_viewport(origin, session, width, height),
        )

    with test_home() as (core, password, url):
        for width, height in ((1360, 900), (360, 800)):
            desktop = width == 1360
            post(
                "/goog/cdp/execute",
                {
                    "cmd": "Emulation.setDeviceMetricsOverride",
                    "params": {
                        "width": width,
                        "height": height,
                        "mobile": not desktop,
                        "deviceScaleFactor": 1,
                    },
                },
            )
            if desktop:
                post("/url", {"url": url})
                for field, text in (("username", "operator"), ("password", password)):
                    element = locate(field, "input")[
                        "element-6066-11e4-a52e-4f735466cecf"
                    ]
                    post(f"/element/{element}/value", {"text": text})
                press("login")
                press("loopback")
            try:
                locate("overview")
                locate("settings", "point")
                capture("overview")
                press("latest")
                locate("event")
                capture("event")
                if not desktop:
                    press("views")
                    locate("overview-tab", "point")
                    capture("views")
                press("overview-tab")
                locate("overview")
                if not desktop:
                    press("menu")
                    locate("current-sidebar", "point")
                    capture("drawer")
                    # The drawer closes on a route change. Visit Settings
                    # first so this also tests returning from another page.
                    press("config")
                    press("config-menu")
                    press("sidebar")
                    locate("overview")
                press("settings")
                locate("configure", "point")
                capture("integration")
                press("configure")
                locate("warning")
                locate("enabled")
                capture("options")
                press("signals")
                locate("sensor", "point")
                capture("sensors")
                press("receivers")
                locate("watch", "point")
                capture("watch")
                if not desktop:
                    press("enabled")
                    locate("disabled")
                press("submit")
                locate("finish")
                capture("saved")
                if desktop:
                    checkpoint(core, b"unchanged", "PRESERVED")
                else:
                    checkpoint(core, b"changed", "RESET")
                press("finish")
                if desktop:
                    press("sidebar")
                    locate("overview")
                else:
                    # Let Home Assistant finish closing the dialog and use
                    # its own back navigation, including the dialog history.
                    press("back")
                    locate("reset")
                capture("returned")
            except Exception:
                if js("return Boolean(document.querySelector('home-assistant'))"):
                    capture("interrupted")
                raise
            print(
                f"PASS: native Home Assistant settings and return at {width}px",
                flush=True,
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("output", type=Path)
    run_hosted_browser(parser.parse_args().output, exercise)
