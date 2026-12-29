"""Synthetic Linux station and association replies shared by Core and unit tests."""

import struct

FAMILY = 42
INDEX = 8
WDEV = 12
PEER = bytes((2, 0, 0, 0, 0, 1))
OTHER_PEER = bytes((2, 0, 0, 0, 0, 2))


def attr(key, body=b""):
    length = 4 + len(body)
    return struct.pack("=HH", length, key) + body + bytes((-length) % 4)


def n(key, value, fmt="I"):
    return attr(key, struct.pack("=" + fmt, value))


def message(command, *attrs):
    return struct.pack("=BBH", command, 1, 0) + b"".join(attrs)


def interface(index=INDEX, mode=2, wdev=WDEV):
    return message(7, n(3, index), n(5, mode), n(153, wdev, "Q"))


def bss(
    peer=PEER,
    status=1,
    *,
    mhz=5955,
    offset=125,
    index=INDEX,
    mlo=False,
    wdev=WDEV,
    extra=b"",
):
    info = attr(1, peer) + n(2, mhz) + n(9, status) + n(20, offset)
    if mlo:
        info += n(21, 0, "B")
    device = n(153, wdev, "Q") if wdev is not None else b""
    return message(34, n(3, index), device, attr(47, info + extra))


def station(peer=PEER, index=INDEX, *, fields=None):
    if fields is None:
        fields = (
            n(7, -64, "b") + n(13, -69, "b") + n(11, 0) + n(12, 4) + n(42, 123_456, "Q")
        )
    return message(19, n(3, index), attr(6, peer), attr(21, fields))


class Kernel:
    def __init__(self):
        self.interfaces = [interface(), interface(9, 3, 13), interface(12, 6, 14)]
        self.cache = [bss(), bss(OTHER_PEER, status=0)]
        self.cache_after: list[bytes] | None = None
        self.reply: list[bytes] | OSError = [station()]
        self.calls = []

    def query(self, family, cmd, index, _deadline, *, peer=None, wdev=None):
        if wdev != (WDEV if cmd == 32 else None):
            raise AssertionError((cmd, wdev))
        self.calls.append((family, cmd, index, peer))
        if (family, cmd, index, peer) == (16, 3, None, None):
            return [message(1, n(1, FAMILY, "H"), attr(2, b"nl80211\0"))]
        if (family, cmd, index, peer) == (FAMILY, 5, None, None):
            return self.interfaces
        if (family, cmd, index, peer) == (FAMILY, 32, INDEX, None):
            if self.cache_after is not None and any(
                call[1] == 17 for call in self.calls
            ):
                return self.cache_after
            return self.cache
        if (family, cmd, index, peer) == (FAMILY, 17, INDEX, PEER):
            if isinstance(self.reply, OSError):
                raise self.reply
            return self.reply
        raise AssertionError(self.calls)
