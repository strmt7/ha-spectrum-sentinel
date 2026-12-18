"""Contract for importing existing Wi-Fi driver FFT records, without radio I/O."""

import io
import json
import os
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from collectors.ath_fft import (
    _linux_file_path,
    decode_record,
    load_capture,
    read_capture_stream,
    survey_report,
)
from custom_components.spectrum_observatory.sweeps import Sweep

ROOT = Path(__file__).resolve().parents[1]
UTC = "2026-01-01T00:00:00Z"


def ath9k(*, peak=31, center=2462, exponent=3):
    values = bytearray([4] * 56)
    values[peak] = 40
    values[0] = 0
    # Distinct adjacent fields catch accidental reads from RSSI or noise.
    payload = struct.pack(">BHbbHBBQ", exponent, center, -43, -96, 40, 17, 5, 8300)
    return struct.pack(">BH", 1, len(payload) + len(values)) + payload + values


def ht40(direction=2, primary=2462, exponent=7, upper=80, lower=20):
    values = bytearray(128)
    values[0:2] = bytes([lower, lower // 2])
    values[63:66] = bytes([255] * 3)
    values[127] = upper
    body = struct.pack(">BH20xB", direction, primary, exponent) + values
    return struct.pack(">BH", 2, len(body)) + body


def ath10k(*, count=128, width=22, center=5180, secondary=0, peak=None):
    values = bytearray([3] * count)
    values[count // 2 + 6 if peak is None else peak] = 96
    payload = struct.pack(
        ">BHHhHHHQbBBBB",
        width,
        center,
        secondary,
        -95,
        96,
        26,
        31,
        11900,
        6,
        37,
        9,
        8,
        3,
    )
    return struct.pack(">BH", 3, len(payload) + len(values)) + payload + values


class AthFftTests(unittest.TestCase):
    def test_ht40_half_geometry_and_independent_normalization(self):
        for raw in (ht40(), ht40(3, 2442, 0)):
            lower = decode_record(raw, 0, half="lower")
            upper = decode_record(raw, 0, half="upper")
            self.assertEqual(lower, decode_record(ht40(upper=250), 0, half="lower"))
            self.assertEqual(upper, decode_record(ht40(lower=240), 0, half="upper"))
            self.assertEqual(lower.values_db[:3], (0, -6.021, -120))
            for row, half, count, first, last in (
                (lower, "lower", 63, -64, -2),
                (upper, "upper", 62, 2, 63),
            ):
                self.assertEqual(row.inspect()["half"], half)
                self.assertEqual(row.inspect()["omitted_center_bins"], [63, 64, 65])
                self.assertEqual(len(row.values_db), count)
                self.assertEqual(row.first_bin_hz, 2452e6 + first * 343750)
                self.assertEqual(
                    row.first_bin_hz + (count - 1) * row.step_hz, 2452e6 + last * 343750
                )
                report = survey_report(row, "fixture", UTC)
                at = report["segments"][0][2]
                self.assertEqual(
                    Sweep.from_json(report, at).peak_hz,
                    2452e6 + (-64 if half == "lower" else 63) * 343750,
                )
                other = "upper" if half == "lower" else "lower"
                with self.assertRaises(ValueError):
                    Sweep.from_json({**report, "backend": "ath9k_ht40_" + other}, at)
                report["segments"][0][0] += 1
                report["segments"][0][1] += 1
                with self.assertRaises(ValueError):
                    Sweep.from_json(report, at)

    def test_ht40_rejects_ambiguous_or_empty_halves(self):
        for raw, half in (
            (ht40(), None),
            (ht40(), "both"),
            (ath9k(), "lower"),
            (ath10k(), "upper"),
            (ht40(lower=0), "lower"),
            (ht40(upper=0), "upper"),
            (ht40(1), "lower"),
            (ht40(4), "upper"),
            (ht40(primary=2300), "upper"),
            (ht40(exponent=8), "lower"),
            (ht40()[:-1], "upper"),
            (ht40() + b"x", "upper"),
            (b"\\x02\\x00\\x97" + ht40()[3:-1], "lower"),
        ):
            with self.subTest(half=half, size=len(raw)), self.assertRaises(ValueError):
                decode_record(raw, 0, half=half)

    def test_ht20_has_56_recorded_bins_centered_on_index_28(self):
        row = decode_record(ath9k(), 0)
        self.assertEqual(row.backend, "ath9k_fft")
        self.assertEqual(row.center_hz, 2_462_000_000)
        self.assertEqual(row.step_hz, 343_750)
        self.assertEqual(len(row.values_db), 56)
        self.assertEqual(row.peak_hz, 2_463_031_250)
        self.assertEqual(row.values_db[31], 0)
        self.assertEqual(row.values_db[30], -20)
        self.assertEqual(row.values_db[0], -120)
        self.assertEqual(row.values_db, decode_record(ath9k(exponent=0), 0).values_db)

    def test_ath10k_uses_reported_fft_width_not_channel_label(self):
        for width, count in ((22, 64), (22, 128), (44, 256), (88, 128)):
            with self.subTest(width=width, count=count):
                row = decode_record(ath9k() + ath10k(count=count, width=width), 1)
                self.assertEqual(row.backend, "ath10k_fft")
                self.assertEqual(row.step_hz, width * 1e6 / count)
                self.assertEqual(row.peak_hz, 5_180_000_000 + 6 * row.step_hz)

    def test_declines_unknown_geometry_and_split_channels(self):
        for data in (
            ath10k(count=64, width=88),
            ath10k(width=20),
            ath10k(secondary=5200),
            ath10k(count=96),
            bytes([2]) + ath9k()[1:],
            ath9k(center=100),
        ):
            with self.subTest(prefix=data[:8]), self.assertRaises(ValueError):
                decode_record(data, 0)

    def test_valid_sample_is_not_returned_from_a_truncated_recording(self):
        for data in (
            b"",
            ath9k()[:-1],
            ath9k()[:1] + ath9k()[1:3][::-1] + ath9k()[3:],
            ath9k() + b"\x03\x00",
            ath9k() + b"\x03\x00\x00",
        ):
            with self.subTest(size=len(data)), self.assertRaises(ValueError):
                decode_record(data, 0)
        with self.assertRaises(ValueError):
            decode_record(ath9k(), 1)

    def test_sample_time_must_be_explicit_utc_and_edges_use_bin_centers(self):
        row = decode_record(ath9k(), 0)
        payload = survey_report(row, "fixture", UTC)
        self.assertEqual(payload["kind"], "sweep")
        self.assertEqual(payload["unit"], "dB relative")
        at = payload["segments"][0][2]
        s = Sweep.from_json(payload, at)
        self.assertEqual(s.peak_hz, row.peak_hz)
        self.assertEqual(s.peak_db, 0)
        self.assertEqual(s.measured_at, 1767225600)
        for invalid in (
            "",
            "2026-01-01",
            "2026-01-01T00:00:00",
            "2026-02-30T00:00:00Z",
        ):
            with self.subTest(stamp=invalid), self.assertRaises(ValueError):
                survey_report(row, "fixture", invalid)

    def test_oversized_file_is_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "fft.dump"
            with path.open("wb") as stream:
                stream.truncate(1_048_577)
            with path.open("rb") as opened, self.assertRaises(ValueError):
                read_capture_stream(opened)
            with self.assertRaises(ValueError):
                load_capture(Path(folder))

    def test_wire_cannot_label_absolute_or_multisample_data_as_a_chipset_capture(self):
        report = survey_report(decode_record(ath10k(), 0), "fixture", UTC)
        low, high, at, values = report["segments"][0]
        for invalid in (
            {**report, "unit": "dBm"},
            {**report, "segments": [[low, high, at, [v - 1 for v in values]]]},
            {
                **report,
                "segments": [[low, high, at, values], [high, high + 1e6, at, [0]]],
            },
        ):
            with self.subTest(unit=invalid["unit"], segments=len(invalid["segments"])):
                with self.assertRaisesRegex(ValueError, "chipset FFT"):
                    Sweep.from_json(invalid, at)

    def test_wire_validates_chipset_backend_bin_count_span_and_center(self):
        report = survey_report(decode_record(ath10k(), 0), "fixture", UTC)
        low, high, at, values = report["segments"][0]
        for invalid in (
            {**report, "backend": "ath9k_fft"},
            {**report, "segments": [[low, high, at, values[:100]]]},
            {**report, "segments": [[low - 1, high + 1, at, values]]},
            {**report, "segments": [[low + 10e9, high + 10e9, at, values]]},
        ):
            with self.subTest(
                backend=invalid["backend"], segment=invalid["segments"][0][:2]
            ):
                with self.assertRaisesRegex(ValueError, "chipset FFT"):
                    Sweep.from_json(invalid, at)

    def test_linux_unrecognized_and_kernel_filesystems_fail_closed(self):
        for filesystem in (b"efivarfs", b"unknown_fs"):
            mount = b"12 8 1:1 / /path rw - " + filesystem + b" dummy rw\n"
            with self.subTest(filesystem=filesystem):
                with patch(
                    "builtins.open",
                    side_effect=[io.BytesIO(b"mnt_id:\t12\n"), io.BytesIO(mount)],
                ):
                    with self.assertRaisesRegex(ValueError, "capture filesystem"):
                        _linux_file_path(3)

    def test_a_file_edited_before_import_remains_readable(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "fft.dump"
            path.write_bytes(ath9k())
            # Windows can expose different path/handle ctime semantics.
            time.sleep(0.05)
            revised = ath10k()
            path.write_bytes(revised)
            with path.open("rb") as opened:
                self.assertEqual(read_capture_stream(opened), revised)

    def test_a_pipe_is_rejected_before_reading(self):
        read, write = os.pipe()
        try:
            with os.fdopen(read, "rb") as opened, self.assertRaises(ValueError):
                read_capture_stream(opened)
        finally:
            os.close(write)

    @unittest.skipIf(sys.platform.startswith("linux"), "Non-Linux path guard")
    def test_non_linux_does_not_open_a_capture_path(self):
        with patch("collectors.ath_fft.os.open") as opener:
            with self.assertRaisesRegex(ValueError, "already opened regular file"):
                load_capture("not-opened.dump")
            opener.assert_not_called()

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux mount isolation")
    def test_refuses_sysfs_regular_looking_file_without_opening_for_data(self):
        # This is a metadata-only O_PATH inspection, even though sysfs reports
        # a regular file with nonzero size. No kernel attribute is read.
        path = Path("/sys/kernel/uevent_seqnum")
        if not path.is_file():
            self.skipTest("Test namespace has no representative sysfs file")
        with self.assertRaisesRegex(ValueError, "capture filesystem"):
            load_capture(path)

    def test_cli_inspect_reports_shape_without_inventing_a_timestamp(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "fft.dump"
            path.write_bytes(ath10k())
            with path.open("rb") as opened:
                result = subprocess.run(
                    [
                        sys.executable,
                        "-B",
                        "-m",
                        "collectors.ath_fft",
                        "inspect",
                        "--capture",
                        "-",
                        "--index",
                        "0",
                    ],
                    cwd=ROOT,
                    env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
                    stdin=opened,
                    check=True,
                    capture_output=True,
                    text=True,
                    timeout=8,
                )
        data = json.loads(result.stdout)
        self.assertEqual(data["backend"], "ath10k_fft")
        self.assertEqual(data["peak_hz"], 5_181_031_250)
        self.assertNotIn("measured_at", data)
        self.assertNotIn("tsf", data)
