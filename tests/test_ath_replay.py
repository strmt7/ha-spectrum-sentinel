"""Exercise replay gates without requiring public hardware recordings in CI."""

import hashlib
import json
import struct
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from benchmarks import ath_fft_reference as full
from benchmarks import ath_ht40_reference as halves
from benchmarks import ath_replay

RESULTS = Path(__file__).resolve().parents[1] / "benchmarks" / "results"


def tone(peak):
    bins = bytearray(56)
    bins[peak] = 100
    return struct.pack(">BHBH14x", 1, 73, 0, 2462) + bins


class TestReplay(unittest.TestCase):
    def test_outlier_survives_median_and_fails_full_check(self):
        raw = tone(28) * 3 + tone(30)
        case = replace(
            full.CASES[0], sha256=hashlib.sha256(raw).hexdigest(), offsets_mhz=(0,)
        )
        row = full.score_bytes(raw, case, individual=True)["resolutions"][0]
        self.assertEqual(row["within_one_bin"], 1)
        self.assertEqual(row["records_within_one_bin"], 3)
        self.assertEqual(row["worst_record_error_bins"], 2)
        with self.assertRaisesRegex(ValueError, "Reference bytes"):
            full.score_bytes(raw[:-1], case)
        with self.assertRaisesRegex(ValueError, "Unaccounted"):
            full.score_bytes(raw, replace(case, repeats=3))
        sample = full.decode_record(raw, 0)
        altered = ath_replay.survey_report(
            sample, "offline_fixture", "2000-01-01T00:00:00Z"
        )
        altered["segments"][0][3][1] = -40
        with (
            patch.object(ath_replay, "survey_report", return_value=altered),
            self.assertRaisesRegex(ValueError, "round trip"),
        ):
            ath_replay.verified_peak(sample)

    def test_complete_pinned_matrix_preserves_prior_results(self):
        result = json.loads((RESULTS / "ath_all_tones.json").read_bytes())
        self.assertTrue(full.passed(result))
        self.assertEqual(result["source_commit"], full.SOURCE_REF)
        self.assertEqual(
            result["known_half_replay"],
            json.loads((RESULTS / "ath_ht40_reference.json").read_bytes()),
        )
        self.assertEqual(
            {
                row["file"]: row["sha256"]
                for row in result["known_half_replay"]["cases"]
            },
            {name: spec[0] for name, spec in halves.FILES.items()},
        )
        narrow = json.loads((RESULTS / "ath_fft_reference.json").read_bytes())
        cases = full.CASES + full.ADDITIONAL_CASES
        self.assertEqual(len({case.name for case in cases}), 10)
        for case, row in zip(cases, result["cases"], strict=True):
            self.assertEqual((row["file"], row["sha256"]), (case.name, case.sha256))
            self.assertEqual(
                row["samples"],
                len(case.resolutions) * len(case.offsets_mhz) * case.repeats,
            )
            self.assertEqual(
                [entry["bins"] for entry in row["resolutions"]], list(case.resolutions)
            )
        for old, new in zip(
            narrow["cases"], result["cases"][: len(full.CASES)], strict=True
        ):
            for expected, actual in zip(
                old["resolutions"], new["resolutions"], strict=True
            ):
                self.assertEqual(expected, {key: actual[key] for key in expected})
        result["records_within_one_bin"] -= 1
        self.assertFalse(full.passed(result))

    def test_equal_aggregate_cannot_hide_a_new_missed_group(self):
        result = json.loads((RESULTS / "ath_all_tones.json").read_bytes())
        tones = [
            tone
            for row in result["known_half_replay"]["cases"]
            for tone in row["tones"]
        ]
        improved = next(tone for tone in tones if tone["within_one_bin"] == 3)
        regressed = next(tone for tone in tones if tone["within_one_bin"] == 4)
        improved["within_one_bin"] += 1
        self.assertTrue(full.passed(result))
        regressed["within_one_bin"] -= 1
        self.assertFalse(full.passed(result))
