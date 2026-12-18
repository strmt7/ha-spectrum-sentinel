"""Bounded aggregate observations from receivers this integration does not drive."""

from collections import OrderedDict, deque
from dataclasses import dataclass

from .measurements import MAX_SOURCES, SOURCE_ID, remaining_lifetime
from .measurements import bounded_number as _number

RADIO_TTL = 45
RADIO_SOURCE_LIMIT = MAX_SOURCES
CONTEXT_TTL = 180
CONTEXT_REPORTS = 32
MAX_FREQUENCY_HZ = 10**12
_FIELDS = {
    "kind",
    "version",
    "source",
    "medium",
    "measured_at",
    "center_hz",
    "bandwidth_hz",
    "window_s",
    "metrics",
}
_METRICS = {
    "rssi_dbm": (-180, 50),
    "snr_db": (-100, 150),
    "noise_dbm": (-220, 50),
    "lqi": (0, 255),
    "busy_pct": (0, 100),
    "retry_pct": (0, 100),
    "loss_pct": (0, 100),
}
_RATES = {"busy_pct", "retry_pct", "loss_pct"}


def _identifier(value, field):
    if not isinstance(value, str) or SOURCE_ID.fullmatch(value) is None:
        raise ValueError(f"Invalid {field}")
    return value


@dataclass(frozen=True, slots=True)
class _Reading:
    sequence: int
    medium: str
    measured_at: float
    deadline: float
    context_deadline: float
    center_hz: int | None
    bandwidth_hz: int | None
    window_s: float | None
    metrics: dict[str, float]
    start: float | None
    lower_twice: int | None
    upper_twice: int | None

    def describe(self, source: str, *, show_metrics: bool = True) -> dict:
        row = {
            "id": source,
            "medium": self.medium,
            "measured_at": self.measured_at,
            "center_hz": self.center_hz,
            "window_s": self.window_s,
            "metrics": dict(self.metrics) if show_metrics else {},
        }
        if self.bandwidth_hz is not None:
            row["bandwidth_hz"] = self.bandwidth_hz
        return row


@dataclass(frozen=True, slots=True)
class DecisionContext:
    """Admission order survives equal wall timestamps and later clock steps."""

    sequence: int
    reasons: tuple[str, ...]


def _reason(row, at, frequency_twice, now, steady):
    if steady >= row.context_deadline:
        return "expired"
    if row.measured_at > now:
        return "future_end"
    if row.start is None:
        return "unknown_window"
    if row.lower_twice is None:
        return "unknown_band"
    if not row.start < at <= row.measured_at:
        return "outside_window"
    if not row.lower_twice <= frequency_twice < row.upper_twice:
        return "outside_band"
    return "matched"


