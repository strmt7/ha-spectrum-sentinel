"""Read Linux Wi-Fi caches, PHY metadata and associated link counters."""

import errno
import os
import socket
import struct
import time
from collections import Counter
from dataclasses import dataclass, field, replace
from hashlib import blake2s
from typing import NamedTuple

from .wifi_worker import check_cancelled

# Linux UAPI: include/uapi/linux/{netlink,genetlink,nl80211}.h.
NETLINK_GENERIC = 16
GENL_ID_CTRL = 16
CTRL_GET_FAMILY = 3
CTRL_NEW_FAMILY = 1
GET_WIPHY, NEW_WIPHY = 1, 3
GET_INTERFACE, NEW_INTERFACE = 5, 7
GET_STATION, NEW_STATION = 17, 19
GET_SCAN, NEW_SCAN_RESULTS = 32, 34
GET_SURVEY, NEW_SURVEY_RESULTS = 50, 51
IFINDEX, BSS, SURVEY_INFO = 3, 47, 84
IFTYPE, MAC, STA_INFO, WDEV = 5, 6, 21, 153
IFTYPE_STATION = 2
WIPHY_TX_POWER_LEVEL, MLO_LINKS, MLO_LINK_ID, MLD_ADDR = 98, 312, 313, 314
_MLO_SCOPE = (MLO_LINKS, MLO_LINK_ID, MLD_ADDR)
MAX_MLO_LINKS = 15
WIPHY_FREQ, CHANNEL_WIDTH, WIPHY_FREQ_OFFSET = 38, 159, 290
CENTER_FREQ1, CENTER_FREQ2, PUNCT_BITMAP = 160, 161, 322
CENTER_FREQ1_OFFSET, S1G_PRIMARY_2MHZ = 291, 345
# nl80211_chan_width enum order. 80+80 consists of two separate segments.
CHANNEL_WIDTHS = (20, 20, 40, 80, "80+80", 160, 5, 10, 1, 2, 4, 8, 16, 320)
_SETTING_FIELDS = (
    WIPHY_TX_POWER_LEVEL,
    WIPHY_FREQ,
    WIPHY_FREQ_OFFSET,
    CHANNEL_WIDTH,
    CENTER_FREQ1,
    CENTER_FREQ1_OFFSET,
    S1G_PRIMARY_2MHZ,
    CENTER_FREQ2,
    PUNCT_BITMAP,
)
WIPHY, WIPHY_BANDS, GENERATION, SPLIT_WIPHY_DUMP = 1, 22, 46, 174
ANTENNA_TX, ANTENNA_RX, ANTENNA_AVAIL_TX, ANTENNA_AVAIL_RX = 105, 106, 113, 114
_ANTENNA_FIELDS = (ANTENNA_TX, ANTENNA_RX, ANTENNA_AVAIL_TX, ANTENNA_AVAIL_RX)
SUPPORTED_IFTYPES, SOFTWARE_IFTYPES = 32, 121
_ROLE_FIELDS = (SUPPORTED_IFTYPES, SOFTWARE_IFTYPES)
_MASK_FIELDS = _ANTENNA_FIELDS + _ROLE_FIELDS
BAND_FREQS, BAND_IFTYPE_DATA = 1, 9
BAND_HT_MCS, BAND_HT_CAP = 3, 4
BAND_VHT_MCS, BAND_VHT_CAP = 7, 8
# nl80211 sends each capability word alongside its packed MCS set.
BAND_MODE_FIELDS = {
    "ht": {BAND_HT_MCS: 16, BAND_HT_CAP: 2},
    "vht": {BAND_VHT_MCS: 8, BAND_VHT_CAP: 4},
}
IFTYPE_LIST, HE_MAC, HE_PHY, HE_MCS = 1, 2, 3, 4
EHT_MAC, EHT_PHY, EHT_MCS, UHR_MAC, UHR_PHY = 8, 9, 10, 12, 13
IFTYPE_AP, IFTYPE_P2P_GO = 3, 9
WIFI_ROLES = {
    IFTYPE_STATION: "client",
    IFTYPE_AP: "ap",
    7: "mesh",
    8: "p2p_client",
    IFTYPE_P2P_GO: "p2p_owner",
    1: "adhoc",
    12: "nan",
    13: "nan_data",
}
# Adapter-wide interface types include roles without per-band rate maps.
_INTERFACE_ROLES = {
    **WIFI_ROLES,
    4: "ap_vlan",
    5: "wds",
    6: "monitor",
    10: "p2p_device",
    11: "ocb",
    14: "pd",
}
BAND_60GHZ = 2
BAND_EDMG_CHANNELS, BAND_EDMG_BW_CONFIG = 10, 11
BAND_S1GHZ = 4
BAND_S1G_MCS, BAND_S1G_CAP = 12, 13
FREQ_MHZ, FREQ_DISABLED, FREQ_NO_IR, FREQ_RADAR, FREQ_OFFSET = 1, 2, 3, 5, 20
FREQ_MAX_TX_POWER, FREQ_PSD = 6, 28
FREQ_DFS_STATE, FREQ_DFS_TIME, FREQ_DFS_CAC_TIME = 7, 8, 13
DFS_STATES = ("needs_check", "unavailable", "checked")
FREQ_FLAGS = (FREQ_DISABLED, FREQ_NO_IR, FREQ_RADAR)
# Older kernels advertise narrow widths with positive flags. Missing flags
# carry no information. Newer kernels can explicitly rule out 4/8/16 MHz.
FREQ_WIDTHS_MHZ = {21: 1, 22: 2, 23: 4, 24: 8, 25: 16}
FREQ_RESTRICTIONS = {
    9: "no_ht40_minus",
    10: "no_ht40_plus",
    11: "no_80mhz",
    12: "no_160mhz",
    14: "indoor_only",
    16: "no_20mhz",
    17: "no_10mhz",
    19: "no_he",
    26: "no_320mhz",
    27: "no_eht",
    30: "no_6ghz_vlp_client",
    31: "no_6ghz_afc_client",
    35: "no_4mhz",
    36: "no_8mhz",
    37: "no_16mhz",
    38: "s1g_no_primary",
    39: "no_uhr",
}
BSS_FREQUENCY, BSS_SIGNAL_MBM, BSS_SIGNAL_UNSPEC, BSS_SEEN_MS_AGO = 2, 7, 8, 10
BSS_BSSID, BSS_STATUS, BSS_FREQUENCY_OFFSET = 1, 9, 20
BSS_MLO_LINK_ID, BSS_MLD_ADDR = 21, 22
BSS_CHAIN_SIGNAL = 19
BSS_ASSOCIATED = 1
WIFI_AGE_MS = 120_000
STA_SIGNAL, STA_TX_RETRIES, STA_TX_FAILED, STA_SIGNAL_AVG, STA_ASSOC_AT_BOOT = (
    7,
    11,
    12,
    13,
    42,
)
STA_RX_BYTES, STA_TX_BYTES = 2, 3
STA_RX_PACKETS, STA_TX_PACKETS = 9, 10
STA_RX_BYTES64, STA_TX_BYTES64 = 23, 24
STA_BSS_PARAM, STA_CONNECTED_TIME = 15, 16
STA_BSS_DTIM_PERIOD, STA_BSS_BEACON_INTERVAL = 4, 5
BSS_FLAGS = {1: "cts_protection", 2: "short_preamble", 3: "short_slot_time"}
STA_EXPECTED_THROUGHPUT = 27
STA_AIRTIME_WEIGHT = 40
STA_TX_BITRATE, STA_RX_BITRATE = 8, 14
STA_CHAIN_SIGNAL, STA_CHAIN_SIGNAL_AVG = 25, 26
STA_BEACON_LOSS, STA_BEACON_RX = 18, 29
STA_TID_STATS = 31
NUM_TIDS = 16  # IEEE80211_NUM_TIDS is also the index for non-QoS data.
TID_COUNTERS = {1: "rx_msdu", 2: "tx_msdu", 3: "retries", 4: "failed"}
_MAX_TID_BYTES = 256  # Four padded u64s plus room for optional queue statistics.
STA_RX_DURATION, STA_TX_DURATION = 32, 39
STA_RX_DROP_MISC, STA_RX_MPDUS, STA_FCS_ERROR_COUNT = 28, 36, 37
MAX_SAFE_COUNTER = (1 << 53) - 1  # Preserve exact counter values in JSON clients.
STA_INACTIVE_TIME, STA_BEACON_SIGNAL_AVG, STA_ACK_SIGNAL, STA_ACK_SIGNAL_AVG = (
    1,
    30,
    34,
    35,
)
MAX_CHAINS = 4
SURVEY_EXT_BUSY, SURVEY_RX, SURVEY_TX, SURVEY_BSS_RX = 6, 7, 8, 11
SURVEY_FREQUENCY_OFFSET = 12
SURVEY_TIME_SCAN, SURVEY_RADIO_STATS = 9, 218
SURVEY_FREQUENCY, SURVEY_NOISE, SURVEY_IN_USE, SURVEY_TIME, SURVEY_BUSY = 1, 2, 3, 4, 5
NLM_F_REQUEST, NLM_F_MULTI, NLM_F_REQUEST_DUMP = 1, 2, 0x301
NLM_F_DUMP_INTR = 0x10
NLMSG_ERROR, NLMSG_DONE, NLMSG_OVERRUN = 2, 3, 4
NLA_F_NET_BYTEORDER = 0x4000
KEY_MASK = 0x3FFF
MAX_INTERFACES = 4
MAX_SURVEY_CHANNELS = 16
TXQ_STATS = 265
_ADAPTER_TXQ_LIMITS = {
    266: "packet_limit",
    267: "memory_limit_bytes",
    268: "quantum_bytes",
}
_ADAPTER_TXQ_FIELDS = {1: "backlog_bytes", 2: "backlog_packets", 11: "flow_buckets"}
# NL80211_TXQ_STATS_* for an interface. PHY-only counters are excluded.
TXQ_BACKLOG = {1: "backlog_bytes", 2: "backlog_packets"}
TXQ_COUNTERS = {
    3: "flows",
    4: "drops",
    5: "ecn_marks",
    6: "overlimit",
    8: "collisions",
    9: "dequeued_bytes",
    10: "dequeued_packets",
}
_TXQ_FIELDS = TXQ_BACKLOG | TXQ_COUNTERS
WIPHY_RADIOS, VIF_RADIO_MASK = 331, 333
RADIO_INDEX, RADIO_RANGE, RADIO_ANTENNAS = 1, 2, 4
RANGE_START, RANGE_END = 1, 2
MAX_RADIOS = 128
MAX_RADIO_RANGES = 256
MAX_PHY_BANDS = 128
MAX_PHY_CHANNELS = 4096
MAX_DATAGRAM = 64 * 1024
MAX_DUMP_BYTES = 1024 * 1024
TOTAL_TIMEOUT = 3.5
DUMP_TIMEOUT = 0.9

_HEADER = struct.Struct("=IHHII")
_GENL = struct.Struct("=BBH")
_NLA = struct.Struct("=HH")
_U8 = struct.Struct("=B")
_S8, _U16, _U32, _I32, _U64 = map(struct.Struct, ("=b", "=H", "=I", "=i", "=Q"))
_ASSOCIATION_KEY = os.urandom(16)


@dataclass(frozen=True, slots=True)
class RelativeSignal:
    """Unitless Linux BSS signal. Never mix with absolute dBm values."""

    value: int


class S1gChannel(NamedTuple):
    """An operating center with optional evidence of a two-MHz primary."""

    center_khz: int
    primary_2mhz: bool


