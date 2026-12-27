"""Synthetic caches shared by snapshot tests and isolated workload measurements."""

from types import SimpleNamespace

from custom_components.spectrum_observatory.observations import BluetoothCache
from custom_components.spectrum_observatory.power import PowerFeed, SpectrumFrame
from custom_components.spectrum_observatory.radio_telemetry import RadioTelemetry
from custom_components.spectrum_observatory.receiver_health import ReceiverWatch
from custom_components.spectrum_observatory.remote_wifi import RemoteWifiFeed
from custom_components.spectrum_observatory.sweeps import SweepFeed

NOW, STEADY = 1800000000, 200
CASES = ("empty", "passive", "power", "multiple", "survey", "combined")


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
        wifi_hardware=None,
        wifi_link=None,
        mesh=None,
        managed_signals=None,
    )
