"""Exercise the portable SigMF bridge with synthetic recordings only."""

import json
import os
import socket
import subprocess
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np

from collectors.sigmf_survey import analyze_recording

ROOT = Path(__file__).resolve().parents[1]
FFT = 128
CENTER = 100_000_000
RATE = 128_000
RECORDED = "2020-06-01T00:00:00Z"


def tone(bin_index, blocks=2, amplitude=0.5):
    index = np.arange(FFT * blocks)
    return amplitude * np.exp(2j * np.pi * bin_index * index / FFT)


def recording(directory, samples, *, global_fields=None, captures=None):
    meta = directory / "example.sigmf-meta"
    config = {
        "core:version": "1.2.0",
        "core:datatype": "cf32_le",
        "core:sample_rate": RATE,
        **(global_fields or {}),
    }
    if captures is None:
        captures = [capture()]
    meta.write_text(
        json.dumps({"global": config, "captures": captures, "annotations": []}),
        encoding="utf-8",
    )
    meta.with_suffix(".sigmf-data").write_bytes(samples)
    return meta


def capture(start=0, center=CENTER, stamp=RECORDED):
    return {
        "core:sample_start": start,
        "core:frequency": center,
        "core:datetime": stamp,
    }


def inspector(meta, *args, env=None):
    return subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            "collectors.sigmf_survey",
            "--meta",
            str(meta),
            "--source",
            "fixture",
            "--fft-size",
            str(FFT),
            *args,
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
        env=env,
    )


def peak_hz(report):
    [[low, high, _, powers]] = report["segments"]
    index = powers.index(max(powers))
    return low + (index + 0.5) * (high - low) / len(powers)


class SigmfRecordingTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)

    def test_duplicate_metadata_never_reads_or_changes_samples(self):
        data = tone(7).astype("<c8").tobytes()
        meta = recording(self.folder, data)
        original = meta.read_bytes().replace(
            b'"core:frequency"', b'"core:frequency": 1, "core:frequency"', 1
        )
        meta.write_bytes(original)
        with patch("collectors.sigmf_survey.os.open", wraps=os.open) as opened:
            with self.assertRaisesRegex(ValueError, "duplicate"):
                analyze_recording(meta, "fixture", fft_size=FFT)
        self.assertEqual([call.args[0] for call in opened.call_args_list], [meta])
        self.assertEqual(meta.read_bytes(), original)
        self.assertEqual(meta.with_suffix(".sigmf-data").read_bytes(), data)

    def test_non_regular_dataset_is_rejected_before_opening_it(self):
        meta = recording(self.folder, tone(7).astype("<c8").tobytes())
        data = meta.with_suffix(".sigmf-data")
        data.unlink()
        data.mkdir()
        # Check the open boundary: rejecting a character device after opening is too late.
        with patch("collectors.sigmf_survey.os.open", wraps=os.open) as opened:
            with self.assertRaisesRegex(ValueError, "regular file"):
                analyze_recording(meta, "fixture", fft_size=FFT)
        self.assertEqual([call.args[0] for call in opened.call_args_list], [meta])

    def test_all_complex_encodings_preserve_q_sign_and_bin_location(self):
        formats = {
            "ci8": "i1",
            "cu8": "u1",
            "ci16_le": "<i2",
            "ci16_be": ">i2",
            "cu16_le": "<u2",
            "cu16_be": ">u2",
            "ci32_le": "<i4",
            "ci32_be": ">i4",
            "cu32_le": "<u4",
            "cu32_be": ">u4",
            "cf32_le": "<f4",
            "cf32_be": ">f4",
            "cf64_le": "<f8",
            "cf64_be": ">f8",
        }
        iq = tone(-9)
        for name, layout in formats.items():
            with self.subTest(datatype=name):
                dtype = np.dtype(layout)
                data = np.c_[iq.real, iq.imag]
                if dtype.kind != "f":
                    scale = (np.iinfo(dtype).max + 1) // (2 if dtype.kind == "u" else 1)
                    data = np.rint(data * scale + (scale if dtype.kind == "u" else 0))
                meta = recording(
                    self.folder,
                    data.astype(dtype).tobytes(),
                    global_fields={"core:datatype": name},
                )
                report = analyze_recording(meta, "fixture", fft_size=FFT)
                self.assertAlmostEqual(peak_hz(report), CENTER - 9 * RATE / FFT)
                self.assertAlmostEqual(max(report["segments"][0][3]), -6.02, delta=0.15)
                self.assertEqual(
                    report["unit"], "dB relative" if dtype.kind == "f" else "dBFS"
                )

    def test_interleaved_channels_absolute_offsets_and_retunes_are_separate(self):
        offset = 8000
        first = np.c_[tone(-7, blocks=1), tone(10, blocks=1)]
        second = np.c_[tone(17, amplitude=0.85), tone(-15, amplitude=0.85)]
        samples = np.vstack((first, second)).astype("<c8").tobytes()
        other_stamp = "2020-06-01T00:00:05.125Z"
        meta = recording(
            self.folder,
            samples,
            global_fields={"core:offset": offset, "core:num_channels": 2},
            captures=[
                capture(offset),
                capture(offset + FFT, CENTER + 3_000_000, other_stamp),
            ],
        )
        a = analyze_recording(meta, "fixture", channel=1, fft_size=FFT)
        b = analyze_recording(meta, "fixture", capture_index=1, channel=1, fft_size=FFT)
        self.assertEqual(peak_hz(a), CENTER + 10 * RATE / FFT)
        self.assertEqual(peak_hz(b), CENTER + 3_000_000 - 15 * RATE / FFT)
        self.assertEqual(
            a["segments"][0][2], datetime.fromisoformat(RECORDED).timestamp()
        )
        self.assertEqual(
            b["segments"][0][2], datetime.fromisoformat(other_stamp).timestamp()
        )
        with self.assertRaisesRegex(ValueError, "receiver channel"):
            analyze_recording(meta, "fixture", channel=2, fft_size=FFT)

    def test_all_retunes_keep_absolute_offsets_channel_time_and_frequency_pairs(self):
        # Higher band first, with a partial block before tuning down.
        offset = 751
        a = np.c_[tone(20), tone(-7)][: FFT + 19]
        b = np.c_[tone(-10), tone(9, amplitude=0.25)]
        later = "2020-06-01T00:00:02.500Z"
        meta = recording(
            self.folder,
            np.vstack((a, b)).astype(">c8").tobytes(),
            global_fields={
                "core:datatype": "cf32_be",
                "core:offset": offset,
                "core:num_channels": 2,
            },
            captures=[
                capture(offset, CENTER + 2_000_000),
                capture(offset + len(a), CENTER, later),
            ],
        )
        result = inspector(meta, "--all-captures", "--channel", "1", "--stdout")
        self.assertEqual(result.returncode, 0, result.stderr)
        low, high = json.loads(result.stdout)["segments"]
        for segment, hz, stamp, db in (
            (low, CENTER + 9000, later, -12.04),
            (high, CENTER + 2_000_000 - 7000, RECORDED, -6.02),
        ):
            self.assertEqual(peak_hz({"segments": [segment]}), hz)
            self.assertEqual(segment[2], datetime.fromisoformat(stamp).timestamp())
            self.assertAlmostEqual(max(segment[3]), db, places=2)
        conflict = inspector(meta, "--capture-index", "0", "--all-captures", "--stdout")
        self.assertEqual(conflict.returncode, 2)
        self.assertEqual(conflict.stdout, "")

    def test_all_retunes_share_fft_budget_and_never_blend_at_a_boundary(self):
        data = np.concatenate(
            [np.concatenate((tone(i, 21, 0.25), tone(19, 1, 1))) for i in (3, 4, 5)]
        )
        meta = recording(
            self.folder,
            data.astype("<c8").tobytes(),
            captures=[capture(i * 22 * FFT, CENTER + i * 1_000_000) for i in range(3)],
        )
        report = analyze_recording(
            meta, "fixture", all_captures=True, fft_size=FFT, averages=64
        )
        self.assertEqual(len(report["segments"]), 3)
        for i, segment in enumerate(report["segments"]):
            self.assertEqual(
                peak_hz({"segments": [segment]}),
                CENTER + i * 1_000_000 + (i + 3) * 1000,
            )
            self.assertAlmostEqual(max(segment[3]), -12.04, places=2)
            self.assertLess(segment[3][52 + 19], -60)

    def test_all_retunes_reject_unusable_sets_without_publishing_a_subset(self):
        samples = tone(3).astype("<c8").tobytes()
        for other, error in (
            (capture(FFT), "Repeated tuning"),
            (capture(FFT, CENTER + 1_000_000, None), "core:datetime"),
            (capture(FFT, CENTER + 1_000_000, "2020-06-01T00:02:00Z"), "timestamp"),
            (capture(FFT + 1, CENTER + 1_000_000), "no complete FFT block"),
        ):
            with self.subTest(error=error):
                meta = recording(self.folder, samples, captures=[capture(), other])
                with self.assertRaisesRegex(ValueError, error):
                    analyze_recording(meta, "fixture", all_captures=True, fft_size=FFT)
                single = analyze_recording(meta, "fixture", fft_size=FFT)
                self.assertEqual(len(single["segments"]), 1)
        result = inspector(meta, "--all-captures", "--stdout")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")

    def test_retune_count_checked_before_dataset_open(self):
        meta = recording(
            self.folder,
            b"",
            captures=[capture(i * FFT, CENTER + i * 1_000_000) for i in range(40)],
        )
        with patch("collectors.sigmf_survey.os.open", wraps=os.open) as opened:
            with self.assertRaisesRegex(ValueError, "Too many survey bins"):
                analyze_recording(meta, "fixture", all_captures=True, fft_size=FFT)
        self.assertEqual([call.args[0] for call in opened.call_args_list], [meta])

    def test_declared_block_limit_excludes_later_stronger_signal(self):
        samples = np.concatenate((tone(8, 1, 0.3), tone(-16, 1, 0.9)))
        meta = recording(self.folder, samples.astype("<c8").tobytes())
        report = analyze_recording(meta, "fixture", averages=1, fft_size=FFT)
        self.assertEqual(peak_hz(report), CENTER + 8 * RATE / FFT)

    def test_requires_a_complete_block_before_the_next_retune(self):
        meta = recording(
            self.folder,
            tone(6).astype("<c8").tobytes(),
            captures=[capture(), capture(FFT - 1, CENTER + 2_000_000)],
        )
        with self.assertRaisesRegex(ValueError, "no complete FFT block"):
            analyze_recording(meta, "fixture", fft_size=FFT)

    def test_rejects_nonconforming_headers_paths_and_unknown_required_extensions(self):
        data = tone(7).astype("<c8").tobytes()
        for fields, captures, error in (
            ({"core:dataset": "unrelated.bin"}, None, "headerless"),
            ({"core:trailing_bytes": 2}, None, "headerless"),
            ({}, [{**capture(), "core:header_bytes": 4}], "headers"),
            (
                {
                    "core:extensions": [
                        {"name": "example", "version": "1.0.0", "optional": False}
                    ]
                },
                None,
                "required extension",
            ),
        ):
            with self.subTest(fields=fields, captures=captures):
                meta = recording(
                    self.folder, data, global_fields=fields, captures=captures
                )
                with self.assertRaisesRegex(ValueError, error):
                    analyze_recording(meta, "fixture", fft_size=FFT)

    def test_rejects_malformed_layout_and_undated_or_invalid_data(self):
        data = tone(7).astype("<c8").tobytes()
        for data_bytes, fields, captures, error in (
            (data + b"\x00", None, None, "complete I/Q samples"),
            (data, {"core:datatype": "rf32_le"}, None, "complex I/Q"),
            (data, {"core:sample_rate": 0}, None, "sample rate"),
            (data, None, [capture(stamp=None)], "core:datetime"),
            (data, None, [capture(stamp="2020-06-01T00:00:00+03:00")], "core:datetime"),
            (data, None, [capture(center=None)], "center frequency"),
            (data, None, [capture(FFT), capture(0)], "strictly increasing"),
            (data, None, [capture(FFT * 3)], "after the end"),
            (
                np.full(FFT, complex(float("nan"), 0), dtype="<c8").tobytes(),
                None,
                None,
                "floating-point I/Q",
            ),
        ):
            with self.subTest(error=error):
                meta = recording(
                    self.folder, data_bytes, global_fields=fields, captures=captures
                )
                with self.assertRaisesRegex(ValueError, error):
                    analyze_recording(meta, "fixture", fft_size=FFT)


