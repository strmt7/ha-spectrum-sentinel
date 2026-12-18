"""Exercise the actual portable collector image without a mapped device or network."""

import argparse
import json
import math
import re
import subprocess
from hashlib import sha256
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
from hashlib import sha256
from pathlib import Path
import numpy, SoapySDR
from collectors.continuous import CHUNK_BLOCKS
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
                  "project_license_sha256": sha256(Path("LICENSE").read_bytes()).hexdigest(),
                  "fft_chunk_blocks": CHUNK_BLOCKS,
                  "api": SoapySDR.getAPIVersion(), "abi": SoapySDR.getABIVersion(),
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


def native_reads(result, sample_format, *, faults=(), mtu=61, chunk=47):
    trace = fixture_trace(result)
    if trace[:3] != ["load", f"setup {sample_format}", "activate"] or trace[-2:] != [
        "deactivate",
        "close",
    ]:
        raise RuntimeError(f"Unexpected native stream lifecycle: {trace}")
    reads = []
    observed_faults = []
    delivered_so_far = 0
    for event in trace[3:-2]:
        if event in ("overflow", "clock discontinuity"):
            observed_faults.append((event, delivered_so_far))
            continue
        match = re.fullmatch(r"read (\d+) (\d+)", event)
        if not match:
            raise RuntimeError(f"Unexpected native stream event: {event}")
        requested, delivered = map(int, match.groups())
        if not 0 < delivered <= min(requested, chunk) or requested > mtu:
            raise RuntimeError(f"Invalid native I/Q element count: {event}")
        reads.append((requested, delivered))
        delivered_so_far += delivered
    if tuple(observed_faults) != faults:
        raise RuntimeError(f"Wrong native fault order or boundary: {observed_faults}")
    return reads


