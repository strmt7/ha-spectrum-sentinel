"""Exercise the actual portable collector image without a mapped device or network."""

import argparse
import json
import math
import re
import subprocess
from pathlib import Path
from uuid import uuid4

PYTHON = "/usr/bin/python3"
FIXTURE_MODULE = "libSpectrumSentinelFixture.so"
FIXTURE_DRIVER = "spectrum_sentinel_ci"
FIXTURE_TRACE = "spectrum-native:"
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


def execute(image, args=(), *, entrypoint=None, mount=None, fixture=None, status=0):
    name = f"spectrum-soapy-smoke-{uuid4().hex[:12]}"
    command = ["docker", "run", "--name", name, *LIMITS]
    if entrypoint:
        command.extend(("--entrypoint", entrypoint))
    if mount:
        command.extend(
            ("--mount", f"type=bind,source={mount.as_posix()},target=/proof,readonly")
        )
    if fixture:
        command.extend(
            (
                "--mount",
                f"type=bind,source={fixture.as_posix()},target=/native/{FIXTURE_MODULE},readonly",
                "--env",
                "SOAPY_SDR_PLUGIN_PATH=/native",
            )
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


DEPENDENCIES = """import json, os, shutil
from pathlib import Path
import numpy, SoapySDR
assert os.getuid() == 65534 and os.getgid() == 65534
assert shutil.which('c++') is None and not Path('tests').exists() and not Path('/native').exists()
paths = SoapySDR.listModules()
assert len(paths) >= 12
for index, path in enumerate(paths, 1):
    error = SoapySDR.loadModule(path)
    if error:
        raise RuntimeError(f'Packaged module {index} did not load: {error}')
    if any(SoapySDR.getLoaderResult(path).values()):
        raise RuntimeError(f'Packaged module {index} reported a registration error')
print(json.dumps({"native_modules_loaded": len(paths), "uid": os.getuid(), "numpy": numpy.__version__,
                  "reports_native_scale": hasattr(SoapySDR, "NativeStreamFormat")}))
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


def fixture_trace(result):
    return [
        line.removeprefix(FIXTURE_TRACE)
        for line in result.stderr.splitlines()
        if line.startswith(FIXTURE_TRACE)
    ]


def native_snapshot(image, fixture, mode, *, status=0, dedicated=True):
    selector = f"driver={FIXTURE_DRIVER},fixture_mode={mode}"
    args = (
        *RX_COMMAND[:2],
        selector,
        *RX_COMMAND[3:],
        "--fft-size=128",
        "--averages=2",
    )
    if dedicated:
        args += ("--dedicated",)
    return execute(image, args, fixture=fixture, status=status)


def native_reads(result, sample_format):
    trace = fixture_trace(result)
    if trace[:3] != ["load", f"setup {sample_format}", "activate"] or trace[-2:] != [
        "deactivate",
        "close",
    ]:
        raise RuntimeError(f"Unexpected native stream lifecycle: {trace}")
    reads = []
    for event in trace[3:-2]:
        match = re.fullmatch(r"read (\d+) (\d+)", event)
        if not match:
            raise RuntimeError(f"Unexpected native stream event: {event}")
        requested, delivered = map(int, match.groups())
        if not 0 < delivered <= min(requested, 47) or requested > 61:
            raise RuntimeError(f"Invalid native I/Q element count: {event}")
        reads.append((requested, delivered))
    return reads


def native_rx(image, fixture, reports_native_scale):
    check = execute(image, fixture=fixture)
    if FIXTURE_MODULE not in json.loads(check.stdout)["modules"] or fixture_trace(
        check
    ):
        raise RuntimeError("Software check did not list the fixture without loading it")
    denied = native_snapshot(image, fixture, "cf32", status=2, dedicated=False)
    if denied.stdout or "--dedicated" not in denied.stderr or fixture_trace(denied):
        raise RuntimeError("Consent check reached the native fixture")
    spectra = {}
    for mode, sample_format, frequency in (
        ("cf32", "CF32", 100_013_000),
        ("cs16", "CS16", 99_981_000),
    ):
        result = native_snapshot(image, fixture, mode)
        reads = native_reads(result, sample_format)
        if sum(delivered for _, delivered in reads) != 256 or not any(
            delivered < requested for requested, delivered in reads
        ):
            raise RuntimeError(
                f"Capture did not complete multiple short reads: {reads}"
            )
        frame = json.loads(result.stdout)
        values, peaks = frame["values_db"], frame["peak_hold_db"]
        if (
            len(values) != 104
            or len(peaks) != len(values)
            or not all(math.isfinite(value) for value in (*values, *peaks))
        ):
            raise RuntimeError(f"Wrong native {sample_format} FFT grid")
        peak = max(range(len(values)), key=values.__getitem__)
        unit, high_amplitude = (
            ("dBFS", 0.5)
            if mode == "cf32" or reports_native_scale
            else ("dB relative", 0.25)
        )
        # One window has half the other's amplitude. CS16 puts the louder one
        # first to distinguish peak hold from keeping only the last window.
        low_amplitude = high_amplitude / 2
        expected_mean = 10 * math.log10((low_amplitude**2 + high_amplitude**2) / 2)
        expected_peak = 20 * math.log10(high_amplitude)
        if (
            frame["source"] != "fixture"
            or frame["start_hz"] != 99_948_000
            or frame["step_hz"] != 1_000
            or frame["start_hz"] + peak * frame["step_hz"] != frequency
            or frame["unit"] != unit
            or frame["acquisition"] != {"mode": "burst", "window_s": 0.002}
            or peaks[peak] != max(peaks)
            or not math.isclose(values[peak], expected_mean, abs_tol=0.04)
            or not math.isclose(peaks[peak], expected_peak, abs_tol=0.04)
        ):
            raise RuntimeError(f"Incorrect native {sample_format} FFT result")
        spectra[mode] = {
            "peak_hz": frequency,
            "mean_db": values[peak],
            "peak_hold_db": peaks[peak],
            "unit": unit,
            "reads": len(reads),
        }
    incomplete = native_snapshot(image, fixture, "early_end", status=1)
    if (
        incomplete.stdout
        or "Discontinuous RX read (code 47, flags 6)" not in incomplete.stderr
        or native_reads(incomplete, "CF32") != [(61, 47)]
    ):
        raise RuntimeError("Premature native burst did not fail and clean up")
    return {**spectra, "premature_burst_rejected": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", required=True)
    parser.add_argument("--arch", required=True, choices=("amd64", "arm64"))
    parser.add_argument("--native-fixture", required=True, type=Path)
    args = parser.parse_args()
    fixture = args.native_fixture
    if (
        fixture.name != FIXTURE_MODULE
        or fixture.is_symlink()
        or not fixture.is_file()
        or not fixture.stat().st_size
    ):
        parser.error(f"--native-fixture must name a built {FIXTURE_MODULE} file")
    fixture = fixture.resolve()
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
        or FIXTURE_MODULE in modules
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
    missing = native_snapshot(args.image, None, "cf32", status=2)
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
    stream = native_rx(args.image, fixture, native["reports_native_scale"])
    print(
        json.dumps(
            {
                "image_platform": args.arch,
                "software": report,
                "isolated_native": native,
                "native_stream": stream,
            }
        )
    )
    print(subset.stderr.strip())


if __name__ == "__main__":
    main()
