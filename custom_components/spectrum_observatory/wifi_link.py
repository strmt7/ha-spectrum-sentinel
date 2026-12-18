"""Rate-limited local Wi-Fi link telemetry, separate from measured RF."""

import asyncio
import sys
from time import monotonic, time

from . import nl80211

LINK_REFRESH_S = 20
LINK_STALE_S = 2 * LINK_REFRESH_S


def _deltas(
    current: nl80211.StationLink, previous: nl80211.StationLink | None, elapsed
):
    if current.state != "reported":
        return None, None, None
    if current.tx_retries is None and current.tx_failed is None:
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
    pairs = (
        (previous.tx_retries, current.tx_retries),
        (previous.tx_failed, current.tx_failed),
    )
    if any(old is not None and new is not None and new < old for old, new in pairs):
        # The driver reset or wrapped at least one counter. Do not bridge it.
        return None, None, "reset"
    retries, failures = (
        new - old if old is not None and new is not None else None for old, new in pairs
    )
    return (
        retries,
        failures,
        "baseline" if retries is None and failures is None else None,
    )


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


class WifiLinks:
    """Keep the last local check and one private counter baseline per interface."""

    def __init__(self):
        self._next_due: float | None = None
        self._checked: float | None = None
        self._previous: dict[int, nl80211.StationLink] = {}
        self.report = {"state": "waiting", "checked_at": None, "links": []}

    def snapshot(self, steady: float) -> dict:
        if (
            self.report["state"] != "unsupported"
            and self._checked is not None
            and steady - self._checked >= LINK_STALE_S
        ):
            return {
                "state": "stale",
                "checked_at": self.report["checked_at"],
                "links": [],
            }
        return self.report

    async def async_refresh(self):
        now = monotonic()
        if self._next_due is not None and now < self._next_due:
            return
        self._next_due = now + LINK_REFRESH_S
        links = ()
        if sys.platform != "linux":
            state = "unsupported"
        else:
            try:
                links = await asyncio.to_thread(nl80211.read_station_links)
            except OSError:
                state = "unavailable"
            else:
                state = "checked" if links else "no_interface"
        checked = monotonic()
        elapsed = 0.0 if self._checked is None else checked - self._checked
        rows = []
        for link in links:
            retry_delta, failed_delta, reason = _deltas(
                link, self._previous.get(link.index), elapsed
            )
            rows.append(
                {
                    **({"interval_reason": reason} if reason else {}),
                    "id": f"radio-{link.index}",
                    "state": link.state,
                    "signal_dbm": link.signal_dbm,
                    "signal_avg_dbm": link.signal_avg_dbm,
                    **_station_details(link),
                    "tx_retries": link.tx_retries,
                    "tx_failed": link.tx_failed,
                    "retry_delta": retry_delta,
                    "failed_delta": failed_delta,
                    "window_s": elapsed
                    if retry_delta is not None or failed_delta is not None
                    else None,
                }
            )
        self._checked = checked
        self._previous = {
            link.index: link for link in links if link.state == "reported"
        }
        self.report = {"state": state, "checked_at": time(), "links": rows}
        return self.report
