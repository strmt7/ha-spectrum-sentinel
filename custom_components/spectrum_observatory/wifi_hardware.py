"""Rate-limited driver-reported Wi-Fi hardware metadata, not activity."""

import asyncio
import sys
from collections import Counter
from time import monotonic, time
from typing import Literal, NotRequired, TypedDict

from . import nl80211, observation_clock, wifi_interface_flags

PHY_REFRESH_S = 60
PHY_STALE_S = 2 * PHY_REFRESH_S

InventoryState = Literal[
    "waiting", "reported", "not_reported", "unsupported", "unavailable", "stale"
]


class LimitLocations(TypedDict, total=False):
    lowest: dict[str, int]
    highest: dict[str, int]


class TransmitLimits(LimitLocations):
    count: int
    low_mbm: int
    high_mbm: int


class DensityLimits(LimitLocations):
    count: int
    low_dbm: int
    high_dbm: int


class CheckDuration(TypedDict):
    count: int
    low_ms: int
    high_ms: int


class DfsSummary(TypedDict):
    total: int
    needs_check: int
    unavailable: int
    checked: int
    check_duration: NotRequired[CheckDuration]
    centers: list[tuple[int, int | None, int | None]]
    state_elapsed_ms: NotRequired[list[tuple[int, int, int]]]


class EdmgSummary(TypedDict):
    channel_mask: int
    bw_config: int


class S1gSummary(TypedDict):
    max_width_mhz: int | None
    short_gi_mhz: list[int]
    rx: int | None
    tx: int | None
    twt_request: bool
    twt_respond: bool


class StreamLimits(TypedDict):
    rx: int | None
    tx: int | None


StreamsByRole = dict[str, dict[str, StreamLimits]]


class FrequencyRules(TypedDict):
    centers_khz: list[int]
    widths_mhz: list[int]
    restrictions: list[str]


class BandSummary(TypedDict):
    phy: int
    band: str
    low_khz: int
    high_khz: int
    reported: int
    disabled: int
    no_ir: int
    radar_required: int
    channel_map: list[tuple[int, bool, bool, bool]]
    tx_limits: TransmitLimits | None
    shared_centers: NotRequired[int]
    psd_limits: NotRequired[DensityLimits]
    power_centers: NotRequired[list[tuple[int, int | None, int | None]]]
    restrictions: NotRequired[dict[str, int]]
    width_counts_mhz: NotRequired[dict[str, int]]
    frequency_rules: NotRequired[list[FrequencyRules]]
    dfs: NotRequired[DfsSummary]
    edmg: NotRequired[EdmgSummary]
    s1g: NotRequired[S1gSummary]
    band_modes: NotRequired[list[str]]
    band_streams: NotRequired[dict[str, StreamLimits]]
    modes_by_role: NotRequired[dict[str, list[str]]]
    he_streams: NotRequired[StreamsByRole]
    eht_streams: NotRequired[StreamsByRole]


class RadioSummary(TypedDict):
    phy: int
    index: int
    ranges_khz: list[list[int]]
    antennas: int | None


class RoleSummary(TypedDict):
    phy: int
    roles: list[str]
    software: NotRequired[list[str]]


class HardwareSnapshot(TypedDict):
    state: InventoryState
    checked_at: float | None
    bands: list[BandSummary]
    physical_radios: NotRequired[list[RadioSummary]]
    interface_roles: NotRequired[list[RoleSummary]]
    tx_queues: NotRequired[list[dict[str, int]]]
    antennas: NotRequired[list[dict[str, int | None]]]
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


def _limit_locations(values: dict[int, int]) -> LimitLocations:
    """Identify a unique center or count ties for each end of a range."""
    low, high = min(values.values()), max(values.values())
    if low == high:
        return {}

    def location(limit: int) -> dict[str, int]:
        centers = [khz for khz, value in values.items() if value == limit]
        return {"khz": centers[0]} if len(centers) == 1 else {"count": len(centers)}

    return {"lowest": location(low), "highest": location(high)}


