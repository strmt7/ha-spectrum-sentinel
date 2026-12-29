"""Rate-limited local Wi-Fi link telemetry, separate from measured RF."""

import secrets
import sys
from time import monotonic, time
from typing import NamedTuple

from . import nl80211, observation_clock, wifi_worker

LINK_REFRESH_S = 20
LINK_STALE_S = 2 * LINK_REFRESH_S


class CounterField(NamedTuple):
    attribute: str
    total: str
    delta: str | None
    maximum: int


AIRTIME = (
    CounterField("rx_duration_us", "rx_us", "rx_delta_us", nl80211.MAX_SAFE_COUNTER),
    CounterField("tx_duration_us", "tx_us", "tx_delta_us", nl80211.MAX_SAFE_COUNTER),
)
RECEIVE = (
    CounterField("rx_mpdus", "frames", "frames_delta", 0xFFFFFFFF),
    CounterField("fcs_errors", "fcs_errors", "fcs_errors_delta", 0xFFFFFFFF),
    CounterField("rx_dropped_misc", "drops", "drops_delta", nl80211.MAX_SAFE_COUNTER),
)
BEACONS = (
    CounterField("rx_beacon", "received", "received_delta", nl80211.MAX_SAFE_COUNTER),
    CounterField("beacon_loss_count", "loss_events", "loss_events_delta", 0xFFFFFFFF),
)
TRAFFIC = (
    CounterField("rx_bytes", "rx_bytes", "rx_delta_bytes", nl80211.MAX_SAFE_COUNTER),
    CounterField("tx_bytes", "tx_bytes", "tx_delta_bytes", nl80211.MAX_SAFE_COUNTER),
    # A busy link can wrap these more than once between two checks.
    CounterField("rx_bytes32", "rx_bytes32", None, 0xFFFFFFFF),
    CounterField("tx_bytes32", "tx_bytes32", None, 0xFFFFFFFF),
)
PACKETS = (
    CounterField("rx_packets", "rx_packets", "rx_delta_packets", 0xFFFFFFFF),
    CounterField("tx_packets", "tx_packets", "tx_delta_packets", 0xFFFFFFFF),
)
STATION_GROUPS = {
    "airtime": AIRTIME,
    "receive": RECEIVE,
    "beacons": BEACONS,
    "traffic": TRAFFIC,
    "packets": PACKETS,
}
# Scalar settings and estimates never participate in counter intervals.
STATION_RANGES = {
    "expected_kbps": (1, 0xFFFFFFFF, "throughput estimate"),
    "connected_s": (0, 0xFFFFFFFF, "connection duration"),
    "beacon_interval_tu": (1, 0xFFFF, "beacon schedule"),
    "dtim_period": (1, 0xFF, "beacon schedule"),
    "airtime_weight": (1, 0xFFFF, "airtime weight"),
}
# Decode modulation after rates and coding so the relay can verify each format.
STATION_EXTENSIONS = (
    *STATION_GROUPS,
    "rates",
    "coding",
    "modulation",
    "link_revision",
    *STATION_RANGES,
    "bss_flags",
    "cached_ap",
    "tid_stats",
)


def _changes(current, previous, elapsed, fields):
    """Compare one family. A counter reset invalidates that family only."""
    if current.state != "reported":
        return {}, None
    if all(getattr(current, key) is None for key in fields):
        return {}, "no_counters"
    if current.association is None or current.cache_frequency_khz is None:
        return {}, "unknown_identity"
    if previous is None:
        return {}, "baseline"
    if not 0 < elapsed < LINK_STALE_S:
        return {}, "gap"
    if previous.association is None or previous.cache_frequency_khz is None:
        return {}, "baseline"
    if (
        current.association != previous.association
        or current.cache_frequency_khz != previous.cache_frequency_khz
    ):
        return {}, "changed"
    changes = {}
    for key in fields:
        old, new = getattr(previous, key), getattr(current, key)
        if old is None or new is None:
            continue
        if new < old:
            return {}, "reset"
        changes[key] = new - old
    return changes, None if changes else "baseline"


