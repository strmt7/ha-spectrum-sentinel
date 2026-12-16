"""Bounded aggregate observations from receivers this integration does not drive."""

from dataclasses import dataclass

from .power import MAX_SOURCES, SOURCE_ID, _number

RADIO_TTL = 45
RADIO_SOURCE_LIMIT = MAX_SOURCES
_FIELDS = {
    "kind",
    "version",
    "source",
    "medium",
    "measured_at",
    "center_hz",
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
    medium: str
    measured_at: float
    deadline: float
    center_hz: int | None
    window_s: float | None
    metrics: dict[str, float]


class RadioTelemetry:
    """One validated sample per source. No polling, hardware I/O or history."""

    def __init__(self):
        self._readings: dict[str, _Reading] = {}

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
        remaining = RADIO_TTL - max(0.0, now - at)
        if remaining <= 0:
            raise ValueError("Radio telemetry has already expired")
        old = self._readings.get(source)
        if old is not None and at <= old.measured_at:
            raise ValueError("Radio telemetry is not newer than the last report")
        center = data.get("center_hz")
        if center is not None and (
            type(center) is not int or not 1 <= center <= 10**12
        ):
            raise ValueError("Invalid reported channel center")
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
            del self._readings[oldest]
        self._readings[source] = _Reading(
            medium, at, steady + remaining, center, window, values
        )

    def summary(self, steady: float) -> list[dict]:
        readings = []
        for source, row in sorted(self._readings.items()):
            fresh = steady < row.deadline
            readings.append(
                {
                    "id": source,
                    "medium": row.medium,
                    "measured_at": row.measured_at,
                    "center_hz": row.center_hz,
                    "window_s": row.window_s,
                    "state": "fresh" if fresh else "stale",
                    "metrics": dict(row.metrics) if fresh else {},
                }
            )
        return readings