class SigmfCliTests(unittest.TestCase):
    def test_standard_complex_float_recording_becomes_a_timestamped_survey(self):
        with TemporaryDirectory() as temp:
            meta = recording(Path(temp), tone(11).astype("<c8").tobytes())
            result = inspector(meta, "--stdout")
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["kind"], "sweep")
        self.assertEqual(report["backend"], "sigmf")
        self.assertEqual(report["source"], "fixture")
        self.assertEqual(report["unit"], "dB relative")
        [[low, high, observed_at, powers]] = report["segments"]
        self.assertEqual(
            observed_at, datetime(2020, 6, 1, tzinfo=timezone.utc).timestamp()
        )
        self.assertEqual(len(powers), FFT - 2 * (FFT // 10))
        spacing = (high - low) / len(powers)
        self.assertEqual(spacing, RATE / FFT)
        peak = powers.index(max(powers))
        self.assertEqual(low + (peak + 0.5) * spacing, CENTER + 11 * RATE / FFT)
        self.assertAlmostEqual(powers[peak], -6.02, places=2)
        self.assertEqual(set(report), {"kind", "backend", "unit", "source", "segments"})

    def test_old_recording_is_rejected_before_opening_upload_connection(self):
        with (
            TemporaryDirectory() as temp,
            socket.create_server(("127.0.0.1", 0)) as server,
        ):
            meta = recording(Path(temp), tone(11).astype("<c8").tobytes())
            port = server.getsockname()[1]
            result = inspector(
                meta,
                "--ha-url",
                f"http://127.0.0.1:{port}",
                "--allow-insecure-loopback",
                env={**os.environ, "SPECTRUM_COLLECTOR_KEY": "test-only" * 4},
            )
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertIn("Invalid segment timestamp", result.stderr)
            self.assertEqual(result.stdout, "")
            server.setblocking(False)
            with self.assertRaises(BlockingIOError):
                server.accept()


if __name__ == "__main__":
    unittest.main()
