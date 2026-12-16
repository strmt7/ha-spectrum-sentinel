"""Read Linux Wi-Fi caches and PHY metadata with allowlisted Netlink dumps."""

import errno
import os
import socket
import struct
import time
from dataclasses import dataclass

# Linux UAPI: include/uapi/linux/{netlink,genetlink,nl80211}.h.
NETLINK_GENERIC = 16
GENL_ID_CTRL = 16
CTRL_GET_FAMILY = 3
CTRL_NEW_FAMILY = 1
GET_WIPHY, NEW_WIPHY = 1, 3
GET_INTERFACE, NEW_INTERFACE = 5, 7
GET_SCAN, NEW_SCAN_RESULTS = 32, 34
GET_SURVEY, NEW_SURVEY_RESULTS = 50, 51
IFINDEX, BSS, SURVEY_INFO = 3, 47, 84
WIPHY, WIPHY_BANDS, SPLIT_WIPHY_DUMP = 1, 22, 174
BAND_FREQS = 1
FREQ_MHZ, FREQ_DISABLED, FREQ_OFFSET = 1, 2, 20
BSS_FREQUENCY, BSS_SIGNAL_MBM, BSS_SEEN_MS_AGO = 2, 7, 10
SURVEY_FREQUENCY, SURVEY_NOISE, SURVEY_IN_USE, SURVEY_TIME, SURVEY_BUSY = 1, 2, 3, 4, 5
NLM_F_REQUEST_DUMP = 0x301
NLM_F_DUMP_INTR = 0x10
NLMSG_ERROR, NLMSG_DONE, NLMSG_OVERRUN = 2, 3, 4
KEY_MASK = 0x3FFF
MAX_INTERFACES = 4
MAX_PHY_BANDS = 128
MAX_PHY_CHANNELS = 4096
MAX_DATAGRAM = 64 * 1024
MAX_DUMP_BYTES = 1024 * 1024
TOTAL_TIMEOUT = 3.5
DUMP_TIMEOUT = 0.9

_HEADER = struct.Struct("=IHHII")
_GENL = struct.Struct("=BBH")
_NLA = struct.Struct("=HH")
_S8, _U16, _U32, _I32, _U64 = map(struct.Struct, ("=b", "=H", "=I", "=i", "=Q"))


@dataclass(frozen=True, slots=True)
class InterfaceSnapshot:
    index: int
    records: tuple[tuple[int, float, int], ...] | None
    survey: tuple[int, int | None, int | None, int | None] | None


@dataclass(frozen=True, slots=True)
class PhyChannel:
    phy: int
    band: int
    frequency_khz: int
    disabled: bool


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


def _dump_packet(packet, family, sequence):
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
            messages.append(body)
    return messages, done


