"""Anonymous signal-strength reports timed by HA writes, not physical samples."""

from collections import OrderedDict
from collections.abc import Mapping
from dataclasses import dataclass
from math import isfinite

MAX_TRACKED = 8
REPORT_TTL_S = 120


def _eligible(attributes):
    if not isinstance(attributes, Mapping) or attributes.get("restored"):
        return False
    device_class = attributes.get("device_class")
    unit = attributes.get("unit_of_measurement")
    return (
        isinstance(device_class, str)
        and device_class == "signal_strength"
        and isinstance(unit, str)
        and unit == "dBm"
    )


def _signal_dbm(value):
    if not isinstance(value, str) or len(value) > 32:
        return None
    try:
        dbm = float(value)
    except ValueError:
        return None
    return dbm if -200 <= dbm <= 100 else None


@dataclass(frozen=True, slots=True, repr=False)
class _Previous:
    """Only scalars. Never retain a link to a previous report or registry owner."""

    at: float
    signal_dbm: float
    deadline: float


@dataclass(slots=True, repr=False)
class _Report:
    owner: object
    source: str
    seen_at: float
    reported_at: float
    deadline: float
    signal_dbm: float | None
    previous: _Previous | None = None

    def observe_clock(self, now, steady):
        """Apply forward jumps even between writes. Never extend either deadline."""
        self.deadline = min(
            self.deadline, steady + (REPORT_TTL_S - (now - self.reported_at))
        )
        previous = self.previous
        if previous is None:
            return
        limit = steady + (REPORT_TTL_S - (now - previous.at))
        if steady >= min(previous.deadline, limit):
            self.previous = None
        elif limit < previous.deadline:
            self.previous = _Previous(previous.at, previous.signal_dbm, limit)

    def previous_for(self, steady):
        if self.signal_dbm is None or steady >= self.deadline:
            return None
        return _Previous(self.reported_at, self.signal_dbm, self.deadline)

    def state(self, steady):
        if self.signal_dbm is None:
            return "unavailable"
        return "reported" if steady < self.deadline else "stale"


class SignalReports:
    """Keep one current report and at most one fresh comparison per source."""

    def __init__(self):
        self._reports: dict[str, _Report] = {}
        self._retired: OrderedDict[str, float] = OrderedDict()
        self._serial = 0
        self._retired_through = 0.0
        self._resume_through = 0.0

    def ids(self) -> tuple[str, ...]:
        return tuple(self._reports)

    def _reclaimable(self, steady):
        for key, report in self._reports.items():
            if report.state(steady) != "reported":
                return key
        return None

    def can_admit(self, steady) -> bool:
        return len(self._reports) < MAX_TRACKED or self._reclaimable(steady) is not None

    def forget(self, key):
        old = self._reports.pop(key, None)
        if old is not None:
            # Keep only the write cutoff. Fold overflow into a conservative
            # common floor so retired writes cannot return after a rollback.
            self._retired[key] = old.seen_at
            if len(self._retired) > MAX_TRACKED:
                _, cutoff = self._retired.popitem(last=False)
                self._retired_through = max(self._retired_through, cutoff)

    def clear(self):
        self._reports.clear()
        self._retired.clear()
        self._retired_through = 0.0
        self._resume_through = 0.0

    def invalidate_through(self, now: float) -> None:
        """Expire retained values and fence unseen cache writes across suspend."""
        self._resume_through = max(self._resume_through, now)
        for report in self._reports.values():
            # Preserve the alias, actual report time and explicit outages.
            report.deadline = float("-inf")
            report.previous = None

    def consider(self, key, *, owner, attributes, value, report_at, now, steady):
        if not _eligible(attributes):
            self.forget(key)
            return
        old = self._reports.get(key)
        if old is not None and old.owner != owner:
            self.forget(key)
            old = None

        dbm = _signal_dbm(value)
        valid_time = (
            all(
                type(t) in (int, float) and isfinite(t)
                for t in (report_at, now, steady)
            )
            and 0 < report_at <= now
        )
        if old is not None and valid_time:
            old.observe_clock(now, steady)
        if valid_time and report_at <= self._resume_through:
            return
        if dbm is None:
            if old is not None:
                if valid_time and report_at < old.seen_at:
                    return
                old.signal_dbm = None
                old.previous = None
                # Block replays without dating the last good value to an outage.
                if valid_time:
                    old.seen_at = max(old.seen_at, report_at)
            elif valid_time and key in self._retired:
                # A replacement owner's outage also supersedes earlier writes.
                self._retired[key] = max(self._retired[key], report_at)
            return
        if not valid_time or (old is not None and report_at <= old.seen_at):
            return

        remaining = REPORT_TTL_S - (now - report_at)
        if old is None:
            if report_at <= max(self._retired_through, self._retired.get(key, 0.0)):
                return
            if remaining <= 0:
                self._retired_through = max(self._retired_through, report_at)
                return
            if len(self._reports) >= MAX_TRACKED:
                victim = self._reclaimable(steady)
                if victim is None:
                    return
                self.forget(victim)
                if report_at <= self._retired_through:
                    return
            self._serial += 1
            source = f"HA signal {self._serial}"
        else:
            source = old.source
        self._reports[key] = _Report(
            owner=owner,
            source=source,
            seen_at=report_at,
            reported_at=report_at,
            deadline=steady + remaining,
            signal_dbm=dbm,
            previous=old.previous_for(steady)
            if old is not None and remaining > 0
            else None,
        )
        self._retired.pop(key, None)

    def summary(self, steady, *, now=None) -> list[dict]:
        rows = []
        for report in self._reports.values():
            if now is not None:
                report.observe_clock(now, steady)
            state = report.state(steady)
            row = {
                "source": report.source,
                "state": state,
                "reported_at": report.reported_at,
            }
            if state == "reported":
                row["signal_dbm"] = report.signal_dbm
            previous = report.previous
            if (
                previous is not None
                and state == "reported"
                and steady < previous.deadline
            ):
                row["previous_report"] = {
                    "at": previous.at,
                    "signal_dbm": previous.signal_dbm,
                }
            elif previous is not None:
                report.previous = None
            rows.append(row)
        return rows
