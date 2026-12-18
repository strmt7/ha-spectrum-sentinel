"""Replay labeled AR9287 HT40 recordings using the known tone half."""

import argparse
import hashlib
import json
from pathlib import Path
from statistics import median

from collectors.ath_fft import decode_record, load_capture

from .ath_replay import HT40_OFFSETS, SOURCE_REF, verified_peak

FILES = {
    "ar9287_ch11_ht40minus_tones.dump": (
        "4fed75802b5d44cef41b3d4bc1b413d5ae7e647e0f6db792e37ddf035b04f672",
        (-19, -14.5, *HT40_OFFSETS[2:]),
    ),
    "ar9287_ch7_ht40plus_tones.dump": (
        "510d5db6941c688d550dcaef9f7d118a46d2aa8e940e4a4cd05bc168a19f9c20",
        HT40_OFFSETS,
    ),
}
CENTER = 2_452_000_000
STEP = 343_750


def score(name, raw):
    digest, offsets = FILES[name]
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError(f"Reference bytes do not match {name}")
    if len(raw) != 155 * 4 * len(offsets):
        raise ValueError(f"Unaccounted records in {name}")
    tones = []
    for i, offset in enumerate(offsets):
        half = "lower" if offset < 0 else "upper"
        target = CENTER + offset * 1_000_000
        peaks = []
        unguarded_hits = 0
        for index in range(i * 4, i * 4 + 4):
            sample = decode_record(raw, index, half=half)
            if (
                sample.center_hz != CENTER
                or sample.step_hz != STEP
                or sample.backend != f"ath9k_ht40_{half}"
                or len(sample.values_db) != (63 if half == "lower" else 62)
            ):
                raise ValueError(f"Unexpected HT40 geometry in {name}")
            peaks.append(verified_peak(sample))
            # Fixed 155-byte records only in these digest-verified files.
            start = index * 155 + 27 + (0 if offset < 0 else 64)
            codes = raw[start : start + 64]
            unguarded = (
                CENTER + (codes.index(max(codes)) - (64 if offset < 0 else 0)) * STEP
            )
            unguarded_hits += abs(unguarded - target) <= STEP
        tones.append(
            {
                "offset_mhz": offset,
                "half": half,
                "unguarded_within_one_bin": unguarded_hits,
                "within_one_bin": sum(abs(peak - target) <= STEP for peak in peaks),
                "median_peak_hz": median(peaks),
                "median_error_bins": round(abs(median(peaks) - target) / STEP, 5),
                "worst_error_bins": round(
                    max(abs(p - target) for p in peaks) / STEP, 5
                ),
            }
        )
    return {"file": name, "sha256": digest, "records": len(tones) * 4, "tones": tones}


def replay(read):
    cases = [score(name, read(name)) for name in FILES]
    rows = [tone for case in cases for tone in case["tones"]]
    return {
        "source_commit": SOURCE_REF,
        "known_half": True,
        "records": len(rows) * 4,
        "unguarded_within_one_bin": sum(
            row["unguarded_within_one_bin"] for row in rows
        ),
        "within_one_bin": sum(row["within_one_bin"] for row in rows),
        "medians_within_one_bin": sum(row["median_error_bins"] <= 1 for row in rows),
        "cases": cases,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture_directory", type=Path)
    args = parser.parse_args()
    result = replay(lambda name: load_capture(args.capture_directory / name))
    print(json.dumps(result, indent=2, allow_nan=False))
    return int(result["medians_within_one_bin"] != result["records"] // 4)


if __name__ == "__main__":
    raise SystemExit(main())
