"""Score peak positions in pinned public FFT_eval hardware recordings."""

import argparse
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from statistics import median

from collectors.ath_fft import decode_record, load_capture

from .ath_ht40_reference import replay as replay_halves
from .ath_replay import HT20_OFFSETS, HT40_OFFSETS, SOURCE_REF, verified_peak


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


ADDITIONAL_CASES = (
    Case(
        "ar9287_ch11_noht_tones.dump",
        "a18ad382924b86cbb184552cab3be2b3355624bc59e160824bf773aa93a3be22",
        2_462_000_000,
        (56,),
        22,
        HT20_OFFSETS,
        4,
    ),
    Case(
        "qca988x_ch11_ht40minus_tones.dump",
        "5ba1f047f9b7c19b51daaaf3e00ec1162ae17462f609549743def8e68f104c4d",
        2_452_000_000,
        (64, 128, 256),
        44,
        HT40_OFFSETS,
        2,
    ),
    Case(
        "qca988x_ch11_noht_tones.dump",
        "531acc1c24f82862d6e153aacde8fba92462e6fae7707daa79759f3405b6a968",
        2_462_000_000,
        (64, 128, 256),
        22,
        HT20_OFFSETS,
        2,
    ),
    Case(
        "qca988x_ch36_noht_tones.dump",
        "98014c9123a645373339cd314869b35e748960eaddaa465eb35f1d73a5126b2d",
        5_180_000_000,
        (64, 128, 256),
        22,
        HT20_OFFSETS,
        2,
    ),
    Case(
        "qca988x_ch40_ht40minus_tones.dump",
        "cb5a14ee9c2fa86fbb16e498fe45977631d42c2ae2425ea48278b6ff76312135",
        5_190_000_000,
        (64, 128, 256),
        44,
        HT40_OFFSETS,
        2,
    ),
    Case(
        "qca988x_ch7_ht40plus_tones.dump",
        "9abf6350e17f72c9cda3c42584320b899d64fde47bfc2742b88e728b20cf27e5",
        2_452_000_000,
        (64, 128, 256),
        44,
        HT40_OFFSETS,
        2,
    ),
)


def score_case(folder, case):
    return score_bytes(load_capture(folder / case.name), case)


def score_bytes(raw, case, *, individual=False):
    if hashlib.sha256(raw).hexdigest() != case.sha256:
        raise ValueError(f"Reference bytes do not match {case.name}")
    # Each type 1 TLV has 20 bytes before its bins, type 3 has 29.
    expected = sum(width + (20 if width == 56 else 29) for width in case.resolutions)
    if len(raw) != expected * len(case.offsets_mhz) * case.repeats:
        raise ValueError(f"Unaccounted records in {case.name}")
    index = 0
    rows = []
    for width in case.resolutions:
        scores = []
        errors = []
        spacing = case.fft_width_mhz * 1_000_000 / (64 if width == 56 else width)
        for offset in case.offsets_mhz:
            batch = [decode_record(raw, index + slot) for slot in range(case.repeats)]
            index += case.repeats
            if any(
                row.backend != ("ath9k_fft" if width == 56 else "ath10k_fft")
                or row.center_hz != case.center_hz
                or len(row.values_db) != width
                or row.step_hz != spacing
                for row in batch
            ):
                raise ValueError(f"Unexpected sample geometry/order in {case.name}")
            target = case.center_hz + offset * 1_000_000
            peaks = [verified_peak(row) for row in batch]
            errors.extend(abs(peak - target) / spacing for peak in peaks)
            scores.append(abs(median(peaks) - target) / spacing)
        rows.append(
            {
                "bins": width,
                "groups": len(scores),
                "within_one_bin": sum(error <= 1 for error in scores),
                "max_error_bins": round(max(scores), 4),
            }
        )
        if individual:
            rows[-1].update(
                records=len(errors),
                records_within_one_bin=sum(e <= 1 for e in errors),
                worst_record_error_bins=round(max(errors), 5),
            )
    return {
        "file": case.name,
        "sha256": case.sha256,
        "samples": index,
        "resolutions": rows,
    }


def replay(read, *, all_tones=False):
    selected = CASES + ADDITIONAL_CASES if all_tones else CASES
    cases = [score_bytes(read(c.name), c, individual=all_tones) for c in selected]
    rows = [r for c in cases for r in c["resolutions"]]
    result = {
        "source_commit": SOURCE_REF,
        "groups": sum(r["groups"] for r in rows),
        "within_one_bin": sum(r["within_one_bin"] for r in rows),
        "cases": cases,
    }
    if all_tones:
        result.update(
            records=sum(r["records"] for r in rows),
            records_within_one_bin=sum(r["records_within_one_bin"] for r in rows),
            known_half_replay=replay_halves(read),
        )
    return result


def passed(result):
    if result["within_one_bin"] != result["groups"]:
        return False
    if "known_half_replay" not in result:
        return True
    halves = result["known_half_replay"]
    return (
        result["records_within_one_bin"] == result["records"]
        and halves["medians_within_one_bin"] * 4 == halves["records"]
        and all(
            tone["within_one_bin"]
            >= (3 if (case["file"], tone["offset_mhz"]) in KNOWN_MISSES else 4)
            for case in halves["cases"]
            for tone in case["tones"]
        )
    )


# One individual miss in each of these three four-sample groups. A gain in
# another group cannot compensate for a new miss.
KNOWN_MISSES = {("ar9287_ch7_ht40plus_tones.dump", offset) for offset in (-7, 3, 15)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture_directory", type=Path)
    parser.add_argument(
        "--all-tones",
        action="store_true",
        help="Include all twelve pinned tone files and enforce per-group regression limits",
    )
    args = parser.parse_args()
    result = replay(
        lambda name: load_capture(args.capture_directory / name),
        all_tones=args.all_tones,
    )
    print(json.dumps(result, indent=2, allow_nan=False))
    return int(not passed(result))


if __name__ == "__main__":
    raise SystemExit(main())
