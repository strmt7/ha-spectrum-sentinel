"""Bounded, sequential sweep reports. A sweep is never used as a live alarm input."""

from dataclasses import dataclass

from . import observation_clock
from .measurements import (
    MAX_SOURCES,
    POWER_UNITS,
    SOURCE_ID,
    RetiredSources,
    remaining_lifetime,
)
from .measurements import bounded_number as _number

SWEEP_TTL = 120
MAX_SWEEP_SEGMENTS = 1536
MAX_SWEEP_BINS = 4096
# Half-open raw bin ranges. Linux interpolates DC at 64. Guard its
# immediate neighbors too, which can dominate the tone recordings.
HT40_RANGES = {"ath9k_ht40_lower": (0, 63), "ath9k_ht40_upper": (66, 128)}
CHIPSET_BACKENDS = ("ath9k_fft", "ath10k_fft", *HT40_RANGES)
BACKENDS = ("external", "rtl_power", "hackrf_sweep", "sigmf", *CHIPSET_BACKENDS)
_CHIPSET_SPANS = {
    **{
        name: {end - start: ((end - start) * 343_750,)}
        for name, (start, end) in HT40_RANGES.items()
    },
    "ath9k_fft": {56: (19_250_000,)},
    "ath10k_fft": {
        64: (22_000_000, 44_000_000),
        128: (22_000_000, 44_000_000, 88_000_000),
        256: (22_000_000, 44_000_000, 88_000_000),
    },
}


def chipset_center_index(backend, count):
    """Signed bin index of the FFT center, possibly outside this half."""
    if backend in HT40_RANGES:
        return 64 - HT40_RANGES[backend][0]
    return count // 2


def chipset_bin_step(backend, center_hz, count, span_hz):
    """Validate recorded span and center; return the supported bin spacing."""
    if (
        span_hz not in _CHIPSET_SPANS[backend].get(count, ())
        or center_hz % 1_000_000 != 0
        or not (2300e6 <= center_hz <= 2600e6 or 4800e6 <= center_hz <= 6000e6)
    ):
        raise ValueError("Unsupported chipset FFT grid")
    return span_hz / count


@dataclass(frozen=True, slots=True)
class Segment:
    low: float
    high: float
    at: float
    powers: tuple[float, ...]

    def wire(self):
        return [self.low, self.high, self.at, list(self.powers)]


