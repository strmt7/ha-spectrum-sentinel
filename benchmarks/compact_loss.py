"""Small, offline-only forecasters for the disjoint link-loss benchmark."""

from math import exp, log1p
from statistics import fmean

from .link_loss import (
    MIN_SUPPORT,
    WINDOW_SECONDS,
    _metrics,
    _persistence,
    examples,
    matched_examples,
)


def _feature(loss):
    # Fixed scaling independent of the test distribution.
    return log1p(loss) / log1p(100)


def _fit(train):
    # Full batch logistic regression with a fixed L2 penalty on the slope.
    points = [(_feature(row.previous_loss), row.high_loss) for row in train]
    bias = slope = 0.0
    for _ in range(500):
        errors = [(x, 1 / (1 + exp(-bias - slope * x)) - y) for x, y in points]
        bias -= fmean(error for _, error in errors)
        slope -= fmean(error * x for x, error in errors) + 0.01 * slope

    # Decision stump. Check each distinct boundary with supported leaves.
    ordered = sorted((row.previous_loss, int(row.high_loss)) for row in train)
    n = len(ordered)
    positives = sum(y for _, y in ordered)
    best = None
    left = 0
    for i, ((x, y), (next_x, _)) in enumerate(
        zip(ordered, ordered[1:], strict=False), 1
    ):
        left += y
        if x == next_x or min(i, n - i) < MIN_SUPPORT:
            continue
        right = positives - left
        impurity = left * (i - left) / i + right * (n - i - right) / (n - i)
        candidate = (
            impurity,
            (x + next_x) / 2,
            (left + 1) / (i + 2),
            (right + 1) / (n - i + 2),
            i,
        )
        if best is None or candidate < best:
            best = candidate
    if best is None:
        raise ValueError("No supported training split")
    _, cut, low, high, count = best
    return {
        "training_windows": n,
        "positive": positives,
        "logistic": {"bias": bias, "slope": slope},
        "stump": {
            "cut_pct": cut,
            "below": low,
            "above": high,
            "support": [count, n - count],
        },
    }


def compare(rows, *, holdout):
    return _compare(examples(rows), holdout)


def compare_leads(rows, *, holdout):
    """Fixed five-second earlier control with disjoint 25-second blocks."""
    lead = 5
    earlier, immediate = matched_examples(rows, lead=lead)
    return {
        "block_seconds": 2 * WINDOW_SECONDS + lead,
        "forecast_lead_seconds": lead,
        "earlier": _compare(earlier, holdout),
        "immediate": _compare(immediate, holdout),
    }


def _compare(cases, holdout):
    train = [r for r in cases if r.scenario != holdout]
    test = [r for r in cases if r.scenario == holdout]
    if not test or len({r.high_loss for r in train}) != 2:
        raise ValueError("Need both training labels and an independent test topology")
    fit = _fit(train)
    logistic = fit["logistic"]
    stump = fit["stump"]
    predictors = {
        "logistic": lambda row: (
            1
            / (
                1
                + exp(
                    -logistic["bias"] - logistic["slope"] * _feature(row.previous_loss)
                )
            )
        ),
        "stump": lambda row: stump[
            "below" if row.previous_loss < stump["cut_pct"] else "above"
        ],
        "persistence": _persistence,
    }

    def score(subset):
        return {
            name: _metrics((r.high_loss, fn(r)) for r in subset)
            for name, fn in predictors.items()
        }

    return {
        "fit": fit,
        "holdout": holdout,
        "forecast_seconds": WINDOW_SECONDS,
        "abstained": 0,
        "scores": score(test),
        "by_run": {
            key: score([row for row in test if row.run == key])
            for key in sorted({r.run for r in test})
        },
    }