class RadioTelemetry:
    """Latest telemetry and a bounded set of reports eligible for context."""

    def __init__(self):
        self._sequence = 0
        self._retired: OrderedDict[str, float] = OrderedDict()
        self._retired_through = float("-inf")
        self._readings: dict[str, _Reading] = {}
        self._context: dict[str, deque[_Reading]] = {}

    def accept(self, data: dict, now: float, steady: float) -> None:
        version = data.get("version")
        if (
            data.get("kind") != "radio_telemetry"
            or type(version) is not int
            or version != 1
        ):
            raise ValueError("Unsupported radio telemetry schema")
        if not data.keys() <= _FIELDS:
            raise ValueError("Unexpected radio telemetry fields")
        source = _identifier(data.get("source"), "source id")
        medium = _identifier(data.get("medium"), "medium id")
        oldest_time = now - RADIO_TTL
        at = _number(data.get("measured_at"), oldest_time, now + 5, "measured_at")
        remaining = remaining_lifetime(RADIO_TTL, now, at)
        if remaining <= 0:
            raise ValueError("Radio telemetry has already expired")
        old = self._readings.get(source)
        cutoff = (
            old.measured_at
            if old is not None
            else max(self._retired_through, self._retired.get(source, float("-inf")))
        )
        if at <= cutoff:
            raise ValueError("Radio telemetry is not newer than the last report")
        center = data.get("center_hz")
        if center is not None and (
            type(center) is not int or not 1 <= center <= MAX_FREQUENCY_HZ
        ):
            raise ValueError("Invalid reported channel center")
        width = data.get("bandwidth_hz")
        if width is not None and (
            type(width) is not int
            or width <= 0
            or center is None
            or not 0 < 2 * center - width < 2 * center + width <= 2 * MAX_FREQUENCY_HZ
        ):
            raise ValueError("Invalid reported channel bandwidth")
        window = data.get("window_s")
        if window is not None:
            window = _number(window, 0.001, 300, "reporting window")
        raw = data.get("metrics")
        if not isinstance(raw, dict) or not raw or not raw.keys() <= _METRICS.keys():
            raise ValueError("Invalid radio metrics")
        if window is None and _RATES.intersection(raw):
            raise ValueError("Percentage metrics require a reporting window")
        values = {
            metric: _number(value, *_METRICS[metric], metric)
            for metric, value in raw.items()
        }
        if old is None and len(self._readings) >= RADIO_SOURCE_LIMIT:
            # A slightly fast producer clock can leave a reading stale for
            # display while its original timestamp is still admissible.
            evictable = (
                key
                for key, reading in self._readings.items()
                if reading.deadline <= steady and reading.measured_at <= oldest_time
            )
            oldest = min(
                evictable, key=lambda key: self._readings[key].deadline, default=None
            )
            if oldest is None:
                raise ValueError("Radio telemetry source limit reached")
            # A wall clock rollback can reopen the timestamp window after
            # eviction. Keep only the last timestamp per retired source.
            # Forget a returning alias only after successful validation.
            self._retired.pop(source, None)
            self._retired[oldest] = self._readings.pop(oldest).measured_at
            if len(self._retired) > RADIO_SOURCE_LIMIT:
                _, retired_at = self._retired.popitem(last=False)
                self._retired_through = max(self._retired_through, retired_at)
            self._context.pop(oldest, None)
        self._sequence += 1
        reading = _Reading(
            sequence=self._sequence,
            medium=medium,
            measured_at=at,
            deadline=steady + remaining,
            context_deadline=steady + CONTEXT_TTL,
            center_hz=center,
            bandwidth_hz=width,
            window_s=window,
            metrics=values,
            start=at - window if window is not None else None,
            lower_twice=2 * center - width if width is not None else None,
            upper_twice=2 * center + width if width is not None else None,
        )
        self._readings[source] = reading
        if width is not None and window is not None:
            self._context.setdefault(source, deque(maxlen=CONTEXT_REPORTS)).append(
                reading
            )

    def _selected(self, at, frequency_hz, now, steady):
        """One representative per route. On failure explain its latest reading."""
        twice = 2 * frequency_hz
        for source, latest in sorted(self._readings.items()):
            best = None
            # Source clocks are strictly increasing at admission. Walk back
            # from the newest report and stop before the first impossible end.
            for row in reversed(self._context.get(source, ())):
                if row.measured_at < at:
                    break
                if _reason(row, at, twice, now, steady) != "matched":
                    continue
                if best is None or (row.window_s, row.measured_at) < (
                    best.window_s,
                    best.measured_at,
                ):
                    best = row
            if best is not None:
                yield source, best, "matched"
            else:
                yield source, latest, _reason(latest, at, twice, now, steady)

    def matching_rise(
        self, at: float, frequency_hz: float, *, now: float, steady: float
    ) -> list[dict]:
        """Return the original matching reports without review metadata."""
        return [
            row.describe(source)
            for source, row, reason in self._selected(at, frequency_hz, now, steady)
            if reason == "matched"
        ]

    def decision(self, event, now, steady):
        selected = self._selected(
            event["measured_at"], event["frequency_hz"], now, steady
        )
        return DecisionContext(
            self._sequence, tuple(reason for _, _, reason in selected)
        )

    def review(self, event, decision, now, steady):
        """Explain the export using the same clock pair and selection as its matches."""
        matches, checks = [], []
        for source, row, reason in self._selected(
            event["measured_at"], event["frequency_hz"], now, steady
        ):
            check = {
                "reason": reason,
                "received_later": row.sequence > decision.sequence,
            }
            if reason != "expired":
                check.update(
                    measured_at=row.measured_at,
                    window_s=row.window_s,
                    center_hz=row.center_hz,
                    bandwidth_hz=row.bandwidth_hz,
                )
            if reason == "matched":
                check["context_index"] = len(matches)
                matches.append(row.describe(source))
            checks.append(check)
        return matches, {"at_detection": list(decision.reasons), "at_export": checks}

    def summary(self, steady: float) -> list[dict]:
        readings = []
        for source, row in sorted(self._readings.items()):
            fresh = steady < row.deadline
            readings.append(
                {
                    **row.describe(source, show_metrics=fresh),
                    "state": "fresh" if fresh else "stale",
                }
            )
        return readings
