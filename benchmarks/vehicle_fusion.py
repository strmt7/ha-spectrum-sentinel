"""Offline multi-radio goodput pilot; no Home Assistant or hardware access."""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
import re
import stat
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass
from pathlib import Path
from statistics import fmean, median, quantiles
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

URL = "https://zenodo.org/api/records/6884095/files/wifi-exp-log-summary.csv/content"
SIZE = 11_281_179
SHA256 = "54ed59246aba32a17bbbfe1a619a42ae5f0120c3f56afb2689aeed54a8a50ae4"
MAX_ROWS = 50_000
FIT = ("302", "303", "304")
HOLDOUT = ("401", "402", "403", "404", "405")
SECONDS = 5
MIN_EVIDENCE = 3
AC = ("ac_goodput", "ac_rssi_dbm", "ac_log_retries")
N = ("n_goodput", "n_rssi_dbm", "n_log_retries")
AD = ("ad_goodput", "ad_snr_db", "ad_log_retries")
RADIO_FIELDS = {"ac": AC, "n": N, "ad": AD}
FEATURES = AC + N + AD
MODES = {
    "signal_only": (AC[1],),
    "same_radio": AC,
    "fusion": FEATURES + ("n_present", "ad_present"),
}
REQUIRED = {
    "traceNr",
    "systime",
    "wifiType",
    "isIperfOn",
    "isInLap",
    "tghptConsumer",
    "rssiMean",
    "snrMean",
    "nRetries",
    "nBytesReceived",
}


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def read_dataset(path: Path | None) -> str:
    """Read only the fingerprinted release, never a replacement or redirect."""
    if path is None:
        client = build_opener(ProxyHandler({}), _NoRedirect())
        request = Request(URL, headers={"Accept-Encoding": "identity"})
        with client.open(request, timeout=30) as response:
            if (
                response.status != 200
                or response.geturl() != URL
                or response.headers.get("Content-Length", str(SIZE)) != str(SIZE)
                or response.headers.get("Content-Encoding", "identity") != "identity"
            ):
                raise ValueError(
                    "The source response does not match the dataset contract"
                )
            data = response.read(SIZE + 1)
    else:
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_size != SIZE:
            raise ValueError("Expected the exact, regular Zenodo CSV file")
        with path.open("rb") as stream:
            data = stream.read(SIZE + 1)
    if len(data) != SIZE or hashlib.sha256(data).hexdigest() != SHA256:
        raise ValueError("Dataset bytes do not match the pinned SHA-256")
    return data.decode("utf-8-sig")


@dataclass(frozen=True, slots=True)
class Observation:
    trace: str
    second: int
    radio: str
    goodput: float
    signal: float | None
    retries: float | None


def _number(text: str, low: float, high: float) -> float:
    result = float(text)
    if not low <= result <= high:
        raise ValueError("Measurement outside the supported numeric range")
    return result


def parse_rows(text: str) -> Iterable[Observation]:
    """Select an explicit field allowlist; do not retain identity or location."""
    rows = csv.DictReader(io.StringIO(text, newline=""))
    headers = rows.fieldnames or []
    if len(headers) != len(set(headers)) or not REQUIRED.issubset(headers):
        raise ValueError("Unexpected measurement header")
    for index, row in enumerate(rows, 1):
        if index > MAX_ROWS or None in row or any(row[k] is None for k in REQUIRED):
            raise ValueError("Dataset row budget or structure is invalid")
        trace, radio, second = (row[k] for k in ("traceNr", "wifiType", "systime"))
        if (
            trace not in FIT + HOLDOUT
            or radio not in RADIO_FIELDS
            or not re.fullmatch(r"[0-9]{10}\.0", second)
            or any(row[k] not in ("0", "1") for k in ("isIperfOn", "isInLap"))
        ):
            raise ValueError("Unknown trace, radio, second or active flag")
        if row["isIperfOn"] == "0" or row["isInLap"] == "0":
            continue
        signal = _number(row["snrMean" if radio == "ad" else "rssiMean"], -200, 100)
        received = _number(row["nBytesReceived"], 0, 1e12)
        retries = _number(row["nRetries"], 0, 1e9)
        yield Observation(
            trace,
            int(second[:-2]),
            radio,
            _number(row["tghptConsumer"], 0, 1e9),
            None if signal == -100 else signal,
            retries if received > 0 else None,
        )


