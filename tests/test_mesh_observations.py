"""Contracts for the passive companion-integration cache readers."""

import asyncio
import unittest
from types import SimpleNamespace as Obj
from unittest.mock import Mock, patch
from weakref import ref

from matter_replay import replay

from custom_components.spectrum_observatory import mesh_observations, observation_clock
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
                "rssi_reports": 2,
                "lqi_reports": 2,
            },
        )
        self.assertNotIn("secret-node", repr(zha_row(radio)))

    def test_zha_refresh_uses_current_descriptor_without_caching_a_wrapper_flag(self):
        from functools import cached_property

        class Wrapper:
            device = Obj(node_desc=None)
            rssi = -63
            lqi = 0

            @cached_property
            def is_coordinator(self):
                descriptor = self.device.node_desc
                return None if descriptor is None else descriptor.logical_type == 0

        wrapper = Wrapper()
        gateway = Obj(devices={1: wrapper})
        self.assertEqual(zha_row(gateway)["lqi"], (0, 0))
        self.assertNotIn("is_coordinator", vars(wrapper))
        wrapper.device = None
        self.assertEqual(zha_row(gateway)["lqi"], (0, 0))
        self.assertNotIn("is_coordinator", vars(wrapper))
        wrapper.device = Obj(node_desc=Obj(logical_type=0))
        self.assertEqual(zha_row(gateway), {"family": "zigbee", "state": "no_data"})
        wrapper.device.node_desc = Obj(logical_type=1)
        self.assertEqual(
            zha_row(gateway)["device_roles"],
            {"routers": 1, "end_devices": 0, "unknown": 0},
        )
        self.assertNotIn("is_coordinator", vars(wrapper))

    def test_zha_roles_count_union_of_contributors_without_private_fields(self):
        def device(code, **values):
            return Obj(device=Obj(node_desc=Obj(logical_type=code)), **values)

        nodes = [
            device(0, lqi=1, rssi=-100),
            device(1, lqi=100, rssi=-63),
            device(2, rssi=-75),
            device(2, lqi=0),
            device(2, lqi=True, rssi=1),
            device("private", rssi=-86),
            device(True, lqi=20),
        ]
        for order in (nodes, reversed(nodes)):
            row = zha_row(Obj(devices=dict(enumerate(order))))
            self.assertEqual(row["rssi_dbm"], (-86, -63))
            self.assertEqual(row["lqi"], (0, 100))
            self.assertEqual(row["rssi_reports"], 3)
            self.assertEqual(row["lqi_reports"], 3)
            self.assertEqual(
                row["device_roles"], {"routers": 1, "end_devices": 2, "unknown": 2}
            )
            self.assertNotIn("private", repr(row))
        for code in (None, False, 3, 7, "1", 1.0, []):
            row = zha_row(Obj(devices={1: device(code, lqi=0)}))
            self.assertNotIn("device_roles", row)
            self.assertEqual(row["lqi"], (0, 0))

    def test_zha_counts_each_metric_and_keeps_settings_separate(self):
        class ForeignInt(int):
            def __int__(self):
                raise AssertionError("Unexpected conversion")

        info = Obj(channel=26, tx_power=-10, pan_id="secret")
        radio = Obj(
            state=Obj(network_info=info),
            devices={
                1: Obj(lqi=0),
                2: Obj(rssi=-113, lqi=255),
                3: Obj(rssi=ForeignInt(-50), lqi=False),
                4: Obj(is_coordinator=True, rssi=0, lqi=1),
            },
        )
        self.assertEqual(
            zha_row(radio),
            {
                "family": "zigbee",
                "state": "reported",
                "rssi_dbm": (-113, -113),
                "lqi": (0, 255),
                "rssi_reports": 1,
                "lqi_reports": 2,
                "network_channel": 26,
                "tx_power_dbm": -10,
            },
        )
        radio.devices.clear()
        self.assertEqual(
            zha_row(radio),
            {
                "family": "zigbee",
                "state": "no_data",
                "network_channel": 26,
                "tx_power_dbm": -10,
            },
        )
        for channel, power in [
            (0, 255),
            (10, -11),
            (27, 21),
            (True, False),
            ("22", "20"),
            (22.5, float("nan")),
        ]:
            info.channel, info.tx_power = channel, power
            self.assertEqual(zha_row(radio), {"family": "zigbee", "state": "no_data"})

    def test_zha_optional_network_state_failure_preserves_device_reports(self):
        class MissingState:
            devices = {1: Obj(lqi=0)}

            @property
            def state(self):
                raise RuntimeError("coordinator restarting")

        self.assertEqual(
            zha_row(MissingState()),
            {"family": "zigbee", "state": "reported", "lqi": (0, 0), "lqi_reports": 1},
        )

    def test_zha_changing_device_map_never_publishes_a_prefix(self):
        class Changing(dict):
            def values(self):
                for _ in range(self.available):
                    yield Obj(rssi=-76)
                if self.available > 1:
                    raise AssertionError("Reader exceeded the size plus one")

        devices = Changing({1: None})
        for devices.available in (0, 2):
            self.assertEqual(
                zha_row(Obj(devices=devices)),
                {"family": "zigbee", "state": "unavailable"},
            )

    def test_zha_over_budget_is_not_a_complete_summary(self):
        radio = Obj(devices=dict.fromkeys(range(MAX_NODES + 1), object()))
        self.assertEqual(
            zha_row(radio),
            {"family": "zigbee", "state": "partial", "cache_limit": "nodes"},
        )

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
            data={"statistics": {"messagesTX": 0, "messagesRX": 8}},
            statistics=stats,
            get_background_rssi=Mock(side_effect=AssertionError("No new RX work")),
        )
        stats.data = ctrl.data["statistics"]
        self.assertEqual(
            zwave_row(ctrl, 1),
            {
                "family": "zwave",
                "state": "reported",
                "source": "Controller 1",
                "tx": 0,
                "rx": 8,
                "background_dbm": ((0, -101), (3, -88)),
                "background_status": ((1, "unavailable"),),
            },
        )
        ctrl.get_background_rssi.assert_not_called()

    def test_zwave_background_byte_domain_and_driver_averages(self):
        raw = {"messagesRX": 0}
        stats = Obj(data=raw, messages_rx=0)
        controller = Obj(data={"statistics": raw}, statistics=stats)
        codes = {125: "no_signal", 126: "saturated", 127: "unavailable"}
        for n in range(-128, 128):
            with self.subTest(n=n):
                stats.background_rssi = Obj(
                    channel_0=Obj(current=n, average=-92.5), timestamp=1800000000000
                )
                row = zwave_row(controller, 1)
                self.assertEqual(row["background_updated_ms"], 1800000000000)
                if n in codes:
                    self.assertEqual(row["background_status"], ((0, codes[n]),))
                    self.assertNotIn("background_dbm", row)
                    self.assertNotIn("background_average_dbm", row)
                else:
                    self.assertEqual(row["background_dbm"], ((0, n),))
                    self.assertEqual(row["background_average_dbm"], ((0, -92.5),))
                    self.assertNotIn("background_status", row)

    def test_zwave_rejects_malformed_and_keeps_controller_counters_separate(self):
        raw = {"messagesRX": 0}
        stats = Obj(
            data=raw,
            messages_rx=0,
            nak=0,
            can=2,
            timeout_ack=3,
            timeout_response=4,
            timeout_callback=5,
        )
        controller = Obj(data={"statistics": raw}, statistics=stats)
        for invalid in (True, None, "99", -129, 128, float("nan"), float("inf"), 2**60):
            stats.background_rssi = Obj(
                timestamp=invalid,
                channel_0=Obj(current=invalid, average=0),
                channel_1=Obj(current=0, average=invalid),
            )
            self.assertEqual(
                zwave_row(controller, 1),
                {
                    "family": "zwave",
                    "source": "Controller 1",
                    "state": "reported",
                    "rx": 0,
                    "nak": 0,
                    "can": 2,
                    "timeout_ack": 3,
                    "timeout_response": 4,
                    "timeout_callback": 5,
                    "background_dbm": ((1, 0),),
                },
            )
        (
            stats.nak,
            stats.can,
            stats.timeout_ack,
            stats.timeout_response,
            stats.timeout_callback,
        ) = True, -1, 2**53, 1.2, "3"
        stats.background_rssi = Obj(
            timestamp=1800000000000, channel_0=Obj(current=None, average=-99)
        )
        self.assertEqual(
            zwave_row(controller, 1),
            {"family": "zwave", "source": "Controller 1", "state": "reported", "rx": 0},
        )

    def test_zwave_long_range_settings_do_not_create_readings(self):
        ctrl = Obj(
            data={
                "supportsLongRange": True,
                "supportsLongRangeAutoChannelSelection": True,
                "maxLongRangePowerlevel": 12.3,
                "maxPayloadSize": 46,
                "maxPayloadSizeLR": 150,
                "private": "do-not-export",
            }
        )
        for code in range(256):
            ctrl.data["longRangeChannel"] = code
            row = zwave_row(ctrl, 2)
            self.assertEqual(row["state"], "no_data")
            self.assertNotIn("do-not-export", repr(row))
            caps = dict(
                long_range=True,
                auto_channel=True,
                max_tx_dbm=12.3,
                explorer_bytes=46,
                lr_bytes=150,
            )
            if code in (0, 1, 2, 255):
                caps["channel"] = code
            self.assertEqual(row["controller_info"], caps)
        for flag in (None, 0, 1, "true", False):
            ctrl.data["supportsLongRange"] = flag
            caps = zwave_row(ctrl, 2)["controller_info"]
            self.assertEqual(
                caps,
                {
                    "explorer_bytes": 46,
                    **({"long_range": False} if flag is False else {}),
                },
            )

    def test_zwave_controller_metadata_limits_and_replacement(self):
        ctrl = Obj(
            data={
                "supportsLongRange": True,
                "longRangeChannel": 255,
                "supportsLongRangeAutoChannelSelection": False,
            }
        )
        for n in range(-100, 301):
            ctrl.data["maxLongRangePowerlevel"] = n / 10
            self.assertEqual(
                zwave_row(ctrl, 1)["controller_info"],
                dict(long_range=True, auto_channel=False, max_tx_dbm=n / 10),
            )
        for bad in (
            None,
            True,
            30.1,
            -10.1,
            1.01,
            float("nan"),
            float("inf"),
            "secret",
            [],
        ):
            ctrl.data.update(maxLongRangePowerlevel=bad, longRangeChannel=bad)
            self.assertEqual(
                zwave_row(ctrl, 1)["controller_info"],
                dict(long_range=True, auto_channel=False),
            )
        for bad in (None, True, 0, 256, "1", 1.0, []):
            ctrl.data.update(maxPayloadSize=bad, maxPayloadSizeLR=bad)
            self.assertEqual(
                zwave_row(ctrl, 1)["controller_info"],
                dict(long_range=True, auto_channel=False),
            )
        ctrl.data.update(maxPayloadSize=1, maxPayloadSizeLR=255)
        ctrl.statistics = Obj(data={}, messages_rx=9)
        ctrl.data["statistics"] = {"messagesRX": 99}
        self.assertEqual(
            zwave_row(ctrl, 1),
            dict(family="zwave", source="Controller 1", state="no_data"),
        )

    def test_zwave_native_default_statistics_are_not_measurements(self):
        controller = Obj(data={}, statistics=Obj(messages_tx=0, messages_rx=0))
        self.assertEqual(
            zwave_row(controller, 1),
            {"family": "zwave", "state": "no_data", "source": "Controller 1"},
        )

    def test_public_matter_projection(self):
        replay(
            lambda attrs, available: matter_rows(
                [endpoint_record(attrs, available=available)]
            ),
            lambda rows: matter_rows(
                endpoint_record(attrs, available=available) for attrs, available in rows
            ),
        )

    def test_limits_distinguish_registry_size_from_loaded_gateways(self):
        def lookup(domain, **kwargs):
            return {
                "zha": [Obj(state="loaded")] * 2,
                "matter": [Obj(disabled_by="user")] * 9,
            }.get(domain, [])

        cache = MeshCache(Obj(config_entries=Obj(async_entries=lookup)))
        cache.refresh(at=90, steady=0)
        rows = {r["family"]: r for r in cache.rows(74)}
        self.assertEqual(rows["zigbee"]["cache_limit"], "gateways")
        self.assertEqual(rows["matter"]["cache_limit"], "registry")
        self.assertTrue(all("cache_limit" not in row for row in cache.rows(75)))
        [row] = matter_rows([None] * 257)
        self.assertEqual(row["cache_limit"], "nodes")

    def test_matter_large_bridge_shares_budget_with_other_nodes(self):
        bridge = endpoint_record({"0/53/36": 0, "65534/53/36": 42, "65534/54/4": -60})
        bridge.endpoints = dict.fromkeys([*range(4094), 65534])
        other = endpoint_record({"0/54/4": -78})
        offline = endpoint_record({"0/54/4": -1}, available=False)
        offline.endpoints = dict.fromkeys(range(4097))
        expected = (
            dict(
                family="matter_thread",
                state="reported",
                channels=(),
                cca_reports=1,
                cca_errors=(0, 42),
            ),
            dict(
                family="matter_wifi",
                state="reported",
                rssi_dbm=(-78, -60),
                rssi_reports=2,
            ),
        )
        for nodes in ([bridge, other, offline], [offline, other, bridge]):
            self.assertEqual(matter_rows(nodes), expected)
            other.endpoints[1] = None
            self.assertEqual(
                matter_rows(nodes),
                (dict(family="matter", state="partial", cache_limit="endpoints"),),
            )
            del other.endpoints[1]
            self.assertEqual(matter_rows(nodes), expected)

    def test_matter_inconsistent_endpoint_count_discards_all_results(self):
        class Changed(dict):
            def __iter__(self):
                yield 0
                yield 1
                raise AssertionError("Reader exceeded the declared size plus one")

        class Short(dict):
            def __iter__(self):
                yield 0

        node = endpoint_record({"0/53/0": 20})
        for mapping in (Changed({0: None}), Short.fromkeys(range(3))):
            node.endpoints = mapping
            self.assertEqual(
                matter_rows([node]), (dict(family="matter", state="unavailable"),)
            )

    def test_matter_rejects_excess_before_any_endpoint_walk(self):
        class Guarded(dict):
            def __iter__(self):
                raise AssertionError("Over-budget server traversed")

        small = endpoint_record({})
        small.endpoints = Guarded({0: None})
        large = endpoint_record({})
        large.endpoints = Guarded.fromkeys(range(4096))
        for nodes in ([small, large], [large, small]):
            self.assertEqual(
                matter_rows(nodes),
                (dict(family="matter", state="partial", cache_limit="endpoints"),),
            )

    def test_matter_diagnostic_bounds_and_independent_fields(self):
        for attrs in (
            {"0/54/4": -121, "0/54/3": 65535, "0/54/5": 0xFFFFFFFF, "0/54/6": None},
            {"0/53/38": True, "0/53/54": -1, "0/53/36": 2**32, "0/55/2": 2**64},
            {"0/54/3": 0, "0/54/5": -1, "0/54/6": False},
        ):
            self.assertEqual(
                matter_rows([endpoint_record(attrs)]),
                ({"family": "matter", "state": "no_data"},),
            )
        nodes = [
            endpoint_record({"0/53/38": 0, "0/53/54": 2**32 - 1, "0/55/2": 2**64 - 1}),
            endpoint_record({"0/54/5": 0, "0/54/6": 2**32 - 2}),
            endpoint_record({"0/54/4": -120, "0/54/5": 3}),
            endpoint_record({"0/54/3": 36, "0/53/38": 8}, available=False),
        ]
        self.assertEqual(
            matter_rows(nodes),
            (
                {
                    "family": "matter_thread",
                    "state": "reported",
                    "channels": (),
                    "cca_reports": 0,
                    "busy_reports": 1,
                    "fcs_reports": 1,
                    "busy_errors": (0, 0),
                    "fcs_errors": (2**32 - 1, 2**32 - 1),
                },
                {
                    "family": "matter_wifi",
                    "state": "reported",
                    "rssi_dbm": (-120, -120),
                    "rssi_reports": 1,
                    "beacons_lost_reports": 2,
                    "beacons_received_reports": 1,
                    "beacons_lost": (0, 3),
                    "beacons_received": (2**32 - 2, 2**32 - 2),
                },
                {"family": "matter_ethernet", "state": "reported", "wired_reports": 1},
            ),
        )

    def test_matter_counts_nodes_once_per_valid_field_across_endpoints(self):
        bridge = endpoint_record(
            {
                "0/53/0": 15,
                "1/53/0": 22,
                "0/53/36": 9,
                "1/53/36": 0,
                "1/53/38": 0,
                "0/53/54": True,
                "1/53/54": 2**32,
                "0/54/3": 6,
                "1/54/3": 6,
                "0/54/4": -80,
                "1/54/4": -45,
                "0/54/5": None,
                "1/54/5": 0,
                "0/54/6": 0,
                "1/54/6": 3,
            }
        )
        bridge.endpoints = {0: None, 1: None}
        others = [
            endpoint_record({"0/53/38": 3, "0/54/3": 1, "0/54/6": 2**32 - 1})
            for _ in range(255)
        ]
        for nodes in ([bridge, *others], [*others, bridge]):
            thread, wifi = matter_rows(nodes)
            self.assertEqual(thread["channel_reports"], 1)
            self.assertEqual(thread["channels"], (15, 22))
            self.assertEqual(thread["channel_nodes"], ((15, 1), (22, 1)))
            self.assertEqual(wifi["channel_nodes"], ((1, 255), (6, 1)))
            self.assertEqual(thread["cca_reports"], 1)
            self.assertEqual(thread["busy_reports"], 256)
            self.assertNotIn("fcs_reports", thread)
            self.assertEqual(wifi["channel_reports"], 256)
            self.assertEqual(wifi["rssi_dbm"], (-80, -45))
            for key in (
                "rssi_reports",
                "beacons_lost_reports",
                "beacons_received_reports",
            ):
                self.assertEqual(wifi[key], 1)

    def test_thread_role_uses_only_cached_diagnostics_on_eligible_endpoints(self):
        class Cache(dict):
            def get(self, key, default=None):
                if key.split("/", 1)[1] not in allowed:
                    raise AssertionError("Unexpected Matter attribute")
                visited.append(key)
                return super().get(key, default)

        visited = []
        allowed = {
            "53/0",
            "53/1",
            "53/36",
            "53/38",
            "53/54",
            "54/3",
            "54/4",
            "54/5",
            "54/6",
            "55/2",
        }
        node = endpoint_record(Cache({"0/53/0": 15, "0/53/1": 5, "1/53/1": 2}))
        node.endpoints = {0: object(), 1: object()}
        [row] = matter_rows([node])
        self.assertEqual(row["thread_roles"], ((5, 1),))
        self.assertEqual(visited.count("0/53/1"), 1)
        self.assertNotIn("1/53/1", visited)
        node.read_attribute.assert_not_called()

    def test_thread_roles_are_per_node_and_require_matching_endpoint_channels(self):
        for code in (*range(256), -1, True, False, None, "5", 5.0, []):
            [row] = matter_rows([endpoint_record({"0/53/0": 11, "0/53/1": code})])
            expected = ((code, 1),) if type(code) is int and 1 <= code <= 6 else None
            self.assertEqual(row.get("thread_roles"), expected)
            self.assertEqual(row["channels"], (11,))
        for channel in (None, 10, 27, True, 11.0):
            [row] = matter_rows([endpoint_record({"0/53/0": channel, "0/53/1": 5})])
            self.assertEqual(row, {"family": "matter", "state": "no_data"})
        bridge = endpoint_record(
            {
                "0/53/1": 6,
                "1/53/0": 23,
                "2/53/0": 11,
                "2/53/1": 2,
                "3/53/0": 26,
                "3/53/1": 2,
                "4/53/0": 12,
                "4/53/1": 4,
            }
        )
        bridge.endpoints = dict.fromkeys(range(5))
        peer = endpoint_record({"0/53/0": 17, "0/53/1": 2})
        offline = endpoint_record({"0/53/0": 21, "0/53/1": 5}, available=False)
        for nodes in ([bridge, peer, offline], [offline, peer, bridge]):
            [row] = matter_rows(nodes)
            self.assertEqual(row["thread_roles"], ((2, 2), (4, 1)))
            self.assertEqual(row["channel_reports"], 2)

    def test_matter_channel_signals_require_both_values_on_the_same_endpoint(self):
        class Once(dict):
            def get(self, key, default=None):
                if key in seen:
                    raise AssertionError(f"Second read of {key}")
                seen.add(key)
                return super().get(key, default)

        bridge = endpoint_record(
            Once(
                {
                    "0/54/3": 6,
                    "0/54/4": -75,
                    "1/54/3": 6,
                    "1/54/4": -52,
                    "2/54/3": 44,
                    "2/54/4": -120,
                    "3/54/3": 1,
                    "3/54/4": True,
                    "4/54/4": 0,
                    "4/54/3": None,
                    "5/54/3": 65535,
                    "5/54/4": -22,
                }
            )
        )
        bridge.endpoints = dict.fromkeys(range(6))
        peer = endpoint_record({"0/54/3": 6, "0/54/4": -84})
        unavailable = endpoint_record({"0/54/3": 6, "0/54/4": -94}, available=False)
        for records in ([bridge, peer, unavailable], [peer, unavailable, bridge]):
            seen = set()
            [row] = matter_rows(records)
            self.assertEqual(row["rssi_dbm"], (-120, 0))
            self.assertEqual(row["channel_nodes"], ((1, 1), (6, 2), (44, 1)))
            self.assertEqual(
                row["channel_rssi_dbm"], ((6, 2, -84, -52), (44, 1, -120, -120))
            )
            self.assertEqual(row["rssi_reports"], 2)
            self.assertEqual(len([k for k in seen if k.endswith("/54/4")]), 6)
        for channel, rssi in ((1, 0), (65534, -120), (11, -51)):
            [row] = matter_rows([endpoint_record({"0/54/3": channel, "0/54/4": rssi})])
            self.assertEqual(row["channel_rssi_dbm"], ((channel, 1, rssi, rssi),))
        for invalid in (None, -121, 1, True, "-81", -80.5):
            bridge = endpoint_record({"0/54/3": 1, "0/54/4": invalid, "1/54/4": -61})
            bridge.endpoints = {0: None, 1: None}
            [row] = matter_rows([bridge])
            self.assertEqual(row["channel_rssi_dbm"], ())
            self.assertEqual(row["rssi_dbm"], (-61, -61))

    def test_matter_channel_signals_follow_visible_channels_in_both_orders(self):
        attrs = {}
        for ep in range(4096):
            attrs[f"{ep}/54/3"] = ep + 1
            if ep != 1:
                attrs[f"{ep}/54/4"] = -ep % 120 - 120
        bridge = endpoint_record(attrs)
        for order in (range(4096), reversed(range(4096))):
            bridge.endpoints = dict.fromkeys(order)
            [row] = matter_rows([bridge])
            self.assertEqual(row["channels"], tuple(range(1, 17)))
            self.assertEqual(row["rssi_reports"], 1)
            self.assertEqual(
                row["channel_rssi_dbm"],
                tuple(
                    (ep + 1, 1, attrs[f"{ep}/54/4"], attrs[f"{ep}/54/4"])
                    for ep in range(16)
                    if ep != 1
                ),
            )
            bridge.endpoints[4096] = None
            self.assertEqual(
                matter_rows([bridge]),
                (dict(family="matter", state="partial", cache_limit="endpoints"),),
            )

    def test_matter_versions_require_a_channel_on_the_same_endpoint(self):
        for code in range(256):
            node = endpoint_record({"0/54/2": code, "0/54/3": 6})
            [wifi] = matter_rows([node])
            self.assertEqual(
                wifi.get("wifi_versions"), ((code, 1),) if code <= 6 else None
            )
        for value in (True, False, None, "3", 3.0, -1):
            [wifi] = matter_rows([endpoint_record({"0/54/2": value, "0/54/3": 1})])
            self.assertNotIn("wifi_versions", wifi)
        for channel in (None, 0, 65535, False):
            [row] = matter_rows([endpoint_record({"0/54/2": 3, "0/54/3": channel})])
            self.assertEqual(row, {"family": "matter", "state": "no_data"})
        bridge = endpoint_record(
            {
                "0/54/2": 3,
                "1/54/3": 6,
                "2/54/2": 5,
                "2/54/3": 6,
                "3/54/2": 5,
                "3/54/3": 44,
                "4/54/2": 0,
                "4/54/3": 36,
            }
        )
        bridge.endpoints = dict.fromkeys(range(5))
        peer = endpoint_record({"0/54/2": 5, "0/54/3": 6})
        offline = endpoint_record({"0/54/2": 2, "0/54/3": 11}, available=False)
        for nodes in ([bridge, peer, offline], [offline, peer, bridge]):
            [row] = matter_rows(nodes)
            self.assertEqual(row["wifi_versions"], ((0, 1), (5, 2)))
            self.assertEqual(row["channel_nodes"], ((6, 2), (36, 1), (44, 1)))
            self.assertEqual(row["channel_reports"], 2)

    def test_matter_channel_only_and_overflow(self):
        nodes = [endpoint_record({"0/54/3": i}) for i in range(17, 0, -1)]
        row = {
            "family": "matter_wifi",
            "state": "reported",
            "channels": tuple(range(1, 17)),
            "channel_reports": 16,
            "channel_nodes": tuple((i, 1) for i in range(1, 17)),
        }
        self.assertEqual(matter_rows(nodes[1:]), (row,))
        self.assertEqual(
            matter_rows(nodes),
            ({**row, "channels_truncated": True, "channel_reports": 17},),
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
                    "channel_reports": 1,
                    "cca_reports": 1,
                    "cca_errors": (9, 9),
                },
                {
                    "family": "matter_wifi",
                    "state": "reported",
                    "rssi_dbm": (-63, -63),
                    "rssi_reports": 1,
                },
                {"family": "matter_ethernet", "state": "reported", "wired_reports": 1},
            ),
        )
        for node in nodes:
            node.read_attribute.assert_not_called()
        self.assertEqual(
            matter_rows([endpoint_record({})]),
            ({"family": "matter", "state": "no_data"},),
        )

    def test_history_is_provider_scoped_bounded_and_expires_without_replay(self):
        loaded = Obj(state="loaded")
        entries = [loaded]

        def lookup(domain, **kwargs):
            return entries if domain == "otbr" else []

        cache = MeshCache(Obj(config_entries=Obj(async_entries=lookup)))
        for tick in range(41):
            cache.refresh(at=1000 + tick * 30, steady=tick * 30)
        rows = cache.history(1200)
        self.assertEqual(len(rows["at"]), 40)
        self.assertEqual(rows["at"][0], 1030)
        self.assertEqual(rows["thread_router"], ((0, "loaded"),))
        self.assertNotIn("matter", rows)
        rows.clear()
        cache.refresh(at=2229, steady=1229)
        self.assertEqual(cache.history(1229)["at"][-1], 2200)
        entries.append(Obj(state="setup_retry"))
        cache.refresh(at=2230, steady=1230)
        self.assertEqual(
            cache.history(1230)["thread_router"], ((0, "loaded"), (39, "partial"))
        )
        self.assertEqual(cache.history(1260)["thread_router"][-1], (38, "partial"))
        self.assertIsNone(cache.history(1305))
        cache.refresh(at=2305, steady=1305)
        self.assertEqual(len(cache.history(1305)["at"]), 1)
        cache.refresh(at=2337, steady=1335)
        self.assertEqual(len(cache.history(1335)["at"]), 2)
        cache.refresh(at=2370, steady=1365)
        self.assertEqual(len(cache.history(1365)["at"]), 1)
        cache.refresh(at=1000, steady=5)
        self.assertEqual(len(cache.history(5)["at"]), 1)

    def helper_clients(self, first_matter=None):
        # Entries in these tests have no runtime_data. Only the helper
        # boundary can supply a client, including after a replacement.
        self.enterContext(
            patch.object(
                mesh_observations,
                "_zwave_client",
                lambda hass, entry: (entry.client, None),
            )
        )
        if first_matter:
            self.enterContext(
                patch.object(
                    mesh_observations,
                    "_matter_client",
                    lambda hass: first_matter().client,
                )
            )

    def test_client_connection_is_explicit_and_never_opens_disconnected_caches(self):
        class Client:
            connected = False

            @property
            def driver(self):
                raise AssertionError("Closed Z-Wave client accessed")

            @property
            def _nodes(self):
                raise AssertionError("Closed Matter client accessed")

        client = Client()
        client.connection = client
        entry = Obj(state="loaded", client=client)
        self.helper_clients(lambda: entry)

        def lookup(domain, **kwargs):
            return [entry] if domain in ("matter", "zwave_js") else []

        cache = MeshCache(Obj(config_entries=Obj(async_entries=lookup)))
        for t, connected in enumerate((False, None, 0, "offline", False)):
            client.connected = connected
            cache.refresh(at=100 + t * 30, steady=t * 30)
            rows = [r for r in cache.rows(t * 30) if r.get("source")]
            self.assertEqual(
                [r["source"] for r in rows], ["Controller 1", "Matter server 1"]
            )
            for row in rows:
                self.assertEqual(row["state"], "unavailable")
                if connected is False:
                    self.assertIs(row["server_connected"], False)
                else:
                    self.assertNotIn("server_connected", row)
        self.assertNotIn("server_connected", repr(cache.history(120)))
        self.assertNotIn("server_connected", repr(cache.rows(195)))

    def test_numbered_outages_do_not_follow_reused_slots_or_missed_checks(self):
        class Client:
            connected = False

        class Entry:
            state = "loaded"

            def __init__(self):
                client = Client()
                client.connection = Obj(connected=False)
                self.client = client

        servers = [Entry(), Entry(), Entry()]
        self.helper_clients(lambda: servers[0])
        controllers = [Entry(), Entry()]
        entries = {"matter": servers, "zwave_js": controllers}
        lookup = Mock(side_effect=lambda domain, **kw: entries.get(domain, []))
        cache = MeshCache(Obj(config_entries=Obj(async_entries=lookup)))

        def read(t):
            cache.refresh(at=1000 + t, steady=t)
            rows, history = cache.snapshot(t)
            self.assertNotIn("outage_revision", repr(history))
            revisions = {}
            for row in rows:
                if row["state"] == "unavailable":
                    revisions[row["source"]] = row["outage_revision"]
                    self.assertRegex(row["outage_revision"], r"^[0-9a-f]{16}$")
                else:
                    self.assertNotIn("outage_revision", row)
            self.assertEqual(len(set(revisions.values())), len(revisions))
            return revisions

        with patch.object(observation_clock, "suspend_epoch", return_value=1) as epoch:
            first = read(0)
            self.assertEqual(len(first), 3)
            self.assertEqual(read(29), first)
            self.assertEqual(lookup.call_count, 4)
            self.assertEqual(read(30), first)
            servers[1].state = "setup_retry"
            old_controller = ref(controllers[1])
            controllers[1] = Entry()
            self.assertIsNone(old_controller())
            changed = read(60)
            for name in ("Matter server 1", "Controller 1"):
                self.assertEqual(changed[name], first[name])
            self.assertNotIn("Matter server 3", changed)
            self.assertNotIn("Matter server 2", changed)
            self.assertNotIn(changed["Controller 2"], first.values())
            # A missed recovery or different symptom between two identical
            # snapshots must not revive the original selection.
            servers[0].client.connection.connected = True
            controllers[0].client.connected = True
            controllers[0].client.driver = Obj(controller=Obj(data={}))
            interim = read(90)
            self.assertNotEqual(interim["Matter server 1"], first["Matter server 1"])
            self.assertNotIn("Controller 1", interim)
            servers[0].client.connection.connected = False
            controllers[0].client.connected = False
            returned = read(120)
            for name in ("Matter server 1", "Controller 1"):
                self.assertNotIn(returned[name], first.values())
            self.assertNotIn("outage_revision", repr(cache.snapshot(195)))
            after_gap = read(195)
            self.assertTrue(set(after_gap.values()).isdisjoint(returned.values()))
            epoch.return_value = 2
            self.assertNotIn("outage_revision", repr(cache.snapshot(196)))
            resumed = read(225)
            self.assertTrue(set(resumed.values()).isdisjoint(after_gap.values()))
            old_client = ref(servers[0].client)
            servers[0].client = Entry().client
            self.assertIsNone(old_client())
            replaced = read(255)
            self.assertNotEqual(replaced["Matter server 1"], resumed["Matter server 1"])
            self.assertEqual(replaced["Controller 1"], resumed["Controller 1"])
            # The same client on a different entry also breaks continuity.
            new = Entry()
            new.client = controllers[0].client
            controllers[0] = new
            moved = read(285)
            self.assertNotEqual(moved["Controller 1"], replaced["Controller 1"])
            # A wall-clock jump separates the same observations just as it
            # separates the history chart.
            cache.refresh(at=1400, steady=315)
            self.assertTrue(set(read(315).values()).isdisjoint(moved.values()))

    def test_warning_without_a_referenceable_client_is_never_reused(self):
        class Entry:
            state = "loaded"

        self.helper_clients()

        entry = Entry()
        entry.client = Obj(connected=False)

        def lookup(domain, **kwargs):
            return [entry] if domain == "zwave_js" else []

        cache = MeshCache(Obj(config_entries=Obj(async_entries=lookup)))
        seen = set()
        for t in (0, 30, 60, 90):
            if t == 60:
                del entry.client
            cache.refresh(at=600 + t, steady=t)
            [row] = [r for r in cache.rows(t) if r.get("source") == "Controller 1"]
            self.assertEqual(row["state"], "unavailable")
            self.assertEqual("server_connected" in row, t < 60)
            seen.add(row["outage_revision"])
        self.assertEqual(len(seen), 4)

    def test_zwave_links_are_bounded_and_stay_with_their_controller(self):
        def device(key, via=None, owner="home", disabled=None):
            return Obj(
                id=key, via_device_id=via, config_entry_id=owner, disabled_by=disabled
            )

        roots = {
            "controller": device("controller"),
            "disabled": device("disabled", disabled="user"),
            "foreign": device("foreign", owner="elsewhere"),
            "nested": device("nested", "controller"),
            "loop": device("loop", "loop"),
        }
        registry = Obj(async_get=Mock(side_effect=lambda key, **kw: roots.get(key)))
        devices = [
            device("a", "missing"),
            device("b", "foreign"),
            device("c", "nested"),
            device("d", "loop"),
            device("e", "disabled"),
            device("f", "unused", disabled="user"),
            device("g", "unrelated", owner="elsewhere"),
        ]
        devices.extend(device(i, "controller") for i in range(MAX_NODES - len(devices)))
        devices.append(device("outside"))
        self.assertEqual(
            list(mesh_observations._zwave_roots(registry, devices, "home")),
            ["controller"],
        )
        self.assertEqual(
            [call.args[0] for call in registry.async_get.call_args_list],
            ["missing", "foreign", "nested", "loop", "disabled", "controller"],
        )
        for call in registry.async_get.call_args_list:
            self.assertEqual(
                call.kwargs,
                dict(include_child_devices=False, include_composite_devices=False),
            )

    def test_matter_rejects_an_inconsistent_inventory_before_reading_devices(self):
        class Untouched:
            @property
            def available(self):
                raise AssertionError("Traversed an unverified list")

        node = endpoint_record({"0/54/3": 11, "0/54/4": -67})
        client = Obj(connection=Obj(connected=True), _nodes={1: node})
        entry = Obj(client=client)
        self.helper_clients(lambda: entry)
        check = mesh_observations._MeshCheck(None, {})

        def read():
            return list(mesh_observations._read_matter(check, [entry]))

        for records in ([], [Untouched(), Untouched()], None):
            client.get_nodes = Mock(return_value=records)
            [failed] = read()
            self.assertEqual(failed["state"], "unavailable")
            self.assertIs(failed["node_list_unavailable"], True)
            self.assertNotIn("server_connected", failed)
            self.assertNotIn("channel_rssi_dbm", failed)
            client.get_nodes.assert_called_once_with()

        def resize():
            client._nodes[2] = node
            return [Untouched()]

        client.get_nodes = resize
        [failed] = read()
        self.assertIs(failed["node_list_unavailable"], True)
        del client._nodes[2]
        client.get_nodes = Mock(return_value=[node])
        [restored] = read()
        self.assertIn("channel_rssi_dbm", restored)
        self.assertNotIn("node_list_unavailable", restored)

    def test_interrupted_matter_list_expires_and_retries_only_when_due(self):
        class Client:
            connection = Obj(connected=True)
            _nodes = {1: endpoint_record({"0/54/3": 11, "0/54/4": -67})}

        class Entry:
            state = "loaded"
            client = Client()

        entry = Entry()
        self.helper_clients(lambda: entry)
        nodes = list(entry.client._nodes.values())
        entry.client.get_nodes = Mock(
            side_effect=[
                nodes,
                TimeoutError("private"),
                ConnectionResetError("private"),
                nodes,
            ]
        )

        def lookup(domain, **kwargs):
            return [entry] if domain == "matter" else []

        cache = MeshCache(Obj(config_entries=Obj(async_entries=lookup)))

        def read(t):
            cache.refresh(at=1000 + t, steady=t)
            rows, history = cache.snapshot(t)
            self.assertNotIn("private", repr((rows, history)))
            [row] = [r for r in rows if r.get("source")]
            return row

        before = read(0)
        failed = read(30)
        self.assertIs(failed["node_list_unavailable"], True)
        self.assertNotIn("server_connected", failed)
        self.assertNotIn("channel_rssi_dbm", failed)
        self.assertEqual(read(59)["check_age_s"], 29)
        self.assertEqual(entry.client.get_nodes.call_count, 2)
        self.assertEqual(read(60)["outage_revision"], failed["outage_revision"])
        restored = read(90)
        self.assertEqual(restored["channel_rssi_dbm"], before["channel_rssi_dbm"])
        self.assertNotIn("outage_revision", restored)
        self.assertEqual(
            cache.history(90)["matter"],
            ((0, "reported"), (1, "unavailable"), (3, "reported")),
        )
        for error in (asyncio.CancelledError, AssertionError, MemoryError):
            entry.client.get_nodes.side_effect = error
            with self.assertRaises(error):
                read(120)

    def test_matter_list_growth_cannot_extend_the_node_walk(self):
        class Changing:
            @property
            def available(self):
                if len(nodes) > 1:
                    raise AssertionError("Read a node added during the check")
                nodes.append(self)
                return False

        nodes = [Changing()]
        self.assertEqual(
            matter_rows(nodes), (dict(family="matter", state="unavailable"),)
        )

    def test_matter_size_guard_never_invokes_an_unknown_descriptor(self):
        class Client:
            connection = Obj(connected=True)

            @property
            def _nodes(self):
                raise AssertionError("Activated an unknown cache property")

            def get_nodes(self):
                raise AssertionError("Requested nodes without a size bound")

        entry = Obj(client=Client())
        self.helper_clients(lambda: entry)
        [row] = mesh_observations._read_matter(
            mesh_observations._MeshCheck(None, {}), [entry]
        )
        self.assertIs(row["node_list_unavailable"], True)

    def test_matter_invalid_endpoint_cache_tracks_the_numbered_warning(self):
        class Client:
            connection = Obj(connected=True)
            _nodes = {1: endpoint_record({"0/54/3": 11, "0/54/4": -67})}

            def get_nodes(self):
                return list(self._nodes.values())

        class Entry:
            state = "loaded"
            client = Client()

        self.helper_clients(lambda: entry)

        entry = Entry()

        def lookup(domain, **kwargs):
            return [entry] if domain == "matter" else []

        cache = MeshCache(Obj(config_entries=Obj(async_entries=lookup)))

        def read(t):
            cache.refresh(at=600 + t, steady=t)
            [row] = [r for r in cache.rows(t) if r.get("source") == "Matter server 1"]
            return row

        self.assertIn("channel_rssi_dbm", read(0))
        Client._nodes[1].endpoints = None
        failed = read(30)
        self.assertEqual(failed["state"], "unavailable")
        self.assertNotIn("server_connected", failed)
        self.assertNotIn("channel_rssi_dbm", failed)
        self.assertEqual(read(60)["outage_revision"], failed["outage_revision"])
        # A panel can miss the middle check while hidden. Returning to
        # the same symptom on the same client is still a new warning.
        with patch.object(entry.client, "get_nodes", return_value=[]):
            inventory = read(90)
            self.assertTrue(inventory["node_list_unavailable"])
            self.assertNotEqual(inventory["outage_revision"], failed["outage_revision"])
            self.assertEqual(read(120)["outage_revision"], inventory["outage_revision"])
        again = read(150)
        self.assertNotIn("node_list_unavailable", again)
        self.assertNotIn(
            again["outage_revision"],
            {failed["outage_revision"], inventory["outage_revision"]},
        )
        entry.client = Client()
        self.assertNotEqual(read(180)["outage_revision"], again["outage_revision"])
        Client._nodes[1].endpoints = {0: None}
        self.assertNotIn("outage_revision", read(210))

    def test_matter_transport_rows_disclose_first_server_limit(self):
        client = Obj(
            connection=Obj(connected=True),
            _nodes={1: endpoint_record({"0/53/0": 11, "0/54/4": -64})},
        )
        client.get_nodes = lambda: list(client._nodes.values())
        bridge = Obj(state="loaded", client=client)
        self.helper_clients(lambda: bridge)
        entries = [bridge, Obj(state="loaded")]
        cache = MeshCache(
            Obj(
                config_entries=Obj(
                    async_entries=lambda domain, **kw: (
                        entries if domain == "matter" else []
                    )
                )
            )
        )
        cache.refresh(at=100, steady=0)
        self.assertEqual(cache.history(0)["matter"][-1][1], "partial")
        rows = cache.rows(0)
        [limit] = [row for row in rows if row["family"] == "matter"]
        self.assertEqual(limit["cache_limit"], "first_server")
        self.assertEqual(limit["state"], "partial")
        self.assertNotIn("Matter server 2", {row.get("source") for row in rows})
        self.assertIn("matter_wifi", {row["family"] for row in rows})
        entries.pop()
        cache.refresh(at=130, steady=30)
        self.assertEqual(cache.history(30)["matter"][-1][1], "reported")
        client._nodes = {}
        cache.refresh(at=160, steady=60)
        self.assertEqual(cache.history(60)["matter"][-1][1], "no_data")
        self.assertNotIn("-64", repr(cache.history(60)))

    def test_resume_hides_cached_history_and_values_until_due(self):
        def lookup(domain, **kwargs):
            return [Obj(state="loaded")] if domain == "otbr" else []

        entries = Mock(side_effect=lookup)
        cache = MeshCache(Obj(config_entries=Obj(async_entries=entries)))
        with patch.object(observation_clock, "suspend_epoch", return_value=1) as epoch:
            cache.refresh(at=600, steady=0)
            cache.refresh(at=630, steady=30)
            rows, history = cache.snapshot(30)
            self.assertEqual(rows[-1]["routers"], 1)
            self.assertEqual(history["at"], (600, 630))
            epoch.return_value = 2
            epoch.reset_mock()
            rows, history = cache.snapshot(31)
            epoch.assert_called_once_with()
            self.assertIsNone(history)
            self.assertEqual(
                rows,
                tuple(
                    {"family": family, "state": "stale"}
                    for family in ("zigbee", "zwave", "matter", "thread_router")
                ),
            )
            cache.refresh(at=631, steady=31)
            self.assertEqual(entries.call_count, 8)
            self.assertIsNone(cache.history(59))
            # Even a wall adjustment masking the suspend must break history.
            cache.refresh(at=660, steady=60)
            self.assertEqual(entries.call_count, 12)
            rows, history = cache.snapshot(60)
            self.assertEqual(rows[-1]["routers"], 1)
            self.assertEqual(history, {"at": (660,), "thread_router": ((0, "loaded"),)})

    def test_resume_during_any_provider_discards_the_pass_and_throttles_recovery(self):
        for interrupt in ("zha", "zwave_js", "matter", "otbr"):
            with self.subTest(interrupt=interrupt):
                self._interrupt_provider(interrupt)

    def _interrupt_provider(self, interrupt):
        with patch.object(observation_clock, "suspend_epoch", return_value=1) as epoch:
            seen = []

            def lookup(domain, **kwargs):
                seen.append(domain)
                if domain == interrupt and interrupted:
                    epoch.return_value = 2
                return [Obj(state="loaded")] if domain == "otbr" else []

            cache = MeshCache(Obj(config_entries=Obj(async_entries=lookup)))
            interrupted = False
            cache.refresh(at=1000, steady=0)
            self.assertIsNotNone(cache.history(0))
            seen.clear()
            interrupted = True
            cache.refresh(at=1030, steady=30)
            self.assertEqual(seen[-1], interrupt)
            rows, history = cache.snapshot(31)
            self.assertIsNone(history)
            self.assertEqual(len(rows), 4)
            for row in rows:
                self.assertEqual(set(row), {"family", "state"})
                self.assertEqual(row["state"], "stale")
            seen.clear()
            cache.refresh(at=1059, steady=59)
            self.assertEqual(seen, [])
            interrupted = False
            cache.refresh(at=1060, steady=60)
            self.assertEqual(len(seen), 4)
            self.assertEqual(cache.history(60)["at"], (1060,))

    def test_mesh_check_expiry_hides_numbers_and_throttles_reads(self):
        entries = Mock(return_value=[])
        cache = MeshCache(Obj(config_entries=Obj(async_entries=entries)))
        self.assertEqual(cache.rows(120), ({"family": "mesh", "state": "waiting"},))
        cache.refresh(at=600, steady=120)
        self.assertEqual(entries.call_count, 4)
        self.assertIsNone(cache.history(120))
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

    def test_otbr_entry_lifecycle_never_opens_runtime_or_publishes_reasons(self):
        class Entry:
            disabled_by = None

            def __init__(self, state):
                self.state = Obj(value=state)

            @property
            def runtime_data(self):
                raise AssertionError("OTBR runtime must remain untouched")

            @property
            def reason(self):
                raise AssertionError("Do not read diagnostic strings")

        entries = []

        def lookup(domain, *, include_ignore):
            self.assertFalse(include_ignore)
            return entries if domain == "otbr" else []

        cache = MeshCache(Obj(config_entries=Obj(async_entries=lookup)))

        def read(t):
            cache.refresh(at=600 + t, steady=t)
            return cache.rows(t)[-1]

        states = (
            "setup_retry",
            "setup_error",
            "migration_error",
            "failed_unload",
            "setup_in_progress",
            "unload_in_progress",
            "not_loaded",
            "private-future-value",
        )
        for i, state in enumerate(states):
            entries[:] = [Entry(state), Entry(state), Obj(disabled_by="user")]
            row = read(i * 30)
            self.assertEqual(row["state"], "not_loaded")
            self.assertEqual(
                row["entry_states"], (("unknown" if state == states[-1] else state, 2),)
            )
            self.assertNotIn("routers", row)
        self.assertNotIn("private-future-value", repr(cache.rows(210)))
        entries[:] = [
            Entry("loaded"),
            Entry("setup_error"),
            Entry("setup_retry"),
            Entry("setup_retry"),
        ]
        mixed = read(240)
        self.assertEqual(mixed["routers"], 1)
        self.assertEqual(
            dict(mixed["entry_states"]), {"setup_error": 1, "setup_retry": 2}
        )
        entries.reverse()
        self.assertEqual(read(270)["entry_states"], mixed["entry_states"])
        self.assertNotIn("entry_states", cache.rows(345)[-1])
        entries[:] = [Entry("loaded")]
        self.assertNotIn("entry_states", read(300))
        self.assertEqual(
            cache.history(300)["thread_router"],
            ((0, "not_loaded"), (8, "partial"), (10, "loaded")),
        )
        entries[:] = [Entry("setup_retry")] * 5
        self.assertNotIn("entry_states", read(330))

    def test_mixed_coverage_is_bounded_and_recovers(self):
        loaded = Obj(state="loaded")
        retry = Obj(state="setup_retry")
        disabled = Obj(state="not_loaded", disabled_by="user")
        entries = [loaded, retry]

        def lookup(domain, *, include_ignore):
            self.assertFalse(include_ignore)
            if domain == "zha":
                raise RuntimeError("unavailable")
            return entries if domain == "otbr" else []

        cache = MeshCache(Obj(config_entries=Obj(async_entries=lookup)))

        def read(t):
            cache.refresh(at=600 + t, steady=t)
            self.assertEqual(cache.rows(t)[0]["state"], "unavailable")
            return cache.rows(t)[-1]

        mixed = read(0)
        self.assertEqual(
            (mixed["coverage"], mixed["loaded"], mixed["eligible"], mixed["routers"]),
            ("partial", 1, 2, 1),
        )
        entries[:] = [loaded, disabled]
        self.assertEqual(read(29)["coverage"], "partial")
        self.assertNotIn("coverage", read(30))
        for count in (3, 4):
            entries[:] = [loaded] * count + [disabled]
            row = read(count * 30)
            self.assertEqual(row["routers"], count)
            self.assertNotIn("coverage", row)
        entries[:] = [loaded] * 5
        row = read(150)
        self.assertEqual(row["state"], "partial")
        self.assertNotIn("eligible", row)
        self.assertEqual(row["cache_limit"], "enabled_entries")
        entries[:] = [disabled]
        self.assertEqual(read(180)["state"], "disabled")
        entries[:] = [retry]
        self.assertEqual(read(210)["state"], "not_loaded")
        entries[:] = [loaded, retry]
        read(240)
        for t in (239, 315):
            self.assertEqual(cache.rows(t)[-1]["state"], "stale")
            self.assertNotIn("loaded", cache.rows(t)[-1])
        entries[:] = [loaded]
        self.assertEqual(read(50)["routers"], 1)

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