@dataclass(frozen=True, slots=True)
class Sweep:
    source: str
    backend: str
    unit: str
    segments: tuple[Segment, ...]
    bands: tuple[tuple[float, float], ...]
    bin_count: int
    first_at: float
    measured_at: float
    peak_hz: float
    peak_db: float
    deadline: float
    epoch: int

    @classmethod
    def from_json(cls, data, now, *, steady_now=None):
        if not isinstance(data, dict) or data.get("kind") != "sweep":
            raise ValueError("Expected a sweep report")
        source = data.get("source")
        if not isinstance(source, str) or not SOURCE_ID.fullmatch(source):
            raise ValueError("Invalid sweep source id")
        unit, backend = data.get("unit"), data.get("backend", "external")
        if unit not in POWER_UNITS or backend not in BACKENDS:
            raise ValueError("Unsupported sweep unit or backend")
        raw = data.get("segments")
        if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_SWEEP_SEGMENTS:
            raise ValueError(f"Expected 1–{MAX_SWEEP_SEGMENTS} sweep segments")
        chipset = backend in CHIPSET_BACKENDS
        if chipset and (unit != "dB relative" or len(raw) != 1):
            raise ValueError("A chipset FFT survey needs one relative-power segment")
        parts = []
        known = set()
        count = 0
        for entry in raw:
            if not isinstance(entry, list) or len(entry) != 4:
                raise ValueError(
                    "Expected [low, high, observed_at, powers] in each sweep segment"
                )
            low, high, at, values = entry
            _number(low, 1_000, 100e9 - 1, "lower sweep edge")
            _number(high, low + 1, 100e9, "upper sweep edge")
            at = _number(at, now - SWEEP_TTL, now + 5, "segment timestamp")
            if now - at >= SWEEP_TTL:
                raise ValueError("Expired sweep segment timestamp")
            if (
                not isinstance(values, list)
                or not 1 <= len(values) <= MAX_SWEEP_BINS - count
            ):
                raise ValueError(
                    f"A sweep may contain at most {MAX_SWEEP_BINS} power bins in total"
                )
            if len(values) > high - low:
                raise ValueError("Invalid sweep bin spacing")
            if (low, high) in known:
                raise ValueError("Duplicate sweep segment: provide one sweep at a time")
            known.add((low, high))
            count += len(values)
            powers = tuple(_number(value, -250, 100, "sweep power") for value in values)
            if chipset:
                span = high - low
                center = low + (chipset_center_index(backend, len(powers)) + 0.5) * (
                    span / len(powers)
                )
                chipset_bin_step(backend, center, len(powers), span)
                if max(powers) != 0 or min(powers) < -120:
                    raise ValueError(
                        "A chipset FFT survey must be peak-relative with a -120 dB floor"
                    )
            parts.append(Segment(low, high, at, powers))
        parts.sort(key=lambda part: (part.low, part.high))
        bands = []
        peak_hz = peak_db = None
        for part in parts:
            if bands and part.low <= bands[-1][1]:
                bands[-1] = (bands[-1][0], max(bands[-1][1], part.high))
            else:
                bands.append((part.low, part.high))
            idx, value = max(enumerate(part.powers), key=lambda item: item[1])
            if peak_db is None or value > peak_db:
                peak_db = value
                peak_hz = part.low + (idx + 0.5) * (part.high - part.low) / len(
                    part.powers
                )
        oldest = min(part.at for part in parts)
        steady = now if steady_now is None else steady_now
        return cls(
            source,
            backend,
            unit,
            tuple(parts),
            tuple(bands),
            count,
            oldest,
            max(part.at for part in parts),
            peak_hz,
            peak_db,
            steady + remaining_lifetime(SWEEP_TTL, now, oldest),
            observation_clock.suspend_epoch(),
        )

    def stale(self, steady):
        # One recent segment must not make an entire older sweep look recent.
        return (
            steady >= self.deadline or self.epoch != observation_clock.suspend_epoch()
        )

    def report(self):
        return {
            "kind": "sweep",
            "source": self.source,
            "backend": self.backend,
            "unit": self.unit,
            "segments": [part.wire() for part in self.segments],
        }

    def summary(self, now):
        lo, hi = self.bands[0][0], self.bands[-1][1]
        return {
            "id": self.source,
            "backend": self.backend,
            "unit": self.unit,
            "state": "stale" if self.stale(now) else "fresh",
            "first_at": self.first_at,
            "measured_at": self.measured_at,
            "low_hz": lo,
            "high_hz": hi,
            "span_hz": hi - lo,
            "covered_hz": sum(high - low for low, high in self.bands),
            "band_count": len(self.bands),
            "bin_count": self.bin_count,
        }

    def detail(self, now):
        return {
            **self.summary(now),
            "peak_hz": self.peak_hz,
            "peak_db": self.peak_db,
            "bands_hz": [list(band) for band in self.bands],
            "segments": [part.wire() for part in self.segments],
        }


class SweepFeed:
    """Latest sweep per source, independent of the real-time power detector."""

    def __init__(self):
        self._retired = RetiredSources()
        self._latest: dict[str, Sweep] = {}

    def accept(self, data, now, *, steady_now=None):
        steady = now if steady_now is None else steady_now
        sweep = Sweep.from_json(data, now, steady_now=steady)
        previous = self._latest.get(sweep.source)
        cutoff = (
            previous.measured_at
            if previous is not None
            else self._retired.cutoff(sweep.source)
        )
        if sweep.measured_at <= cutoff:
            raise ValueError("Sweep is not newer than the last report")
        if previous is None and len(self._latest) >= MAX_SOURCES:
            oldest = min(
                (
                    entry
                    for entry in self._latest.values()
                    if entry.stale(steady) and now - entry.measured_at >= SWEEP_TTL
                ),
                key=lambda entry: entry.deadline,
                default=None,
            )
            if oldest is None:
                raise ValueError("Sweep source limit reached")
            self._retired.replace(sweep.source, oldest.source, oldest.measured_at)
            del self._latest[oldest.source]
        self._latest[sweep.source] = sweep

    def summary(self, now):
        return [sweep.summary(now) for _, sweep in sorted(self._latest.items())]

    def detail(self, source, now):
        if source is None:
            selected = max(
                (s for s in self._latest.values() if not s.stale(now)),
                key=lambda s: (s.measured_at, s.source),
                default=None,
            )
        else:
            selected = self._latest.get(source)
        return (
            selected.detail(now)
            if selected is not None and not selected.stale(now)
            else None
        )
