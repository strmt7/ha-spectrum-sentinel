"""Anonymous signal-strength reports timed by HA writes, not physical samples."""

from collections import OrderedDict
from collections.abc import Mapping
from dataclasses import dataclass
from math import isfinite

MAX_TRACKED = 8
REPORT_TTL_S = 120


def signal_unit(attributes):
    if not isinstance(attributes, Mapping) or attributes.get("restored"):
        return None
    device_class = attributes.get("device_class")
    unit = attributes.get("unit_of_measurement")
    if not isinstance(device_class, str) or device_class != "signal_strength":
        return None
    if isinstance(unit, str):
        if unit == "dBm":
            return "dBm"
        if unit == "dB":
            return "dB"
    return None


def _signal_level(value, unit):
    if not isinstance(value, str) or len(value) > 32:
        return None
    try:
        level = float(value)
    except ValueError:
        return None
    # Relative levels have no common reference or direction of improvement.
    low, high = (-300, 300) if unit == "dB" else (-200, 100)
    return level if low <= level <= high else None


def _valid_report_time(report_at, now):
    return (
        type(report_at) in (int, float)
        and type(now) in (int, float)
        and 0 < report_at <= now
        and isfinite(now)
    )


def _reading_issue(value):
    """Keep only fixed codes, never an entity's unexpected state text."""
    if isinstance(value, str):
        if value == "unknown":
            return "unknown"
        if value == "unavailable":
            return "unavailable"
    return "invalid"


@dataclass(frozen=True, slots=True, repr=False)
class _Previous:
    """Only scalars. Never retain a link to a previous report or registry owner."""

    at: float
    level: float
    deadline: float