@dataclass(frozen=True, slots=True)
class Window:
    trace: str
    start: int
    history: Mapping[str, float | None]
    future_goodput: float

    def vector(self, mode: str) -> tuple[float | None, ...] | None:
        if mode == "signal_only":
            signal = self.history[AC[1]]
            return None if signal is None else (signal,)
        main = tuple(self.history[name] for name in AC)
        if None in main:
            return None
        if mode == "same_radio":
            return main
        if mode != "fusion":
            raise ValueError("Unknown model input mode")
        peers = tuple(tuple(self.history[k] for k in fields) for fields in (N, AD))
        complete = tuple(None not in row for row in peers)
        if not any(complete):
            return None
        usable = tuple(
            v
            for row, seen in zip(peers, complete, strict=True)
            for v in (row if seen else (None,) * len(row))
        )
        return main + usable + tuple(float(value) for value in complete)


def _past_values(rows: list[Observation]) -> tuple[float | None, ...]:
    columns = (
        [r.goodput for r in rows],
        [r.signal for r in rows],
        [r.retries for r in rows],
    )
    grouped = [[a for a in field if a is not None] for field in columns]
    goodput, signal, retries = [
        median(v) if len(v) >= MIN_EVIDENCE else None for v in grouped
    ]
    return goodput, signal, None if retries is None else math.log1p(retries)


def make_windows(observations: Iterable[Observation]) -> list[Window]:
    """Build disjoint known target intervals, joining peers to history only."""
    traces: dict[str, dict[tuple[int, str], Observation]] = defaultdict(dict)
    for row in observations:
        key = row.second, row.radio
        if key in traces[row.trace]:
            raise ValueError("Duplicate radio row in the same trace and second")
        traces[row.trace][key] = row
    result = []
    for trace, indexed in sorted(traces.items()):
        block: list[int] = []
        for second in sorted(s for s, radio in indexed if radio == "ac"):
            if block and second != block[-1] + 1:
                block.clear()
            block.append(second)
            if len(block) != 2 * SECONDS:
                continue
            history = {}
            for radio, fields in RADIO_FIELDS.items():
                past = [
                    indexed[(s, radio)]
                    for s in block[:SECONDS]
                    if (s, radio) in indexed
                ]
                history.update(zip(fields, _past_values(past), strict=True))
            future = median(indexed[(s, "ac")].goodput for s in block[SECONDS:])
            result.append(Window(trace, block[0], history, future))
            block.clear()
    return result


def split_by_day(windows: Iterable[Window]) -> tuple[list[Window], list[Window]]:
    fit, test = [], []
    for item in windows:
        if item.trace in FIT:
            fit.append(item)
        elif item.trace in HOLDOUT:
            test.append(item)
        else:
            raise ValueError("Trace does not belong to the preregistered split")
    return fit, test


@dataclass(frozen=True, slots=True)
class Logistic:
    fields: tuple[str, ...]
    center: tuple[float, ...]
    scale: tuple[float, ...]
    weights: tuple[float, ...]
    intercept: float

    def __post_init__(self):
        if (
            self.fields not in MODES.values()
            or len(
                {len(x) for x in (self.fields, self.center, self.scale, self.weights)}
            )
            != 1
            or not all(
                math.isfinite(v)
                for v in (*self.center, *self.scale, *self.weights, self.intercept)
            )
            or not all(v > 0 for v in self.scale)
        ):
            raise ValueError("Invalid model parameters")

    @classmethod
    def from_json(cls, data: str) -> Logistic:
        p = json.loads(data)
        return cls(
            tuple(p["fields"]),
            tuple(p["center"]),
            tuple(p["scale"]),
            tuple(p["weights"]),
            p["intercept"],
        )

    def score(self, vector: tuple[float | None, ...] | None) -> float | None:
        if vector is None:
            return None
        if len(vector) != len(self.fields) or not all(
            v is None or math.isfinite(v) for v in vector
        ):
            raise ValueError("Model inputs do not match the trained feature contract")
        log_odds = self.intercept + math.fsum(
            ((v - c) / s) * w
            for v, c, s, w in zip(
                vector, self.center, self.scale, self.weights, strict=True
            )
            if v is not None
        )
        odds = math.exp(-abs(log_odds))
        return 1 / (1 + odds) if log_odds >= 0 else odds / (1 + odds)


