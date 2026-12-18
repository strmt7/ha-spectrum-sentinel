"""Predict the next window's reported loss from preceding observations only."""

import argparse
import csv
import io
import json
import re
from bisect import bisect_right
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from statistics import fmean
from typing import TextIO

WINDOW_SECONDS = 10
LOSS_THRESHOLD = 5.0
MIN_SUPPORT = 3
MAX_ROWS = 20_000
MAX_CSV_BYTES = 2 * 1024 * 1024
_BUCKETS = (1.0, 5.0, 20.0)
_FIELDS = ["scenario", "run", "second", "loss_pct"]
_ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,47}\Z")
_MODELS = ("learned", "persistence", "prevalence")


@dataclass(frozen=True, slots=True)
class Observation:
    scenario: str
    run: str
    second: int
    loss_pct: float

    def __post_init__(self):
        for value in (self.scenario, self.run):
            if not isinstance(value, str) or _ID.fullmatch(value) is None:
                raise ValueError("Invalid scenario or run ID")
        if type(self.second) is not int or not 0 <= self.second <= 10**9:
            raise ValueError("Invalid elapsed second")
        if type(self.loss_pct) not in (int, float) or not 0 <= self.loss_pct <= 100:
            raise ValueError("Invalid loss percentage")


@dataclass(frozen=True, slots=True)
class Example:
    scenario: str
    run: str
    first_second: int
    previous_loss: float
    high_loss: bool


def parse_csv(stream: TextIO) -> list[Observation]:
    reader = csv.DictReader(stream, strict=True)
    if reader.fieldnames != _FIELDS:
        raise ValueError("Expected scenario,run,second,loss_pct CSV columns in order")
    rows = []
    for r in reader:
        if len(rows) == MAX_ROWS:
            raise ValueError("Too many loss observations")
        if None in r or any(value is None for value in r.values()):
            raise ValueError(f"Invalid CSV shape on row {reader.line_num}")
        try:
            second = int(r["second"])
            loss = float(r["loss_pct"])
            rows.append(Observation(r["scenario"], r["run"], second, loss))
        except ValueError as err:
            raise ValueError(
                f"Invalid observation on CSV row {reader.line_num}"
            ) from err
    return rows


def _blocks(rows: list[Observation], size: int) -> Iterable[list[Observation]]:
    """Use consecutive, disjoint blocks; never bridge an unobserved second."""
    if len(rows) > MAX_ROWS:
        raise ValueError("Too many loss observations")
    by_run: dict[str, list[Observation]] = defaultdict(list)
    for row in rows:
        by_run[row.run].append(row)
    for _, observations in sorted(by_run.items()):
        if len({row.scenario for row in observations}) != 1:
            raise ValueError("A run belongs to multiple topologies")
        block: list[Observation] = []
        prior = None
        for row in sorted(observations, key=lambda item: item.second):
            if row.second == prior:
                raise ValueError("Duplicate elapsed second within run")
            if prior is not None and row.second != prior + 1:
                block.clear()
            prior = row.second
            block.append(row)
            if len(block) == size:
                yield block
                block = []


def matched_examples(
    rows: list[Observation], *, lead: int
) -> tuple[list[Example], list[Example]]:
    """Compare earlier and immediate histories on identical targets, without reuse across blocks."""
    if type(lead) is not int or not 1 <= lead <= WINDOW_SECONDS:
        raise ValueError("Invalid forecast lead")
    early, immediate = [], []
    for block in _blocks(rows, 2 * WINDOW_SECONDS + lead):
        early.append(_example(block, 0))
        immediate.append(_example(block, lead))
    return early, immediate


def _example(block: list[Observation], start: int) -> Example:
    first = block[start]
    before = fmean(item.loss_pct for item in block[start : start + WINDOW_SECONDS])
    after = fmean(item.loss_pct for item in block[-WINDOW_SECONDS:])
    return Example(
        first.scenario, first.run, first.second, before, after >= LOSS_THRESHOLD
    )


def examples(rows: list[Observation]) -> list[Example]:
    return [_example(block, 0) for block in _blocks(rows, 2 * WINDOW_SECONDS)]


def _metrics(predictions: Iterable[tuple[bool, float]]) -> dict:
    errors = []
    confusion = dict.fromkeys(("tp", "tn", "fp", "fn"), 0)
    for actual, probability in predictions:
        errors.append((probability - int(actual)) ** 2)
        positive = probability >= 0.5
        if actual:
            cell = "tp" if positive else "fn"
        else:
            cell = "fp" if positive else "tn"
        confusion[cell] += 1
    return {
        "windows": len(errors),
        "brier": fmean(errors) if errors else None,
        "confusion": confusion,
    }


