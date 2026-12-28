"""A full page of scanner reports alongside the other bounded report sources."""

from benchmarks.snapshot_fixtures import NOW
from custom_components.spectrum_observatory.managed_signals import MAX_TRACKED
from custom_components.spectrum_observatory.measurements import MAX_SOURCES
from custom_components.spectrum_observatory.mesh_observations import MAX_BRIDGES
from custom_components.spectrum_observatory.observations import (
    MAX_BLE_ROSTER,
    MAX_BLE_SCANNERS,
)
from custom_components.spectrum_observatory.receiver_paths import describe_paths


def mesh_reports():
    yield {"family": "zigbee", "state": "reported", "network_channel": 15}
    yield {"family": "thread_router", "state": "loaded", "routers": MAX_BRIDGES}
    for slot in range(1, MAX_BRIDGES + 1):
        yield {
            "family": "zwave",
            "source": f"Controller {slot}",
            "state": "reported",
            "background_dbm": ((0, -95), (1, -92)),
        }
        server = {"source": f"Matter server {slot}", "state": "reported"}
        yield {
            **server,
            "family": "matter_thread",
            "channels": (15,),
            "channel_reports": 1,
            "cca_reports": 0,
        }
        yield {
            **server,
            "family": "matter_wifi",
            "channels": (6,),
            "channel_reports": 3,
            "rssi_dbm": (-76, -51),
            "rssi_reports": 2,
            "channel_rssi_dbm": ((6, 2, -76, -51),),
        }
        yield {**server, "family": "matter_ethernet", "wired_reports": 1}


def search_fixture():
    """Use the production row projection, with no registered devices or HA instance."""
    wifi = {
        "state": "fresh",
        "measured_at": NOW,
        "interfaces": [{"survey": [{"noise_dbm": -93}]}],
    }
    senders = [
        {"id": f"loft-{i}", "measured_at": NOW, "state": "fresh"}
        for i in range(1, MAX_SOURCES + 1)
    ]
    scanners = [
        {
            "source": f"BLE scanner {slot}",
            "at": NOW,
            "check_age_s": 0,
            "state": "reported",
            "mode": "active",
            "scanner_type": "remote" if slot % 2 else "usb",
            "connectable": True,
            "connection_slots": 3,
            "free_slots": slot % 4,
            "scan_state": "scanning",
            "selected_age_s": 1,
            "selected_dbm": -60 - slot,
            "selected_count": 1,
            "selected_signal_count": 1,
        }
        for slot in range(1, MAX_BLE_SCANNERS + 1)
    ]
    scanners.append({"source": None, "state": "partial", "at": NOW, "check_age_s": 0})
    signals = [
        {
            "source": f"HA signal {i}",
            "state": "reported",
            "reported_at": NOW,
            "signal_dbm": -50 - i,
            "selected": True,
        }
        for i in range(1, MAX_TRACKED + 1)
    ]
    snapshot = {
        "at": NOW,
        "ble": {
            "state": "fresh",
            "count": MAX_BLE_SCANNERS,
            "scanners": MAX_BLE_ROSTER,
            "scanner_group": 1,
            "scanner_groups": -(-MAX_BLE_ROSTER // MAX_BLE_SCANNERS),
            "measured_at": NOW,
        },
        "feed_enabled": True,
        "wifi_hardware": None,
        "wifi_link": None,
        "wifi_sources": [],
        "trends": [],
        "alarm": None,
        "power_sources": [
            {
                **s,
                "state": "observing",
                "start_hz": 90000000,
                "end_hz": 91000000,
                "unit": "dBFS",
            }
            for s in senders
        ],
        "sweep_sources": [
            {**s, "backend": "rtl_power", "covered_hz": 1000000} for s in senders
        ],
        "radio_sources": [
            {**s, "medium": "sub-ghz", "metrics": {"rssi_dbm": -72}} for s in senders
        ],
        "receiver_health": {"receivers": []},
    }
    snapshot["receiver_paths"] = describe_paths(
        snapshot,
        wifi_enabled=True,
        local_wifi=wifi,
        wifi_relays=[{**wifi, "id": s["id"]} for s in senders],
        ble_scanners=scanners,
        ha_signals=signals,
        mesh=({**row, "at": NOW, "check_age_s": 0} for row in mesh_reports()),
    )
    return snapshot
