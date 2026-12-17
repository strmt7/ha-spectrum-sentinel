"""Contracts for the passive companion-integration cache readers."""

import unittest
from types import SimpleNamespace as Obj
from unittest.mock import Mock

from custom_components.spectrum_observatory.mesh_observations import (
    MAX_NODES,
    MeshCache,
    matter_rows,
    zha_row,
    zwave_row,
)


def endpoint_record(device_attributes, *, available=True):
    return Obj(
        available=available,
        endpoints={0: object()},
        node_data=Obj(attributes=device_attributes),
        read_attribute=Mock(side_effect=AssertionError("Never query a Matter device")),
    )


class MeshObservationTests(unittest.TestCase):
    def test_zha_reads_cached_values_only_and_exports_no_identity(self):
        radio = Obj(
            devices={
                "secret-node-1": Obj(is_coordinator=False, lqi=0, rssi=-78),
                "secret-node-2": Obj(is_coordinator=False, lqi=192, rssi=-42),
                "invalid": Obj(is_coordinator=False, lqi=256, rssi=True),
                "coordinator": Obj(is_coordinator=True, lqi=255, rssi=0),
            }
        )
        self.assertEqual(
            zha_row(radio),
            {
                "family": "zigbee",
                "state": "reported",
                "rssi_dbm": (-78, -42),
                "lqi": (0, 192),
            },
        )
        self.assertNotIn("secret-node", repr(zha_row(radio)))

    def test_zha_over_budget_is_not_a_complete_summary(self):
        radio = Obj(devices=dict.fromkeys(range(MAX_NODES + 1), object()))
        self.assertEqual(zha_row(radio), {"family": "zigbee", "state": "partial"})

    def test_zwave_reads_counters_and_excludes_special_rssi_codes(self):
        stats = Obj(
            messages_tx=0,
            messages_rx=8,
            messages_dropped_tx=-1,
            messages_dropped_rx=True,
            background_rssi=Obj(
                channel_0=Obj(current=-101),
                channel_1=Obj(current=127),
                channel_2=None,
                channel_3=Obj(current=-88),
            ),
        )
        ctrl = Obj(
            data={"statistics": {}},
            statistics=stats,
            get_background_rssi=Mock(side_effect=AssertionError("No new RX work")),
        )
        self.assertEqual(
            zwave_row(ctrl, 1),
            {
                "family": "zwave",
                "state": "reported",
                "source": "Controller 1",
                "tx": 0,
                "rx": 8,
                "background_dbm": ((0, -101), (3, -88)),
            },
        )
        ctrl.get_background_rssi.assert_not_called()

    def test_zwave_native_default_statistics_are_not_measurements(self):
        controller = Obj(data={}, statistics=Obj(messages_tx=0, messages_rx=0))
        self.assertEqual(
            zwave_row(controller, 1),
            {"family": "zwave", "state": "no_data", "source": "Controller 1"},
        )

    def test_matter_wired_thread_and_wifi_are_not_inferred_from_matter_itself(self):
        nodes = [
            endpoint_record({"0/53/0": 20, "0/53/36": 9, "private-temperature": 20}),
            endpoint_record({"0/54/4": -63}),
            endpoint_record({"0/55/2": 0}),
            endpoint_record({"0/54/4": 127, "0/53/0": 0}),
            endpoint_record({"0/54/4": -5}, available=False),
            endpoint_record({"0/53/0": 2, "0/54/4": True}),
        ]
        self.assertEqual(
            matter_rows(nodes),
            (
                {
                    "family": "matter_thread",
                    "state": "reported",
                    "channels": (20,),
                    "cca_reports": 1,
                    "cca_errors": (9, 9),
                },
                {"family": "matter_wifi", "state": "reported", "rssi_dbm": (-63, -63)},
                {"family": "matter_ethernet", "state": "reported", "wired_reports": 1},
            ),
        )
        for node in nodes:
            node.read_attribute.assert_not_called()
        self.assertEqual(
            matter_rows([endpoint_record({})]),
            ({"family": "matter", "state": "no_data"},),
        )

    def test_mesh_check_expiry_hides_numbers_and_throttles_reads(self):
        entries = Mock(return_value=[])
        cache = MeshCache(Obj(config_entries=Obj(async_entries=entries)))
        self.assertEqual(cache.rows(120), ({"family": "mesh", "state": "waiting"},))
        cache.refresh(at=600, steady=120)
        self.assertEqual(entries.call_count, 4)
        self.assertEqual(
            cache.rows(120)[0],
            {
                "family": "zigbee",
                "state": "not_configured",
                "at": 600,
                "check_age_s": 0,
            },
        )
        cache.refresh(at=42, steady=149)
        self.assertEqual(entries.call_count, 4)
        self.assertEqual(
            cache.rows(195)[0],
            {"family": "zigbee", "state": "stale", "at": 600, "check_age_s": 75},
        )
        cache.refresh(at=42, steady=195)
        self.assertEqual(entries.call_count, 8)
        self.assertEqual(cache.rows(195)[0]["at"], 42)

    def test_unloaded_companions_are_not_opened(self):
        class Unloaded:
            state = "setup_retry"

            @property
            def runtime_data(self):
                raise AssertionError("Never open an unloaded integration")

        cache = MeshCache(
            Obj(config_entries=Obj(async_entries=lambda _, **_kw: [Unloaded()]))
        )
        cache.refresh(at=600, steady=120)
        self.assertTrue(all(row["state"] == "not_loaded" for row in cache.rows(120)))


if __name__ == "__main__":
    unittest.main()
