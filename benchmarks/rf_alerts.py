"""Offline RF rise evaluation; never interacts with a receiver or HA server."""

import argparse
import hashlib
import json
import math
import stat
from dataclasses import dataclass
from pathlib import Path
from random import Random
from statistics import median

from custom_components.spectrum_observatory.power import PowerFeed, SpectrumFrame

PREFIX_BYTES = 32 * 1024 * 1024
WSS = {
    "airport": "2bef7b26258c366dfb0104c4fd3a46e6c8e2ea885714f9f578cc0d54d4f2acf8",
    "laboratory": "79a460e23fee6ee689b6cd9e99fd401e1877838a6d74875d737996c2679f2bfb",
}
RECEIPT_DELAY = 0.125
GRID_ORIGIN = 100_000_000  # Abstract grid for the scoring adapter, not physical tuning.
GRID_STEP = 1_000_000


@dataclass(frozen=True)
class Event:
    first: int  # Inclusive: starts at the beginning of this window.
    stop: int  # Exclusive: ends at the beginning of this window.
    low: int  # Inclusive bin index.
    high: int  # Exclusive bin index.


def replay(frames, labels, *, cadence, missing=()):
    """Score entering-elevated events once against overlapping labeled windows/bins."""
    count, width = len(frames), len(frames[0])
    missing = tuple(missing)
    if any(type(index) is not int or not 0 <= index < count for index in missing):
        raise ValueError("Missing report index is outside the replay")
    missing = frozenset(missing)
    if not all(len(frame) == width for frame in frames):
        raise ValueError("A replay must keep its observation grid")
    if labels is not None and not all(
        0 <= e.first < e.stop <= count and 0 <= e.low < e.high <= width for e in labels
    ):
        raise ValueError("Label exceeds the observation grid or time span")
    feed = PowerFeed()
    remaining = [] if labels is None else list(labels)
    delay = []
    advisories = unmatched = outside = 0
    for i, values in enumerate(frames):
        if i in missing:
            continue
        window_end = (i + 1) * cadence
        now = window_end + RECEIPT_DELAY
        frame = SpectrumFrame.from_json(
            {
                "source": "offline",
                "measured_at": window_end,
                "start_hz": GRID_ORIGIN,
                "step_hz": GRID_STEP,
                "unit": "dB relative",
                "values_db": list(values),
                "acquisition": {
                    "mode": "continuous",
                    "window_s": cadence,
                    "session": "replay",
                    "sequence": i + 1,
                    "report_interval_s": cadence,
                },
            },
            now,
        )
        rise = feed.accept(frame, now, steady_now=now)
        if rise is None:
            continue
        advisories += 1
        if labels is None:
            continue
        low, high = rise.region  # The production region includes both edges.
        match = next(
            (
                e
                for e in remaining
                if e.first <= i < e.stop and low < e.high and e.low <= high
            ),
            None,
        )
        if match is None:
            unmatched += 1
            outside += not any(e.first <= i < e.stop for e in labels)
        else:
            remaining.remove(match)
            delay.append(round(now - match.first * cadence, 3))
    return {
        "exposure_s": count * cadence,
        "submitted_reports": count - len(missing),
        "missing_reports": len(missing),
        "advisories": advisories,
        "labeled_events": None if labels is None else len(labels),
        "matched": None if labels is None else len(delay),
        "missed": None if labels is None else len(remaining),
        "unmatched_advisories": None if labels is None else unmatched,
        "outside_label_advisories": None if labels is None else outside,
        "latency_s": None if labels is None else delay,
    }


def _make_frames(seed, conditions, *, drift=0, count=48, width=16):
    random = Random(seed)
    return tuple(
        tuple(
            -98
            + (j % 4)
            + (random.random() - 0.5) * 2
            + i * drift
            + sum(
                db
                for e, db in conditions
                if e.first <= i < e.stop and e.low <= j < e.high
            )
            for j in range(width)
        )
        for i in range(count)
    )


