"""Rate-limited local Wi-Fi link telemetry, separate from measured RF."""

import asyncio
import sys
from time import monotonic, time

from . import nl80211, observation_clock

LINK_REFRESH_S = 20
LINK_STALE_S = 2 * LINK_REFRESH_S


def _deltas(
    current: nl80211.StationLink,
    previous: nl80211.StationLink | None,
    elapsed,
    fields: tuple[str, str] = ("tx_retries", "tx_failed"),
):
    if current.state != "reported":
        return None, None, None
    if all(getattr(current, key) is None for key in fields):
        return None, None, "no_counters"
    if current.association is None or current.cache_frequency_khz is None:
        return None, None, "unknown_identity"
    if previous is None:
        return None, None, "baseline"
    if not 0 < elapsed < LINK_STALE_S:
        return None, None, "gap"
    if previous.association is None or previous.cache_frequency_khz is None:
        return None, None, "baseline"
    if (
        current.association != previous.association
        or current.cache_frequency_khz != previous.cache_frequency_khz
    ):
        return None, None, "changed"
    pairs = [(getattr(previous, key), getattr(current, key)) for key in fields]
    if any(old is not None and new is not None and new < old for old, new in pairs):
        # The driver reset or wrapped at least one counter. Do not bridge it.
        return None, None, "reset"
    changes = [
        new - old if old is not None and new is not None else None for old, new in pairs
    ]
    return (*changes, "baseline" if all(value is None for value in changes) else None)


def _airtime(current, previous, elapsed):
    """The driver can restart duration counters independently of retries."""
    if current.state != "reported":
        return None
    values = {"rx_us": current.rx_duration_us, "tx_us": current.tx_duration_us}
    totals = {key: value for key, value in values.items() if value is not None}
    if not totals:
        return None
    rx, tx, reason = _deltas(
        current, previous, elapsed, ("rx_duration_us", "tx_duration_us")
    )
    if reason:
        return {**totals, "interval_reason": reason}
    if rx is not None:
        totals["rx_delta_us"] = rx
    if tx is not None:
        totals["tx_delta_us"] = tx
    return {**totals, "window_s": elapsed}


def _station_details(link: nl80211.StationLink) -> dict:
    """Expose only reported optional values, including genuine zeroes."""
    if link.state != "reported":
        return {}
    fields = {
        "inactive_ms": link.inactive_ms,
        "beacon_avg_dbm": link.beacon_avg_dbm,
        "ack_dbm": link.ack_dbm,
        "ack_avg_dbm": link.ack_avg_dbm,
    }
    details = {key: value for key, value in fields.items() if value is not None}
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
        self._rotation.interrupt()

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
            started, result = await asyncio.to_thread(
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
        self._epoch = epoch
        rows = []
        for link in links:
            previous = self._previous.get(link.index)
            retry_delta, failed_delta, reason = _deltas(link, previous, elapsed)
            airtime = _airtime(link, previous, elapsed)
            rows.append(
                {
                    **({"interval_reason": reason} if reason else {}),
                    "id": f"radio-{link.index}",
                    "state": link.state,
                    "signal_dbm": link.signal_dbm,
                    "signal_avg_dbm": link.signal_avg_dbm,
                    **_station_details(link),
                    **({"airtime": airtime} if airtime else {}),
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
