"""Exercise the actual portable collector image without a mapped device or network."""

import argparse
import json
import re
import subprocess
from pathlib import Path
from uuid import uuid4

PYTHON = "/usr/bin/python3"
LIMITS = (
    "--rm",
    "--pull=never",
    "--network=none",
    "--read-only",
    "--cap-drop=ALL",
    "--security-opt=no-new-privileges",
    "--memory=256m",
    "--memory-swap=256m",
    "--cpus=1",
    "--pids-limit=80",
)


def execute(image, args=(), *, entrypoint=None, mount=None, status=0):
    name = f"spectrum-soapy-smoke-{uuid4().hex[:12]}"
    command = ["docker", "run", "--name", name, *LIMITS]
    if entrypoint:
        command.extend(("--entrypoint", entrypoint))
    if mount:
        command.extend(
            ("--mount", f"type=bind,source={mount.as_posix()},target=/proof,readonly")
        )
    command.extend((image, *args))
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, timeout=40, check=False
        )
    except subprocess.TimeoutExpired:
        subprocess.run(
            ["docker", "stop", "-t", "2", name],
            capture_output=True,
            timeout=12,
            check=False,
        )
        raise
    if result.returncode != status:
        raise RuntimeError(
            f"Container exited {result.returncode}, expected {status}: {result.stderr[-1200:]}"
        )
    return result


DEPENDENCIES = """import json, os
import numpy, SoapySDR
assert os.getuid() == 65534 and os.getgid() == 65534
paths = SoapySDR.listModules()
assert len(paths) >= 12
for index, path in enumerate(paths, 1):
    error = SoapySDR.loadModule(path)
    if error:
        raise RuntimeError(f'Packaged module {index} did not load: {error}')
    if any(SoapySDR.getLoaderResult(path).values()):
        raise RuntimeError(f'Packaged module {index} reported a registration error')
print(json.dumps({"native_modules_loaded": len(paths), "uid": os.getuid(), "numpy": numpy.__version__}))
"""
RX_COMMAND = (
    "snapshot",
    "--device",
    "driver=spectrum_sentinel_no_fixture",
    "--source",
    "fixture",
    "--center-hz",
    "100000000",
    "--rate-hz",
    "128000",
    "--gain-db",
    "10",
    "--stdout",
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", required=True)
    parser.add_argument("--arch", required=True, choices=("amd64", "arm64"))
    args = parser.parse_args()
    image_spec = subprocess.run(
        [
            "docker",
            "image",
            "inspect",
            "--format",
            "{{.Os}}/{{.Architecture}} {{.Config.User}}",
            args.image,
        ],
        check=True,
        text=True,
        capture_output=True,
        timeout=10,
    ).stdout.strip()
    if image_spec != f"linux/{args.arch} 65534:65534":
        raise RuntimeError("Wrong image architecture or user")
    check = execute(args.image)
    report = json.loads(check.stdout)
    expected = {
        "schema": 1,
        "mode": "software_only",
        "runtime": "software_ready",
        "soapy_abi": "0.8",
    }
    if not all(report.get(k) == v for k, v in expected.items()):
        raise RuntimeError(f"Unexpected software-only report: {report}")
    modules = report["modules"]
    if (
        len(modules) < 12
        or len(set(modules)) != len(modules)
        or any("/" in name for name in modules)
    ):
        raise RuntimeError("Missing modules or unscoped module labels")
    native = json.loads(
        execute(args.image, ("-B", "-c", DEPENDENCIES), entrypoint=PYTHON).stdout
    )
    if native["native_modules_loaded"] != len(modules):
        raise RuntimeError("Native module load count differs from inventory")
    denied = execute(args.image, RX_COMMAND, status=2)
    if denied.stdout or "--dedicated" not in denied.stderr:
        raise RuntimeError("Snapshot without dedicated consent did not fail closed")
    for duplicate in (("--device=driver=ambiguous",), ("--channel=0", "--channel=1")):
        ambiguous = execute(
            args.image, (*RX_COMMAND, "--dedicated", *duplicate), status=2
        )
        if ambiguous.stdout or "only once" not in ambiguous.stderr:
            raise RuntimeError("A repeated snapshot option did not fail closed")
    missing = execute(args.image, (*RX_COMMAND, "--dedicated"), status=2)
    if missing.stdout or "found 0" not in missing.stderr:
        raise RuntimeError("Native isolated selector did not return zero matches")
    subset = execute(
        args.image,
        (
            "-B",
            "-m",
            "unittest",
            "discover",
            "-s",
            "/proof",
            "-p",
            "test_soapy*.py",
            "-v",
        ),
        entrypoint=PYTHON,
        mount=Path(__file__).resolve().parent,
    )
    required = (
        "test_one_snapshot_emits_a_real_fft_and_releases_the_fixture",
        "test_default_reports_software_only_without_probing_receivers",
        "test_conflicting_device_options_do_not_override_the_receiver",
        "test_repeated_snapshot_options_never_enumerate",
        "test_burst_cli_uses_native_capture_when_cf32_is_not_advertised",
    )
    if (
        not re.search(r"(?m)^Ran [1-9][0-9]* tests? in ", subset.stderr)
        or subset.stderr.strip().splitlines()[-1] != "OK"
        or any(test not in subset.stderr for test in required)
    ):
        raise RuntimeError("The synthetic RX smoke did not execute tests")
    print(
        json.dumps(
            {"image_platform": args.arch, "software": report, "isolated_native": native}
        )
    )
    print(subset.stderr.strip())


if __name__ == "__main__":
    main()