def native_continuous_recovery(image, fixture):
    result = execute(
        image,
        (
            "-B",
            "-m",
            "collectors.soapy_rx",
            "--continuous",
            "--once",
            "--stdout",
            "--device",
            f"driver={FIXTURE_DRIVER},fixture_mode=continuous_recovery",
            "--source=fixture-recovery",
            "--center-hz=100000000",
            "--rate-hz=65536",
            "--gain-db=10",
            "--fft-size=128",
            "--window-s=0.5",
        ),
        entrypoint=PYTHON,
        fixture=fixture,
    )
    reads = native_reads(
        result,
        "CF32",
        faults=(("overflow", 16_497), ("clock discontinuity", 32_960)),
        mtu=2_053,
        chunk=1_537,
    )
    if sum(delivered for _, delivered in reads) != 65_787:
        raise RuntimeError("Recovered window did not read exactly 32768 new elements")
    gaps = [
        line
        for line in result.stderr.splitlines()
        if line.startswith("Dropped RX window:")
    ]
    if gaps != [
        "Dropped RX window: Discontinuous RX read (code -4, flags 0)",
        "Dropped RX window: RX sample timestamp discontinuity",
    ]:
        raise RuntimeError(f"Continuous collector lost a native gap: {gaps}")
    frame = json.loads(result.stdout)
    capture = frame["acquisition"]
    session = capture.get("session")
    values, peaks = frame["values_db"], frame["peak_hold_db"]
    if (
        len(values) != 104
        or len(peaks) != 104
        or not all(map(math.isfinite, values + peaks))
    ):
        raise RuntimeError("Recovered native window has the wrong I/Q-derived grid")
    peak = max(range(len(values)), key=values.__getitem__)
    peak_hz = frame["start_hz"] + peak * frame["step_hz"]
    # The fixture leaves a louder tone at bin -19 in the abandoned chunks.
    discarded_index = 52 - 19
    if (
        frame["source"] != "fixture-recovery"
        or frame["unit"] != "dBFS"
        or frame["start_hz"] != 99_973_376
        or frame["step_hz"] != 512
        or peak_hz != 100_006_656
        or not math.isclose(values[peak], -6.02, abs_tol=0.03)
        or not math.isclose(peaks[peak], -6.02, abs_tol=0.03)
        or peaks[discarded_index] >= -30
        or not isinstance(session, str)
        or not re.fullmatch(r"[0-9a-f]{32}", session)
        or capture
        != {
            "mode": "continuous",
            "window_s": 0.5,
            "sequence": 3,
            "report_interval_s": 0.5,
            "session": session,
        }
    ):
        raise RuntimeError("Gap recovery did not preserve sequence or correct FFT data")
    return {
        "sequence": capture["sequence"],
        "completed_elements": 32_768,
        "peak_hz": peak_hz,
    }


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
    for mode, sample_format, frequency, storage_amplitude, tolerance in (
        ("cf32", "CF32", 100_013_000, 0.5, 0.04),
        ("cs16", "CS16", 99_981_000, 0.25, 0.04),
        ("cu8", "CU8", 100_015_000, 0.5, 0.14),
        ("cu16", "CU16", 99_978_000, 0.5, 0.04),
        ("cu32", "CU32", 100_031_000, 0.5, 0.04),
        ("cu8_reverse", "CU8", 99_985_000, 0.5, 0.14),
        ("cu16_reverse", "CU16", 100_022_000, 0.5, 0.04),
        ("cu32_reverse", "CU32", 99_969_000, 0.5, 0.04),
        ("cf64", "CF64", 99_973_000, 1.0, 0.04),
        ("cs8", "CS8", 99_984_000, 0.25, 0.14),
        ("cs32", "CS32", 100_021_000, 0.25, 0.04),
        ("cf32_reverse", "CF32", 99_987_000, 0.5, 0.04),
        ("cs16_reverse", "CS16", 100_019_000, 0.25, 0.04),
        ("cf64_reverse", "CF64", 100_027_000, 1.0, 0.04),
        ("cs8_reverse", "CS8", 100_016_000, 0.25, 0.14),
        ("cs32_reverse", "CS32", 99_979_000, 0.25, 0.04),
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
            if sample_format == "CF32" or reports_native_scale
            else ("dB relative", storage_amplitude)
        )
        # One window has half the other's amplitude. CS16 puts the louder one
        # first to distinguish peak hold from keeping only the last window.
        low_amplitude = high_amplitude / 2
        expected_mean = 10 * math.log10((low_amplitude**2 + high_amplitude**2) / 2)
        expected_peak = 20 * math.log10(high_amplitude)
        # Expected references from the fixture's declared scale, or the
        # storage conversion used by bindings without native scale output.
        scales = (
            {"CF32": 1, "CS16": 16384, "CF64": 2, "CS8": 64, "CS32": 2**30}
            if reports_native_scale
            else {"CF32": 1, "CS16": 32768, "CF64": 1, "CS8": 128, "CS32": 2**31}
        )
        scales.update(CU8=128, CU16=32768, CU32=2**31)
        if sample_format.startswith("CU") and max(values[52], peaks[52]) > -50:
            raise RuntimeError(f"Unexpected DC offset in {sample_format}")
        settings = f"soapy-burst-v1|0|{float.hex(10.0)}|{sample_format}|{float(scales[sample_format]).hex()}"
        if sample_format == "CS16":
            lna, vga = (2.0, 8.0) if mode.endswith("_reverse") else (8.0, 2.0)
            settings = settings.replace("soapy-burst-v1", "soapy-burst-v2")
            settings += f"|4c4e41={lna.hex()}|564741={vga.hex()}"
        expected_reference = sha256(settings.encode("ascii")).hexdigest()[:32]
        if (
            frame["source"] != "fixture"
            or frame["start_hz"] != 99_948_000
            or frame["step_hz"] != 1_000
            or frame["start_hz"] + peak * frame["step_hz"] != frequency
            or frame["unit"] != unit
            or frame["acquisition"]
            != {"mode": "burst", "window_s": 0.002, "reference_id": expected_reference}
            or peaks[peak] != max(peaks)
            or not math.isclose(values[peak], expected_mean, abs_tol=tolerance)
            or not math.isclose(peaks[peak], expected_peak, abs_tol=tolerance)
        ):
            raise RuntimeError(f"Incorrect native {sample_format} FFT result")
        spectra[mode] = {
            "peak_hz": frequency,
            "mean_db": values[peak],
            "peak_hold_db": peaks[peak],
            "unit": unit,
            "reads": len(reads),
        }
    invalid_formats = native_snapshot(image, fixture, "bad_formats", status=2)
    if (
        invalid_formats.stdout
        or "RX stream format list" not in invalid_formats.stderr
        or fixture_trace(invalid_formats) != ["load"]
    ):
        raise RuntimeError("Invalid native format list reached stream setup")
    invalid_gain = native_snapshot(image, fixture, "bad_gain", status=2)
    if (
        invalid_gain.stdout
        or "RX gain stage readback" not in invalid_gain.stderr
        or fixture_trace(invalid_gain) != ["load"]
    ):
        raise RuntimeError("Invalid native gain reached stream setup")
    incomplete = native_snapshot(image, fixture, "early_end", status=1)
    if (
        incomplete.stdout
        or "Discontinuous RX read (code 47, flags 6)" not in incomplete.stderr
        or native_reads(incomplete, "CF32") != [(61, 47)]
    ):
        raise RuntimeError("Premature native burst did not fail and clean up")
    rejected = native_snapshot(image, fixture, "failed_start", status=1)
    if (
        rejected.stdout
        or "Could not activate RX stream" not in rejected.stderr
        or fixture_trace(rejected) != ["load", "setup CF32", "start rejected", "close"]
    ):
        raise RuntimeError("Failed activation must close without reading or retrying")
    close_error = native_snapshot(image, fixture, "failed_close", status=1)
    if (
        close_error.stdout
        or "Could not close RX stream" not in close_error.stderr
        or sum(count for _, count in native_reads(close_error, "CF32")) != 256
    ):
        raise RuntimeError("Failed close must suppress the snapshot")
    failed = native_snapshot(image, fixture, "failed_stop", status=1)
    if (
        failed.stdout
        or "Could not deactivate RX stream" not in failed.stderr
        or sum(count for _, count in native_reads(failed, "CF32")) != 256
    ):
        raise RuntimeError("Failed shutdown must close without publishing")
    packed = native_snapshot(image, fixture, "packed_only", status=2)
    if (
        packed.stdout
        or "No supported RX stream format" not in packed.stderr
        or fixture_trace(packed) != ["load"]
    ):
        raise RuntimeError(
            "The packed-only receiver should be rejected without opening a stream"
        )
    return {
        **spectra,
        "fixture_sha256": sha256(fixture.read_bytes()).hexdigest(),
        "invalid_formats_rejected": True,
        "invalid_gain_rejected": True,
        "failed_start_rejected": True,
        "failed_close_rejected": True,
        "failed_stop_rejected": True,
        "premature_burst_rejected": True,
        "packed_only_rejected": True,
        "continuous_recovery": native_continuous_recovery(image, fixture),
    }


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
    if (native["api"], native["abi"]) != ("0.8.0", "0.8"):
        raise RuntimeError("Unexpected Soapy API or ABI")
    if native["native_modules_loaded"] != len(modules):
        raise RuntimeError("Native module load count differs from inventory")
    project_license = Path(__file__).resolve().parents[1] / "LICENSE"
    if (
        native["project_license_sha256"]
        != sha256(project_license.read_bytes()).hexdigest()
    ):
        raise RuntimeError("The image did not preserve the project license")
    if not 0 < native["fft_chunk_blocks"] * 128 <= 16_384:
        raise RuntimeError("The fault profile must cross a completed FFT batch")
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
        "test_inventory_is_bounded_even_for_duplicate_or_infinite_module_lists",
        "test_conflicting_device_options_do_not_override_the_receiver",
        "test_repeated_snapshot_options_never_enumerate",
        "test_burst_cli_uses_native_capture_when_cf32_is_not_advertised",
        "test_unsigned_offset_binary_extremes_and_midpoint",
        "test_native_cf32_normalizes_burst_and_changes_reference",
        "test_invalid_format_reports_never_open_stream_or_expose_driver_text",
        "test_gain_distribution_is_order_independent_and_distinct_from_total",
        "test_incomplete_gain_readback_rejects_before_stream_setup",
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