def _persistence(case: Example) -> float:
    return float(case.previous_loss >= LOSS_THRESHOLD)


def _score(
    cases: list[Example], probabilities: list[float | None], prevalence: float
) -> dict:
    scored: list[tuple[Example, float]] = []
    for case in cases:
        forecast = probabilities[bisect_right(_BUCKETS, case.previous_loss)]
        if forecast is not None:
            scored.append((case, forecast))
    paired = {
        "learned": _metrics(
            (case.high_loss, probability) for case, probability in scored
        ),
        "persistence": _metrics(
            (case.high_loss, _persistence(case)) for case, _ in scored
        ),
        "prevalence": _metrics((case.high_loss, prevalence) for case, _ in scored),
    }
    return {
        "windows": len(cases),
        "positive": sum(case.high_loss for case in cases),
        "scored": len(scored),
        "scored_positive": sum(case.high_loss for case, _ in scored),
        "abstained": len(cases) - len(scored),
        "brier": {model: paired[model]["brier"] for model in _MODELS},
        "confusion": {model: paired[model]["confusion"] for model in _MODELS},
        "always_on": {
            "persistence": _metrics(
                (case.high_loss, _persistence(case)) for case in cases
            ),
            "prevalence": _metrics((case.high_loss, prevalence) for case in cases),
        },
    }


def evaluate(rows: list[Observation], *, holdout: str) -> dict:
    """Fit a small Laplace-smoothed risk table and score one unseen topology."""
    all_cases = examples(rows)
    train = [case for case in all_cases if case.scenario != holdout]
    test = [case for case in all_cases if case.scenario == holdout]
    if not train or not test:
        raise ValueError(
            "Both training and held-out topologies need complete observations"
        )
    totals = [0] * (len(_BUCKETS) + 1)
    positives = totals.copy()
    for case in train:
        index = bisect_right(_BUCKETS, case.previous_loss)
        totals[index] += 1
        positives[index] += int(case.high_loss)
    probabilities = [
        (p + 1) / (n + 2) if n >= MIN_SUPPORT else None
        for p, n in zip(positives, totals, strict=True)
    ]
    prevalence = (sum(positives) + 1) / (len(train) + 2)
    groups: dict[str, list[Example]] = defaultdict(list)
    for case in test:
        groups[case.run].append(case)
    by_run = {
        run: _score(cases, probabilities, prevalence)
        for run, cases in sorted(groups.items())
    }
    result = _score(test, probabilities, prevalence)
    result["by_run"] = by_run
    result["topology"] = holdout
    return {
        "schema": 1,
        "purpose": "offline link-loss forecast; not RF attribution or live alerts",
        "input_rows": len(rows),
        "previous_seconds": WINDOW_SECONDS,
        "forecast_seconds": WINDOW_SECONDS,
        "high_loss_mean_pct": LOSS_THRESHOLD,
        "training_topologies": sorted({case.scenario for case in train}),
        "training_windows": len(train),
        "training_positive": sum(positives),
        "model": {
            "bin_edges_pct": list(_BUCKETS),
            "minimum_support": MIN_SUPPORT,
            "training_prevalence_probability": prevalence,
            "bins": [
                {"training_windows": n, "positive": p, "probability": probability}
                for n, p, probability in zip(
                    totals, positives, probabilities, strict=True
                )
            ],
        },
        "holdout": result,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "csv",
        type=Path,
        help="Input CSV with one elapsed-second loss percentage per row",
    )
    parser.add_argument(
        "--holdout", required=True, help="One entire topology not used in training"
    )
    args = parser.parse_args(argv)
    try:
        if not args.csv.is_file():
            raise ValueError("Expected a regular input CSV file")
        with args.csv.open("rb") as stream:
            content = stream.read(MAX_CSV_BYTES + 1)
        if len(content) > MAX_CSV_BYTES:
            raise ValueError("CSV input exceeds the byte limit")
        report = evaluate(
            parse_csv(io.StringIO(content.decode("utf-8-sig"))), holdout=args.holdout
        )
    except (OSError, ValueError, csv.Error) as err:
        parser.error(str(err))
    print(json.dumps(report, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