def _power_limits(row: BandSummary, channels: list[nl80211.PhyChannel]) -> None:
    """Derive both ranges from the same merged, ordered frequency list."""
    centers = [
        (
            c.frequency_khz,
            None if c.tx_limit_invalid else c.tx_limit_mbm,
            None if c.psd_limit_invalid else c.psd_limit_dbm,
        )
        for c in channels
        if not c.disabled
    ]
    limits = {khz: tx for khz, tx, _ in centers if tx is not None}
    density = {khz: psd for khz, _, psd in centers if psd is not None}
    if limits:
        row["tx_limits"] = {
            "count": len(limits),
            "low_mbm": min(limits.values()),
            "high_mbm": max(limits.values()),
            **_limit_locations(limits),
        }
    if density:
        row["psd_limits"] = {
            "count": len(density),
            "low_dbm": min(density.values()),
            "high_dbm": max(density.values()),
            **_limit_locations(density),
        }
    if (limits or density) and row["reported"] > 1:
        row["power_centers"] = centers


def _dfs_summary(channels: list[nl80211.PhyChannel]) -> DfsSummary | None:
    # The caller already merged and sorted exact centers for this adapter.
    radar = []
    elapsed = []
    for c in channels:
        if not c.radar_required or c.disabled:
            continue
        state = None if c.dfs_state_invalid else c.dfs_state
        duration = None if c.cac_invalid else c.cac_ms or None
        radar.append((c.frequency_khz, state, duration))
        if (
            state is not None
            and not c.dfs_elapsed_invalid
            and c.dfs_elapsed_ms is not None
        ):
            elapsed.append((c.frequency_khz, state, c.dfs_elapsed_ms))
    counts = Counter(
        nl80211.DFS_STATES[state] for _, state, _ in radar if state is not None
    )
    durations = [ms for _, _, ms in radar if ms is not None]
    if not counts and not durations:
        return None
    result: DfsSummary = {
        "total": len(radar),
        "centers": radar,
        "needs_check": counts["needs_check"],
        "unavailable": counts["unavailable"],
        "checked": counts["checked"],
    }
    if elapsed:
        result["state_elapsed_ms"] = elapsed
    if durations:
        result["check_duration"] = {
            "count": len(durations),
            "low_ms": min(durations),
            "high_ms": max(durations),
        }
    return result


def _band_label(khz):
    return next((band for lo, hi, band in _FREQUENCY_GROUPS if lo <= khz < hi), None)


def _frequency_rules(row: BandSummary, channels: list[nl80211.PhyChannel]) -> None:
    """Group identical reports without filling gaps between centers."""
    groups = {}
    widths = Counter()
    restrictions = Counter()
    for channel in channels:
        if channel.disabled:
            continue
        flags = channel.restrictions
        # A restriction overrides a positive flag only at this exact center.
        allowed = tuple(
            sorted(w for w in channel.widths_mhz if f"no_{w}mhz" not in flags)
        )
        if not allowed and not flags:
            continue
        groups.setdefault((allowed, tuple(sorted(flags))), []).append(
            channel.frequency_khz
        )
        widths.update(allowed)
        restrictions.update(flags)
    if widths:
        row["width_counts_mhz"] = {str(w): widths[w] for w in sorted(widths)}
    if restrictions:
        row["restrictions"] = dict(sorted(restrictions.items()))
    if groups:
        row["frequency_rules"] = [
            FrequencyRules(
                centers_khz=centers, widths_mhz=list(reported), restrictions=list(flags)
            )
            for (reported, flags), centers in groups.items()
        ]


