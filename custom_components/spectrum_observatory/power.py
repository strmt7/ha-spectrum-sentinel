"""Bounded, receiver-specific RF power measurements; no hardware I/O here."""

import re
from collections import deque
from dataclasses import dataclass
from statistics import median

from . import observation_clock
from .measurements import (
    DOMAIN,
    MAX_SOURCES,
    POWER_UNITS,
    SOURCE_ID,
    RetiredSources,
    remaining_lifetime,
)
from .measurements import bounded_number as _number

EVENT_POWER_RISE = f"{DOMAIN}_power_rise"
POWER_TTL = 35
MAX_BINS = 512
HISTORY_ROWS = 48
BASELINE_FRAMES = 8
BASELINE_WINDOW = 16
MIN_RISE_DB = 10.0
HOLD_FRAMES = 3


@dataclass(frozen=True, slots=True)
class Acquisition:
    mode: str
    duration: float
    session: str | None = None
    sequence: int | None = None
    report_interval: float | None = None
    reference_id: str | None = None

    @classmethod
    def from_json(cls, raw):
        if raw is None:
            return None
        if not isinstance(raw, dict):
            raise ValueError("Invalid acquisition metadata")
        mode = raw.get("mode")
        if mode not in ("burst", "continuous"):
            raise ValueError("Unsupported acquisition mode")
        duration = _number(raw.get("window_s"), 1e-8, 10, "acquisition window")
        session = raw.get("session")
        seq = raw.get("sequence")
        if mode == "continuous":
            if not isinstance(session, str) or not SOURCE_ID.fullmatch(session):
                raise ValueError("Invalid capture session")
            if type(seq) is not int or not 1 <= seq <= 2**53 - 1:
                raise ValueError("Invalid capture sequence")
        elif session is not None or seq is not None:
            raise ValueError("Burst reports must not claim stream continuity")
        cadence = raw.get("report_interval_s")
        if cadence is not None:
            cadence = _number(cadence, 0.5, 10, "report interval")
        reference = raw.get("reference_id")
        if "reference_id" in raw and (
            not isinstance(reference, str)
            or not re.fullmatch(r"[0-9a-f]{32}", reference)
        ):
            raise ValueError("Invalid acquisition reference ID")
        return cls(mode, duration, session, seq, cadence, reference)

    @property
    def profile(self):
        return self.mode, self.duration, self.session, self.reference_id


@dataclass(frozen=True, slots=True)
class SpectrumFrame:
    """A uniform grid of bin centers, with explicit power units."""

    source: str
    measured_at: float
    start_hz: float
    step_hz: float
    unit: str
    values_db: tuple[float, ...]
    peak_hold_db: tuple[float, ...] | None = None
    acquisition: Acquisition | None = None

    @classmethod
    def from_json(cls, data, now: float):
        if not isinstance(data, dict):
            raise ValueError("Expected a JSON object")
        source = data.get("source")
        if not isinstance(source, str) or SOURCE_ID.fullmatch(source) is None:
            raise ValueError("Invalid source id")
        at = _number(data.get("measured_at"), now - POWER_TTL, now + 5, "measured_at")
        start = _number(data.get("start_hz"), 1_000, 100e9, "start_hz")
        step = _number(data.get("step_hz"), 1, 100e6, "step_hz")
        unit = data.get("unit")
        if unit not in POWER_UNITS:
            raise ValueError("Unsupported power unit")
        values = data.get("values_db")
        if not isinstance(values, list) or not 2 <= len(values) <= MAX_BINS:
            raise ValueError(f"Expected 2–{MAX_BINS} bins")
        if start + step * (len(values) - 1) > 100e9:
            raise ValueError("Frequency grid exceeds supported bounds")
        powers = tuple(_number(value, -250, 100, "power value") for value in values)
        raw_peaks = data.get("peak_hold_db")
        peaks = None
        if raw_peaks is not None:
            if not isinstance(raw_peaks, list) or len(raw_peaks) != len(powers):
                raise ValueError("Peak hold must share the mean power grid")
            peaks = tuple(
                _number(peak, mean, 100, "peak hold value")
                for peak, mean in zip(raw_peaks, powers, strict=True)
            )
        frame = cls(
            source,
            at,
            start,
            step,
            unit,
            powers,
            peaks,
            Acquisition.from_json(data.get("acquisition")),
        )
        if now - at >= frame.freshness_s:
            raise ValueError("Report is past its freshness deadline")
        return frame

    @property
    def freshness_s(self):
        cadence = self.acquisition.report_interval if self.acquisition else None
        return POWER_TTL if cadence is None else max(4, 3 * cadence)

    @property
    def capture_profile(self):
        return self.acquisition.profile if self.acquisition is not None else None

    @property
    def grid(self):
        return self.start_hz, self.step_hz, len(self.values_db), self.unit

    @property
    def peak(self):
        i, value = max(enumerate(self.values_db), key=lambda pair: pair[1])
        return self.start_hz + self.step_hz * i, value

    def capture_summary(self, missing_windows: int) -> dict:
        acquisition = self.acquisition
        return {
            "capture_mode": acquisition.mode if acquisition else None,
            "capture_seconds": acquisition.duration if acquisition else None,
            "report_interval_s": acquisition.report_interval if acquisition else None,
            "missing_windows": missing_windows
            if acquisition and acquisition.sequence is not None
            else None,
        }


