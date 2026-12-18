"""Rate-limited driver-reported Wi-Fi hardware metadata, not activity."""

import asyncio
import sys
from time import monotonic, time
from typing import Literal, TypedDict

from . import nl80211, wifi_interface_flags

PHY_REFRESH_S = 60
PHY_STALE_S = 2 * PHY_REFRESH_S

InventoryState = Literal[
    "waiting", "reported", "not_reported", "unsupported", "unavailable", "stale"
]


class TransmitLimits(TypedDict):
    count: int
    low_mbm: int
    high_mbm: int


class BandSummary(TypedDict):
    phy: int
    band: str
    low_khz: int
    high_khz: int
    reported: int
    disabled: int
    no_ir: int
    radar_required: int
    tx_limits: TransmitLimits | None


class HardwareSnapshot(TypedDict):
    state: InventoryState
    checked_at: float | None
    bands: list[BandSummary]
    interfaces: wifi_interface_flags.FlagReport


# Display groups by center, not regulatory eligibility. Some drivers use one
# band identifier for both 5 GHz and 6 GHz entries.
_FREQUENCY_GROUPS = (
    (100_000, 1_000_000, "Sub-1 GHz"),
    (2_400_000, 2_500_000, "2.4 GHz"),
    (4_900_000, 5_000_000, "4.9 GHz"),
    (5_000_000, 5_925_000, "5 GHz"),
    (5_925_000, 7_125_001, "6 GHz"),
    (57_000_000, 71_000_001, "60 GHz"),
)


def _transmit_limits(channels: list[nl80211.PhyChannel]) -> TransmitLimits | None:
    limits = [
        c.tx_limit_mbm
        for c in channels
        if not c.disabled and not c.tx_limit_invalid and c.tx_limit_mbm is not None
    ]
    if not limits:
        return None
    return {"count": len(limits), "low_mbm": min(limits), "high_mbm": max(limits)}


def _summarize(channels: tuple[nl80211.PhyChannel, ...]) -> list[BandSummary]:
    centers = {}
    for channel in channels:
        key = (channel.phy, channel.frequency_khz)
        centers[key] = centers[key].merge(channel) if key in centers else channel

    groups = {}
    for (phy, khz), channel in sorted(centers.items()):
        label = next(
            (band for lo, hi, band in _FREQUENCY_GROUPS if lo <= khz < hi),
            None,
        )
        # The driver ID describes an unmapped center but does not establish
        # that two such centers belong to the same frequency group.
        key = (
            (phy, f"Band {channel.band}", khz) if label is None else (phy, label, None)
        )
        groups.setdefault(key, []).append(channel)
    return [
        {
            "phy": phy,
            "band": label,
            "low_khz": values[0].frequency_khz,
            "high_khz": values[-1].frequency_khz,
            "reported": len(values),
            "disabled": sum(c.disabled for c in values),
            "no_ir": sum(c.no_ir for c in values),
            "radar_required": sum(c.radar_required for c in values),
            "tx_limits": _transmit_limits(values),
        }
        for (phy, label, _), values in groups.items()
    ]


class WifiHardware:
    """Cache one inventory per enabled local observer using monotonic cadence."""

    def __init__(self):
        self._next_due: float | None = None
        self._checked: float | None = None
        self.report: HardwareSnapshot = {
            "state": "waiting",
            "checked_at": None,
            "bands": [],
            "interfaces": {"state": "waiting", "counts": None},
        }

    def snapshot(self, steady: float) -> HardwareSnapshot:
        if self._checked is not None and steady - self._checked > PHY_STALE_S:
            return {
                "state": "stale",
                "checked_at": self.report["checked_at"],
                "bands": [],
                "interfaces": {"state": "stale", "counts": None},
            }
        return self.report

    async def async_refresh(self):
        now = monotonic()
        if self._next_due is not None and now < self._next_due:
            return
        self._next_due = now + PHY_REFRESH_S
        bands: list[BandSummary] = []
        state: InventoryState
        interfaces: wifi_interface_flags.FlagReport
        if sys.platform != "linux":
            state = "unsupported"
            interfaces = {"state": "unsupported", "counts": None}
        else:
            try:
                channels = await asyncio.to_thread(nl80211.read_phy_channels)
            except OSError:
                state = "unavailable"
            else:
                bands = _summarize(channels)
                state = "reported" if bands else "not_reported"
            # This is a separate observation, not contingent on Netlink access.
            interfaces = await asyncio.to_thread(wifi_interface_flags.read_flags)
        self._checked = monotonic()
        self.report = {
            "state": state,
            "checked_at": time(),
            "bands": bands,
            "interfaces": interfaces,
        }