def _timeout(sock, deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("Netlink dump timed out")
    sock.settimeout(remaining)


def _kernel_dump(family, command, ifindex, deadline):
    control = family == GENL_ID_CTRL and command == CTRL_GET_FAMILY and ifindex is None
    interfaces = family > GENL_ID_CTRL and command == GET_INTERFACE and ifindex is None
    phy_inventory = family > GENL_ID_CTRL and command == GET_WIPHY and ifindex is None
    cached = (
        family > GENL_ID_CTRL
        and command in (GET_SCAN, GET_SURVEY)
        and type(ifindex) is int
        and 0 < ifindex <= 0x7FFFFFFF
    )
    if not (control or interfaces or cached or phy_inventory):
        raise ValueError(
            "Only read-only PHY, interface, scan-cache and survey dumps are allowed"
        )
    if not hasattr(socket, "AF_NETLINK"):
        raise OSError(errno.EAFNOSUPPORT, "Generic Netlink requires Linux")
    data = _GENL.pack(command, 2 if control else 1, 0)
    if phy_inventory:
        data += _NLA.pack(_NLA.size, SPLIT_WIPHY_DUMP)
    elif ifindex is not None:
        data += _NLA.pack(_NLA.size + _U32.size, IFINDEX) + _U32.pack(ifindex)
    seq = 1  # A fresh, unicast-only socket per dump.
    total = 0
    messages = []
    with socket.socket(socket.AF_NETLINK, socket.SOCK_RAW, NETLINK_GENERIC) as sock:
        sock.bind((0, 0))
        request = (
            _HEADER.pack(
                _HEADER.size + len(data),
                family,
                NLM_F_REQUEST_DUMP,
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
            if peer != (0, 0):
                continue  # Only a unicast kernel response can satisfy a query.
            total += len(packet)
            if not packet or flags & socket.MSG_TRUNC or total > MAX_DUMP_BYTES:
                raise OSError(
                    errno.EMSGSIZE, "Empty, oversized or truncated Netlink dump"
                )
            chunk, done = _dump_packet(packet, family, seq)
            messages.extend(chunk)
            if done:
                return messages


def _attr_items(payload):
    payload = memoryview(payload)
    offset = 0
    while offset < len(payload):
        if len(payload) - offset < _NLA.size:
            raise OSError(errno.EPROTO, "Truncated Netlink attribute header")
        length, kind = _NLA.unpack_from(payload, offset)
        if length < _NLA.size or length > len(payload) - offset:
            raise OSError(errno.EPROTO, "Invalid Netlink attribute length")
        yield kind & KEY_MASK, payload[offset + _NLA.size : offset + length]
        offset += _align4(length)


def _attrs(payload, fields):
    """Read only selected attributes; don't decode names, BSSIDs, or beacon contents."""
    return {key: value for key, value in _attr_items(payload) if key in fields}


def _reply(payload, command, fields):
    if len(payload) < _GENL.size or payload[0] != command:
        raise OSError(errno.EPROTO, "Unexpected Generic Netlink response")
    return _attrs(memoryview(payload)[_GENL.size :], fields)


def _scalar(attrs, key, layout):
    value = attrs.get(key)
    return (
        layout.unpack(value)[0]
        if value is not None and len(value) == layout.size
        else None
    )


def _records(messages):
    valid = []
    for msg in messages:
        fields = _reply(msg, NEW_SCAN_RESULTS, (BSS,)).get(BSS)
        if fields is None:
            continue
        info = _attrs(fields, (BSS_FREQUENCY, BSS_SIGNAL_MBM, BSS_SEEN_MS_AGO))
        freq = _scalar(info, BSS_FREQUENCY, _U32)
        power = _scalar(info, BSS_SIGNAL_MBM, _I32)
        age = _scalar(info, BSS_SEEN_MS_AGO, _U32)
        if freq is not None and power is not None and age is not None:
            valid.append((freq, power / 100, age))
    return tuple(valid)


def _survey(messages):
    for msg in messages:
        fields = _reply(msg, NEW_SURVEY_RESULTS, (SURVEY_INFO,)).get(SURVEY_INFO)
        if fields is None:
            continue
        info = _attrs(
            fields,
            (SURVEY_FREQUENCY, SURVEY_NOISE, SURVEY_IN_USE, SURVEY_TIME, SURVEY_BUSY),
        )
        frequency = _scalar(info, SURVEY_FREQUENCY, _U32)
        if SURVEY_IN_USE in info and frequency is not None:
            return (
                frequency,
                _scalar(info, SURVEY_NOISE, _S8),
                _scalar(info, SURVEY_TIME, _U64),
                _scalar(info, SURVEY_BUSY, _U64),
            )
    return None


def _requester(dump, budget):
    until = time.monotonic() + budget

    def request(family, cmd, ifindex=None):
        deadline = min(until, time.monotonic() + DUMP_TIMEOUT)
        if deadline <= time.monotonic():
            raise TimeoutError("Wi-Fi inventory timed out")
        return dump(family, cmd, ifindex, deadline)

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


def read_snapshot(*, dump=_kernel_dump):
    """Return cached readings and optional survey counters, without opening radios."""
    request = _requester(dump, TOTAL_TIMEOUT)
    family = _find_family(request)
    if family is None:
        return []
    indexes = set()
    for reply in request(family, GET_INTERFACE):
        attrs = _reply(reply, NEW_INTERFACE, (IFINDEX,))
        index = _scalar(attrs, IFINDEX, _U32)
        if index is not None and 0 < index <= 0x7FFFFFFF:
            indexes.add(index)
    snapshots = []
    for index in sorted(indexes)[:MAX_INTERFACES]:
        try:
            records = _records(request(family, GET_SCAN, index))
        except OSError:
            records = None
        try:
            survey = _survey(request(family, GET_SURVEY, index))
        except OSError:
            survey = None
        snapshots.append(InterfaceSnapshot(index, records, survey))
    return snapshots


def _phy_channels(messages):
    """Merge fragments of split dumps without interpreting vendor attributes."""
    channels = {}
    groups = set()
    for message in messages:
        root = _reply(message, NEW_WIPHY, (WIPHY, WIPHY_BANDS))
        phy = _scalar(root, WIPHY, _U32)
        if phy is None:
            raise OSError(errno.EPROTO, "PHY inventory fragment lacks an identifier")
        for band, attrs in _attr_items(root.get(WIPHY_BANDS, b"")):
            frequencies = _attrs(attrs, (BAND_FREQS,)).get(BAND_FREQS, b"")
            for _, raw in _attr_items(frequencies):
                info = _attrs(raw, (FREQ_MHZ, FREQ_DISABLED, FREQ_OFFSET))
                mhz = _scalar(info, FREQ_MHZ, _U32)
                offset = _scalar(info, FREQ_OFFSET, _U32) if FREQ_OFFSET in info else 0
                disabled = info.get(FREQ_DISABLED)
                if mhz is None or offset is None or not 0 <= offset < 1000 or disabled:
                    raise OSError(errno.EPROTO, "Malformed PHY frequency data")
                khz = mhz * 1000 + offset
                if not 100_000 <= khz <= 100_000_000:
                    raise OSError(errno.EPROTO, "Out-of-range PHY frequency")
                groups.add((phy, band))
                key = (phy, band, khz)
                channels[key] = channels.get(key, False) or disabled is not None
                if len(groups) > MAX_PHY_BANDS or len(channels) > MAX_PHY_CHANNELS:
                    raise OSError(errno.E2BIG, "PHY inventory limit exceeded")
    return tuple(
        PhyChannel(*key, disabled) for key, disabled in sorted(channels.items())
    )


def read_phy_channels(*, dump=_kernel_dump):
    """Return driver-reported channel centers, not actual activity or RF power."""
    request = _requester(dump, 2 * DUMP_TIMEOUT)
    family = _find_family(request)
    return () if family is None else _phy_channels(request(family, GET_WIPHY))
