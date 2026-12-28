"""Synthetic caches shared by snapshot tests and isolated workload measurements."""

from types import SimpleNamespace

from custom_components.spectrum_observatory import nl80211, wifi_hardware
from custom_components.spectrum_observatory.observations import BluetoothCache
from custom_components.spectrum_observatory.power import PowerFeed, SpectrumFrame
from custom_components.spectrum_observatory.radio_telemetry import RadioTelemetry
from custom_components.spectrum_observatory.receiver_health import ReceiverWatch
from custom_components.spectrum_observatory.remote_wifi import RemoteWifiFeed
from custom_components.spectrum_observatory.sweeps import SweepFeed

NOW, STEADY = 1800000000, 200
CASES = ("empty", "passive", "power", "multiple", "survey", "combined", "inventory")


def adapter_inventory():
    """Five dual-band adapters plus one HaLow adapter. No hardware reads."""
    centers = {
        0: tuple(range(2412000, 2473000, 5000)),
        1: tuple(range(5180000, 5420000, 20000)),
        4: tuple(range(902500, 928500, 1000)),
    }
    adapters = range(6)
    bands = [(0, 1)] * 5 + [(4,)]
    inventory = nl80211.PhyInventory(
        channels=tuple(
            nl80211.PhyChannel(phy, band, khz, False, tx_limit_mbm=1600)
            for phy in adapters
            for band in bands[phy]
            for khz in centers[band]
        ),
        physical_radios=tuple(
            nl80211.PhysicalRadio(
                phy,
                0,
                tuple((centers[band][0], centers[band][-1]) for band in bands[phy]),
                2,
            )
            for phy in adapters
        ),
        antennas=tuple(nl80211.AntennaCounts(phy, 2, 1, 2, 2) for phy in adapters),
        tx_queues=tuple(
            nl80211.AdapterQueue(phy, backlog_packets=phy, packet_limit=128)
            for phy in adapters
        ),
        interface_roles=tuple(
            nl80211.InterfaceRoles(phy, ("client", "ap")) for phy in adapters
        ),
        s1g=(nl80211.S1gCapability(5, 8, (1, 2, 4), 2, 1, True, False),),
    )
    report = wifi_hardware.HardwareSnapshot(
        **wifi_hardware.inventory_details(inventory),
        checked_at=NOW,
        interfaces={"state": "no_interface", "counts": None},
    )
    return SimpleNamespace(snapshot=lambda steady: report)


def fixture(case):
    power, sweeps = PowerFeed(), SweepFeed()
    watch = ReceiverWatch([], started=0)
    passive = case in ("passive", "combined")
    ble = BluetoothCache(enabled=passive)
    trends = []
    if passive:
        for i in range(-120, 1):
            t = STEADY + i * 10
            ble.record(
                [SimpleNamespace(time=t, rssi=-60)],
                scanners=1,
                at=NOW + i * 10,
                steady=t,
            )
            if i > -120:
                trends.append(
                    {"at": NOW + i * 10, **ble.activity_counts(t), "wifi": None}
                )
    if case in ("power", "multiple", "combined"):
        for source in ["a", "b"] if case == "multiple" else ["a"]:
            for i in range(-47, 1):
                frame = SpectrumFrame.from_json(
                    dict(
                        source=source,
                        measured_at=NOW + i,
                        start_hz=2400000000,
                        step_hz=20000,
                        unit="dBFS",
                        values_db=[-70.0 if source == "a" else -80.0] * 512,
                    ),
                    NOW + i,
                )
                power.accept(frame, NOW + i, steady_now=STEADY + i)
    if case in ("survey", "combined"):
        sweeps.accept(
            dict(
                kind="sweep",
                source="wide",
                unit="dBFS",
                segments=[[1000000, 5100000, NOW, [-85] * 4096]],
            ),
            NOW,
            steady_now=STEADY,
        )
    return SimpleNamespace(
        power=power,
        sweeps=sweeps,
        digest=True,
        ble=ble,
        trends=trends,
        receiver_health=lambda t: watch.snapshot(power, t, enabled=True),
        recent_rises=[],
        remote_wifi=RemoteWifiFeed(),
        radio_telemetry=RadioTelemetry(),
        _local_wifi=lambda t: None,
        wifi_hardware=adapter_inventory() if case == "inventory" else None,
        wifi_link=None,
        mesh=None,
        managed_signals=None,
    )