class LinkSetting(NamedTuple):
    """One interface or MLO link. Frequency is the control channel in MHz."""

    link: int | None
    mbm: int | None
    frequency: int | float | None
    width: int | str | None
    puncturing: tuple[int, int] | None = None
    centers: tuple[int, ...] = ()
    s1g: S1gChannel | None = None


class SurveyCounters(NamedTuple):
    """Operating channel and independently optional cumulative milliseconds."""

    frequency: int | float
    noise: int | None
    active: int | None
    busy: int | None
    receive: int | None = None
    transmit: int | None = None
    bss_rx: int | None = None
    ext_busy: int | None = None
    scan: int | None = None

    def valid_counters(self):
        """Keep valid cumulative counters independently, even without busy time."""
        if self.active is None or not 0 <= self.active < 2**64:
            return {}
        return {
            key: value
            for key, value in (
                ("busy", self.busy),
                ("rx", self.receive),
                ("tx", self.transmit),
                ("bss_rx", self.bss_rx),
                ("ext_busy", self.ext_busy),
                ("scan", self.scan),
            )
            if value is not None and 0 <= value <= self.active
        }


@dataclass(frozen=True, slots=True)
class InterfaceSnapshot:
    index: int
    records: tuple[tuple[int | float, float | RelativeSignal, int], ...] | None
    survey: SurveyCounters | None
    wdev: int | None = field(default=None, repr=False)
    survey_issue: str | None = None
    radio_counters: dict[str, int] | None = None
    settings: tuple[LinkSetting, ...] = ()
    phy: int | None = None
    radio_mask: int | None = None
    tx_queue: dict[str, int] | None = None
    channel_group: tuple[SurveyCounters, ...] = field(default=(), repr=False)


InterfaceIdentity = tuple[int, int, int]  # ifindex, wireless device, PHY


@dataclass(frozen=True, slots=True)
class CacheSnapshot:
    interfaces: list[InterfaceSnapshot]
    total: int
    next_offset: int = 0
    members: frozenset[InterfaceIdentity] = field(default_factory=frozenset, repr=False)


def _merge_reading(left, right, invalid):
    """Missing fragments are neutral. Conflicts persist until the next dump."""
    if invalid or (left is not None and right is not None and left != right):
        return None, True
    return (left if left is not None else right), False


@dataclass(frozen=True, slots=True)
class PhyChannel:
    phy: int
    band: int
    frequency_khz: int
    disabled: bool
    no_ir: bool = False
    radar_required: bool = False
    tx_limit_mbm: int | None = None
    tx_limit_invalid: bool = False
    psd_limit_dbm: int | None = None
    psd_limit_invalid: bool = False
    restrictions: frozenset[str] = frozenset()
    dfs_state: int | None = None
    dfs_state_invalid: bool = False
    cac_ms: int | None = None
    cac_invalid: bool = False
    widths_mhz: frozenset[int] = frozenset()
    dfs_elapsed_ms: int | None = None
    dfs_elapsed_invalid: bool = False

    def merge(self, other: "PhyChannel") -> "PhyChannel":
        """Retain every restriction reported for a single physical center."""
        if self.phy != other.phy or self.frequency_khz != other.frequency_khz:
            raise ValueError("Cannot combine distinct PHY frequencies")
        return PhyChannel(
            self.phy,
            min(self.band, other.band),
            self.frequency_khz,
            self.disabled or other.disabled,
            self.no_ir or other.no_ir,
            self.radar_required or other.radar_required,
            *_merge_reading(
                self.tx_limit_mbm,
                other.tx_limit_mbm,
                self.tx_limit_invalid or other.tx_limit_invalid,
            ),
            *_merge_reading(
                self.psd_limit_dbm,
                other.psd_limit_dbm,
                self.psd_limit_invalid or other.psd_limit_invalid,
            ),
            self.restrictions | other.restrictions,
            *_merge_reading(
                self.dfs_state,
                other.dfs_state,
                self.dfs_state_invalid or other.dfs_state_invalid,
            ),
            *_merge_reading(
                self.cac_ms, other.cac_ms, self.cac_invalid or other.cac_invalid
            ),
            self.widths_mhz | other.widths_mhz,
            *_merge_reading(
                self.dfs_elapsed_ms,
                other.dfs_elapsed_ms,
                self.dfs_elapsed_invalid or other.dfs_elapsed_invalid,
            ),
        )


class ChainSignal(NamedTuple):
    """Sparse driver chain index, independent last and average signal."""

    index: int
    last: int | None
    average: int | None


class CachedApSignal(NamedTuple):
    """Age of the associated cache entry at check, not a station timestamp."""

    age_ms: int
    signal_mbm: int | None = None
    score: int | None = None
    chains: tuple[tuple[int, int], ...] = ()


class StationModulation(NamedTuple):
    """Optional details of one direction, separate from the numeric rate."""

    guard_ns: int | None = None
    short_gi: bool | None = None
    ru_tones: tuple[int, ...] | None = None


class TidStats(NamedTuple):
    """Cumulative MSDU counts as supplied by the station driver."""

    tid: int
    rx_msdu: int | None = None
    tx_msdu: int | None = None
    retries: int | None = None
    failed: int | None = None


class StationRate(NamedTuple):
    """Unicast transmission details, with a numeric rate when supplied."""

    rate_100kbps: int | None
    width_mhz: int | None = None
    mode: str | None = None
    mcs: int | None = None
    streams: int | None = None
    modulation: StationModulation | None = None


@dataclass(frozen=True, slots=True)
class StationLink:
    index: int
    state: str
    cache_frequency_khz: int | None = field(default=None, repr=False)
    signal_dbm: int | None = None
    signal_avg_dbm: int | None = None
    tx_retries: int | None = None
    tx_failed: int | None = None
    association: bytes | None = field(default=None, repr=False)
    chains: tuple[ChainSignal, ...] = ()
    inactive_ms: int | None = None
    beacon_avg_dbm: int | None = None
    ack_dbm: int | None = None
    ack_avg_dbm: int | None = None
    rx_duration_us: int | None = None
    tx_duration_us: int | None = None
    rx_mpdus: int | None = None
    fcs_errors: int | None = None
    rx_dropped_misc: int | None = None
    rx_beacon: int | None = None
    beacon_loss_count: int | None = None
    rx_rate: StationRate | None = None
    tx_rate: StationRate | None = None
    expected_kbps: int | None = None
    rx_bytes: int | None = None
    tx_bytes: int | None = None
    rx_bytes32: int | None = None
    tx_bytes32: int | None = None
    rx_packets: int | None = None
    tx_packets: int | None = None
    connected_s: int | None = None
    beacon_interval_tu: int | None = None
    dtim_period: int | None = None
    airtime_weight: int | None = None
    bss_flags: tuple[str, ...] = ()
    cached_ap: CachedApSignal | None = None
    tid_stats: tuple[TidStats, ...] = ()


def _align4(length):
    return (length + 3) & ~3


def _status_error(payload):
    if len(payload) < _I32.size:
        raise OSError(errno.EPROTO, "Short Netlink status")
    status = _I32.unpack_from(payload)[0]
    if status < 0:
        raise OSError(-status, os.strerror(-status))
    if status > 0:
        raise OSError(errno.EPROTO, "Invalid Netlink status")


def _dump_packet(packet, family, sequence, *, single=False):
    messages = []
    done = False
    offset = 0
    while offset < len(packet):
        if len(packet) - offset < _HEADER.size:
            raise OSError(errno.EPROTO, "Truncated Netlink message header")
        length, kind, flags, seq, _pid = _HEADER.unpack_from(packet, offset)
        if length < _HEADER.size or length > len(packet) - offset:
            raise OSError(errno.EPROTO, "Invalid Netlink message length")
        body = packet[offset + _HEADER.size : offset + length]
        offset += _align4(length)
        if seq != sequence:
            continue
        if flags & NLM_F_DUMP_INTR or kind == NLMSG_OVERRUN:
            raise OSError(errno.EINTR, "Incomplete Netlink dump")
        if kind == NLMSG_ERROR:
            _status_error(body)
        elif kind == NLMSG_DONE:
            if body:
                _status_error(body)
            done = True
        elif kind == family and not done:
            if single and (flags & NLM_F_MULTI or messages):
                raise OSError(errno.EPROTO, "Unexpected multipart station reply")
            messages.append(body)
    return messages, done


def _timeout(sock, deadline):
    check_cancelled()
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("Netlink dump timed out")
    sock.settimeout(remaining)


def _unicast_mac(peer):
    return type(peer) is bytes and len(peer) == 6 and any(peer) and not peer[0] & 1


def native_available():
    """Check Python's socket API without touching a device or testing permissions."""
    return all(
        hasattr(socket, name) for name in ("AF_NETLINK", "SOCK_RAW", "MSG_TRUNC")
    ) and callable(getattr(socket.socket, "recvmsg", None))


def _kernel_dump(family, command, ifindex, deadline, *, peer=None, wdev=None):
    control = family == GENL_ID_CTRL and command == CTRL_GET_FAMILY and ifindex is None
    interfaces = family > GENL_ID_CTRL and command == GET_INTERFACE and ifindex is None
    phy_inventory = family > GENL_ID_CTRL and command == GET_WIPHY and ifindex is None
    indexed = (
        family > GENL_ID_CTRL and type(ifindex) is int and 0 < ifindex <= 0x7FFFFFFF
    )
    cached = indexed and command in (GET_SCAN, GET_SURVEY)
    station = indexed and command == GET_STATION and _unicast_mac(peer)
    if not (
        station or (peer is None and (control or interfaces or cached or phy_inventory))
    ):
        raise ValueError(
            "Only read-only Wi-Fi dumps and targeted station queries are allowed"
        )
    if wdev is not None and not (cached and type(wdev) is int and 0 <= wdev < 1 << 64):
        raise ValueError("Wireless device selectors require a cached Wi-Fi dump")
    if not native_available():
        raise OSError(errno.EAFNOSUPPORT, "Generic Netlink requires Linux")
    data = _GENL.pack(command, 2 if control else 1, 0)
    if phy_inventory:
        data += _NLA.pack(_NLA.size, SPLIT_WIPHY_DUMP)
    elif wdev is not None:
        # cfg80211 can match either selector on the same PHY. Sending
        # IFINDEX as well could select a new interface using the old index.
        data += _NLA.pack(_NLA.size + _U64.size, WDEV) + _U64.pack(wdev)
    elif ifindex is not None:
        data += _NLA.pack(_NLA.size + _U32.size, IFINDEX) + _U32.pack(ifindex)
    if command == GET_SURVEY:
        data += _NLA.pack(_NLA.size, SURVEY_RADIO_STATS)
    if peer is not None:
        size = _NLA.size + len(peer)
        data += _NLA.pack(size, MAC) + peer + bytes(_align4(size) - size)
    seq = 1  # A fresh, unicast-only socket per request.
    total = 0
    messages = []
    with socket.socket(socket.AF_NETLINK, socket.SOCK_RAW, NETLINK_GENERIC) as sock:
        sock.bind((0, 0))
        request = (
            _HEADER.pack(
                _HEADER.size + len(data),
                family,
                NLM_F_REQUEST if station else NLM_F_REQUEST_DUMP,
                seq,
                sock.getsockname()[0],
            )
            + data
        )
        _timeout(sock, deadline)
        sock.sendto(request, (0, 0))
        while True:
            _timeout(sock, deadline)
            packet, _, flags, peer = sock.recvmsg(MAX_DATAGRAM)
            check_cancelled()
            if peer != (0, 0):
                continue  # Only a unicast kernel response can satisfy a query.
            total += len(packet)
            if not packet or flags & socket.MSG_TRUNC or total > MAX_DUMP_BYTES:
                raise OSError(
                    errno.EMSGSIZE, "Empty, oversized or truncated Netlink dump"
                )
            chunk, done = _dump_packet(packet, family, seq, single=station)
            if station and (chunk or done):
                if done or len(chunk) != 1:
                    raise OSError(errno.EPROTO, "Invalid station reply")
                return chunk
            messages.extend(chunk)
            if done:
                return messages