def _summarize(
    channels: tuple[nl80211.PhyChannel, ...],
    edmg: tuple[nl80211.EdmgCapability, ...] = (),
    roles: tuple[nl80211.RoleCapability, ...] = (),
    band_modes: tuple[nl80211.BandModes, ...] = (),
    s1g: tuple[nl80211.S1gCapability, ...] = (),
) -> list[BandSummary]:
    # A center can occur under multiple driver band IDs. Check the original
    # band association before the merge selects a representative ID.
    capabilities = {entry.phy: entry for entry in edmg}
    narrow = {entry.phy: entry for entry in s1g}
    original_bands = set()
    general = {(m.phy, m.band): m for m in band_modes}
    role_modes = {}
    he_limits = {}
    eht_limits = {}
    for entry in roles:
        role_modes.setdefault((entry.phy, entry.band), {})[entry.role] = list(
            entry.modes
        )
        for limits, streams in (
            (he_limits, entry.he_streams),
            (eht_limits, entry.eht_streams),
        ):
            if streams:
                limits.setdefault((entry.phy, entry.band), {})[entry.role] = {
                    s.width: StreamLimits(rx=s.rx, tx=s.tx) for s in streams
                }
    mode_keys = general.keys() | role_modes.keys()
    centers = {}
    for channel in channels:
        key = (channel.phy, channel.frequency_khz)
        if (
            channel.phy in capabilities
            or channel.phy in narrow
            or (channel.phy, channel.band) in mode_keys
        ):
            original_bands.add(
                (channel.phy, _band_label(channel.frequency_khz), channel.band)
            )
        centers[key] = centers[key].merge(channel) if key in centers else channel

    # Count each exact center once per PHY, after merging disabled flags.
    owners = Counter(khz for (_, khz), row in centers.items() if not row.disabled)
    compare = len({phy for phy, _ in centers}) > 1
    groups = {}
    for (phy, khz), channel in sorted(centers.items()):
        label = _band_label(khz)
        # The driver ID describes an unmapped center but does not establish
        # that two such centers belong to the same frequency group.
        key = (
            (phy, f"Band {channel.band}", khz) if label is None else (phy, label, None)
        )
        groups.setdefault(key, []).append(channel)
    summaries = []
    for (phy, label, _), values in groups.items():
        row: BandSummary = {
            "phy": phy,
            "band": label,
            "low_khz": values[0].frequency_khz,
            "high_khz": values[-1].frequency_khz,
            "reported": len(values),
            "disabled": sum(c.disabled for c in values),
            "no_ir": sum(c.no_ir for c in values),
            "radar_required": sum(c.radar_required for c in values),
            "channel_map": [
                (c.frequency_khz, c.disabled, c.no_ir, c.radar_required) for c in values
            ],
            "tx_limits": None,
        }
        if (
            label == "60 GHz"
            and phy in capabilities
            and (phy, label, nl80211.BAND_60GHZ) in original_bands
        ):
            cap = capabilities[phy]
            row["edmg"] = {"channel_mask": cap.channel_mask, "bw_config": cap.bw_config}
        band_id = {"2.4 GHz": 0, "4.9 GHz": 1, "5 GHz": 1, "6 GHz": 3}.get(label)
        if (phy, label, band_id) in original_bands:
            if band_options := general.get((phy, band_id)):
                row["band_modes"] = list(band_options.modes)
                if band_options.streams:
                    row["band_streams"] = {
                        s.mode: StreamLimits(rx=s.rx, tx=s.tx)
                        for s in band_options.streams
                    }
            if modes := role_modes.get((phy, band_id)):
                row["modes_by_role"] = modes
            if streams := he_limits.get((phy, band_id)):
                row["he_streams"] = streams
            if streams := eht_limits.get((phy, band_id)):
                row["eht_streams"] = streams
        if dfs := _dfs_summary(values):
            row["dfs"] = dfs
        _frequency_rules(row, values)
        if (
            label == "Sub-1 GHz"
            and phy in narrow
            and (phy, label, nl80211.BAND_S1GHZ) in original_bands
        ):
            report = narrow[phy]
            # A wider short-GI or frequency flag contradicts a lower ceiling.
            # Never infer a replacement maximum from those independent flags.
            widest = max(
                (*report.short_gi_mhz, *map(int, row.get("width_counts_mhz", {}))),
                default=0,
            )
            row["s1g"] = S1gSummary(
                max_width_mhz=report.max_width_mhz
                if widest <= report.max_width_mhz
                else None,
                short_gi_mhz=list(report.short_gi_mhz),
                rx=report.rx,
                tx=report.tx,
                twt_request=report.twt_request,
                twt_respond=report.twt_respond,
            )
        if compare:
            row["shared_centers"] = sum(
                not c.disabled and owners[c.frequency_khz] > 1 for c in values
            )
        _power_limits(row, values)
        summaries.append(row)
    return summaries


def _stale(checked_at: float | None) -> HardwareSnapshot:
    return {
        "state": "stale",
        "checked_at": checked_at,
        "bands": [],
        "interfaces": {"state": "stale", "counts": None},
    }


def _read_before_deadline(read, requested):
    """Check queue delay on the worker before touching either kernel API."""
    started = monotonic()
    if not 0 <= started - requested < PHY_REFRESH_S:
        return started, None
    try:
        return started, read(deadline=requested + PHY_REFRESH_S)
    except OSError:
        return started, None