def _deltas(
    current: nl80211.StationLink, previous: nl80211.StationLink | None, elapsed
):
    changes, reason = _changes(current, previous, elapsed, ("tx_retries", "tx_failed"))
    return changes.get("tx_retries"), changes.get("tx_failed"), reason


def _counter_group(current, previous, elapsed, fields: tuple[CounterField, ...]):
    if current.state != "reported":
        return None
    totals = {
        field.total: value
        for field in fields
        if (value := getattr(current, field.attribute)) is not None
    }
    if not totals:
        return None
    comparable = tuple(
        field.attribute for field in fields if field.delta and field.total in totals
    )
    if not comparable:
        return {**totals, "interval_reason": "totals_only"}
    changes, reason = _changes(current, previous, elapsed, comparable)
    if reason:
        return {**totals, "interval_reason": reason}
    return {
        **totals,
        **{
            field.delta: changes[field.attribute]
            for field in fields
            if field.delta and field.attribute in changes
        },
        "window_s": elapsed,
    }


def _station_details(link: nl80211.StationLink) -> dict:
    """Expose only reported optional values, including genuine zeroes."""
    if link.state != "reported":
        return {}
    fields = {
        "inactive_ms": link.inactive_ms,
        **{name: getattr(link, name) for name in STATION_RANGES},
        "beacon_avg_dbm": link.beacon_avg_dbm,
        "ack_dbm": link.ack_dbm,
        "ack_avg_dbm": link.ack_avg_dbm,
    }
    details = {key: value for key, value in fields.items() if value is not None}
    for direction, rate in (("rx", link.rx_rate), ("tx", link.tx_rate)):
        if rate is None:
            continue
        group = "rates" if rate.rate_100kbps is not None else "coding"
        details.setdefault(group, {})[direction] = {
            key: value
            for key, value in rate._asdict().items()
            if value is not None and key != "modulation"
        }
        if rate.modulation is not None:
            options = {
                key: value
                for key, value in rate.modulation._asdict().items()
                if value is not None
            }
            if "ru_tones" in options:
                options["ru_tones"] = list(options["ru_tones"])
            details.setdefault("modulation", {})[direction] = options
    if link.cached_ap is not None:
        cached = link.cached_ap
        sample = {"age_ms": cached.age_ms}
        if cached.signal_mbm is not None:
            sample["signal_mbm"] = cached.signal_mbm
        if cached.score is not None:
            sample["score"] = cached.score
        if cached.chains:
            sample["chains"] = [
                {"index": index, "signal_dbm": level} for index, level in cached.chains
            ]
        details["cached_ap"] = sample
    if link.tid_stats:
        details["tid_stats"] = [
            {key: value for key, value in row._asdict().items() if value is not None}
            for row in link.tid_stats
        ]
    if link.bss_flags:
        details["bss_flags"] = list(link.bss_flags)
    if link.chains:
        details["chains"] = [
            {
                "index": chain.index,
                "signal_dbm": chain.last,
                "signal_avg_dbm": chain.average,
            }
            for chain in link.chains
        ]
    return details


def _read_station(requested, deadline, offset):
    """Measure worker dispatch separately from the event loop request."""
    started = monotonic()
    if not requested <= started < deadline:
        return started, None
    try:
        return started, nl80211.read_station_snapshot(deadline=deadline, offset=offset)
    except OSError:
        return started, None


