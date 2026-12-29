"""Opt-in check inside the disposable Linux guest described in the driver record."""

import asyncio
import os
import sys
import time
from pathlib import Path


def guest_only():
    if (
        not __debug__
        or sys.platform != "linux"
        or not sys.flags.isolated
        or not Path("/guest-only").is_file()
        or "sentinel_simulation" not in Path("/proc/cmdline").read_text().split()
        or not os.getuid()
        or not os.geteuid()
        or os.getgroups()
        or "CapEff:\t0000000000000000"
        not in Path("/proc/self/status").read_text().splitlines()
    ):
        raise SystemExit("Run only as an unprivileged user in the offline test VM")
    phys = {p.resolve(strict=True) for p in Path("/sys/class/ieee80211").iterdir()}
    if len(phys) != 5 or any(
        (p / "device/driver").resolve(strict=True).name != "mac80211_hwsim"
        for p in phys
    ):
        raise SystemExit("Expected five simulated radios only")
    net = Path("/sys/class/net")
    virtual = Path("/sys/devices/virtual/net")
    ports = [
        p
        for p in net.iterdir()
        if p.resolve(strict=True) not in (virtual / "lo", virtual / "hwsim0")
    ]
    if (
        len(ports) != 5
        or {(p / "phy80211").resolve(strict=True) for p in ports} != phys
    ):
        raise SystemExit("Unexpected guest interface")
    return {
        (
            int((p / "ifindex").read_text()),
            int((p / "phy80211/index").read_text()),
            bool(int((p / "flags").read_text(), 16) & 1),
        )
        for p in ports
    }


async def check_readers(ports):
    import wifi_hwsim as sample

    from custom_components.spectrum_observatory import (
        nl80211,
        observations,
        wifi_hardware,
    )

    assert ports == {(i, phy, up) for i, _, phy, up, _ in sample.RADIOS}
    hardware = wifi_hardware.WifiHardware()
    await hardware.async_refresh()
    inventory = hardware.snapshot(time.monotonic())
    assert inventory["interfaces"]["counts"] == {"up": 3, "down": 2, "unknown": 0}
    bands = inventory["bands"]
    assert {row["phy"] for row in bands} == {phy for _, phy, _ in ports}
    print(
        "Band rows, reported, disabled:",
        len(bands),
        sum(row["reported"] for row in bands),
        sum(row["disabled"] for row in bands),
    )

    async def fallback(*args):
        return await observations.run_iw(*args)

    listing = await fallback("dev")
    assert (
        "".join(
            line
            for line in listing.splitlines(True)
            if not line.lstrip().startswith("addr ")
        )
        == sample.listing()
    )
    native = await sample.check_rotation(observations, observations.run_iw, "nl80211")
    iw = await sample.check_rotation(observations, fallback, "iw")
    print("Readers selected different first groups:", native[0] != iw[0])

    first = nl80211.read_station_snapshot()
    second = nl80211.read_station_snapshot(offset=first.next_offset)
    assert first.members == second.members == {row[:3] for row in sample.RADIOS}
    links = first.links + second.links
    assert {link.index for link in links} == {i for i, _, _ in ports}
    assert all(link.state == "no_association" for link in links)
    print("PASS: both readers covered all five radios without a network or station")


if __name__ == "__main__":
    ports = guest_only()
    here = Path(__file__).resolve().parent
    sys.path[:0] = [str(here), str(here.parent)]
    asyncio.run(check_readers(ports))