def synthetic_report():
    normal = Event(12, 18, 5, 9)
    second = Event(27, 34, 5, 9)
    short = Event(12, 14, 5, 9)
    pairs = (
        ("sustained-half-second", [(normal, 18)], [normal], 0.5, (), 0),
        ("sustained-two-seconds", [(normal, 18)], [normal], 2.0, (), 0),
        (
            "separate-episodes",
            [(normal, 18), (second, 18)],
            [normal, second],
            1.0,
            (),
            0,
        ),
        ("short-rise", [(short, 18)], [short], 1.0, (), 0),
        ("below-floor", [(normal, 6)], [normal], 1.0, (), 0),
        ("single-bin", [(one := Event(12, 18, 5, 6), 20)], [one], 1.0, (), 0),
        (
            "present-during-warmup",
            [(early := Event(0, 7, 5, 9), 20)],
            [early],
            1.0,
            (),
            0,
        ),
        ("continuity-gap", [(normal, 18)], [normal], 1.0, (14, 16), 0),
        ("quiet", [], [], 1.0, (), 0),
        ("gradual-drift", [], [], 1.0, (), 0.12),
        ("ordinary-rise", [(normal, 18)], [], 1.0, (), 0),
    )
    rows = [
        {
            "name": name,
            "cadence_s": cadence,
            **replay(
                _make_frames(203, changes, drift=drift),
                labels,
                cadence=cadence,
                missing=missing,
            ),
        }
        for name, changes, labels, cadence, missing, drift in pairs
    ]
    return {
        "schema": 1,
        "input": "synthetic-window-powers",
        "seed": 203,
        "receipt_delay_s": RECEIPT_DELAY,
        "labeled_events": sum(row["labeled_events"] for row in rows),
        "matched": sum(row["matched"] for row in rows),
        "missed": sum(row["missed"] for row in rows),
        "unmatched_advisories": sum(row["unmatched_advisories"] for row in rows),
        "cases": rows,
    }


def _power_windows(stream, *, bins, samples, windows):
    if stream.readline(1025).rstrip(b"\r\n").split(b",") != [
        b"Time",
        *(str(i).encode() for i in range(bins)),
    ]:
        raise ValueError("Unexpected WSS24 header")
    result = []
    for frame in range(windows):
        sums = [0.0] * bins
        for row in range(samples):
            line = stream.readline(1025)
            fields = line.rstrip(b"\r\n").split(b",")
            expected_ns = 26_500 + (frame * samples + row) * 100_000
            secs, nanos = divmod(expected_ns, 1_000_000_000)
            expected = f"{secs}.{nanos:09d}".encode()
            if (
                len(line) > 1024
                or not line.endswith(b"\n")
                or len(fields) != bins + 1
                or fields[0] != expected
            ):
                raise ValueError("Truncated, discontinuous or malformed WSS24 row")
            for i, value in enumerate(map(float, fields[1:])):
                if not -200 <= value <= 0:
                    raise ValueError("Invalid WSS24 power")
                sums[i] += 10 ** (value / 10)
        result.append(tuple(10 * math.log10(total / samples) for total in sums))
    return tuple(result)


def measured_windows(name, path):
    if name not in WSS or not stat.S_ISREG(path.stat().st_mode):
        raise ValueError("Expected one of the pinned WSS24 CSV prefixes")
    with path.open("rb") as stream:
        if stream.seek(0, 2) != PREFIX_BYTES:
            raise ValueError("WSS24 prefix size does not match")
        stream.seek(0)
        if hashlib.file_digest(stream, "sha256").hexdigest() != WSS[name]:
            raise ValueError("WSS24 prefix digest does not match")
        stream.seek(0)
        # Only the first 7 s; never pad, loop or invent timestamps.
        return _power_windows(stream, bins=79, samples=5000, windows=14)


def _added_power(frames, label, relative_db):
    reference = tuple(median(samples) for samples in zip(*frames[:8], strict=True))
    return tuple(
        tuple(
            10
            * math.log10(10 ** (value / 10) + 10 ** ((reference[j] + relative_db) / 10))
            if label.first <= i < label.stop and label.low <= j < label.high
            else value
            for j, value in enumerate(frame)
        )
        for i, frame in enumerate(frames)
    )


def measured_report(name, path):
    frames = measured_windows(name, path)
    conditions = (
        ("unmodified", None, 0),
        ("added-strong", Event(8, 13, 14, 18), 18),
        ("added-weak", Event(8, 13, 41, 45), 5),
        ("added-short", Event(10, 12, 72, 76), 18),
    )
    return {
        "input": name,
        "prefix_sha256": WSS[name],
        "samples": 70_000,
        "bins": 79,
        "cadence_s": 0.5,
        "cases": [
            {
                "name": case,
                **replay(
                    frames if event is None else _added_power(frames, event, strength),
                    None if event is None else [event],
                    cadence=0.5,
                ),
            }
            for case, event, strength in conditions
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--airport", type=Path)
    parser.add_argument("--laboratory", type=Path)
    args = parser.parse_args()
    report = synthetic_report()
    if args.airport or args.laboratory:
        if args.airport is None or args.laboratory is None:
            parser.error("Provide both pinned prefixes to run measured cases")
        report["measured"] = [
            measured_report(name, getattr(args, name)) for name in WSS
        ]
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
