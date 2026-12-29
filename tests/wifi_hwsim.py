"""Reproduce the disconnected five-radio VM. No kernel or command access."""

from wifi_station_fixture import FAMILY, attr, message, n

# Public numeric fields from mac80211_hwsim. The three enabled interfaces
# reported 20 dBm. The two disabled ones still reported a 0 dBm setting.
# ifindex, WDEV, PHY, IFF_UP, setting in hundredths of a dBm
RADIOS = (
    (6, 0x400000001, 4, True, 2000),
    (5, 0x300000001, 3, False, 0),
    (4, 0x200000001, 2, True, 2000),
    (3, 0x100000001, 1, False, 0),
    (2, 0x000000001, 0, True, 2000),
)


def interfaces():
    """Re-encode the selected attributes in the guest's reply order."""
    backlog = b"".join(n(k, 0) for k in (1, 2, 3, 4, 5, 6, 8, 9, 10))
    return [
        message(
            7,
            n(3, index),
            n(1, phy),
            n(5, 2),
            n(153, wdev, "Q"),
            n(333, 0),
            n(98, power, "i"),
            attr(265, backlog),
        )
        for index, wdev, phy, _, power in RADIOS
    ]


def dump(family, command, index, _deadline, *, wdev=None):
    if (family, command, index, wdev) == (16, 3, None, None):
        return [message(1, n(1, FAMILY, "H"), attr(2, b"nl80211\0"))]
    assert family == FAMILY
    if (command, index, wdev) == (5, None, None):
        return interfaces()
    assert (index, wdev) in {row[:2] for row in RADIOS}
    assert command in (32, 50)
    return []


def listing():
    """iw 6.9 with addresses omitted. Preserve tabs, including the last spacer."""
    return "".join(
        f"phy#{phy}\n\tInterface wlan{phy}\n\t\tifindex {index}\n"
        f"\t\twdev {wdev:#x}\n\t\ttype managed\n\t\ttxpower {power / 100:.2f} dBm\n"
        "\t\tmulticast TXQ:\n"
        "\t\t\tqsz-byt\tqsz-pkt\tflows\tdrops\tmarks\toverlmt\thashcol\ttx-bytes\ttx-packets\n"
        "\t\t\t0\t0\t0\t0\t0\t0\t0\t0\t\t0\n"
        for index, wdev, phy, _, power in RADIOS
    )


async def iw(*args):
    if args == ("dev",):
        return listing()
    dev, name, operation, action = args
    assert dev == "dev" and name in {f"wlan{row[2]}" for row in RADIOS}
    assert operation in ("survey", "scan") and action == "dump"
    return ""


async def check_rotation(obs, run, backend):
    """Compare by stable membership, even when the two readers start differently."""
    expected = {row[:3]: row[4] for row in RADIOS}
    rotation = obs.nl80211.InterfaceRotation()
    windows = []
    previous = {}
    for _ in range(4):
        identities = {}
        members = set()
        frame = await obs.read_wifi_cache(
            run,
            previous,
            rotation=rotation,
            local_ids=identities,
            local_members=members,
            include_phy=True,
        )
        assert frame["backend"] == backend and frame["state"] == "waiting"
        assert frame["count"] is None and frame["interface_total"] == len(expected)
        assert members == expected.keys()
        assert len(frame["interfaces"]) == obs.nl80211.MAX_INTERFACES == 4
        group = set()
        for item in frame["interfaces"]:
            key = identities[item["name"]]
            assert item["local_phy"] == key[2]
            assert item["tx_levels"] == [{"mbm": expected[key]}]
            assert not item["channels"] and not item["survey"]
            assert item["state"] == "waiting" and item["survey_issue"] == "no_reading"
            if backend == "nl80211":
                assert item["local_radio_mask"] == 0
            assert item["tx_queue"]["backlog_bytes"] == 0
            assert item["tx_queue"]["backlog_packets"] == 0
            group.add(key)
        assert len(group) == 4
        windows.append(group)
    assert windows[0] == windows[1] and windows[2] == windows[3]
    assert windows[0] | windows[2] == expected.keys()
    return windows