class WifiHardware:
    """Cache one inventory per enabled local observer using monotonic cadence."""

    def __init__(self):
        self._next_due: float | None = None
        self._checked: float | None = None
        self._epoch: int | None = None
        self._members: dict[nl80211.InterfaceIdentity, object] = {}
        self._confirmed: frozenset[object] = frozenset()
        self.report: HardwareSnapshot = {
            "state": "waiting",
            "checked_at": None,
            "bands": [],
            "interfaces": {"state": "waiting", "counts": None},
        }

    def observe_interfaces(
        self, members: set[nl80211.InterfaceIdentity], *, continuous: bool
    ) -> None:
        """Keep private continuity tokens only for the current interface listing."""
        previous = self._members if continuous else {}
        self._members = {key: previous.get(key) or object() for key in members}

    def matches_interface(
        self, identity: nl80211.InterfaceIdentity, started: float | None, steady: float
    ) -> bool:
        """Require one continuous interface before and after the inventory read."""
        return (
            self._checked is not None
            and started is not None
            and self._checked < started <= steady <= self._checked + PHY_STALE_S
            and self._epoch == observation_clock.suspend_epoch()
            and self.report["state"] == "reported"
            and self._members.get(identity) in self._confirmed
        )

    def snapshot(self, steady: float) -> HardwareSnapshot:
        if self._checked is not None and (
            not 0 <= steady - self._checked <= PHY_STALE_S
            or self._epoch != observation_clock.suspend_epoch()
        ):
            return _stale(self.report["checked_at"])
        return self.report

    async def async_refresh(self):
        requested = monotonic()
        if self._next_due is not None and requested < self._next_due:
            return
        self._next_due = requested + PHY_REFRESH_S
        if sys.platform != "linux":
            self.report = {
                "state": "unsupported",
                "checked_at": time(),
                "bands": [],
                "interfaces": {"state": "unsupported", "counts": None},
            }
            return

        epoch = observation_clock.suspend_epoch()
        # A concurrent listing can retire these tokens but cannot add new ones.
        candidates = frozenset(self._members.values())

        def interrupted(steady):
            # Never stamp an interrupted attempt with a new check time.
            if (
                epoch != observation_clock.suspend_epoch()
                or not 0 <= steady - requested < PHY_REFRESH_S
            ):
                self.report = _stale(self.report["checked_at"])
                return True
            return False

        started, inventory = await asyncio.to_thread(
            _read_before_deadline, nl80211.read_phy_inventory, requested
        )
        self._next_due = started + PHY_REFRESH_S
        if interrupted(monotonic()):
            return

        # A denied Netlink query still allows an independent sysfs reading.
        started, interfaces = await asyncio.to_thread(
            _read_before_deadline, wifi_interface_flags.read_flags, requested
        )
        self._next_due = started + PHY_REFRESH_S
        bands = (
            _summarize(
                inventory.channels,
                inventory.edmg,
                inventory.roles,
                inventory.band_modes,
                inventory.s1g,
            )
            if inventory is not None
            else []
        )
        checked = monotonic()
        if interrupted(checked):
            return
        state: InventoryState = "unavailable"
        if inventory is not None:
            state = (
                "reported"
                if bands
                or inventory.antennas
                or inventory.physical_radios
                or inventory.interface_roles
                or inventory.tx_queues
                else "not_reported"
            )
        self._checked = checked
        self._epoch = epoch
        self._confirmed = candidates
        self.report = {
            "state": state,
            "checked_at": time(),
            "bands": bands,
            "interfaces": interfaces
            if interfaces is not None
            else {"state": "unavailable", "counts": None},
        }
        if inventory is not None and inventory.interface_roles:
            summaries = []
            for row in inventory.interface_roles:
                summary = RoleSummary(phy=row.phy, roles=list(row.roles))
                if row.software:
                    summary["software"] = list(row.software)
                summaries.append(summary)
            self.report["interface_roles"] = summaries
        if inventory is not None and inventory.tx_queues:
            self.report["tx_queues"] = [
                {
                    name: value
                    for name, value in row._asdict().items()
                    if value is not None
                }
                for row in inventory.tx_queues
            ]
        if inventory is not None and inventory.physical_radios:
            self.report["physical_radios"] = [
                RadioSummary(
                    phy=row.phy,
                    index=row.index,
                    antennas=row.antennas,
                    ranges_khz=[list(pair) for pair in row.ranges_khz],
                )
                for row in inventory.physical_radios
            ]
        if inventory is not None and inventory.antennas:
            self.report["antennas"] = [row._asdict() for row in inventory.antennas]