def _attr_items(payload, *, keep_flags=False):
    payload = memoryview(payload)
    offset = 0
    while offset < len(payload):
        if len(payload) - offset < _NLA.size:
            raise OSError(errno.EPROTO, "Truncated Netlink attribute header")
        length, kind = _NLA.unpack_from(payload, offset)
        if length < _NLA.size or length > len(payload) - offset:
            raise OSError(errno.EPROTO, "Invalid Netlink attribute length")
        if not keep_flags:
            kind &= KEY_MASK
        yield kind, payload[offset + _NLA.size : offset + length]
        offset += _align4(length)


def _attrs(payload, fields):
    """Decode only the attributes required by a particular read path."""
    return {key: value for key, value in _attr_items(payload) if key in fields}


def _reply(payload, command, fields):
    if len(payload) < _GENL.size or payload[0] != command:
        raise OSError(errno.EPROTO, "Unexpected Generic Netlink response")
    attrs = _unique_fields(memoryview(payload)[_GENL.size :], fields)
    if attrs is None:
        raise OSError(errno.EPROTO, "Duplicate Generic Netlink reply attribute")
    return attrs


def _scalar(attrs, key, layout):
    return _decode_scalar(attrs.get(key), layout)


def _decode_scalar(value, layout):
    return (
        layout.unpack(value)[0]
        if value is not None and len(value) == layout.size
        else None
    )


def _device_id(attrs):
    identity = _scalar(attrs, WDEV, _U64)
    if WDEV in attrs and identity is None:
        raise OSError(errno.EPROTO, "Invalid wireless device identifier")
    return identity


def _read_scoped(message, command, index, wdev, attribute):
    fields = _reply(message, command, (IFINDEX, WDEV, attribute))
    for key, layout, expected in ((IFINDEX, _U32, index), (WDEV, _U64, wdev)):
        if key in fields:
            observed = _scalar(fields, key, layout)
            if observed is None or (expected is not None and observed != expected):
                raise OSError(errno.EPROTO, "Wi-Fi reply belongs to another interface")
    return fields


def center_mhz(mhz: int | None, offset_khz: int | None) -> int | float | None:
    """Combine the two Linux fields once, preserving whole-MHz wire values."""
    if mhz is None or offset_khz is None or not 0 <= offset_khz < 1000:
        return None
    khz = mhz * 1000 + offset_khz
    if not 100_000 <= khz <= 100_000_000:
        return None
    return khz / 1000 if offset_khz else mhz


def _center(info, frequency, offset):
    return center_mhz(
        _scalar(info, frequency, _U32),
        _scalar(info, offset, _U32) if offset in info else 0,
    )


def _unique_fields(fields, keys):
    """Reject ambiguous observations instead of using the last duplicate."""
    info = {}
    for key, raw in _attr_items(fields):
        if key in keys:
            if key in info:
                return None
            info[key] = raw
    return info


def _records(messages, index, wdev):
    valid = []
    for msg in messages:
        fields = _read_scoped(msg, NEW_SCAN_RESULTS, index, wdev, BSS).get(BSS)
        if fields is None:
            continue
        info = _unique_fields(
            fields,
            (
                BSS_FREQUENCY,
                BSS_FREQUENCY_OFFSET,
                BSS_SIGNAL_MBM,
                BSS_SIGNAL_UNSPEC,
                BSS_SEEN_MS_AGO,
            ),
        )
        if info is None:
            continue
        freq = _center(info, BSS_FREQUENCY, BSS_FREQUENCY_OFFSET)
        power = _scalar(info, BSS_SIGNAL_MBM, _I32)
        age = _scalar(info, BSS_SEEN_MS_AGO, _U32)
        if freq is None or age is None:
            continue
        if BSS_SIGNAL_UNSPEC in info:
            relative = _scalar(info, BSS_SIGNAL_UNSPEC, _U8)
            if BSS_SIGNAL_MBM not in info and relative is not None and relative <= 100:
                valid.append((freq, RelativeSignal(relative), age))
        elif power is not None:
            valid.append((freq, power / 100, age))
    return tuple(valid)


def survey_group(channels):
    """Keep distinct in-use centers together. Never choose between duplicate claims."""
    if not 2 <= len(channels) <= MAX_SURVEY_CHANNELS:
        return ()
    records = {}
    for channel in channels:
        frequency = channel.frequency
        if frequency in records or not 100 <= frequency <= 100_000:
            return ()
        noise = channel.noise
        if noise is not None and not -127 <= noise <= 0:
            noise = None
        records[frequency] = channel._replace(noise=noise)
    if not any(
        row.noise is not None or row.valid_counters() for row in records.values()
    ):
        return ()
    return tuple(records[f] for f in sorted(records))


def _surveys(messages, index, wdev):
    """Keep global counters distinct from the operating channel in one dump."""
    channel = radio = None
    channel_count = radio_count = 0
    centers = []
    for msg in messages:
        reply = _read_scoped(msg, NEW_SURVEY_RESULTS, index, wdev, SURVEY_INFO)
        fields = reply.get(SURVEY_INFO)
        if fields is None:
            continue
        info = _unique_fields(
            fields,
            (
                SURVEY_FREQUENCY,
                SURVEY_FREQUENCY_OFFSET,
                SURVEY_NOISE,
                SURVEY_IN_USE,
                SURVEY_TIME,
                SURVEY_BUSY,
                SURVEY_RX,
                SURVEY_TX,
                SURVEY_BSS_RX,
                SURVEY_EXT_BUSY,
                SURVEY_TIME_SCAN,
            ),
        )
        if info is None:
            # A duplicate in one scope must not erase the other scope.
            scope = _attrs(fields, (SURVEY_FREQUENCY, SURVEY_IN_USE))
            if SURVEY_FREQUENCY not in scope:
                radio_count += 1
            elif SURVEY_IN_USE in scope:
                channel_count += 1
            continue
        if SURVEY_FREQUENCY not in info:
            radio_count += 1
            if IFINDEX not in reply or any(
                key in info
                for key in (
                    SURVEY_IN_USE,
                    SURVEY_FREQUENCY_OFFSET,
                    SURVEY_NOISE,
                    SURVEY_BUSY,
                    SURVEY_EXT_BUSY,
                    SURVEY_BSS_RX,
                )
            ):
                continue
            radio = {
                name: value
                for name, key in (
                    ("active", SURVEY_TIME),
                    ("rx", SURVEY_RX),
                    ("tx", SURVEY_TX),
                    ("scan", SURVEY_TIME_SCAN),
                )
                if (value := _scalar(info, key, _U64)) is not None
            } or None
        elif SURVEY_IN_USE in info:
            channel_count += 1
            frequency = _center(info, SURVEY_FREQUENCY, SURVEY_FREQUENCY_OFFSET)
            if (
                frequency is None
                or info[SURVEY_IN_USE]
                or channel_count > MAX_SURVEY_CHANNELS
            ):
                continue
            channel = SurveyCounters(
                frequency,
                _scalar(info, SURVEY_NOISE, _S8),
                _scalar(info, SURVEY_TIME, _U64),
                _scalar(info, SURVEY_BUSY, _U64),
                _scalar(info, SURVEY_RX, _U64),
                _scalar(info, SURVEY_TX, _U64),
                _scalar(info, SURVEY_BSS_RX, _U64),
                _scalar(info, SURVEY_EXT_BUSY, _U64),
                _scalar(info, SURVEY_TIME_SCAN, _U64),
            )
            centers.append(channel)
    return (
        channel if channel_count == 1 else None,
        radio if radio_count == 1 else None,
        survey_group(centers) if len(centers) == channel_count else (),
    )


def _requester(dump, budget, *, deadline=None):
    until = time.monotonic() + budget
    if deadline is not None:
        until = min(until, deadline)

    def request(family, cmd, ifindex=None, *, peer=None, wdev=None):
        check_cancelled()
        deadline = min(until, time.monotonic() + DUMP_TIMEOUT)
        if deadline <= time.monotonic():
            raise TimeoutError("Wi-Fi inventory timed out")
        if wdev is not None:
            if peer is not None:
                raise ValueError("A cache dump cannot target a station")
            reply = dump(family, cmd, ifindex, deadline, wdev=wdev)
        elif peer is not None:
            reply = dump(family, cmd, ifindex, deadline, peer=peer)
        else:
            reply = dump(family, cmd, ifindex, deadline)
        check_cancelled()
        return reply

    return request


def _find_family(request):
    # Dump registered families: no lookup by name which could request module loading.
    for reply in request(GENL_ID_CTRL, CTRL_GET_FAMILY):
        attrs = _reply(reply, CTRL_NEW_FAMILY, (1, 2))
        if attrs.get(2) == b"nl80211\0":
            family = _scalar(attrs, 1, _U16)
            if family is None or family <= GENL_ID_CTRL:
                raise OSError(errno.EPROTO, "Invalid nl80211 family identifier")
            return family
    return None


@dataclass(slots=True)
class InterfaceRotation:
    """Give each group two checks without retaining any interface identities."""

    offset: int = 0
    repeat: bool = False

    def interrupt(self):
        self.repeat = False

    def advance(self, total, following):
        if total <= MAX_INTERFACES:
            self.offset = 0
            self.repeat = False
        elif self.repeat:
            self.offset = following
            self.repeat = False
        else:
            self.repeat = True


def interface_window(phys, ambiguous, offset):
    """Cover distinct PHYs first, then unknowns, then additional interfaces."""
    depth = Counter()
    ranks = {}
    for key, phy in phys.items():
        # Missing PHY metadata cannot establish that two interfaces share one.
        if key in ambiguous:
            ranks[key] = (2, 0)
        elif phy is None:
            ranks[key] = (1, 0)
        else:
            ranks[key] = (0 if not depth[phy] else 1, depth[phy])
            depth[phy] += 1
    ranked = sorted(phys, key=ranks.__getitem__)
    eligible = sum(key not in ambiguous for key in ranked)
    # Only rotate queryable entries. Fill a short final window from the
    # beginning, without displacing healthy interfaces with conflicting ones.
    if eligible <= MAX_INTERFACES:
        chosen = set(ranked[:MAX_INTERFACES])
        following = 0
    else:
        if not 0 <= offset < eligible:
            offset = 0
        chosen = {ranked[(offset + i) % eligible] for i in range(MAX_INTERFACES)}
        following = (offset + MAX_INTERFACES) % eligible
    return [key for key in phys if key in chosen], following


def valid_tx_level(value):
    """Signed hundredths of dBm, bounded like the frequency inventory."""
    return type(value) is int and -10000 <= value <= 10000


