"""Score peak positions in pinned public FFT_eval hardware recordings."""

import argparse
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from statistics import median

from collectors.ath_fft import decode_record, load_capture

SOURCE_REF = "93eb01e6a653917819a2e46e8561b3026625016a"
HT20_OFFSETS = (-9, -6, -3, -1, 1, 3, 6, 9)
HT40_OFFSETS = (-19, -15, -11, -7, -3, -1, 1, 3, 7, 11, 15, 19)


@dataclass(frozen=True)
class Case:
    name: str
    sha256: str
    center_hz: int
    resolutions: tuple[int, ...]
    fft_width_mhz: int
    offsets_mhz: tuple[int, ...]
    repeats: int


CASES = (
    Case(
        "ar9287_ch11_ht20_tones.dump",
        "c9f6d9e82f66b635a24be21cf3ca6f401e3d84ff91a81d4f60945437513b51ae",
        2_462_000_000,
        (56,),
        22,
        HT20_OFFSETS,
        4,
    ),
    Case(
        "qca988x_ch11_ht20_tones.dump",
        "04a47df0f01c90d8abd88aacfbd15ce23b395015c678187ef12612b9735f7909",
        2_462_000_000,
        (64, 128, 256),
        22,
        HT20_OFFSETS,
        2,
    ),
    Case(
        "qca988x_ch36_ht20_tones.dump",
        "486822c6a4f0089ceb743e22f29538752f8974ae80685dd422886ab3835f84fb",
        5_180_000_000,
        (64, 128, 256),
        22,
        HT20_OFFSETS,
        2,
    ),
    Case(
        "qca988x_ch36_ht40plus_tones.dump",
        "a0f197779b27085b82a07e83dae136e97d95eeb7979b8776f2a94ed3e1da0cf6",
        5_190_000_000,
        (64, 128, 256),
        44,
        HT40_OFFSETS,
        2,
    ),
)


def score_case(folder, case):
    raw = load_capture(folder / case.name)
    if hashlib.sha256(raw).hexdigest() != case.sha256:
        raise ValueError(f"Reference bytes do not match {case.name}")
    index = 0
    rows = []
    for width in case.resolutions:
        scores = []
        spacing = case.fft_width_mhz * 1_000_000 / (64 if width == 56 else width)
        for offset in case.offsets_mhz:
            batch = [decode_record(raw, index + slot) for slot in range(case.repeats)]
            index += case.repeats
            if any(
                row.center_hz != case.center_hz
                or len(row.values_db) != width
                or row.step_hz != spacing
                for row in batch
            ):
                raise ValueError(f"Unexpected sample geometry/order in {case.name}")
            target = case.center_hz + offset * 1_000_000
            scores.append(abs(median(row.peak_hz for row in batch) - target) / spacing)
        rows.append(
            {
                "bins": width,
                "groups": len(scores),
                "within_one_bin": sum(error <= 1 for error in scores),
                "max_error_bins": round(max(scores), 4),
            }
        )
    return {
        "file": case.name,
        "sha256": case.sha256,
        "samples": index,
        "resolutions": rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture_directory", type=Path)
    args = parser.parse_args()
    cases = [score_case(args.capture_directory, c) for c in CASES]
    rows = [r for c in cases for r in c["resolutions"]]
    groups = sum(r["groups"] for r in rows)
    passed = sum(r["within_one_bin"] for r in rows)
    print(
        json.dumps(
            {
                "source_commit": SOURCE_REF,
                "groups": groups,
                "within_one_bin": passed,
                "cases": cases,
            },
            indent=2,
            allow_nan=False,
        )
    )
    return int(passed != groups)


if __name__ == "__main__":
    raise SystemExit(main())
