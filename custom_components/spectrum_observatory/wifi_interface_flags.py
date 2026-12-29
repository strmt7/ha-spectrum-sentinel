"""Read only cached Linux interface flags; never open a radio device."""

import os
import re
from math import inf
from time import monotonic
from typing import Literal, TypedDict

from .wifi_worker import check_cancelled

NET_CLASS = "/sys/class/net"
MAX_NETDEVS = 64
IFF_UP = 1  # Linux uapi/linux/if.h: administrative state, not carrier.
_FLAGS = re.compile(rb"(?:0|0x[0-9a-f]{1,8})\n")


class FlagCounts(TypedDict):
    up: int
    down: int
    unknown: int


class FlagReport(TypedDict):
    state: Literal[
        "waiting",
        "reported",
        "partial",
        "no_interface",
        "unavailable",
        "unsupported",
        "stale",
    ]
    counts: FlagCounts | None


def _expired(deadline: float) -> bool:
    check_cancelled()
    return monotonic() >= deadline


def _administrative_up(directory: int, open_flags: int, deadline: float) -> bool | None:
    try:
        fd = os.open("flags", open_flags, dir_fd=directory)
        try:
            if _expired(deadline):
                return None
            raw = os.read(fd, 16)
        finally:
            os.close(fd)
    except OSError:
        return None
    return bool(int(raw, 16) & IFF_UP) if _FLAGS.fullmatch(raw) else None


def read_flags(root=NET_CLASS, *, deadline: float = inf) -> FlagReport:
    """Summarize cfg80211 network interfaces visible through this sysfs mount."""
    stale: FlagReport = {"state": "stale", "counts": None}
    if _expired(deadline):
        return stale
    directory_flag = getattr(os, "O_DIRECTORY", None)
    no_follow = getattr(os, "O_NOFOLLOW", None)
    nonblock = getattr(os, "O_NONBLOCK", None)
    if directory_flag is None or no_follow is None or nonblock is None:
        return {"state": "unsupported", "counts": None}
    open_flags = os.O_RDONLY | no_follow | nonblock
    counts: FlagCounts = {"up": 0, "down": 0, "unknown": 0}
    partial = False
    try:
        with os.scandir(root) as entries:
            for index in range(MAX_NETDEVS + 1):
                if _expired(deadline):
                    return stale
                entry = next(entries, None)
                if entry is None:
                    break
                if _expired(deadline):
                    return stale
                if index == MAX_NETDEVS:
                    partial = True
                    break
                try:
                    directory = os.open(entry.path, os.O_RDONLY | directory_flag)
                    try:
                        # cfg80211 marks wireless netdevs with this link. Do not
                        # follow it or let a rename mix two device directories.
                        if _expired(deadline):
                            return stale
                        try:
                            os.readlink("phy80211", dir_fd=directory)
                        except FileNotFoundError:
                            continue
                        if _expired(deadline):
                            return stale
                        up = _administrative_up(directory, open_flags, deadline)
                    finally:
                        os.close(directory)
                except OSError:
                    partial = True
                    continue
                counts["unknown" if up is None else "up" if up else "down"] += 1
    except OSError:
        return {"state": "unavailable", "counts": None}
    if _expired(deadline):
        return stale
    known = counts if any(counts.values()) else None
    if partial or counts["unknown"]:
        return {"state": "partial", "counts": known}
    return {"state": "reported" if known else "no_interface", "counts": known}