# cfg80211 valid_puncturing_bitmap (Linux 6.17). Unknown patterns leave
# the nominal channel intact. Each set bit excludes one 20 MHz segment.
_PUNCTURES = {
    80: {1, 2, 4, 8},
    160: {1, 2, 4, 8, 16, 32, 64, 128, 3, 12, 48, 192},
    320: {
        0xC000,
        0x3000,
        0xC00,
        0x300,
        0xC0,
        0x30,
        0xC,
        3,
        0xF000,
        0xF00,
        0xF0,
        0xF,
        0xFC00,
        0xF300,
        0xF0C0,
        0xF030,
        0xF00C,
        0xF003,
        0xC00F,
        0x300F,
        0xC0F,
        0x30F,
        0xCF,
        0x3F,
    },
}


def channel_centers(frequency, width, centers):
    """Preserve the control block first, regardless of frequency order."""
    split = width == "80+80"
    if (
        frequency is None
        or width not in (40, 80, 160, 320, "80+80")
        or len(centers) != (2 if split else 1)
    ):
        return ()
    span = 80 if split else width
    edge = span // 2 - 10
    if any(type(c) is not int or not 100 + edge <= c <= 100000 - edge for c in centers):
        return ()
    offset = frequency - (centers[0] - edge)
    if not 0 <= offset < span or offset % 20:
        return ()
    if split and abs(centers[1] - centers[0]) <= 80:
        return ()
    return tuple(centers)