def _fit(mode: str, examples: list[Window], cutoff: float) -> tuple[Logistic, int]:
    from sklearn.linear_model import LogisticRegression
    from threadpoolctl import threadpool_limits

    rows = [
        (v, int(w.future_goodput < cutoff))
        for w in examples
        if (v := w.vector(mode)) is not None
    ]
    if len({y for _, y in rows}) != 2:
        raise ValueError("Both outcomes must be observed in fit-day data")
    vectors, y = zip(*rows, strict=True)
    center = tuple(
        fmean(known) if (known := [v for v in col if v is not None]) else 0.0
        for col in zip(*vectors, strict=True)
    )
    scale = tuple(
        math.sqrt(fmean((v - m) ** 2 if v is not None else 0.0 for v in col)) or 1.0
        for col, m in zip(zip(*vectors, strict=True), center, strict=True)
    )
    x = [
        [
            (v - c) / s if v is not None else 0.0
            for v, c, s in zip(row, center, scale, strict=True)
        ]
        for row in vectors
    ]
    with threadpool_limits(limits=1):
        trainer = LogisticRegression(
            alpha=1.0, solver="lbfgs", max_iter=1000, tol=1e-9
        ).fit(x, y)
        if trainer.n_iter_[0] >= trainer.max_iter or list(trainer.classes_) != [0, 1]:
            raise ValueError("Fit did not converge to the expected binary model")
        model = Logistic(
            MODES[mode],
            center,
            scale,
            tuple(float(v) for v in trainer.coef_[0]),
            float(trainer.intercept_[0]),
        )
        loaded = Logistic.from_json(json.dumps(asdict(model), allow_nan=False))
        probs = trainer.predict_proba(x)[:, 1]
        if any(
            abs(s - loaded.score(v)) > 1e-12
            for v, s in zip(vectors, probs, strict=True)
        ):
            raise ValueError("Exported model differs from the trainer")
    return loaded, len(rows)


def score_metrics(
    truth: Iterable[int], scores: Iterable[float | None], onsets: Iterable[bool]
) -> dict:
    rows = list(zip(truth, scores, onsets, strict=True))
    scored = [(actual, prob, onset) for actual, prob, onset in rows if prob is not None]
    tp = sum(actual == 1 and prob >= 0.5 for actual, prob, _ in scored)
    fp = sum(actual == 0 and prob >= 0.5 for actual, prob, _ in scored)
    tn = sum(actual == 0 and prob < 0.5 for actual, prob, _ in scored)
    positives = sum(actual == 1 for actual, _, _ in rows)
    onset_count = sum(onset for _, _, onset in rows)
    return {
        "eligible": len(rows),
        "scored": len(scored),
        "low_goodput": positives,
        "abstained_low_goodput": sum(
            actual == 1 and prob is None for actual, prob, _ in rows
        ),
        "true_alerts": tp,
        "false_alerts": fp,
        "precision": tp / (tp + fp) if tp + fp else None,
        "recall_all_eligible": tp / positives if positives else None,
        "accuracy_scored": (tp + tn) / len(scored) if scored else None,
        "onsets": onset_count,
        "onsets_flagged": sum(onset and prob >= 0.5 for _, prob, onset in scored),
        "brier": fmean((prob - actual) ** 2 for actual, prob, _ in scored)
        if scored
        else None,
    }