@dataclass(frozen=True, slots=True)
class PowerRise:
    """Retain immutable data from the decision, not from a later track lookup."""

    frame: SpectrumFrame
    reference_db: tuple[float, ...]
    index: int
    region: tuple[int, int]
    missing_windows: int

    def event_data(self) -> dict:
        frame = self.frame
        left, right = self.region
        baseline = self.reference_db[self.index]
        power = frame.values_db[self.index]
        return {
            "source": frame.source,
            "measured_at": frame.measured_at,
            "frequency_hz": frame.start_hz + self.index * frame.step_hz,
            "hot_start_hz": frame.start_hz + left * frame.step_hz,
            "hot_end_hz": frame.start_hz + right * frame.step_hz,
            "step_hz": frame.step_hz,
            "rise_db": round(power - baseline, 3),
            "power_db": power,
            "baseline_db": baseline,
            "unit": frame.unit,
            "held_frames": HOLD_FRAMES,
            **frame.capture_summary(self.missing_windows),
        }

    def spectrum_data(self) -> dict:
        frame = self.frame
        capture = frame.acquisition
        return {
            "start_hz": frame.start_hz,
            "step_hz": frame.step_hz,
            "unit": frame.unit,
            "values_db": list(frame.values_db),
            "reference_db": list(self.reference_db),
            "peak_hold_db": None
            if frame.peak_hold_db is None
            else list(frame.peak_hold_db),
            "acquisition": None
            if capture is None
            else {
                "mode": capture.mode,
                "window_s": capture.duration,
                "session": capture.session,
                "sequence": capture.sequence,
                "report_interval_s": capture.report_interval,
            },
        }


