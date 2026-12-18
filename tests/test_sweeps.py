"""Wire bounds, timestamps, and supported CSV formats for wideband sweeps."""

import tempfile
import unittest
from contextlib import redirect_stderr
from datetime import datetime, timezone
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from collectors.sweep_csv import main, parse_csv
from custom_components.spectrum_observatory.sweeps import SWEEP_TTL, Sweep, SweepFeed

T0 = 1800000000.0


def report(segments=None, source="antenna_1", backend="external"):
    return {
        "kind": "sweep",
        "source": source,
        "unit": "dB relative",
        "backend": backend,
        "segments": [
            [101_000_000, 102_000_000, T0 - 3, [-73, -70]],
            [110_000_000, 112_000_000, T0, [-65, -60]],
        ]
        if segments is None
        else segments,
    }


class SweepTests(unittest.TestCase):
    def test_union_counts_and_disjoint_ranges(self):
        sweep = Sweep.from_json(
            report(
                [
                    [110_000_000, 112_000_000, T0, [-65, -60]],
                    [101_000_000, 102_000_000, T0 - 3, [-73, -70]],
                    [101_900_000, 103_000_000, T0 - 3, [-71]],
                ]
            ),
            T0,
        )
        detail = sweep.detail(T0)
        self.assertEqual(
            detail["bands_hz"], [[101_000_000, 103_000_000], [110_000_000, 112_000_000]]
        )
        self.assertEqual(detail["covered_hz"], 4_000_000)
        self.assertEqual(detail["span_hz"], 11_000_000)
        self.assertEqual(detail["bin_count"], 5)
        self.assertEqual(detail["peak_hz"], 111_500_000)
        self.assertEqual(detail["peak_db"], -60)
        self.assertEqual(detail["measured_at"], T0)
        self.assertEqual(detail["first_at"], T0 - 3)

    def test_old_segment_invalidates_sweep_even_if_last_range_is_fresh(self):
        with self.assertRaisesRegex(ValueError, "segment timestamp"):
            Sweep.from_json(
                report(
                    [
                        [100_000, 101_000, T0 - SWEEP_TTL - 1, [-70]],
                        [200_000, 201_000, T0, [-70]],
                    ]
                ),
                T0,
            )
        feed = SweepFeed()
        feed.accept(report(), T0)
        stale = T0 + SWEEP_TTL - 2
        self.assertEqual(feed.summary(stale)[0]["state"], "stale")
        self.assertIsNone(feed.detail(None, stale))

    def test_rejects_invalid_range_power_and_duplicate_part(self):
        for segments in (
            [[False, 101_000, T0, [-60]]],
            [[101_000, 101_000, T0, [-60]]],
            [[100_000, 101_000, T0 + 6, [-60]]],
            [[100_000, 101_000, T0, [float("nan")]]],
            [[100_000, 101_000, T0, [-60] * 4097]],
            [[100_000, 101_000, T0, [-60]], [100_000, 101_000, T0 - 1, [-61]]],
        ):
            with self.subTest(parts=str(segments)[:110]), self.assertRaises(ValueError):
                Sweep.from_json(report(segments), T0)

    def test_default_selects_newest_fresh_and_always_rejects_replay(self):
        feed = SweepFeed()
        feed.accept(report(), T0)
        with self.assertRaisesRegex(ValueError, "not newer"):
            feed.accept(report(), T0)
        feed.accept(
            report([[200_000, 201_000, T0 + 1, [-60]]], source="second"), T0 + 1
        )
        self.assertEqual(feed.detail(None, T0 + 1)["id"], "second")
        self.assertEqual(feed.detail("antenna_1", T0 + 1)["id"], "antenna_1")

    def test_capacity_rejects_new_sources_until_one_is_stale(self):
        feed = SweepFeed()
        for i in range(8):
            feed.accept(report(source=f"source_{i}"), T0)
        with self.assertRaisesRegex(ValueError, "limit"):
            feed.accept(report(source="ninth"), T0)
        now = T0 + SWEEP_TTL + 2
        feed.accept(report([[200_000, 201_000, now, [-60]]], source="ninth"), now)
        self.assertEqual(len(feed.summary(now)), 8)
        self.assertEqual(feed.detail(None, now)["id"], "ninth")

    def test_future_clock_skew_does_not_give_the_survey_extra_display_time(self):
        feed = SweepFeed()
        feed.accept(report([[200_000, 201_000, T0 + 4, [-60]]]), T0)
        self.assertEqual(feed.summary(T0 + SWEEP_TTL + 1)[0]["state"], "stale")
        self.assertIsNone(feed.detail(None, T0 + SWEEP_TTL + 1))

    def test_discarded_partial_survey_keeps_its_newest_time_for_admission(self):
        feed = SweepFeed()
        segments = [[100_000, 101_000, T0 - 119, [-70]], [200_000, 201_000, T0, [-60]]]
        for index in range(8):
            feed.accept(report(segments, source=f"source_{index}"), T0)
        after = T0 + 2
        self.assertTrue(all(row["state"] == "stale" for row in feed.summary(after)))
        with self.assertRaisesRegex(ValueError, "limit"):
            feed.accept(
                report([[200_000, 201_000, after, [-60]]], source="ninth"), after
            )