class WifiLinks:
    """Keep the last local check and one private counter baseline per interface."""

    def __init__(self):
        self._next_due: float | None = None
        self._epoch = observation_clock.suspend_epoch()
        self._expires: float | None = None
        self._checked: float | None = None
        self._rotation = nl80211.InterfaceRotation()
        self._previous: dict[int, nl80211.StationLink] = {}
        self._revisions: dict[nl80211.InterfaceIdentity, int] = {}
        self._revision = secrets.randbelow(nl80211.MAX_SAFE_COUNTER)
        self.report = {"state": "waiting", "checked_at": None, "links": []}

    @property
    def next_due(self) -> float | None:
        """Earliest monotonic start for the next managed link check."""
        return self._next_due

    def expire(self) -> None:
        """End validity at completion when the enclosing relay frame expired."""
        self._expires = self._checked

    def discard_baseline(self) -> None:
        """Forget undelivered counters without shortening the worker cooldown."""
        self._previous.clear()
        self._revisions.clear()
        self._rotation.interrupt()

    def _link_revisions(
        self, members: frozenset[nl80211.InterfaceIdentity], elapsed: float
    ) -> dict[int, int]:
        """Keep private selectors across window rotation, never across a gap."""
        previous = self._revisions if 0 < elapsed < LINK_STALE_S else {}
        self._revisions = {}
        for member in members:
            revision = previous.get(member)
            if revision is None:
                # A random starting point separates collector lifetimes. No part
                # of the published number encodes the driver or associated AP.
                self._revision = self._revision % nl80211.MAX_SAFE_COUNTER + 1
                revision = self._revision
            self._revisions[member] = revision
        return {member[0]: revision for member, revision in self._revisions.items()}

    def snapshot(self, steady: float) -> dict:
        if (
            self.report["state"] != "unsupported"
            and self._expires is not None
            and (
                steady >= self._expires
                or self._epoch != observation_clock.suspend_epoch()
            )
        ):
            return {
                "state": "stale",
                "checked_at": self.report["checked_at"],
                "links": [],
            }
        return self.report

    async def async_refresh(self, *, deadline=None):
        """Share a relay frame deadline without extending the local freshness limit."""
        now = monotonic()
        limit = now + LINK_STALE_S
        if deadline is not None:
            limit = min(limit, deadline)
        if self._next_due is not None and now < self._next_due:
            return
        self._next_due = now + LINK_REFRESH_S
        epoch = observation_clock.suspend_epoch()
        links = ()
        result = None
        if sys.platform != "linux":
            state = "unsupported"
        else:
            started, result = await wifi_worker.async_read(
                _read_station, now, limit, self._rotation.offset
            )
            self._next_due = started + LINK_REFRESH_S
            if result is None:
                state = "unavailable"
            else:
                links = result.links
                state = "checked" if links else "no_interface"
        checked = monotonic()
        if epoch != observation_clock.suspend_epoch() or not now <= checked < limit:
            # A stalled worker cannot establish a fresh comparison point.
            state, links = "unavailable", ()
        elapsed = (
            0.0
            if self._checked is None
            or self._epoch != epoch
            or self._expires is None
            or checked >= self._expires
            else checked - self._checked
        )
        # Repeat each group once so its second check can yield counter deltas.
        # Rotate even at slow relay cadences. Freshness gates deltas separately.
        if state != "checked" or result is None:
            self._rotation.interrupt()
        else:
            self._rotation.advance(result.total, result.next_offset)
        revisions = self._link_revisions(
            result.members
            if state == "checked" and result is not None
            else frozenset(),
            elapsed,
        )
        self._epoch = epoch
        rows = []
        for link in links:
            previous = self._previous.get(link.index)
            retry_delta, failed_delta, reason = _deltas(link, previous, elapsed)
            groups = {
                name: group
                for name, fields in STATION_GROUPS.items()
                if (group := _counter_group(link, previous, elapsed, fields))
                is not None
            }
            rows.append(
                {
                    **({"interval_reason": reason} if reason else {}),
                    "id": f"radio-{link.index}",
                    **(
                        {"link_revision": revisions[link.index]}
                        if link.index in revisions and link.state != "ambiguous"
                        else {}
                    ),
                    "state": link.state,
                    "signal_dbm": link.signal_dbm,
                    "signal_avg_dbm": link.signal_avg_dbm,
                    **_station_details(link),
                    **groups,
                    "tx_retries": link.tx_retries,
                    "tx_failed": link.tx_failed,
                    "retry_delta": retry_delta,
                    "failed_delta": failed_delta,
                    "window_s": elapsed
                    if retry_delta is not None or failed_delta is not None
                    else None,
                }
            )
        self._expires = limit
        self._checked = checked
        self._previous = {
            link.index: link for link in links if link.state == "reported"
        }
        self.report = {"state": state, "checked_at": time(), "links": rows}
        if links and result is not None and result.total > len(rows):
            self.report["interface_total"] = result.total
        return self.report