def _evaluate(windows: list[Window]) -> tuple[dict, dict]:
    fit, test = split_by_day(windows)
    if {w.trace for w in fit} != set(FIT) or {w.trace for w in test} != set(HOLDOUT):
        raise ValueError("The measured recording split is incomplete")
    cutoff = quantiles([w.future_goodput for w in fit], n=4, method="inclusive")[0]
    prevalence = fmean(w.future_goodput < cutoff for w in fit)
    fitted = {mode: _fit(mode, fit, cutoff) for mode in MODES}
    scores = {
        mode: [model.score(w.vector(mode)) for w in test]
        for mode, (model, _) in fitted.items()
    }
    scores["persistence"] = [float(w.history["ac_goodput"] < cutoff) for w in test]
    scores["fit_prevalence"] = [prevalence] * len(test)
    truth = [int(w.future_goodput < cutoff) for w in test]
    onsets = [
        bool(y and past == 0)
        for y, past in zip(truth, scores["persistence"], strict=True)
    ]
    by_time = {(w.trace, w.start): w for w in test}
    lagged: list[float | None] = []
    for w in test:
        prev = by_time.get((w.trace, w.start - 2 * SECONDS))
        hist = {**w.history, **{k: prev.history[k] for k in N + AD}} if prev else None
        lagged.append(
            fitted["fusion"][0].score(
                Window(w.trace, w.start, hist, w.future_goodput).vector("fusion")
            )
            if hist
            else None
        )

    def metrics(vector, indices):
        return score_metrics(
            (truth[i] for i in indices),
            (vector[i] for i in indices),
            (onsets[i] for i in indices),
        )

    paired = [i for i, val in enumerate(scores["fusion"]) if val is not None]
    lag_pair = [i for i in paired if lagged[i] is not None]
    common = {m: metrics(v, paired) for m, v in scores.items()}
    if not paired or not lag_pair:
        raise ValueError("No common cases for the paired comparisons")
    fusion = common["fusion"]
    best_baseline = min(
        (m for m in common if m != "fusion"), key=lambda m: common[m]["brier"]
    )
    research_gate = (
        len(paired) / len(test) >= 0.80
        and common[best_baseline]["brier"] - fusion["brier"] >= 0.01
        # Eligibility is measured over all holdout onsets, not only scored rows.
        and 0 < fusion["onsets"] == sum(onsets)
        and fusion["onsets_flagged"]
        >= max(m["onsets_flagged"] for m in common.values())
    )
    report = {
        "schema": 1,
        "seconds_history_and_target": [SECONDS, SECONDS],
        "fit_cutoff_reported_goodput": cutoff,
        "fit_windows": len(fit),
        "fit_per_model": {m: count for m, (_, count) in fitted.items()},
        "fit_low_goodput": sum(w.future_goodput < cutoff for w in fit),
        "heldout_windows": len(test),
        "full_holdout": {
            m: metrics(pred, range(len(test))) for m, pred in scores.items()
        },
        "paired_holdout": common,
        "per_trace_fusion": {
            t: metrics(
                scores["fusion"], [i for i, w in enumerate(test) if w.trace == t]
            )
            for t in HOLDOUT
        },
        "lag_control": {
            "aligned": metrics(scores["fusion"], lag_pair),
            "prior_peers": metrics(lagged, lag_pair),
        },
        "best_paired_baseline": best_baseline,
        "passes_pilot_gate": research_gate,
        "runtime_enabled": False,
    }
    return report, {
        "schema": 1,
        "offline_only": True,
        "model": asdict(fitted["fusion"][0]),
        "goodput_cutoff": cutoff,
    }


def evaluate(windows: list[Window]) -> tuple[dict, dict]:
    """Evaluate arbitrary windows without attributing them to a measured dataset."""
    report, artifact = _evaluate(windows)
    report["meets_metric_gate"] = report["passes_pilot_gate"]
    report["passes_pilot_gate"] = False
    return report, artifact


def evaluate_dataset(path: Path | None) -> tuple[dict, dict]:
    """Attach published provenance only after checking the exact input bytes."""
    report, artifact = _evaluate(make_windows(parse_rows(read_dataset(path))))
    report.update(source_doi="10.5281/zenodo.6884095", source_sha256=SHA256)
    return report, artifact


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument(
        "--csv", type=Path, help="Exact verified public CSV already on disk"
    )
    source.add_argument(
        "--download", action="store_true", help="Read the pinned CC BY CSV from Zenodo"
    )
    parser.add_argument(
        "--model-out", type=Path, help="Write non-executable pilot JSON to a new file"
    )
    args = parser.parse_args()
    report, artifact = evaluate_dataset(args.csv)
    if args.model_out is not None:
        with args.model_out.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(
                json.dumps(
                    artifact, sort_keys=True, separators=(",", ":"), allow_nan=False
                )
                + "\n"
            )
    print(json.dumps(report, sort_keys=True, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