class CsvSweepTests(unittest.TestCase):
    def test_named_sweep_input_must_be_a_regular_file(self):
        with tempfile.TemporaryDirectory() as work:
            args = [
                "sweep_csv",
                "--format",
                "rtl_power",
                "--source",
                "fixture",
                "--input",
                str(Path(work)),
                "--utc-offset",
                "Z",
                "--stdout",
            ]
            with patch("sys.argv", args), redirect_stderr(StringIO()) as errors:
                self.assertEqual(main(), 1)
            self.assertIn("regular file", errors.getvalue())

    def test_imports_interleaved_hackrf_rows_and_preserves_raw_powers(self):
        # From the published HackRF Tools CSV example; two rows reordered here.
        csv = (
            "2019-01-03, 11:57:34.967805, 2410000000, 2415000000, 1000000.00, 20, -69.22, -60.67, -59.50, -61.81, -58.16\n"
            "2019-01-03, 11:57:34.967805, 2400000000, 2405000000, 1000000.00, 20, -64.72, -63.36, -60.91, -61.74, -58.58\n"
        )
        data = parse_csv(csv, "hackrf_sweep", "sweep1", "+01:00")
        stamp = datetime(
            2019, 1, 3, 10, 57, 34, 967805, tzinfo=timezone.utc
        ).timestamp()
        self.assertEqual(data["unit"], "dB relative")
        self.assertEqual(
            data["segments"][0],
            [2400000000, 2405000000, stamp, [-64.72, -63.36, -60.91, -61.74, -58.58]],
        )
        self.assertEqual(data["segments"][1][0], 2410000000)

    def test_rtl_power_rows_accept_native_width_rounding(self):
        row = "2026-01-03, 12:00:00, 1000000, 1066667, 22222.22, 128, -92.0, -60.2, -83.6\n"
        data = parse_csv(row, "rtl_power", "rtl_1", "Z")
        self.assertEqual(data["backend"], "rtl_power")
        self.assertEqual(data["segments"][0][0:2], [1000000, 1066667])
        self.assertEqual(data["segments"][0][3], [-92.0, -60.2, -83.6])

    def test_rtl_power_stock_writer_repeats_the_terminal_bin(self):
        # csv_dbm() writes through i2 inclusive, then emits the same i2 reading to end the row.
        row = "2026-01-03, 12:00:00, 1000000, 1004000, 1000.00, 128, -72.00, -65.00, -80.00, -91.00, -91.00\n"
        data = parse_csv(row, "rtl_power", "rtl_1", "Z")
        self.assertEqual(data["segments"][0][3], [-72, -65, -80, -91])
        with self.assertRaisesRegex(ValueError, "geometry"):
            parse_csv(row.rstrip("\n")[:-6] + "-89.00\n", "rtl_power", "rtl_1", "Z")

    def test_rtl_power_does_not_guess_when_rounding_cannot_distinguish_widths(self):
        row = "2026-01-03, 12:00:00, 1000000, 1000004, 1.00, 128, -71, -64, -60, -91, -91\n"
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            parse_csv(row, "rtl_power", "rtl_1", "Z")

    def test_rejects_geometry_mismatch_multiple_rtl_reports_and_bad_clock(self):
        row = "2026-01-03, 12:00:00, 1000000, 1003000, 1000.00, 128, -90, -65, -90\n"
        for text, offset in (
            (row.replace("1003000", "1005000"), "Z"),
            (
                row
                + row.replace("12:00:00", "12:00:01")
                .replace("1000000", "2000000")
                .replace("1003000", "2003000"),
                "Z",
            ),
            (row + row, "Z"),
            (row.replace("12:00:00", ""), "Z"),
            (row, "+01:60"),
            (row, "Local"),
        ):
            with self.subTest(text=text, offset=offset), self.assertRaises(ValueError):
                parse_csv(text, "rtl_power", "rtl_1", offset)

    def test_supports_large_one_shot_sweep_without_expanding_missing_bins(self):
        rows = []
        for i in range(1200):
            low = 1_000_000 + 5_000_000 * i
            rows.append(
                f"2026-01-03, 12:00:00.000001, {low}, {low + 5_000_000}, 5000000.00, 4, -72.00"
            )
        data = parse_csv(
            "\n".join(reversed(rows)), "hackrf_sweep", "survey_hardware", "Z"
        )
        detail = Sweep.from_json(data, data["segments"][-1][2]).detail(
            data["segments"][-1][2]
        )
        self.assertEqual(detail["bin_count"], 1200)
        self.assertEqual(detail["covered_hz"], 6_000_000_000)
        self.assertEqual(len(detail["bands_hz"]), 1)