@dataclass(slots=True, repr=False)
class _Report:
    owner: object
    source: str
    seen_at: float
    reported_at: float
    deadline: float
    unit: str
    level: float | None
    previous: _Previous | None = None
    reading_issue: str | None = None
    resumed_after_gap: bool = False
    unit_change_at: float = 0.0

    @property
    def cutoff(self):
        return max(self.seen_at, self.unit_change_at)

    def interrupt(self, at, issue, *, unit_change=False):
        """Break a comparison even when an event arrives after the next tick."""
        if at is not None and at < self.cutoff:
            if self.previous is not None and self.previous.at < at:
                self.previous = None
                self.resumed_after_gap = True
            return
        self.level = None
        self.previous = None
        self.resumed_after_gap = False
        self.reading_issue = issue if at is not None else None
        # A valid change of unit fences the old unit immediately. Only a
        # registry check of the new unit can accept the transition itself.
        if at is not None:
            if unit_change:
                self.unit_change_at = at
            else:
                self.seen_at = at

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
            self.previous = _Previous(previous.at, previous.level, limit)

    def previous_for(self, steady):
        if self.level is None or steady >= self.deadline:
            return None
        return _Previous(self.reported_at, self.level, self.deadline)

    def state(self, steady):
        if self.level is None:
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

    def has_history(self, key) -> bool:
        return key in self._reports or key in self._retired

    def _reclaimable(self, steady):
        for key, report in self._reports.items():
            if report.state(steady) != "reported":
                return key
        return None

    def can_admit(self, steady) -> bool:
        return len(self._reports) < MAX_TRACKED or self._reclaimable(steady) is not None

    def forget(self, key, *, last_report_at=None, now=None):
        old = self._reports.pop(key, None)
        if old is not None:
            # Keep only the write cutoff. Fold overflow into a conservative
            # common floor so retired writes cannot return after a rollback.
            self._retired[key] = old.cutoff
            if len(self._retired) > MAX_TRACKED:
                _, cutoff = self._retired.popitem(last=False)
                self._retired_through = max(self._retired_through, cutoff)
        if key in self._retired and _valid_report_time(last_report_at, now):
            # The removed HA state may include a write between observer ticks.
            self._retired[key] = max(self._retired[key], last_report_at)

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

    def observe_change(self, key, *, attributes, value, changed_at, now):
        """A change can interrupt a tracked signal, never admit or renew one."""
        report = self._reports.get(key)
        if report is None:
            return
        unit = signal_unit(attributes)
        usable = unit is not None and _signal_level(value, unit) is not None
        if usable and unit == report.unit:
            return
        at = changed_at if _valid_report_time(changed_at, now) else None
        if at is not None and at <= self._resume_through:
            return
        report.interrupt(
            at,
            _reading_issue(value) if unit == report.unit else None,
            unit_change=usable,
        )

    def consider(
        self, key, *, owner, attributes, value, report_at, now, steady
    ) -> str | None:
        """Check a cached write and explain a missing first report when possible."""
        valid_time = (
            _valid_report_time(report_at, now)
            and type(steady) in (int, float)
            and isfinite(steady)
        )
        unit = signal_unit(attributes)
        if unit is None:
            self.forget(key)
            if not valid_time or report_at <= self._resume_through:
                return None
            if isinstance(attributes, Mapping) and attributes.get("restored") is True:
                return "restored"
            issue = _reading_issue(value)
            if issue != "invalid":
                return issue
            return "incompatible"
        old = self._reports.get(key)
        if old is not None and old.owner != owner:
            self.forget(key)
            old = None
        if old is not None and valid_time:
            old.observe_clock(now, steady)
        if valid_time and report_at <= self._resume_through:
            return
        if old is not None and old.unit != unit:
            if valid_time and report_at < old.cutoff:
                return
            if valid_time:
                # The new unit is confirmed. Retire only the old unit's
                # cutoff so the change itself can be its first fresh report.
                old.unit_change_at = 0.0
            self.forget(key)
            old = None
        level = _signal_level(value, unit)
        if level is None:
            if old is not None:
                old.interrupt(report_at if valid_time else None, _reading_issue(value))
            elif valid_time and key in self._retired:
                # A replacement owner's outage also supersedes earlier writes.
                self._retired[key] = max(self._retired[key], report_at)
            if old is None and valid_time:
                return _reading_issue(value)
            return
        if not valid_time or (old is not None and report_at <= old.cutoff):
            return

        remaining = REPORT_TTL_S - (now - report_at)
        if old is None:
            if report_at <= max(self._retired_through, self._retired.get(key, 0.0)):
                return
            if remaining <= 0:
                self._retired_through = max(self._retired_through, report_at)
                return
            victim = None
            if len(self._reports) >= MAX_TRACKED:
                victim = self._reclaimable(steady)
                if victim is None:
                    return
                # Check the floor that retiring the victim would create before
                # changing either collection. A returning key frees its own slot.
                if (
                    key not in self._retired
                    and len(self._retired) == MAX_TRACKED
                    and report_at <= next(iter(self._retired.values()))
                ):
                    return
            self._retired.pop(key, None)
            if victim is not None:
                self.forget(victim)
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
            unit=unit,
            level=level,
            resumed_after_gap=old is not None and old.level is None,
            previous=old.previous_for(steady)
            if old is not None and remaining > 0
            else None,
        )

    def summary(self, steady, *, now=None, selected=(), waiting=None) -> list[dict]:
        # A saved position identifies one registry owner, even while absent.
        # Keep the ordinary report cutoffs and comparison lifetimes underneath.
        reports = self._reports.values()
        if selected:
            by_owner = {report.owner: report for report in reports}
            reports = [by_owner.get(owner) for owner in selected]
        rows = []
        for position, report in enumerate(reports, 1):
            if selected:
                row = {"source": f"HA signal {position}", "selected": True}
                if report is None:
                    if waiting and (reason := waiting.get(selected[position - 1])):
                        row["waiting_reason"] = reason
                    rows.append({**row, "state": "waiting"})
                    continue
            else:
                row = {"source": report.source}
            if now is not None:
                report.observe_clock(now, steady)
            state = report.state(steady)
            row["state"] = state
            row["reported_at"] = report.reported_at
            field = "signal_dbm"
            if report.unit == "dB":
                row["unit"] = "dB"
                field = "signal_db"
            if state == "reported":
                row[field] = report.level
                if report.resumed_after_gap:
                    row["resumed_after_gap"] = True
            elif state == "unavailable" and report.reading_issue:
                row["reading_issue"] = report.reading_issue
            previous = report.previous
            if (
                previous is not None
                and state == "reported"
                and steady < previous.deadline
            ):
                row["previous_report"] = {
                    "at": previous.at,
                    field: previous.level,
                }
            elif previous is not None:
                report.previous = None
            rows.append(row)
        return rows