class _Track:
    def __init__(self, frame, deadline, epoch, reason):
        self.learning_reason = reason
        self.epoch = epoch
        self.latest = frame
        self.baseline = deque(maxlen=BASELINE_WINDOW)
        self.waterfall = deque(maxlen=HISTORY_ROWS)
        self.streaks = [0] * len(frame.values_db)
        self.state = "learning"
        self.reference = None
        self.rise_index = None
        self.rise_region = None
        self.missing_windows = 0
        self.update(frame, deadline)

    def reset_reason(self, frame, steady, epoch):
        """Return the first reason this report needs its own baseline."""
        previous = self.latest
        if frame.grid != previous.grid:
            return "unit" if frame.unit != previous.unit else "grid"
        if frame.capture_profile != previous.capture_profile:
            before, after = previous.acquisition, frame.acquisition
            if before and after and before.mode == after.mode:
                if before.session != after.session:
                    return "session"
                if before.reference_id != after.reference_id:
                    return "reference"
            return "capture"
        if self.epoch != epoch:
            return "continuity"
        if (
            frame.measured_at - previous.measured_at >= previous.freshness_s
            or self.stale(steady, epoch)
        ):
            return "expired"
        return None

    def update(self, frame, deadline, missing=0):
        self.latest = frame
        self.deadline = deadline
        values = frame.values_db
        self.waterfall.append((frame.measured_at, values, missing))
        self.missing_windows += missing
        if missing:
            self.streaks = [0] * len(values)
        if len(self.baseline) < BASELINE_FRAMES:
            self.baseline.append(values)
            if len(self.baseline) == BASELINE_FRAMES:
                self.reference = tuple(
                    median(column) for column in zip(*self.baseline, strict=True)
                )
                self.state = "observing"
            return

        columns = list(zip(*self.baseline, strict=True))
        self.reference = tuple(median(column) for column in columns)
        rises = [
            value - base for value, base in zip(values, self.reference, strict=True)
        ]
        over = [
            rise >= max(MIN_RISE_DB, 6 * median(abs(value - base) for value in column))
            for rise, base, column in zip(rises, self.reference, columns, strict=True)
        ]
        # Isolated bins are prone to narrow artifacts; keep adjacent-bin detections only.
        adjacent = [
            hit and ((i > 0 and over[i - 1]) or (i + 1 < len(over) and over[i + 1]))
            for i, hit in enumerate(over)
        ]
        self.streaks = [
            min(HOLD_FRAMES, streak + 1) if hit else 0
            for streak, hit in zip(self.streaks, adjacent, strict=True)
        ]
        held = [
            i
            for i, streak in enumerate(self.streaks)
            if streak >= HOLD_FRAMES
            and (
                (i > 0 and self.streaks[i - 1] >= HOLD_FRAMES)
                or (i + 1 < len(over) and self.streaks[i + 1] >= HOLD_FRAMES)
            )
        ]
        self.rise_index = None
        self.rise_region = None
        if held:
            self.state = "elevated"
            self.rise_index = max(held, key=rises.__getitem__)
            left = right = self.rise_index
            sustained = set(held)
            while left - 1 in sustained:
                left -= 1
            while right + 1 in sustained:
                right += 1
            self.rise_region = (left, right)
        elif any(adjacent):
            self.state = "candidate"
        else:
            self.state = "observing"
            # Do not learn isolated peaks into their bins either.
            self.baseline.append(
                tuple(
                    base if hit else value
                    for value, base, hit in zip(
                        values, self.reference, over, strict=True
                    )
                )
            )

    def stale(self, now, epoch):
        return self.epoch != epoch or now >= self.deadline

    def rise_evidence(self) -> PowerRise | None:
        """Describe the strongest sustained change, not the loudest raw bin."""
        index = self.rise_index
        if index is None or self.rise_region is None or self.reference is None:
            return None
        return PowerRise(
            self.latest, self.reference, index, self.rise_region, self.missing_windows
        )