def channel_puncturing(frequency, width, center, bitmap):
    """Match the control channel to an enabled segment of a contiguous channel."""
    if (
        type(bitmap) is not int
        or width not in _PUNCTURES
        or bitmap not in _PUNCTURES[width]
        or not channel_centers(frequency, width, (center,))
    ):
        return None
    primary = int((frequency - center + width // 2 - 10) // 20)
    if bitmap & (1 << primary):
        return None
    return center, bitmap


def s1g_channel(frequency, width, center_khz, primary_2mhz):
    """Check that the reported control frequency selects a 1 MHz subchannel."""
    if (
        frequency is None
        or width not in (1, 2, 4, 8, 16)
        or type(center_khz) is not int
        or type(primary_2mhz) is not bool
        or (primary_2mhz and width == 1)
    ):
        return None
    half = width * 500
    start = center_khz - half
    offset = round(frequency * 1000) - start
    if (
        start < 100_000
        or center_khz + half > 1_000_000
        or not 0 <= offset < 2 * half
        or offset % 1000 != 500
    ):
        return None
    return S1gChannel(center_khz, primary_2mhz)


def _link_setting(index, fields):
    # A duplicate or malformed measurement invalidates only that field.
    info = {}
    for key, raw in fields:
        if key in _SETTING_FIELDS:
            info[key] = raw if key not in info else None
    power = _scalar(info, WIPHY_TX_POWER_LEVEL, _I32)
    frequency = _center(info, WIPHY_FREQ, WIPHY_FREQ_OFFSET)
    code = _scalar(info, CHANNEL_WIDTH, _U32)
    width = (
        CHANNEL_WIDTHS[code]
        if frequency and code is not None and code < len(CHANNEL_WIDTHS)
        else None
    )
    center = _center(info, CENTER_FREQ1, CENTER_FREQ1_OFFSET)
    centers = (center,)
    s1g = None
    if CENTER_FREQ2 in info:
        centers += (_scalar(info, CENTER_FREQ2, _U32),)
    elif center is not None and PUNCT_BITMAP not in info:
        # Legacy encoders omit the fractional center even when nonzero.
        # Require explicit offset or the newer S1G primary flag.
        primary = info.get(S1G_PRIMARY_2MHZ) == b""
        if CENTER_FREQ1_OFFSET in info or primary:
            s1g = s1g_channel(frequency, width, round(center * 1000), primary)
    return LinkSetting(
        index,
        power if valid_tx_level(power) else None,
        frequency,
        width,
        channel_puncturing(
            frequency, width, centers[0], _scalar(info, PUNCT_BITMAP, _U32)
        )
        if len(centers) == 1
        else None,
        channel_centers(frequency, width, centers),
        s1g,
    )


def _interface_settings(fields):
    nested = [raw for key, raw in fields if key == MLO_LINKS]
    if not nested:
        return (_link_setting(None, fields),)
    if len(fields) != 1:
        return ()
    settings = {}
    try:
        for slot, link in _attr_items(nested[0]):
            info = _unique_fields(link, (MLO_LINK_ID,))
            if not info:
                return ()
            index = _scalar(info, MLO_LINK_ID, _U8)
            if (
                index is None
                or index >= MAX_MLO_LINKS
                or index in settings
                or slot != index + 1
            ):
                return ()
            settings[index] = _link_setting(index, _attr_items(link))
    except OSError:
        # A malformed optional link list must not discard the interface.
        return ()
    return tuple(settings[i] for i in sorted(settings))


class _Interface(NamedTuple):
    index: int
    wdev: int | None
    ambiguous: bool
    settings: tuple[LinkSetting, ...]
    phy: int | None
    radio_mask: int | None
    tx_queue: dict[str, int] | None
    invalid_phy: bool


def _queue_fields(payload, names):
    """Retain invalid fields as unknown so later fragments cannot override conflicts."""
    fields = {}
    if payload is None:
        return dict.fromkeys(names.values())
    try:
        for key, raw in _attr_items(payload):
            if key in names:
                name = names[key]
                fields[name] = _decode_scalar(raw, _U32) if name not in fields else None
    except OSError:
        return dict.fromkeys(names.values())
    return fields


def _interface_queue(payload):
    fields = _queue_fields(payload, _TXQ_FIELDS)
    return {k: v for k, v in fields.items() if v is not None} or None


def _interface_inventory(messages, *, stations_only=False, offset=0, members=None):
    """Resolve selectors across all roles before applying the query limit."""
    devices = {}
    phys = {}
    stations = set()
    multi_link_stations = set()
    settings = {}
    radio_masks = {}
    queues = {}
    invalid_phys = set()
    ambiguous = set()
    claims = Counter()
    for message in messages:
        if len(message) < _GENL.size or message[0] != NEW_INTERFACE:
            raise OSError(errno.EPROTO, "Unexpected interface reply")
        indexes, identities, roles, radios = [], [], [], []
        multi_link = False
        masks = []
        queue = None
        fields = []
        for key, raw in _attr_items(memoryview(message)[_GENL.size :]):
            if key == IFINDEX:
                indexes.append(_decode_scalar(raw, _U32))
            elif key == WDEV:
                identities.append(_decode_scalar(raw, _U64))
            elif key == WIPHY:
                radios.append(_decode_scalar(raw, _U32))
            elif key == TXQ_STATS and not stations_only:
                queue = raw if queue is None else b""
            elif key == VIF_RADIO_MASK and not stations_only:
                masks.append(_decode_scalar(raw, _U32))
            elif key == IFTYPE:
                roles.append(_decode_scalar(raw, _U32))
            elif stations_only and key in _MLO_SCOPE:
                # Even an incomplete link list rules out treating the
                # associated peer as a single link. Keep cache reads separate.
                multi_link = True
            elif not stations_only and (key in _SETTING_FIELDS or key == MLO_LINKS):
                fields.append((key, raw))

        # A wireless device without a network interface can still claim
        # a WDEV. It cannot be queried by this reader.
        valid = {i for i in indexes if i is not None and 0 < i <= 0x7FFFFFFF}
        if len(indexes) != 1 or len(identities) > 1 or None in identities:
            ambiguous.update(valid)
        # A valid WDEV still selects the current readings. A contradictory
        # PHY must not compare as an omitted one on consecutive reads.
        if len(radios) > 1 or None in radios:
            invalid_phys.update(valid)
        if IFTYPE_STATION in roles:
            stations.update(valid)
            if multi_link:
                multi_link_stations.update(valid)
            if len(roles) != 1:
                ambiguous.update(valid)
        claims.update(i for i in identities if i is not None)
        for index in valid:
            if index in devices:
                ambiguous.add(index)
            devices[index] = identities[0] if identities else None
            phys[index] = radios[0] if len(radios) == 1 else None
            if phys[index] is not None and len(masks) == 1:
                radio_masks[index] = masks[0]
            if queue and len(indexes) == 1:
                queues[index] = _interface_queue(queue)
            if fields and len(indexes) == 1:
                settings[index] = _interface_settings(fields)

    ambiguous.update(
        index for index, identity in devices.items() if claims[identity] > 1
    )
    # Resolve continuity before the four-interface query window rotates.
    # An ambiguous or missing selector cannot establish an inventory match.
    candidates = stations if stations_only else devices.keys()
    if members is not None:
        members.update(
            (index, wdev, phys[index])
            for index, wdev in devices.items()
            if index in candidates
            and index not in ambiguous
            and index not in multi_link_stations
            and wdev is not None
            and phys[index] is not None
        )
    selected, following = interface_window(
        {i: phys[i] for i in sorted(candidates)}, ambiguous, offset
    )
    # These interfaces have a real place in the rotation. Only their
    # single-link metrics are ambiguous, so keep them visible to the panel.
    ambiguous.update(multi_link_stations)
    rows = [
        _Interface(
            i,
            devices[i],
            i in ambiguous,
            settings.get(i, ()),
            phys[i],
            radio_masks.get(i),
            queues.get(i),
            i in invalid_phys,
        )
        for i in selected
    ]
    return rows, len(candidates), following


def read_snapshot(*, dump=_kernel_dump, deadline=None, offset=0) -> CacheSnapshot:
    """Return cached readings and optional survey counters, without opening radios."""
    request = _requester(dump, TOTAL_TIMEOUT, deadline=deadline)
    family = _find_family(request)
    if family is None:
        return CacheSnapshot([], 0)
    snapshots = []
    members: set[InterfaceIdentity] = set()
    inventory, total, following = _interface_inventory(
        request(family, GET_INTERFACE), offset=offset, members=members
    )
    for device in inventory:
        index, wdev = device.index, device.wdev
        if device.ambiguous:
            snapshots.append(
                InterfaceSnapshot(index, None, None, survey_issue="unavailable")
            )
            continue
        try:
            records = _records(request(family, GET_SCAN, index, wdev=wdev), index, wdev)
        except OSError:
            records = None
        issue = None
        try:
            survey, radio, channel_group = _surveys(
                request(family, GET_SURVEY, index, wdev=wdev), index, wdev
            )
        except OSError as err:
            survey = radio = None
            channel_group = ()
            if isinstance(err, TimeoutError):
                issue = "timeout"
            elif err.errno == errno.EOPNOTSUPP:
                issue = "not_supported"
            elif err.errno in (errno.EACCES, errno.EPERM):
                issue = "denied"
            else:
                issue = "unavailable"
        snapshots.append(
            InterfaceSnapshot(
                index,
                records,
                survey,
                None if device.invalid_phy else wdev,
                issue,
                radio,
                device.settings,
                device.phy,
                device.radio_mask,
                device.tx_queue,
                channel_group,
            )
        )
    return CacheSnapshot(snapshots, total, following, frozenset(members))


def _frequency_fields(raw):
    """Keep ambiguous optional measurements from hiding channel restrictions."""
    info = {}
    ambiguous = set()
    restrictions = set()
    widths = set()
    for key, value in _attr_items(raw):
        if key in FREQ_WIDTHS_MHZ:
            if not value:
                widths.add(FREQ_WIDTHS_MHZ[key])
            continue
        if key in FREQ_RESTRICTIONS:
            # Empty NLA_FLAGs are idempotent. Ignore data-bearing extensions.
            if not value:
                restrictions.add(FREQ_RESTRICTIONS[key])
            continue
        if key in (
            FREQ_MAX_TX_POWER,
            FREQ_PSD,
            FREQ_DFS_STATE,
            FREQ_DFS_TIME,
            FREQ_DFS_CAC_TIME,
        ):
            if key in info:
                ambiguous.add(key)
        elif key in (FREQ_MHZ, FREQ_OFFSET, *FREQ_FLAGS):
            if key in info:
                raise OSError(errno.EPROTO, "Duplicate PHY frequency attribute")
        else:
            continue
        info[key] = value
    # Linux writes DBM_TO_MBM(int max_power) through nla_put_u32. Recover
    # the signed bit pattern, including negative ceilings. Bound bad data.
    limit = _scalar(info, FREQ_MAX_TX_POWER, _I32)
    if FREQ_MAX_TX_POWER in info and (limit is None or not -10000 <= limit <= 10000):
        ambiguous.add(FREQ_MAX_TX_POWER)
    # NL80211_FREQUENCY_ATTR_PSD is a separate signed byte in whole dBm.
    density = _scalar(info, FREQ_PSD, _S8)
    if FREQ_PSD in info and density is None:
        ambiguous.add(FREQ_PSD)
    state = _scalar(info, FREQ_DFS_STATE, _U32)
    if FREQ_DFS_STATE in info and (state is None or state >= len(DFS_STATES)):
        ambiguous.add(FREQ_DFS_STATE)
    # The timer and its state must come from the same frequency record.
    elapsed = _scalar(info, FREQ_DFS_TIME, _U32)
    if FREQ_DFS_TIME in info and (
        elapsed is None or state is None or FREQ_DFS_STATE in ambiguous
    ):
        ambiguous.add(FREQ_DFS_TIME)
    cac_ms = _scalar(info, FREQ_DFS_CAC_TIME, _U32)
    if FREQ_DFS_CAC_TIME in info and not cac_ms:
        ambiguous.add(FREQ_DFS_CAC_TIME)
    return info, {
        "dfs_state": None if FREQ_DFS_STATE in ambiguous else state,
        "dfs_state_invalid": FREQ_DFS_STATE in ambiguous,
        "dfs_elapsed_ms": None if FREQ_DFS_TIME in ambiguous else elapsed,
        "dfs_elapsed_invalid": FREQ_DFS_TIME in ambiguous,
        "cac_ms": None if FREQ_DFS_CAC_TIME in ambiguous else cac_ms,
        "cac_invalid": FREQ_DFS_CAC_TIME in ambiguous,
        "tx_limit_mbm": None if FREQ_MAX_TX_POWER in ambiguous else limit,
        "tx_limit_invalid": FREQ_MAX_TX_POWER in ambiguous,
        "psd_limit_dbm": None if FREQ_PSD in ambiguous else density,
        "psd_limit_invalid": FREQ_PSD in ambiguous,
        "restrictions": frozenset(restrictions),
        "widths_mhz": frozenset(widths),
    }


class AntennaCounts(NamedTuple):
    phy: int
    available_rx: int | None
    allowed_rx: int | None
    available_tx: int | None
    allowed_tx: int | None


class EdmgCapability(NamedTuple):
    """Band capabilities from GET_WIPHY, independent of operating channels."""

    phy: int
    channel_mask: int
    bw_config: int


class S1gCapability(NamedTuple):
    phy: int
    max_width_mhz: int
    short_gi_mhz: tuple[int, ...]
    rx: int | None
    tx: int | None
    twt_request: bool
    twt_respond: bool


class BandStreams(NamedTuple):
    mode: str
    rx: int | None
    tx: int | None


class BandModes(NamedTuple):
    phy: int
    band: int
    modes: tuple[str, ...]
    streams: tuple[BandStreams, ...] = ()


class SpatialStreams(NamedTuple):
    width: str
    rx: int | None
    tx: int | None


class RoleCapability(NamedTuple):
    phy: int
    band: int
    role: str
    modes: tuple[str, ...]
    he_streams: tuple[SpatialStreams, ...] = ()
    eht_streams: tuple[SpatialStreams, ...] = ()


class PhysicalRadio(NamedTuple):
    phy: int
    index: int
    ranges_khz: tuple[tuple[int, int], ...]
    antennas: int | None


def _physical_radios(phy, payload):
    """GET_WIPHY uses zero-based slots and repeats the range attribute."""
    rows = {}
    try:
        for slot, raw in _attr_items(payload):
            if slot >= 32 or slot in rows:
                return ()
            fields = _unique_fields(raw, (RADIO_INDEX,))
            if not fields or _scalar(fields, RADIO_INDEX, _U32) != slot:
                return ()
            masks = []
            ranges = set()
            for key, value in _attr_items(raw):
                if key == RADIO_ANTENNAS:
                    masks.append(_decode_scalar(value, _U32))
                elif key == RADIO_RANGE:
                    pair = _unique_fields(value, (RANGE_START, RANGE_END))
                    if not pair:
                        continue
                    low = _scalar(pair, RANGE_START, _U32)
                    high = _scalar(pair, RANGE_END, _U32)
                    if low is not None and high is not None and low < high:
                        ranges.add((low, high))
                        if len(ranges) > 16:
                            return ()
            mask = masks[0] if len(masks) == 1 else None
            rows[slot] = PhysicalRadio(
                phy, slot, tuple(sorted(ranges)), mask.bit_count() if mask else None
            )
    except OSError:
        # Keep the adapter's independent band and antenna data.
        return ()
    return tuple(rows[i] for i in sorted(rows))


class AdapterQueue(NamedTuple):
    phy: int
    backlog_packets: int | None = None
    backlog_bytes: int | None = None
    packet_limit: int | None = None
    memory_limit_bytes: int | None = None
    quantum_bytes: int | None = None
    flow_buckets: int | None = None


class InterfaceRoles(NamedTuple):
    phy: int
    roles: tuple[str, ...]
    software: tuple[str, ...] = ()


class PhyInventory(NamedTuple):
    channels: tuple[PhyChannel, ...] = ()
    antennas: tuple[AntennaCounts, ...] = ()
    edmg: tuple[EdmgCapability, ...] = ()
    roles: tuple[RoleCapability, ...] = ()
    band_modes: tuple[BandModes, ...] = ()
    physical_radios: tuple[PhysicalRadio, ...] = ()
    tx_queues: tuple[AdapterQueue, ...] = ()
    interface_roles: tuple[InterfaceRoles, ...] = ()
    s1g: tuple[S1gCapability, ...] = ()


def _role_mask(payload):
    """Rebuild the known bits of the kernel's interface mask from flag attributes."""
    if payload is None:
        return None
    mask = 0
    try:
        for kind, body in _attr_items(payload, keep_flags=True):
            if body or kind & ~KEY_MASK:
                return None
            if kind not in _INTERFACE_ROLES:
                continue
            bit = 1 << kind
            if mask & bit:
                return None
            mask |= bit
    except OSError:
        return None
    return mask


def _interface_roles(phy, masks):
    def names(mask):
        return tuple(
            name for key, name in _INTERFACE_ROLES.items() if mask & (1 << key)
        )

    supported = masks[SUPPORTED_IFTYPES]
    software = masks.get(SOFTWARE_IFTYPES) or 0
    return InterfaceRoles(
        phy, names(supported), () if software & ~supported else names(software)
    )


def _antenna_counts(phy, masks):
    def counts(available, allowed):
        # A zero availability mask is common for drivers without this API.
        if not available:
            return None, None
        if not allowed or allowed & ~available:
            return available.bit_count(), None
        return available.bit_count(), allowed.bit_count()

    rx = counts(masks.get(ANTENNA_AVAIL_RX), masks.get(ANTENNA_RX))
    tx = counts(masks.get(ANTENNA_AVAIL_TX), masks.get(ANTENNA_TX))
    return AntennaCounts(phy, *rx, *tx)


def _phy_fragment(message, radios, physical, queues):
    if len(message) < _GENL.size or message[0] != NEW_WIPHY:
        raise OSError(errno.EPROTO, "Unexpected PHY response")
    root = {}
    for key, value in _attr_items(memoryview(message)[_GENL.size :]):
        if key in (WIPHY, WIPHY_BANDS, GENERATION):
            if key in root:
                raise OSError(errno.EPROTO, "Ambiguous PHY fragment")
            root[key] = value
        elif key == WIPHY_RADIOS:
            root[key] = value if key not in root else b""
        elif key in _MASK_FIELDS or key in _ADAPTER_TXQ_LIMITS or key == TXQ_STATS:
            # Duplicate values within one message are ambiguous.
            root[key] = value if key not in root else None
    phy = _scalar(root, WIPHY, _U32)
    if phy is None:
        raise OSError(errno.EPROTO, "PHY inventory fragment lacks an identifier")
    generation = _scalar(root, GENERATION, _U32)
    if GENERATION in root and generation is None:
        raise OSError(errno.EPROTO, "Invalid PHY generation")
    masks = radios.setdefault(phy, {})
    if len(radios) > MAX_RADIOS:
        raise OSError(errno.E2BIG, "PHY radio limit exceeded")
    if WIPHY_RADIOS in root:
        rows = _physical_radios(phy, root[WIPHY_RADIOS])
        if physical.setdefault(phy, rows) != rows:
            physical[phy] = ()
    queue = {
        name: _scalar(root, key, _U32)
        for key, name in _ADAPTER_TXQ_LIMITS.items()
        if key in root
    }
    if TXQ_STATS in root:
        queue.update(_queue_fields(root[TXQ_STATS], _ADAPTER_TXQ_FIELDS))
    if queue:
        previous = queues.setdefault(phy, {})
        for name, value in queue.items():
            if previous.setdefault(name, value) != value:
                previous[name] = None
    for key in _MASK_FIELDS:
        if key in root:
            mask = (
                _role_mask(root[key])
                if key in _ROLE_FIELDS
                else _scalar(root, key, _U32)
            )
            # Conflicts stay unknown even if another fragment repeats a value.
            if masks.setdefault(key, mask) != mask:
                masks[key] = None
    return phy, root.get(WIPHY_BANDS, b""), generation


def _eht_mcs_size(he_phy, eht_phy, roles):
    """Match the kernel's variable EHT MCS/NSS payload length."""
    if he_phy & 0x02:  # 40 MHz in 2.4 GHz
        return 3
    blocks = (he_phy & 0x0C).bit_count() + bool(eht_phy & 0x02)
    if blocks:
        return 3 * blocks
    return 3 if IFTYPE_AP in roles or IFTYPE_P2P_GO in roles else 4


def _stream_limit(rate_map, slots=8):
    """Two bits per NSS, starting at one. Code 3 means unsupported."""
    limit = 0
    for index in range(slots):
        if (rate_map >> (2 * index)) & 3 != 3:
            if index != limit:
                return None  # A gap cannot be represented as a simple range.
            limit += 1
    return limit or None


# HT indexes 0–31 use equal modulation. Index 32 is a single stream;
# 33–76 use unequal modulation. The remaining three bits are reserved.
_HT_RX_MASKS = tuple(
    (0xFF << (8 * index)) | ((1 << end) - (1 << start))
    for index, (start, end) in enumerate(((32, 33), (33, 39), (39, 53), (53, 77)))
)


def _band_streams(mode, fields):
    if mode == "ht":
        raw = fields[BAND_HT_MCS]
        mask = int.from_bytes(raw[:10], "little")
        rx = max(
            (i for i, group in enumerate(_HT_RX_MASKS, 1) if mask & group), default=None
        )
        params = raw[12]
        tx = None
        if params & 1:  # Transmit set defined, either shared or explicitly different.
            tx = 1 + ((params >> 2) & 3) if params & 2 else rx
    else:
        # The intervening and trailing highest-rate words are not stream maps.
        rx, tx = map(_stream_limit, struct.unpack("<H2xH2x", fields[BAND_VHT_MCS]))
    return BandStreams(mode, rx, tx)


def _record_band_mode(reports, mode, sizes, fields):
    if not fields.keys() & sizes.keys():
        return
    if any(len(fields.get(key) or b"") != size for key, size in sizes.items()):
        reports[mode] = None
        return
    current = _band_streams(mode, fields)
    previous = reports.get(mode, current)
    if previous is not None:
        # Repeated valid reports can agree on the mode but disagree on a limit.
        reports[mode] = BandStreams(
            mode,
            current.rx if previous.rx == current.rx else None,
            current.tx if previous.tx == current.tx else None,
        )


def _band_modes(band_reports):
    for (phy, band), reports in sorted(band_reports.items()):
        entries = [reports[mode] for mode in BAND_MODE_FIELDS if reports.get(mode)]
        if entries:
            yield BandModes(
                phy,
                band,
                tuple(entry.mode for entry in entries),
                tuple(entry for entry in entries if entry.rx or entry.tx),
            )


def _he_streams(band, widths, raw):
    """GET_WIPHY has fixed little-endian pairs even for unadvertised widths."""
    base = (
        ("40" if widths & 2 else "20") if band == 0 else ("80" if widths & 4 else "20")
    )
    options = [(base, 0)]
    if band != 0:
        if widths & 8:
            options.append(("160", 4))
        if widths & 16:
            options.append(("80+80", 8))
    limits = []
    for width, offset in options:
        rx, tx = map(_stream_limit, struct.unpack_from("<HH", raw, offset))
        if rx or tx:
            limits.append(SpatialStreams(width, rx, tx))
    return tuple(limits)


def _eht_streams(band, he_phy, eht_phy, raw):
    """Decode the fixed width slots in Linux's length-checked EHT report."""
    # A 20 MHz station has four rate groups. APs use three even at 20 MHz.
    if he_phy & 2:
        if band != 0:
            return ()
        widths = ("40",)
    elif he_phy & 4:
        if band == 0:
            return ()
        widths = ("80", "160", "320")
    elif he_phy & 8 or eht_phy & 2:
        # Without the base slot a shortened report is ambiguous.
        return ()
    else:
        widths = ("20",)

    limits = []
    for index, width in enumerate(widths):
        if width == "160" and not he_phy & 8:
            break
        if width == "320" and (band != 3 or not eht_phy & 2):
            break
        group = raw if len(widths) == 1 else raw[3 * index : 3 * index + 3]
        rx = max(value & 0x0F for value in group)
        tx = max(value >> 4 for value in group)
        # A bad nibble only affects its own direction and width.
        rx = rx if 1 <= rx <= 8 else None
        tx = tx if 1 <= tx <= 8 else None
        if rx or tx:
            limits.append(SpatialStreams(width, rx, tx))
    return tuple(limits)


def _role_modes(phy, band, raw):
    """Decode a single band report. No addresses, vendor data or raw IEs leave it."""
    result = {}
    for _, entry in _attr_items(raw):
        fields = {}
        for key, value in _attr_items(entry):
            if key in (
                IFTYPE_LIST,
                HE_MAC,
                HE_PHY,
                HE_MCS,
                EHT_MAC,
                EHT_PHY,
                EHT_MCS,
                UHR_MAC,
                UHR_PHY,
            ):
                fields[key] = value if key not in fields else b""
        roles = set()
        for role, flag in _attr_items(fields.get(IFTYPE_LIST, b"")):
            if flag or role in roles:
                return ()
            if role in WIFI_ROLES:
                roles.add(role)
        if not roles:
            continue
        modes = []
        streams = ()
        eht_streams = ()
        if (
            len(fields.get(HE_MAC, b"")) == 6
            and len(fields.get(HE_PHY, b"")) == 11
            and len(fields.get(HE_MCS, b"")) == 12
        ):
            modes.append("he")
            streams = _he_streams(band, fields[HE_PHY][0], fields[HE_MCS])
            if (
                len(fields.get(EHT_MAC, b"")) == 2
                and len(fields.get(EHT_PHY, b"")) == 9
                and len(fields.get(EHT_MCS, b""))
                == _eht_mcs_size(fields[HE_PHY][0], fields[EHT_PHY][0], roles)
            ):
                modes.append("eht")
                eht_streams = _eht_streams(
                    band, fields[HE_PHY][0], fields[EHT_PHY][0], fields[EHT_MCS]
                )
        if len(fields.get(UHR_MAC, b"")) == 6 and len(fields.get(UHR_PHY, b"")) == 5:
            modes.append("uhr")
        for role in roles:
            # One role may occur in only one entry of a band report.
            result[role] = (
                RoleCapability(
                    phy, band, WIFI_ROLES[role], tuple(modes), streams, eht_streams
                )
                if modes and role not in result
                else None
            )
    return tuple(result[i] for i in sorted(result) if result[i])


def _s1g_capability(phy, fields):
    cap = fields.get(BAND_S1G_CAP)
    rates = fields.get(BAND_S1G_MCS)
    if not cap or len(cap) != 10 or not rates or len(rates) != 5:
        return None
    # Each four-stream map occupies eight bits. A nine-bit rate separates them.
    word = int.from_bytes(rates, "little")
    return S1gCapability(
        phy,
        2 << (cap[0] >> 6),
        tuple(w for w in (1, 2, 4, 8, 16) if cap[0] & (w << 1)),
        _stream_limit(word & 0xFF, 4),
        _stream_limit((word >> 17) & 0xFF, 4),
        bool(cap[8] & 0x20),
        bool(cap[8] & 0x40),
    )


@dataclass(slots=True)
class _BandReports:
    """Optional data for one dump. No partial pairs survive between fragments."""

    edmg: dict[int, EdmgCapability | None] = field(default_factory=dict)
    s1g: dict[int, S1gCapability | None] = field(default_factory=dict)
    roles: dict[tuple[int, int], tuple[RoleCapability, ...]] = field(
        default_factory=dict
    )
    modes: dict[tuple[int, int], dict[str, BandStreams | None]] = field(
        default_factory=dict
    )


def _band_frequencies(phy, band, attrs, metadata):
    """Stream all frequency lists and collect optional band data independently."""
    fields = {}
    for key, raw in _attr_items(attrs):
        if key == BAND_FREQS:
            yield from _attr_items(raw)
        elif key == BAND_IFTYPE_DATA and band in (0, 1, 3):
            try:
                modes = _role_modes(phy, band, raw)
            except OSError:
                # A malformed optional report must not erase the frequency list.
                modes = ()
            if metadata.roles.setdefault((phy, band), modes) != modes:
                metadata.roles[phy, band] = ()
        elif band in (0, 1) and key in (
            BAND_HT_MCS,
            BAND_HT_CAP,
            BAND_VHT_MCS,
            BAND_VHT_CAP,
        ):
            fields[key] = raw if key not in fields else None
        elif band == BAND_60GHZ and key in (BAND_EDMG_CHANNELS, BAND_EDMG_BW_CONFIG):
            fields[key] = raw if key not in fields else None
        elif band == BAND_S1GHZ and key in (BAND_S1G_MCS, BAND_S1G_CAP):
            fields[key] = raw if key not in fields else None
    if fields and band in (0, 1):
        # A missing mode in another fragment is fine. Never combine partial
        # pairs, or recover a malformed report from a later duplicate.
        reports = metadata.modes.setdefault((phy, band), {})
        for mode, sizes in BAND_MODE_FIELDS.items():
            _record_band_mode(reports, mode, sizes, fields)
    elif fields and band == BAND_S1GHZ:
        cap = _s1g_capability(phy, fields)
        if metadata.s1g.setdefault(phy, cap) != cap:
            metadata.s1g[phy] = None
    elif fields:
        # The kernel emits the pair together. Never splice unrelated fragments.
        mask = _scalar(fields, BAND_EDMG_CHANNELS, _U8)
        config = _scalar(fields, BAND_EDMG_BW_CONFIG, _U8)
        value = None
        if (
            mask is not None
            and 1 <= mask <= 0x3F
            and config is not None
            and 4 <= config <= 15
        ):
            value = EdmgCapability(phy, mask, config)
        if metadata.edmg.setdefault(phy, value) != value:
            metadata.edmg[phy] = None


def _phy_inventory(messages):
    """Merge fragments of split dumps without interpreting vendor attributes."""
    channels = {}
    groups = set()
    radios = {}
    physical = {}
    queues = {}
    metadata = _BandReports()
    # The kernel tags every split fragment with the global radio list
    # generation. Accept untagged sources only if the whole dump is untagged.
    generation = None
    for index, message in enumerate(messages):
        phy, band_data, current = _phy_fragment(message, radios, physical, queues)
        if index and current != generation:
            raise OSError(errno.EAGAIN, "Radio list changed during PHY inventory")
        generation = current
        for band, attrs in _attr_items(band_data):
            for _, raw in _band_frequencies(phy, band, attrs, metadata):
                info, readings = _frequency_fields(raw)
                mhz = _scalar(info, FREQ_MHZ, _U32)
                offset = _scalar(info, FREQ_OFFSET, _U32) if FREQ_OFFSET in info else 0
                if (
                    mhz is None
                    or offset is None
                    or not 0 <= offset < 1000
                    or any(info.get(flag) for flag in FREQ_FLAGS)
                ):
                    raise OSError(errno.EPROTO, "Malformed PHY frequency data")
                khz = mhz * 1000 + offset
                if not 100_000 <= khz <= 100_000_000:
                    raise OSError(errno.EPROTO, "Out-of-range PHY frequency")
                groups.add((phy, band))
                key = (phy, band, khz)
                channel = PhyChannel(
                    *key,
                    FREQ_DISABLED in info,
                    FREQ_NO_IR in info,
                    FREQ_RADAR in info,
                    **readings,
                )
                channels[key] = (
                    channels[key].merge(channel) if key in channels else channel
                )
                if len(groups) > MAX_PHY_BANDS or len(channels) > MAX_PHY_CHANNELS:
                    raise OSError(errno.E2BIG, "PHY inventory limit exceeded")
    antennas = tuple(
        _antenna_counts(phy, masks)
        for phy, masks in sorted(radios.items())
        if masks.get(ANTENNA_AVAIL_RX) or masks.get(ANTENNA_AVAIL_TX)
    )
    units = tuple(row for _, rows in sorted(physical.items()) for row in rows)
    if (
        len(units) > MAX_RADIOS
        or sum(len(row.ranges_khz) for row in units) > MAX_RADIO_RANGES
    ):
        units = ()
    return PhyInventory(
        tuple(channels[key] for key in sorted(channels)),
        antennas,
        tuple(value for _, value in sorted(metadata.edmg.items()) if value is not None),
        tuple(
            entry for _, entries in sorted(metadata.roles.items()) for entry in entries
        ),
        tuple(_band_modes(metadata.modes)),
        units,
        tuple(
            AdapterQueue(phy, **fields)
            for phy, fields in sorted(queues.items())
            if any(value is not None for value in fields.values())
        ),
        interface_roles=tuple(
            _interface_roles(phy, masks)
            for phy, masks in sorted(radios.items())
            if masks.get(SUPPORTED_IFTYPES)
        ),
        s1g=tuple(
            value for _, value in sorted(metadata.s1g.items()) if value is not None
        ),
    )


def read_phy_inventory(*, dump=_kernel_dump, deadline=None) -> PhyInventory:
    """Collect driver metadata from one split dump."""
    request = _requester(dump, 2 * DUMP_TIMEOUT, deadline=deadline)
    family = _find_family(request)
    return (
        PhyInventory() if family is None else _phy_inventory(request(family, GET_WIPHY))
    )


def read_phy_channels(*, dump=_kernel_dump):
    """Return driver-reported channel centers, not actual activity or RF power."""
    return read_phy_inventory(dump=dump).channels


def _cached_ap_signal(raw):
    """Read only age and levels. Never keep the BSS payload or its identifiers."""
    info = _unique_fields(
        raw, (BSS_SEEN_MS_AGO, BSS_SIGNAL_MBM, BSS_SIGNAL_UNSPEC, BSS_CHAIN_SIGNAL)
    )
    if info is None:
        return None
    age = _scalar(info, BSS_SEEN_MS_AGO, _U32)
    if age is None or age > WIFI_AGE_MS:
        return None
    power = _scalar(info, BSS_SIGNAL_MBM, _I32)
    score = _scalar(info, BSS_SIGNAL_UNSPEC, _U8)
    # mac80211 can supply zero for missing signal. Never convert a driver
    # score to dBm or choose between two competing unit declarations.
    if BSS_SIGNAL_UNSPEC in info or power is None or not -12700 <= power < 0:
        power = None
    if BSS_SIGNAL_MBM in info or score is None or score > 100:
        score = None
    chains = _chain_levels(info.get(BSS_CHAIN_SIGNAL))
    if power is None and score is None and not chains:
        return None
    return CachedApSignal(age, power, score, tuple(sorted(chains.items())))


def _associated_bss(messages, index, wdev):
    associated = set()
    signal = None
    for message in messages:
        attrs = _reply(message, NEW_SCAN_RESULTS, (IFINDEX, WDEV, BSS))
        cache_wdev = _scalar(attrs, WDEV, _U64)
        if _scalar(attrs, IFINDEX, _U32) != index or (
            wdev is not None and cache_wdev != wdev
        ):
            raise OSError(errno.EPROTO, "Scan cache belongs to another interface")
        info = _unique_fields(
            attrs.get(BSS, b""),
            (
                BSS_STATUS,
                BSS_BSSID,
                BSS_FREQUENCY,
                BSS_FREQUENCY_OFFSET,
                BSS_MLO_LINK_ID,
                BSS_MLD_ADDR,
            ),
        )
        if info is None:
            raise OSError(errno.EPROTO, "Ambiguous cached association")
        if _scalar(info, BSS_STATUS, _U32) != BSS_ASSOCIATED:
            continue
        if BSS_MLO_LINK_ID in info or BSS_MLD_ADDR in info:
            # An MLD can aggregate station counters over other frequencies.
            return None, None
        peer = bytes(info.get(BSS_BSSID, b""))
        mhz = _scalar(info, BSS_FREQUENCY, _U32)
        offset = (
            _scalar(info, BSS_FREQUENCY_OFFSET, _U32)
            if BSS_FREQUENCY_OFFSET in info
            else 0
        )
        if (
            not _unicast_mac(peer)
            or mhz is None
            or offset is None
            or not 0 <= offset < 1000
        ):
            raise OSError(errno.EPROTO, "Invalid cached association")
        khz = mhz * 1000 + offset
        if not 100_000 <= khz <= 100_000_000:
            raise OSError(errno.EPROTO, "Invalid association frequency")
        # Even identical duplicate rows cannot establish which sample to use.
        signal = None if associated else _cached_ap_signal(attrs[BSS])
        associated.add((peer, khz))
    return associated, signal


def _chain_levels(payload):
    """Linux emits one signed byte per set bit, using the bit index as key."""
    if not payload or len(payload) > MAX_CHAINS * _align4(_NLA.size + _S8.size):
        return {}
    levels = {}
    try:
        for index, value in _attr_items(payload):
            if index >= MAX_CHAINS or index in levels or len(value) != _S8.size:
                return {}
            levels[index] = _S8.unpack(value)[0]
    except OSError:
        # A malformed optional group must not hide independent counters.
        return {}
    return levels


_OPTIONAL_STATION_SCALARS = {
    # Duration at this check only. Never use as an association identifier.
    STA_CONNECTED_TIME: ("connected_s", _U32),
    STA_EXPECTED_THROUGHPUT: ("expected_kbps", _U32),
    STA_AIRTIME_WEIGHT: ("airtime_weight", _U16),
    STA_RX_BYTES64: ("rx_bytes", _U64),
    STA_TX_BYTES64: ("tx_bytes", _U64),
    STA_RX_BYTES: ("rx_bytes32", _U32),
    STA_TX_BYTES: ("tx_bytes32", _U32),
    STA_RX_PACKETS: ("rx_packets", _U32),
    STA_TX_PACKETS: ("tx_packets", _U32),
    STA_RX_DURATION: ("rx_duration_us", _U64),
    STA_TX_DURATION: ("tx_duration_us", _U64),
    STA_BEACON_RX: ("rx_beacon", _U64),
    STA_BEACON_LOSS: ("beacon_loss_count", _U32),
    STA_RX_DROP_MISC: ("rx_dropped_misc", _U64),
    STA_RX_MPDUS: ("rx_mpdus", _U32),
    STA_FCS_ERROR_COUNT: ("fcs_errors", _U32),
}


# nl80211_rate_info. Only explicit width flags are readings. Missing flags
# can also mean a resource unit, so there is no default width here.
_RATE_WIDTHS = {
    3: 40,
    8: 80,
    10: 160,
    11: 10,
    12: 5,
    18: 320,
    25: 1,
    26: 2,
    27: 4,
    28: 8,
    29: 16,
}
RATE_WIDTHS = frozenset(_RATE_WIDTHS.values())
# MCS attribute -> (modulation family, spatial stream attribute).
_RATE_MODES = {
    2: ("ht", None),
    6: ("vht", 7),
    13: ("he", 14),
    19: ("eht", 20),
    23: ("s1g", 24),
    30: ("uhr", 20),
}
_RATE_NSS = frozenset(key for _, key in _RATE_MODES.values() if key is not None)
_BITRATE16, _BITRATE32 = 1, 5
_SHORT_GI, _HE_GI, _EHT_GI = 4, 15, 21
_HE_RU, _EHT_RU = 17, 22
_GUARDS = {_SHORT_GI, _HE_GI, _EHT_GI}
_RESOURCE_UNITS = {_HE_RU, _EHT_RU}
# Reserved 80+80 flag and explicit HE/EHT resource units.
_OTHER_WIDTH_FIELDS = {9} | _RESOURCE_UNITS
# nl80211_he_ru_alloc and nl80211_eht_ru_alloc are different enumerations.
_HE_TONES = ((26,), (52,), (106,), (242,), (484,), (996,), (996, 996))
_EHT_TONES = (
    (26,),
    (52,),
    (52, 26),
    (106,),
    (106, 26),
    (242,),
    (484,),
    (484, 242),
    (996,),
    (996, 484),
    (996, 484, 242),
    (996, 996),
    (996, 996, 484),
    (996, 996, 996),
    (996, 996, 996, 484),
    (996, 996, 996, 996),
)
_GUARD_NS = (800, 1600, 3200)
_SHORT_MODES = {"ht", "vht", "s1g"}
_RU_MODES = {"he": _HE_TONES, "eht": _EHT_TONES, "uhr": _EHT_TONES}

_RATE_FIELDS = (
    {_BITRATE16, _BITRATE32}
    | _OTHER_WIDTH_FIELDS
    | _GUARDS
    | _RATE_WIDTHS.keys()
    | _RATE_MODES.keys()
    | _RATE_NSS
)
# Match cfg80211_calculate_bitrate, including extended VHT and HE indices.
_RATE_INDICES = {
    "ht": range(32),
    "vht": range(12),
    "he": range(14),
    "eht": range(16),
    "s1g": range(11),
    "uhr": (*range(16), 17, 19, 20, 23),
}


_MODE_WIDTHS = {
    "ht": (40,),
    "vht": (40, 80, 160),
    "he": (40, 80, 160),
    "eht": (40, 80, 160, 320),
    "uhr": (40, 80, 160, 320),
    "s1g": (1, 2, 4, 8, 16),
}


def valid_rate_mode(mode, mcs, streams, width, *, coding_only=False):
    """Check optional coding details without inferring an antenna count."""
    return (
        isinstance(mode, str)
        and type(mcs) is int
        and (
            mcs in _RATE_INDICES.get(mode, ())
            # cfg80211 has no numeric conversion for HT indices 32–76.
            or (coding_only and mode == "ht" and 32 <= mcs <= 76)
        )
        and not (mode == "ht" and mcs == 32 and width != 40)
        and (width is None or width in _MODE_WIDTHS[mode])
        and not (mode == "s1g" and mcs == 10 and width not in (None, 1))
        and not (mode in ("eht", "uhr") and mcs == 14 and width == 40)
        and (
            streams is None
            or (
                mode != "ht"
                and type(streams) is int
                and 1 <= streams <= (4 if mode == "s1g" else 8)
            )
        )
    )


def valid_guard(mode, guard_ns):
    return mode in _RU_MODES and type(guard_ns) is int and guard_ns in _GUARD_NS


def valid_short_gi(mode, flag):
    return mode in _SHORT_MODES and flag is True


def valid_tones(mode, mcs, tones):
    """Accept exact UAPI groups. EHT MCS 14 uses only 996, 2x996 or 4x996."""
    return tones in _RU_MODES.get(mode, ()) and (
        mcs != 14 or (len(tones) in (1, 2, 4) and all(t == 996 for t in tones))
    )


def _station_modulation(info, mode, mcs):
    """Decode explicit options independently. Never infer a normal guard."""
    guard = short = tones = None
    guard_fields = info.keys() & _GUARDS
    if mode in _SHORT_MODES:
        if guard_fields == {_SHORT_GI} and info[_SHORT_GI] == b"":
            short = True
    else:
        gi_key, ru_key = (_HE_GI, _HE_RU) if mode == "he" else (_EHT_GI, _EHT_RU)
        if guard_fields == {gi_key}:
            index = _scalar(info, gi_key, _U8)
            if index is not None and index < len(_GUARD_NS):
                guard = _GUARD_NS[index]
        if info.keys() & _OTHER_WIDTH_FIELDS == {ru_key} and info.keys().isdisjoint(
            _RATE_WIDTHS
        ):
            index = _scalar(info, ru_key, _U8)
            allocations = _RU_MODES[mode]
            if (
                index is not None
                and index < len(allocations)
                and valid_tones(mode, mcs, allocations[index])
            ):
                tones = allocations[index]
    if guard is None and short is None and tones is None:
        return None
    return StationModulation(guard, short, tones)


def _station_rate(payload):
    """Read the kernel's rate in 100 kbit/s units. Never calculate one from MCS."""
    if not payload or len(payload) > 512:
        return None
    try:
        info = {}
        for key, raw in _attr_items(payload):
            if key not in _RATE_FIELDS:
                continue
            if key in info:
                # A duplicate option should not erase a valid bitrate. Keep
                # its key so a conflicting width or guard remains ambiguous.
                if key not in _GUARDS and key not in _RESOURCE_UNITS:
                    return None
                raw = None
            info[key] = raw
    except OSError:
        return None
    if not info:
        return None
    # Kernels can publish both sizes, but the values must agree.
    legacy = _scalar(info, _BITRATE16, _U16)
    rate = _scalar(info, _BITRATE32, _U32) if _BITRATE32 in info else legacy
    coding_only = _BITRATE16 not in info and _BITRATE32 not in info
    if not coding_only and (not rate or (_BITRATE16 in info and legacy != rate)):
        return None
    widths = info.keys() & _RATE_WIDTHS.keys()
    width = None
    if len(widths) == 1 and info.keys().isdisjoint(_OTHER_WIDTH_FIELDS):
        key = widths.pop()
        if not info[key]:
            width = _RATE_WIDTHS[key]
    modes = info.keys() & _RATE_MODES.keys()
    if len(modes) == 1:
        key = modes.pop()
        mode, nss_key = _RATE_MODES[key]
        mcs = _scalar(info, key, _U8)
        streams = _scalar(info, nss_key, _U8)
        if (
            (info.keys() & _RATE_NSS) <= {nss_key}
            and (nss_key not in info or streams is not None)
            and valid_rate_mode(mode, mcs, streams, width, coding_only=coding_only)
        ):
            return StationRate(
                rate, width, mode, mcs, streams, _station_modulation(info, mode, mcs)
            )
    return None if coding_only else StationRate(rate, width)


_STATION_RATES = {STA_TX_BITRATE: "tx_rate", STA_RX_BITRATE: "rx_rate"}


_BEACON_FIELDS = {
    STA_BSS_BEACON_INTERVAL: ("beacon_interval_tu", _U16),
    STA_BSS_DTIM_PERIOD: ("dtim_period", _U8),
}


def _bss_parameters(payload):
    """Keep unambiguous settings. Drivers can report only a subset of flags."""
    result = {}
    flags = set()
    seen = set()
    try:
        for key, raw in _attr_items(payload):
            if key in BSS_FLAGS:
                if key in seen or raw:
                    flags.discard(key)
                else:
                    flags.add(key)
                seen.add(key)
                continue
            if key not in _BEACON_FIELDS:
                continue
            name, layout = _BEACON_FIELDS[key]
            if key in seen:
                result.pop(name, None)
                continue
            seen.add(key)
            if value := _decode_scalar(raw, layout):
                result[name] = value
    except OSError:
        # A broken nested attribute invalidates the whole BSS group.
        return {}
    if flags:
        result["bss_flags"] = tuple(BSS_FLAGS[key] for key in sorted(flags))
    return result


def _tid_stats(payload):
    """Decode the one-based nl80211 nests without retaining queue data."""
    if len(payload) > (NUM_TIDS + 1) * (4 + _MAX_TID_BYTES):
        return ()
    rows = {}
    seen = set()
    try:
        for slot, group in _attr_items(payload, keep_flags=True):
            tid = (slot & KEY_MASK) - 1
            if not 0 <= tid <= NUM_TIDS:
                continue
            if tid in seen:
                rows.pop(tid, None)
                continue
            seen.add(tid)
            if slot & NLA_F_NET_BYTEORDER or len(group) > _MAX_TID_BYTES:
                continue
            counts = {}
            try:
                # Both nest levels may omit NLA_F_NESTED on older kernels.
                # The counters themselves are always unflagged native u64s.
                for kind, raw in _attr_items(group, keep_flags=True):
                    key = kind & KEY_MASK
                    if name := TID_COUNTERS.get(key):
                        counts[name] = (
                            None
                            if kind != key or name in counts
                            else _decode_scalar(raw, _U64)
                        )
            except OSError:
                continue
            valid = {
                name: value
                for name, value in counts.items()
                if value is not None and value <= MAX_SAFE_COUNTER
            }
            if valid:
                rows[tid] = TidStats(tid, **valid)
    except OSError:
        return ()
    return tuple(rows[tid] for tid in sorted(rows))


def _station_optional(payload):
    """Decode optional station fields once, isolating duplicate and malformed values."""
    metrics = {}
    seen = set()
    bss = tids = None
    for kind, raw in _attr_items(payload, keep_flags=True):
        key = kind & KEY_MASK
        if key == STA_TID_STATS:
            tids = None if key in seen or kind & NLA_F_NET_BYTEORDER else raw
            seen.add(key)
            continue
        if key == STA_BSS_PARAM:
            bss = None if key in seen else raw
            seen.add(key)
            continue
        if key in _STATION_RATES:
            name = _STATION_RATES[key]
            layout = None
        elif key in _OPTIONAL_STATION_SCALARS:
            name, layout = _OPTIONAL_STATION_SCALARS[key]
        else:
            continue
        if key in seen:
            metrics.pop(name, None)
            continue
        seen.add(key)
        if layout is None:
            if (rate := _station_rate(raw)) is not None:
                metrics[name] = rate
        else:
            value = _decode_scalar(raw, layout)
            if value is not None and value <= MAX_SAFE_COUNTER:
                metrics[name] = value
    if tids and (rows := _tid_stats(tids)):
        metrics["tid_stats"] = rows
    if bss:
        metrics.update(_bss_parameters(bss))
    # Zero means no estimate in mac80211 and is not a scheduling weight.
    for name in ("expected_kbps", "airtime_weight"):
        if metrics.get(name) == 0:
            del metrics[name]
    # nl80211 also emits the low word for older readers. Never fall back
    # to that word when a full counter is malformed or too large for JSON.
    for wide, narrow in (
        (STA_RX_BYTES64, STA_RX_BYTES),
        (STA_TX_BYTES64, STA_TX_BYTES),
    ):
        if wide not in seen:
            continue
        name = _OPTIONAL_STATION_SCALARS[wide][0]
        low = metrics.pop(_OPTIONAL_STATION_SCALARS[narrow][0], None)
        if narrow in seen and name in metrics and low != (metrics[name] & 0xFFFFFFFF):
            del metrics[name]
    return metrics


def _station_link(messages, device, peer, frequency_khz):
    index, wdev, phy = device.index, device.wdev, device.phy
    if len(messages) != 1:
        raise OSError(errno.EPROTO, "Expected one station reply")
    msg = messages[0]
    if len(msg) < _GENL.size or msg[0] != NEW_STATION:
        raise OSError(errno.EPROTO, "Unexpected station response")
    attrs = _unique_fields(
        memoryview(msg)[_GENL.size :], (IFINDEX, MAC, STA_INFO, WDEV, *_MLO_SCOPE)
    )
    if (
        attrs is None
        or _scalar(attrs, IFINDEX, _U32) != index
        or (WDEV in attrs and _device_id(attrs) != wdev)
        or attrs.get(MAC) != peer
        or STA_INFO not in attrs
    ):
        raise OSError(errno.EPROTO, "Station response does not match the queried peer")
    if any(key in attrs for key in _MLO_SCOPE):
        return StationLink(index, "ambiguous")
    info = _unique_fields(
        attrs[STA_INFO],
        (
            STA_SIGNAL,
            STA_SIGNAL_AVG,
            STA_TX_RETRIES,
            STA_TX_FAILED,
            STA_ASSOC_AT_BOOT,
            STA_CHAIN_SIGNAL,
            STA_CHAIN_SIGNAL_AVG,
            STA_INACTIVE_TIME,
            STA_BEACON_SIGNAL_AVG,
            STA_ACK_SIGNAL,
            STA_ACK_SIGNAL_AVG,
        ),
    )
    if info is None:
        raise OSError(errno.EPROTO, "Ambiguous station metrics")
    last = _chain_levels(info.get(STA_CHAIN_SIGNAL))
    average = _chain_levels(info.get(STA_CHAIN_SIGNAL_AVG))
    chains = tuple(
        ChainSignal(i, last.get(i), average.get(i))
        for i in sorted(last.keys() | average.keys())
    )
    # Signal bytes use signed dBm even when encoded with nla_put_u8.
    # Inactivity measures either direction, never the age of a signal.
    metrics = {
        "signal_dbm": _scalar(info, STA_SIGNAL, _S8),
        "signal_avg_dbm": _scalar(info, STA_SIGNAL_AVG, _S8),
        "tx_retries": _scalar(info, STA_TX_RETRIES, _U32),
        "tx_failed": _scalar(info, STA_TX_FAILED, _U32),
        "inactive_ms": _scalar(info, STA_INACTIVE_TIME, _U32),
        "beacon_avg_dbm": _scalar(info, STA_BEACON_SIGNAL_AVG, _S8),
        "ack_dbm": _scalar(info, STA_ACK_SIGNAL, _S8),
        "ack_avg_dbm": _scalar(info, STA_ACK_SIGNAL_AVG, _S8),
        **_station_optional(attrs[STA_INFO]),
    }
    started = _scalar(info, STA_ASSOC_AT_BOOT, _U64)
    association = None
    if wdev is not None and started and not device.invalid_phy:
        # Compare consecutive reads without keeping the raw peer or boot time.
        association = blake2s(
            _U64.pack(wdev)
            + peer
            + _U64.pack(started)
            + (_U32.pack(phy) if phy is not None else b""),
            key=_ASSOCIATION_KEY,
            digest_size=16,
        ).digest()
    return StationLink(
        index,
        "reported"
        if chains or any(m is not None for m in metrics.values())
        else "no_metrics",
        frequency_khz,
        association=association,
        chains=chains,
        **metrics,
    )


@dataclass(frozen=True, slots=True)
class StationSnapshot:
    links: tuple[StationLink, ...]
    total: int
    next_offset: int = 0
    members: frozenset[InterfaceIdentity] = field(default_factory=frozenset, repr=False)


def read_station_links(*, dump=_kernel_dump, deadline=None) -> tuple[StationLink, ...]:
    """Return the first window for callers making a single check."""
    return read_station_snapshot(dump=dump, deadline=deadline).links


def _read_managed_link(request, family, device):
    """Check one managed interface within the shared snapshot deadline."""
    index, wdev = device.index, device.wdev

    def cache():
        messages = request(family, GET_SCAN, index, wdev=wdev)
        return _associated_bss(messages, index, wdev)

    peers, initial = cache()
    if peers is None or len(peers) > 1:
        return StationLink(index, "ambiguous")
    if not peers:
        return StationLink(index, "no_association")
    ((peer, frequency_khz),) = peers
    try:
        response = request(family, GET_STATION, index, peer=peer)
    except OSError as err:
        # A driver can publish BSS levels without implementing get_station.
        # Only recheck a usable entry on a known wireless device. Never retry
        # the station request or establish a counter baseline from cache data.
        if err.errno != errno.EOPNOTSUPP or wdev is None or initial is None:
            raise
        link = StationLink(index, "unavailable")
    else:
        link = _station_link(response, device, peer, frequency_khz)
        if link.state == "ambiguous":
            # A matching cache entry cannot make aggregate counters or the
            # cached signal a reading from one known link.
            return link

    after, signal = cache()
    if after != peers:
        raise OSError(errno.EAGAIN, "Association changed during station read")
    if signal is None:
        return link
    return replace(link, state="reported", cached_ap=signal)


def read_station_snapshot(
    *, dump=_kernel_dump, deadline=None, offset=0
) -> StationSnapshot:
    """Query only the single cached associated AP of managed interfaces."""
    request = _requester(dump, TOTAL_TIMEOUT, deadline=deadline)
    family = _find_family(request)
    if family is None:
        return StationSnapshot((), 0)
    links = []
    members: set[InterfaceIdentity] = set()
    inventory, total, following = _interface_inventory(
        request(family, GET_INTERFACE),
        stations_only=True,
        offset=offset,
        members=members,
    )
    for device in inventory:
        if device.ambiguous:
            links.append(StationLink(device.index, "ambiguous"))
            continue
        try:
            link = _read_managed_link(request, family, device)
        except OSError:
            link = StationLink(device.index, "unavailable")
        links.append(link)
    return StationSnapshot(tuple(links), total, following, frozenset(members))