class PowerFeed:
    """Independent history and anomaly state for each receiving configuration."""

    def __init__(self, *, expected=()):
        self._retired = RetiredSources()
        self._tracks: dict[str, _Track] = {}
        self._expected = frozenset(expected)

    def accept(
        self, frame: SpectrumFrame, now: float, *, steady_now=None
    ) -> PowerRise | None:
        """Update one receiver; return evidence only when it enters elevated state."""
        remaining = remaining_lifetime(frame.freshness_s, now, frame.measured_at)
        if remaining <= 0:
            raise ValueError("Report is past its freshness deadline")
        steady = now if steady_now is None else steady_now
        deadline = steady + remaining
        epoch = observation_clock.suspend_epoch()
        old = self._tracks.get(frame.source)
        # Expected receivers have reserved slots and can never be evicted.
        # Their first report must not depend on unrelated source churn.
        if old is not None:
            cutoff = old.latest.measured_at
        elif frame.source in self._expected:
            cutoff = float("-inf")
        else:
            cutoff = self._retired.cutoff(frame.source)
        if frame.measured_at <= cutoff:
            raise ValueError("Measurement is not newer than the last frame")
        already_elevated = (
            old is not None and old.state == "elevated" and not old.stale(steady, epoch)
        )
        missing = 0
        if old and frame.acquisition and old.latest.acquisition:
            current, previous = frame.acquisition, old.latest.acquisition
            if current.session is not None and current.session == previous.session:
                if current.sequence <= previous.sequence:
                    raise ValueError(
                        "Capture sequence is not newer than the last frame"
                    )
                missing = current.sequence - previous.sequence - 1
        if old is None and frame.source not in self._expected:
            unreserved = [uid for uid in self._tracks if uid not in self._expected]
            if len(unreserved) >= MAX_SOURCES - len(self._expected):
                key = min(
                    (
                        source
                        for source in unreserved
                        if self._tracks[source].stale(steady, epoch)
                        # The next report can use a different cadence. Keep
                        # the cutoff until its time is outside all profiles.
                        and now - self._tracks[source].latest.measured_at >= POWER_TTL
                    ),
                    key=lambda source: self._tracks[source].deadline,
                    default=None,
                )
                if key is None:
                    raise ValueError("Unreserved receiver limit reached")
                self._retired.replace(
                    frame.source, key, self._tracks.pop(key).latest.measured_at
                )
        reason = "initial" if old is None else old.reset_reason(frame, steady, epoch)
        if reason is not None:
            self._tracks[frame.source] = _Track(frame, deadline, epoch, reason)
        else:
            old.update(frame, deadline, missing)
        if not already_elevated:
            return self._tracks[frame.source].rise_evidence()
        return None

    def next_expiry(self, now, sources=None):
        epoch = observation_clock.suspend_epoch()
        return min(
            (
                track.deadline
                for uid, track in self._tracks.items()
                if not track.stale(now, epoch) and (sources is None or uid in sources)
            ),
            default=None,
        )

    def status(self, source, now):
        track = self._tracks.get(source)
        if track is None:
            return None
        return {
            "id": source,
            "state": "stale"
            if track.stale(now, observation_clock.suspend_epoch())
            else "reporting",
            "measured_at": track.latest.measured_at,
            "report_interval_s": track.latest.acquisition.report_interval
            if track.latest.acquisition
            else None,
        }

    def alarm(self, now: float) -> bool | None:
        epoch = observation_clock.suspend_epoch()
        states = {
            track.state
            for track in self._tracks.values()
            if not track.stale(now, epoch)
        }
        if "elevated" in states:
            return True
        return False if states.intersection({"observing", "candidate"}) else None

    def summary(self, now: float) -> list[dict]:
        epoch = observation_clock.suspend_epoch()
        rows = []
        for source, track in sorted(self._tracks.items()):
            frame = track.latest
            state = "stale" if track.stale(now, epoch) else track.state
            peak_hz, peak_db = frame.peak
            rows.append(
                {
                    "id": source,
                    "state": state,
                    "measured_at": frame.measured_at,
                    "start_hz": frame.start_hz,
                    "end_hz": frame.start_hz
                    + frame.step_hz * (len(frame.values_db) - 1),
                    "unit": frame.unit,
                    "peak_hz": None if state == "stale" else peak_hz,
                    "peak_db": None if state == "stale" else peak_db,
                    "baseline_frames": min(BASELINE_FRAMES, len(track.baseline)),
                    **(
                        {"baseline_target": BASELINE_FRAMES}
                        if state == "learning"
                        else {}
                    ),
                    **frame.capture_summary(track.missing_windows),
                }
            )
        return rows

    def detail(self, source: str, now: float) -> dict | None:
        track = self._tracks.get(source)
        if track is None or track.stale(now, observation_clock.suspend_epoch()):
            return None
        frame = track.latest
        peak_hz, peak_db = frame.peak
        index = track.rise_index
        learning = (
            {
                "baseline_reason": track.learning_reason,
                "baseline_target": BASELINE_FRAMES,
            }
            if track.state == "learning"
            else {}
        )
        return {
            **learning,
            "id": source,
            "measured_at": frame.measured_at,
            "start_hz": frame.start_hz,
            "step_hz": frame.step_hz,
            "unit": frame.unit,
            "peak_hz": peak_hz,
            "peak_db": peak_db,
            "rise_hz": None
            if index is None
            else frame.start_hz + index * frame.step_hz,
            "values_db": list(frame.values_db),
            "peak_hold_db": None
            if frame.peak_hold_db is None
            else list(frame.peak_hold_db),
            **frame.capture_summary(track.missing_windows),
            "baseline_db": None if track.reference is None else list(track.reference),
            "waterfall": [
                {"at": at, "values_db": list(values), "missing_before": missing}
                for at, values, missing in track.waterfall
            ],
        }
