"""Tests for the passive receiver path projection, not a hardware census."""

import json
import unittest
from itertools import product
from types import SimpleNamespace

from custom_components.spectrum_observatory.observations import BluetoothCache
from custom_components.spectrum_observatory.receiver_paths import describe_paths

NOW = 1_800_000_000


def result(
    *,
    local=None,
    relays=(),
    wifi_enabled=True,
    ble_scanners=(),
    mesh=(),
    ha_signals=(),
    **changes,
):
    snapshot = {
        "wifi_hardware": None,
        "wifi_link": None,
        "ble": {"state": "not_setup"},
        "power_sources": [],
        "receiver_health": {"receivers": []},
        "sweep_sources": [],
        "radio_sources": [],
        "feed_enabled": True,
        **changes,
    }
    return describe_paths(
        snapshot,
        local_wifi=local,
        wifi_relays=relays,
        wifi_enabled=wifi_enabled,
        ble_scanners=ble_scanners,
        mesh=mesh,
        ha_signals=ha_signals,
    )


def index(report):
    return {(row["kind"], row["scope"], row["source"]): row for row in report["rows"]}


class ReceiverPathTests(unittest.TestCase):
    def test_disabled_signal_hint_is_anonymous_and_never_a_reading(self):
        def path(**changes):
            hint = {
                "state": "waiting",
                "disabled_signal": True,
                "owner": "private",
                **changes,
            }
            paths = result(ha_signals=[hint])
            return next(row for row in paths["rows"] if row["scope"] == "ha_entity")

        self.assertEqual(
            path(),
            {
                "kind": "ha_signal",
                "scope": "ha_entity",
                "state": "waiting",
                "source": None,
                "disabled_signal": True,
                "at": None,
                "basis": None,
            },
        )
        for changes in (
            {"selected": True},
            {"source": "HA signal 1"},
            {"reported_at": NOW},
            {"unit": "dB"},
            {"state": "disabled"},
            {"disabled_signal": "1"},
        ):
            self.assertNotIn("disabled_signal", path(**changes))

    def test_waiting_reason_is_fixed_and_requires_an_empty_selected_position(self):
        waiting = {"source": "HA signal 1", "selected": True, "state": "waiting"}

        def path(**changes):
            paths = result(
                ha_signals=[{**waiting, "waiting_reason": "missing", **changes}]
            )
            return index(paths)["ha_signal", "ha_entity", "HA signal 1"]

        for reason in (
            "missing",
            "disabled",
            "restored",
            "incompatible",
            "unknown",
            "unavailable",
            "invalid",
        ):
            row = path(waiting_reason=reason)
            self.assertEqual(row["waiting_reason"], reason)
            self.assertIsNone(row["at"])
            self.assertIsNone(row["basis"])
        for changes in (
            {"waiting_reason": "private-id"},
            {"waiting_reason": ["invalid"]},
            {"selected": False},
            {"selected": 1},
            {"reported_at": NOW},
            {"state": "reported", "reported_at": NOW, "signal_dbm": -63},
            {"state": "unavailable", "reported_at": NOW},
        ):
            self.assertNotIn("waiting_reason", path(**changes))

    def test_missing_selection_has_neither_identity_nor_a_measurement(self):
        paths = result(
            ha_signals=[
                {
                    "source": "HA signal 1",
                    "state": "waiting",
                    "selected": True,
                    "owner": "private-fixture",
                    "entity_id": "sensor.private",
                    "signal_dbm": -42,
                }
            ]
        )
        row = index(paths)["ha_signal", "ha_entity", "HA signal 1"]
        self.assertEqual(
            row,
            {
                "kind": "ha_signal",
                "scope": "ha_entity",
                "source": "HA signal 1",
                "state": "waiting",
                "selected": True,
                "basis": None,
                "at": None,
            },
        )

    def test_previous_sensor_report_projects_only_the_pair_for_a_current_sensor(self):
        prior = {"at": NOW - 10, "signal_dbm": -71.5}
        sensor = {
            "source": "HA signal 1",
            "state": "reported",
            "reported_at": NOW,
            "signal_dbm": -68,
            "previous_report": {**prior, "owner": "private-fixture"},
        }
        paths = result(
            ha_signals=[sensor, {**sensor, "state": "stale", "source": "HA signal 2"}]
        )
        current, stale = [row for row in paths["rows"] if row["kind"] == "ha_signal"]
        self.assertEqual(current["previous_report"], prior)
        self.assertNotIn("previous_report", stale)
        self.assertNotIn("signal_dbm", stale)
        self.assertNotIn("private-fixture", json.dumps(paths))

    def test_relative_reports_never_borrow_a_dbm_field_or_prior(self):
        sensor = {
            "source": "HA signal 1",
            "state": "reported",
            "reported_at": NOW,
            "unit": "dB",
            "signal_db": 0,
            "signal_dbm": -61,
            "previous_report": {"at": NOW - 2, "signal_db": -3.5, "owner": "private"},
        }
        paths = result(
            ha_signals=[
                sensor,
                {**sensor, "state": "stale"},
                {**sensor, "state": "unavailable", "reading_issue": "invalid"},
                {**sensor, "previous_report": {"at": NOW - 1, "signal_dbm": -70}},
            ]
        )
        current, stale, gap, other = [
            r for r in paths["rows"] if r["kind"] == "ha_signal_db"
        ]
        self.assertEqual(current["signal_db"], 0)
        self.assertEqual(current["previous_report"], {"at": NOW - 2, "signal_db": -3.5})
        self.assertEqual(gap["reading_issue"], "invalid")
        self.assertNotIn("previous_report", other)
        for row in (stale, gap):
            self.assertNotIn("signal_db", row)
            self.assertNotIn("previous_report", row)
        self.assertNotIn("signal_dbm", json.dumps(paths))
        self.assertNotIn("private", json.dumps(paths))

    def test_only_a_current_sensor_can_resume_and_never_with_a_prior(self):
        sensor = {
            "source": "HA signal 1",
            "state": "reported",
            "reported_at": NOW,
            "signal_dbm": -70,
            "resumed_after_gap": True,
            "previous_report": {"at": NOW - 2, "signal_dbm": -55},
        }
        paths = result(
            ha_signals=[
                sensor,
                {**sensor, "state": "stale"},
                {**sensor, "state": "unavailable"},
                {**sensor, "resumed_after_gap": "private"},
            ]
        )
        current, stale, gap, other = [
            r for r in paths["rows"] if r["kind"] == "ha_signal"
        ]
        self.assertIs(current["resumed_after_gap"], True)
        self.assertNotIn("previous_report", current)
        for row in (stale, gap, other):
            self.assertNotIn("resumed_after_gap", row)
        self.assertEqual(other["previous_report"], sensor["previous_report"])

    def test_signal_issue_codes_are_only_projected_for_known_outages(self):
        paths = result(
            ha_signals=[
                {
                    "source": f"HA signal {i}",
                    "state": state,
                    "reported_at": NOW,
                    "reading_issue": code,
                    "signal_dbm": -42,
                }
                for i, (state, code) in enumerate(
                    [
                        ("reported", "invalid"),
                        ("stale", "unknown"),
                        ("unavailable", "private-fixture"),
                        ("unavailable", ["invalid"]),
                        ("unavailable", "unknown"),
                        ("unavailable", "unavailable"),
                        ("unavailable", "invalid"),
                    ],
                    1,
                )
            ]
        )
        rows = [r for r in paths["rows"] if r["kind"] == "ha_signal"]
        self.assertEqual(
            [r.get("reading_issue") for r in rows],
            [None] * 4 + ["unknown", "unavailable", "invalid"],
        )
        self.assertNotIn("private-fixture", json.dumps(paths))
        self.assertFalse(any("signal_dbm" in r for r in rows[1:]))

    def test_mesh_routes_are_cache_checks_outside_rf_and_private_by_projection(self):
        diagnostic = {
            "family": "matter_thread",
            "state": "reported",
            "at": NOW,
            "channels": (20,),
            "cca_reports": 1,
            "source": "Matter server 1",
            "hidden": "private-fixture",
            "start_hz": 1,
        }
        paths = index(result(mesh=(diagnostic,)))
        row = paths["mesh_cache", "ha_mesh", "Matter server 1"]
        self.assertEqual(row["basis"], "cache_check")
        self.assertEqual(row["family"], "matter_thread")
        self.assertEqual(row["channels"], (20,))
        self.assertNotIn("hidden", row)
        self.assertNotIn("start_hz", row)
        self.assertEqual(paths["rf_power", "relay", None]["state"], "waiting")
        diagnostic.update(state="stale", source="private-fixture")
        stale = index(result(mesh=(diagnostic,)))["mesh_cache", "ha_mesh", None]
        self.assertNotIn("channels", stale)
        self.assertNotIn("cca_reports", stale)

    def test_matter_signal_groups_need_matching_counts_ranges_and_channels(self):
        readings = ((1, 2, -81, -51), (11, 1, -57, -57))

        def project(**changes):
            row = dict(
                family="matter_wifi",
                state="reported",
                source="Matter server 1",
                channels=(1, 11),
                channel_nodes=((1, 2), (11, 1)),
                channel_reports=3,
                rssi_dbm=(-82, -51),
                rssi_reports=3,
                channel_rssi_dbm=readings,
            )
            row.update(changes)
            return next(
                r for r in result(mesh=(row,))["rows"] if r["kind"] == "mesh_cache"
            )

        self.assertEqual(project()["channel_rssi_dbm"], readings)
        self.assertEqual(
            project(channel_reports=2, rssi_reports=2)["channel_rssi_dbm"], readings
        )
        self.assertEqual(project(channel_rssi_dbm=())["channel_rssi_dbm"], ())
        self.assertEqual(
            project(
                channels=(1,),
                channel_reports=2,
                channel_nodes=None,
                channel_rssi_dbm=readings[:1],
            )["channel_rssi_dbm"],
            readings[:1],
        )
        for groups in (
            None,
            [readings[0]],
            (list(readings[0]),),
            ((1, 1, -50),),
            readings[::-1],
            readings * 2,
            (readings[0], readings[0]),
            ((True, 1, -75, -75),),
            ((11, 2, -80, -71),),
            ((1, 0, -75, -75),),
            ((1, True, -75, -75),),
            ((6, 1, -74, -71),),
            ((1, 1, -70, -75),),
            ((1, 1, -83, -51),),
            ((1, 1, -81, -49),),
            ((1, 1, "private", -51),),
            ((1, 1, -60, -53.1),),
        ):
            row = project(channel_rssi_dbm=groups)
            self.assertNotIn("channel_rssi_dbm", row, groups)
            self.assertEqual(row["rssi_dbm"], (-82, -51))
            self.assertEqual(row["channel_nodes"], ((1, 2), (11, 1)))
        for change in (
            dict(family="matter_thread"),
            dict(family="zigbee"),
            dict(state="stale"),
            dict(state="unavailable"),
            dict(state="partial"),
            dict(channel_reports=None),
            dict(channel_nodes=None),
            dict(channels_truncated=True),
            dict(rssi_reports=2),
            dict(rssi_dbm=(0, -120)),
            dict(rssi_dbm=(-121, 0)),
            dict(rssi_dbm=(-82, True)),
            dict(rssi_reports=257),
            dict(rssi_dbm=None),
        ):
            self.assertNotIn("channel_rssi_dbm", project(**change), change)

    def test_matter_channel_counts_match_the_visible_channels(self):
        def project(**changes):
            row = dict(
                family="matter_thread",
                state="reported",
                at=NOW,
                channels=(11, 12),
                channel_reports=2,
                channel_nodes=((11, 1), (12, 2)),
            )
            row.update(changes)
            return index(result(mesh=(row,)))["mesh_cache", "ha_mesh", None]

        self.assertEqual(project()["channel_nodes"], ((11, 1), (12, 2)))
        for changes in (
            dict(state="stale"),
            dict(family="zigbee"),
            dict(channel_reports=True),
            dict(channel_reports=4),
            dict(channel_nodes=((11, 1),)),
            dict(channel_nodes=((11, 0), (12, 1))),
            dict(channel_nodes=((11, 3), (12, 1))),
            dict(channel_nodes=((11, True), (12, 1))),
            dict(channel_nodes=((11, 1), ["private", 1])),
            dict(channel_nodes=((11, 1), (13, 1))),
            dict(channels=(11, 11), channel_nodes=((11, 1), (11, 2))),
            dict(channels=(12, 11), channel_nodes=((12, 1), (11, 2))),
        ):
            self.assertNotIn("channel_nodes", project(**changes), changes)
        channels = tuple(range(1, 17))
        wifi = dict(
            family="matter_wifi",
            channels=channels,
            channel_nodes=tuple((ch, 1) for ch in channels),
            channel_reports=17,
        )
        self.assertNotIn("channel_nodes", project(**wifi))
        self.assertEqual(
            project(**wifi, channels_truncated=True)["channel_nodes"],
            wifi["channel_nodes"],
        )
        wifi.update(
            channel_nodes=tuple((ch, 256) for ch in channels), channel_reports=256
        )
        self.assertIn("channel_nodes", project(**wifi))
        self.assertNotIn("channel_nodes", project(**wifi, channels_truncated=True))

    def test_thread_roles_require_current_thread_channel_coverage(self):
        def project(**changes):
            row = dict(
                family="matter_thread",
                state="reported",
                at=NOW,
                channels=(11, 12),
                channel_reports=2,
                thread_roles=((1, 1), (6, 2)),
            )
            row.update(changes)
            return index(result(mesh=(row,)))["mesh_cache", "ha_mesh", None]

        self.assertEqual(project()["thread_roles"], ((1, 1), (6, 2)))
        for bad in (
            None,
            (),
            ((0, 1),),
            ((7, 1),),
            ((True, 1),),
            ((1, False),),
            ((2, 0),),
            ((2, 3),),
            ((1, 1), (1, 1)),
            ((5, 1), (3, 1)),
            (["private", 1],),
        ):
            self.assertNotIn("thread_roles", project(thread_roles=bad))
        for changes in (
            dict(channels=()),
            dict(channels=(11, 27)),
            dict(channels=(11,) * 17),
            dict(channel_reports=None),
            dict(family="matter_wifi"),
            dict(state="stale"),
        ):
            self.assertNotIn("thread_roles", project(**changes))

    def test_wifi_version_counts_are_bounded_by_channel_coverage(self):
        def project(**changes):
            row = dict(
                family="matter_wifi",
                state="reported",
                at=NOW,
                channels=(6, 11),
                channel_reports=2,
                wifi_versions=((0, 1), (5, 2)),
            )
            row.update(changes)
            return index(result(mesh=(row,)))["mesh_cache", "ha_mesh", None]

        self.assertEqual(project()["wifi_versions"], ((0, 1), (5, 2)))
        for bad in (
            None,
            (),
            ((0, 0),),
            ((False, 1),),
            ((5, True),),
            ((5, 3),),
            ((-1, 1),),
            ((7, 1),),
            ((1, 1), (1, 1)),
            ((6, 1), (0, 1)),
            (["private", 1],),
        ):
            self.assertNotIn("wifi_versions", project(wifi_versions=bad))
        for changes in (
            dict(channels=()),
            dict(channel_reports=None),
            dict(family="matter_thread"),
            dict(state="stale"),
        ):
            self.assertNotIn("wifi_versions", project(**changes))

    def test_matter_counts_require_a_current_matching_metric(self):
        def project(**changes):
            row = dict(
                family="matter_wifi",
                state="reported",
                at=NOW,
                channel_reports=3,
                channels=(),
                busy_reports=1,
                busy_errors=(0, 0),
                beacons_lost_reports=2,
                rssi_dbm=(-66, -66),
                rssi_reports=256,
            )
            row.update(changes)
            return index(result(mesh=(row,)))["mesh_cache", "ha_mesh", None]

        row = project()
        self.assertEqual(row["rssi_reports"], 256)
        self.assertNotIn("channel_reports", row)
        self.assertNotIn("busy_reports", row)
        self.assertNotIn("beacons_lost_reports", row)
        self.assertEqual(project(beacons_lost=(0, 0))["beacons_lost_reports"], 2)
        for bad in (0, -1, True, 257, None, "1", 1.0):
            self.assertNotIn("rssi_reports", project(rssi_reports=bad))
        for state in ("no_data", "stale", "partial", "unavailable"):
            self.assertNotIn("rssi_reports", project(state=state))

    def test_closed_server_flags_require_the_matching_alias_and_state(self):
        def project(family, source, state="unavailable", connected=False):
            row = dict(
                family=family,
                state=state,
                source=source,
                at=NOW,
                server_connected=connected,
                rssi_dbm=(-66, -66),
            )
            return next(
                r for r in result(mesh=(row,))["rows"] if r["kind"] == "mesh_cache"
            )

        for family, source in (
            ("matter", "Matter server 2"),
            ("zwave", "Controller 4"),
        ):
            row = project(family, source)
            self.assertIs(row["server_connected"], False)
            self.assertNotIn("rssi_dbm", row)
            for connected in (0, True, None, "false", []):
                self.assertNotIn(
                    "server_connected", project(family, source, connected=connected)
                )
            for state in ("reported", "stale", "partial", "no_data"):
                self.assertNotIn("server_connected", project(family, source, state))
        for family, source in (
            ("matter", "Controller 1"),
            ("zwave", "private"),
            ("matter_thread", "Matter server 1"),
            ("zigbee", None),
        ):
            self.assertNotIn("server_connected", project(family, source))

    def test_only_numbered_server_outages_can_carry_a_temporary_revision(self):
        marker = "fedcba9876543210"
        row = dict(
            family="matter",
            source="Matter server 4",
            state="unavailable",
            outage_revision=marker,
            at=NOW,
        )

        def project(**changes):
            return next(
                r
                for r in result(mesh=({**row, **changes},))["rows"]
                if r["kind"] == "mesh_cache"
            )

        self.assertEqual(project()["outage_revision"], marker)
        starting = dict(family="zwave", source="Controller 1", driver_not_ready=True)
        self.assertIs(project(**starting)["driver_not_ready"], True)
        for changes in (
            {"server_connected": False},
            {"source": None},
            {"source": "Controller 5"},
            {"family": "matter", "source": "Matter server 1"},
            {"state": "reported"},
            {"state": "stale"},
            {"driver_not_ready": 1},
            {"driver_not_ready": "true"},
        ):
            self.assertNotIn("driver_not_ready", project(**{**starting, **changes}))
        self.assertIs(
            project(node_list_unavailable=True)["node_list_unavailable"], True
        )
        for changes in (
            {"server_connected": False},
            {"source": None},
            {"family": "matter_wifi"},
            {"family": "zwave", "source": "Controller 1"},
            {"state": "stale"},
            {"state": "reported"},
            {"state": "partial"},
        ):
            self.assertNotIn(
                "node_list_unavailable", project(node_list_unavailable=True, **changes)
            )
        for invalid in (False, None, "true", 1, [], {}):
            self.assertNotIn(
                "node_list_unavailable", project(node_list_unavailable=invalid)
            )
        controller = project(
            family="zwave", source="Controller 1", server_connected=False
        )
        self.assertEqual(controller["outage_revision"], marker)
        for state in (
            "loaded",
            "partial",
            "stale",
            "reported",
            "no_data",
            "not_loaded",
        ):
            self.assertNotIn("outage_revision", project(state=state))
        for bad in (
            None,
            0,
            [],
            True,
            "0123456789abcdeg",
            "x" * 16,
            marker.upper(),
            marker + "0",
            marker[:-1],
        ):
            self.assertNotIn("outage_revision", project(outage_revision=bad))
        for bad in ("Controller 1", "Matter server 5", None, "private"):
            self.assertNotIn("outage_revision", project(source=bad))
        for family in ("matter_wifi", "thread_router", "zigbee", "zwave"):
            self.assertNotIn("outage_revision", project(family=family))

    def test_mesh_limit_codes_are_scoped_and_expire_with_the_check(self):
        def view(code, family="matter", state="partial"):
            row = dict(family=family, state=state, cache_limit=code, at=NOW)
            return index(result(mesh=(row,)))["mesh_cache", "ha_mesh", None]

        for code in (
            "nodes",
            "endpoints",
            "registry",
            "enabled_entries",
            "first_server",
        ):
            self.assertEqual(view(code)["cache_limit"], code)
        self.assertEqual(view("devices", "zwave")["cache_limit"], "devices")
        self.assertNotIn("cache_limit", view("first_server", "zwave"))
        self.assertNotIn("cache_limit", view("devices"))
        self.assertEqual(view("gateways", "zigbee")["cache_limit"], "gateways")
        for code in ("private", "gateways", None, [], 42):
            self.assertNotIn("cache_limit", view(code))
        for family in ("zigbee", "thread_router", "zwave", "matter_wifi"):
            self.assertNotIn("cache_limit", view("endpoints", family))
        for state in ("reported", "unavailable", "stale", "no_data"):
            self.assertNotIn("cache_limit", view("nodes", state=state))

    def test_entry_counts_require_valid_coverage_and_never_pass_private_text(self):
        row = dict(
            family="thread_router",
            state="loaded",
            routers=1,
            coverage="partial",
            loaded=1,
            eligible=3,
            at=NOW,
        )

        def project(**changes):
            return index(result(mesh=({**row, **changes},)))[
                "mesh_cache", "ha_mesh", None
            ]

        valid = (("setup_retry", 1), ("setup_error", 1))
        self.assertEqual(project(entry_states=valid)["entry_states"], valid)
        for invalid in (
            None,
            (),
            (("setup_retry", 1),),
            (("setup_error", 2), ("failed_unload", 1)),
            (("setup_retry", True), ("setup_error", 1)),
            (("private", 2),),
            (("setup_retry", 1), ("setup_retry", 1)),
            (("loaded", 2),),
            ("bad",),
            ([[], 2],),
        ):
            self.assertNotIn("entry_states", project(entry_states=invalid))
        for state in ("disabled", "stale", "not_configured", "waiting"):
            self.assertNotIn("entry_states", project(state=state, entry_states=valid))
        self.assertNotIn("entry_states", project(entry_states=valid, coverage=None))

    def test_zigbee_role_counts_must_match_the_possible_union_of_readings(self):
        def project(**changes):
            row = dict(
                family="zigbee",
                state="reported",
                at=NOW,
                lqi=(0, 100),
                rssi_dbm=(-82, -61),
                lqi_reports=5,
                rssi_reports=3,
            )
            row.update(changes)
            return index(result(mesh=(row,)))["mesh_cache", "ha_mesh", None]

        roles = {"routers": 1, "end_devices": 3, "unknown": 1}
        for total in range(10):
            counts = {**roles, "unknown": total - 4}
            self.assertEqual(
                project(device_roles=counts).get("device_roles"),
                counts if 5 <= total <= 8 else None,
            )
        for changes in (
            dict(state="no_data"),
            dict(state="stale"),
            dict(family="matter_thread"),
            dict(lqi_reports=None),
            dict(lqi_reports=False),
            dict(lqi=None),
        ):
            self.assertNotIn("device_roles", project(device_roles=roles, **changes))
        for bad in (
            None,
            [],
            {**roles, "unknown": True},
            {**roles, "private": 1},
            {**roles, "routers": -1},
            {"routers": 0, "end_devices": 0, "unknown": 5},
        ):
            self.assertNotIn("device_roles", project(device_roles=bad))

    def test_zha_metadata_cannot_promote_no_data_or_survive_expiry(self):
        fields = dict(network_channel=20, tx_power_dbm=0)
        metrics = dict(rssi_dbm=(-82, -61), lqi=(0, 30), rssi_reports=3, lqi_reports=5)
        for state, expected in (
            ("reported", {**fields, **metrics}),
            ("no_data", fields),
            ("stale", {}),
            ("unavailable", {}),
            ("disabled", {}),
        ):
            diagnostic = dict(family="zigbee", state=state, at=NOW, **fields, **metrics)
            row = index(result(mesh=(diagnostic,)))["mesh_cache", "ha_mesh", None]
            self.assertEqual(row["state"], state)
            self.assertEqual(
                {key: row[key] for key in fields | metrics if key in row}, expected
            )

    def test_zwave_controller_info_needs_a_current_anonymous_source(self):
        info = dict(long_range=True, channel=2, max_tx_dbm=-2.5, lr_bytes=101)

        def project(**changes):
            row = dict(
                family="zwave",
                source="Controller 1",
                state="no_data",
                at=NOW,
                controller_info={**info, "private": "secret", "auto_channel": 1},
            )
            row.update(changes)
            return next(
                r for r in result(mesh=(row,))["rows"] if r["kind"] == "mesh_cache"
            )

        self.assertEqual(project()["controller_info"], info)
        self.assertEqual(project(state="reported")["controller_info"], info)
        for changes in (
            dict(state="stale"),
            dict(state="unavailable"),
            dict(source="private"),
            dict(controller_info=[]),
            dict(controller_info={"private": True}),
            dict(family="zigbee"),
        ):
            self.assertNotIn("controller_info", project(**changes))

    def test_zwave_driver_fields_never_survive_stale_or_cross_family(self):
        fields = dict(
            nak=0,
            can=2,
            timeout_ack=0,
            timeout_response=1,
            timeout_callback=2,
            background_average_dbm=((1, -80),),
            background_dbm=((1, -83),),
            background_status=((0, "saturated"),),
            background_updated_ms=1800000000000,
        )
        base = dict(
            family="zwave", state="reported", source="Controller 1", at=NOW, **fields
        )
        for changes in (
            {},
            {"state": "stale"},
            {"state": "unavailable"},
            {"family": "zigbee"},
        ):
            rows = result(mesh=({**base, **changes},))
            row = next(row for row in rows["rows"] if row["kind"] == "mesh_cache")
            self.assertEqual(
                {k: row[k] for k in fields if k in row}, {} if changes else fields
            )

    def test_cached_advertiser_tx_power_cannot_create_a_signal(self):
        base = {
            "source": "BLE scanner 1",
            "state": "reported",
            "at": NOW,
            "check_age_s": 0,
            "selected_age_s": 60,
            "cached_tx_dbm": 0,
        }
        for change in (
            {},
            {"state": "partial"},
            {"state": "stale"},
            {"selected_age_s": -1},
            {"selected_age_s": 61},
            {"selected_age_s": True},
            *({"cached_tx_dbm": v} for v in (-127, 127, False, 1.5, "8")),
        ):
            rows = index(result(ble_scanners=({**base, **change},)))
            row = rows["ble_scanner", "ha", "BLE scanner 1"]
            self.assertNotIn("selected_dbm", row)
            self.assertEqual("cached_tx_dbm" in row, not change, change)

    def test_selected_count_must_agree_with_the_scanner_state(self):
        base = {
            "source": "BLE scanner 1",
            "state": "reported",
            "at": NOW,
            "check_age_s": 0,
            "selected_age_s": 60,
            "selected_count": 2048,
        }

        def project(**changes):
            rows = index(result(ble_scanners=({**base, **changes},)))
            return rows["ble_scanner", "ha", "BLE scanner 1"].get("selected_count")

        self.assertEqual(project(), 2048)
        self.assertEqual(project(state="no_selected", selected_count=0), 0)
        for invalid in (False, True, 0, -1, 2049, 1.5, "1"):
            self.assertIsNone(project(selected_count=invalid))
        for state in ("no_selected", "partial", "stale"):
            self.assertIsNone(project(state=state))
        self.assertIsNone(project(selected_age_s=61))
        self.assertIsNone(project(state="no_selected", selected_count=False))

    def test_scanner_signal_count_agrees_with_selection_and_newest_reading(self):
        base = {
            "source": "BLE scanner 1",
            "state": "reported",
            "at": NOW,
            "check_age_s": 0,
            "selected_age_s": 60,
            "selected_count": 3,
            "selected_signal_count": 2,
        }

        def project(**changes):
            rows = index(result(ble_scanners=({**base, **changes},)))
            return rows["ble_scanner", "ha", "BLE scanner 1"].get(
                "selected_signal_count"
            )

        self.assertEqual(project(), 2)
        self.assertEqual(project(selected_signal_count=0), 0)
        self.assertEqual(project(selected_dbm=-60, selected_signal_count=3), 3)
        self.assertEqual(
            project(state="no_selected", selected_count=0, selected_signal_count=0), 0
        )
        for invalid in (None, False, True, 1.5, "1", -1, 3, 4):
            self.assertIsNone(project(selected_signal_count=invalid))
        self.assertIsNone(project(selected_dbm=-60, selected_signal_count=0))
        self.assertIsNone(project(state="no_selected", selected_count=0))
        self.assertIsNone(
            project(state="no_selected", selected_count=0, selected_signal_count=False)
        )
        self.assertIsNone(project(selected_count=None))
        self.assertIsNone(project(selected_age_s=61))
        for state in ("partial", "stale"):
            self.assertIsNone(project(state=state))

    def test_earlier_signal_requires_a_distinct_in_window_measured_report(self):
        base = dict(
            source="BLE scanner 1",
            state="reported",
            at=NOW,
            check_age_s=0,
            selected_age_s=3,
            selected_count=2,
            selected_signal_count=1,
            earlier_signal_dbm=-63.5,
            earlier_signal_age_s=60,
            cached_tx_dbm=0,
        )

        def project(**changes):
            rows = index(result(ble_scanners=({**base, **changes},)))
            return rows["ble_scanner", "ha", "BLE scanner 1"]

        row = project()
        self.assertEqual(row.get("earlier_signal_dbm"), -63.5)
        self.assertEqual(row["earlier_signal_age_s"], 60)
        self.assertEqual(row["cached_tx_dbm"], 0)
        self.assertNotIn("selected_dbm", row)
        for invalid in (
            {"selected_dbm": -42},
            {"selected_dbm": 127},
            {"selected_count": 1},
            {"selected_signal_count": 0},
            {"selected_signal_count": True},
            {"state": "no_selected"},
            {"state": "partial"},
            {"state": "stale"},
            *(
                {"earlier_signal_age_s": x}
                for x in (None, "5", False, 2, 3, 60.01, float("nan"))
            ),
            *(
                {"earlier_signal_dbm": x}
                for x in (None, "private", True, -127, 0, 21, 127, float("nan"))
            ),
        ):
            with self.subTest(invalid=invalid):
                row = project(**invalid)
                self.assertNotIn("earlier_signal_dbm", row)
                self.assertNotIn("earlier_signal_age_s", row)

    def test_selected_scanner_signal_needs_a_current_record(self):
        base = {
            "source": "BLE scanner 1",
            "state": "reported",
            "at": NOW,
            "check_age_s": 0,
            "selected_age_s": 60,
            "selected_dbm": -72,
        }
        for extra in (
            {"state": "stale"},
            {"state": "partial"},
            {"selected_age_s": 60.1},
            {"selected_age_s": False},
            {"selected_dbm": 0},
            {"selected_dbm": -127},
            {"selected_dbm": True},
            {"selected_dbm": "private"},
        ):
            with self.subTest(extra=extra):
                rows = index(result(ble_scanners=({**base, **extra},)))
                self.assertNotIn(
                    "selected_dbm", rows["ble_scanner", "ha", "BLE scanner 1"]
                )

    def test_bluetooth_scanner_compatibility_matrix(self):
        """Cross the observable API fields, not hardware model names."""
        cases = product(
            ("active", "passive", "auto", None),
            ("usb", "uart", "remote", "unknown"),
            ("complete", "omitted", "duplicate", "unavailable"),
            ("selected", "other", "anonymous", "empty"),
            (False, True),
        )
        for mode, kind, roster, selection, reverse in cases:
            with self.subTest(
                mode=mode,
                kind=kind,
                roster=roster,
                selection=selection,
                reverse=reverse,
            ):
                self.check_scanner_profile(mode, kind, roster, selection, reverse)

    def check_scanner_profile(self, mode, kind, roster, selection, reverse):
        cache = BluetoothCache(enabled=True)
        target = SimpleNamespace(
            source="private-target",
            current_mode=SimpleNamespace(value=mode),
            details=SimpleNamespace(scanner_type=SimpleNamespace(value=kind)),
        )
        other = SimpleNamespace(source="private-other")
        initial = [other, target] if reverse else [target, other]
        cache.record([], scanners=2, at=NOW, steady=100, scanner_inventory=initial)
        source = {"selected": target.source, "other": other.source}.get(selection)
        infos = (
            []
            if selection == "empty"
            else [
                SimpleNamespace(
                    time=104, source=source, rssi=-61, address="private-address"
                )
            ]
        )
        inventory = {
            "complete": [target, other],
            "omitted": [other],
            "duplicate": [target, other, target],
            "unavailable": None,
        }[roster]
        cache.record(
            iter(infos),
            scanners=2,
            at=NOW + 5,
            steady=105,
            scanner_inventory=inventory,
            scanner_state="unavailable" if inventory is None else None,
        )
        current = cache.snapshot(105)
        self.assertEqual(current["count"], len(infos))
        self.assertEqual(current["strongest_dbm"], -61 if infos else None)

        def rows(at):
            view = result(ble=cache.snapshot(at), ble_scanners=cache.scanner_paths(at))
            self.assertNotIn("private-", json.dumps(view))
            return {r["source"]: r for r in view["rows"] if r["kind"] == "ble_scanner"}

        projected = rows(105)
        first, second = "BLE scanner 1", "BLE scanner 2"
        if reverse:
            first, second = second, first
        if roster == "complete":
            self.assertEqual(set(projected), {first, second})
        elif roster == "unavailable":
            self.assertEqual(set(projected), {None})
            self.assertEqual(projected[None]["state"], "unavailable")
        else:
            self.assertEqual(set(projected), {second, None})
            self.assertEqual(projected[None]["state"], "partial")

        # Restore the full list in reverse registration order. A retained
        # report must still describe the right scanner without a new sample.
        cache.record(
            infos,
            scanners=2,
            at=NOW + 10,
            steady=110,
            scanner_inventory=reversed(initial),
        )
        restored = rows(110)
        self.assertEqual(set(restored), {first, second})
        self.assertEqual(restored[first].get("mode"), mode)
        self.assertEqual(
            restored[first].get("scanner_type"), None if kind == "unknown" else kind
        )
        for alias, selected in ((first, "selected"), (second, "other")):
            expected = (
                "reported"
                if selection == selected
                else "partial"
                if selection == "anonymous"
                else "no_selected"
            )
            self.assertEqual(restored[alias]["state"], expected)
            self.assertEqual(
                restored[alias].get("selected_age_s"),
                6 if expected == "reported" else None,
            )
            self.assertEqual(
                restored[alias].get("selected_dbm"),
                -61 if expected == "reported" else None,
            )
            if alias in projected:
                self.assertEqual(projected[alias]["state"], expected)
        self.assertEqual(cache.signal_history(110)[-1], {"at": NOW + 10})
        expired = rows(150)
        self.assertEqual(set(expired), {first, second})
        for row in expired.values():
            self.assertEqual(row["state"], "stale")
            self.assertFalse({"mode", "scanner_type", "selected_age_s"} & row.keys())

    def test_connection_slots_require_a_current_connectable_scanner_and_valid_pair(
        self,
    ):
        row = dict(
            source="BLE scanner 1",
            state="no_selected",
            at=NOW,
            check_age_s=0,
            connectable=True,
            connection_slots=3,
            free_slots=0,
            allocated=["private"],
            connection_attempts=0,
        )

        def project(**extra):
            data = index(result(ble_scanners=({**row, **extra},)))
            return data["ble_scanner", "ha", extra.get("source", row["source"])]

        self.assertEqual(project()["free_slots"], 0)
        self.assertEqual(project(state="partial")["connection_slots"], 3)
        self.assertNotIn("allocated", project())
        self.assertEqual(project()["connection_attempts"], 0)
        self.assertEqual(
            project(state="partial", free_slots=None, connection_attempts=6)[
                "connection_attempts"
            ],
            6,
        )
        for extra in (
            dict(source=None),
            dict(connectable=False),
            dict(connectable=1),
            dict(state="stale"),
            dict(state="unavailable"),
            *(
                dict(connection_attempts=value)
                for value in (True, 1.0, -1, 2**32, "private")
            ),
        ):
            self.assertNotIn("connection_attempts", project(**extra))
        for extra in (
            dict(source=None),
            dict(connectable=False),
            dict(connectable=1),
            dict(state="stale"),
            dict(free_slots=4),
            dict(connection_slots=0),
            dict(free_slots=None),
            dict(free_slots=True),
        ):
            self.assertFalse(
                {"connection_slots", "free_slots"} & project(**extra).keys()
            )

    def test_scanner_rows_project_only_known_context_and_are_not_rf_paths(self):
        diagnostic = {
            "source": "BLE scanner 1",
            "state": "no_selected",
            "at": NOW - 1,
            "check_age_s": 2,
            "mode": "passive",
            "requested_mode": "auto",
            "scanner_type": "remote",
            "hidden": "fixture-must-not-publish",
            "connectable": False,
            "scan_state": "connecting",
        }
        rows = index(result(ble_scanners=(diagnostic,)))
        self.assertEqual(
            rows["ble_scanner", "ha", "BLE scanner 1"],
            {
                "kind": "ble_scanner",
                "scope": "ha",
                "source": "BLE scanner 1",
                "state": "no_selected",
                "at": NOW - 1,
                "basis": "check",
                "check_age_s": 2,
                "mode": "passive",
                "requested_mode": "auto",
                "scanner_type": "remote",
                "connectable": False,
                "scan_state": "connecting",
            },
        )
        for invalid in (
            {"state": "stale"},
            {"requested_mode": "private", "mode": []},
            {"requested_mode": False, "mode": "private"},
        ):
            filtered = index(result(ble_scanners=({**diagnostic, **invalid},)))
            row = filtered["ble_scanner", "ha", "BLE scanner 1"]
            self.assertFalse({"requested_mode", "mode"} & row.keys())
        for invalid in (
            {"state": "stale"},
            {"scan_state": "private"},
            {"scan_state": []},
        ):
            filtered = index(result(ble_scanners=({**diagnostic, **invalid},)))
            self.assertNotIn(
                "scan_state", filtered["ble_scanner", "ha", "BLE scanner 1"]
            )
        for extra in (
            {"state": "stale"},
            {"connectable": 1},
            {"connectable": "private"},
        ):
            filtered = index(result(ble_scanners=({**diagnostic, **extra},)))
            self.assertNotIn(
                "connectable", filtered["ble_scanner", "ha", "BLE scanner 1"]
            )
        self.assertEqual(rows["rf_power", "relay", None]["state"], "waiting")

    def test_wifi_interface_flags_remain_context_not_coverage(self):
        counts = {"up": 0, "down": 1, "unknown": 1}
        inventory = {
            "state": "unavailable",
            "checked_at": NOW - 4,
            "interfaces": {"state": "partial", "counts": counts},
        }
        paths = index(result(wifi_hardware=inventory))
        interface = paths["wifi_interface", "core", None]
        self.assertEqual(
            interface,
            {
                "kind": "wifi_interface",
                "scope": "core",
                "source": None,
                "state": "partial",
                "at": NOW - 4,
                "basis": "check",
                "counts": counts,
            },
        )
        self.assertEqual(paths["wifi_inventory", "core", None]["state"], "unavailable")
        self.assertEqual(paths["rf_power", "relay", None]["state"], "waiting")
        for enabled, expected in ((True, "stale"), (False, "disabled")):
            inventory["interfaces"]["state"] = "stale"
            paths = index(result(wifi_enabled=enabled, wifi_hardware=inventory))
            interface = paths["wifi_interface", "core", None]
            self.assertEqual(interface["state"], expected)
            self.assertNotIn("counts", interface)

    def test_first_poll_is_distinct_from_disabled_and_no_scanner(self):
        initial = result()
        self.assertEqual(initial["version"], 1)
        paths = index(initial)
        self.assertEqual(paths["wifi_interface", "core", None]["state"], "waiting")
        self.assertEqual(paths["wifi_cache", "core", None]["state"], "waiting")
        self.assertEqual(paths["ble_cache", "ha", None]["state"], "not_setup")
        self.assertEqual(paths["rf_power", "relay", None]["state"], "waiting")
        paths = index(
            result(
                wifi_enabled=False,
                feed_enabled=False,
                ble={"state": "no_scanner", "measured_at": NOW},
            )
        )
        self.assertEqual(paths["wifi_cache", "core", None]["state"], "disabled")
        self.assertEqual(paths["wifi_inventory", "core", None]["state"], "disabled")
        self.assertEqual(paths["rf_power", "relay", None]["state"], "disabled")
        self.assertEqual(paths["ble_cache", "ha", None]["state"], "no_scanner")
        self.assertEqual(paths["ble_cache", "ha", None]["basis"], "check")

    def test_driver_inventory_counters_and_empty_wifi_cache_are_independent(self):
        local = {
            "state": "waiting",
            "backend": "nl80211",
            "measured_at": NOW,
            "interfaces": [
                {"name": "hidden-interface", "survey": [{"noise_dbm": -91}]}
            ],
        }
        report = result(
            local=local,
            wifi_hardware={
                "state": "reported",
                "checked_at": NOW - 2,
                "bands": [{"phy": 9}],
            },
            wifi_link={
                "state": "checked",
                "checked_at": NOW - 1,
                "links": [{"state": "reported", "id": "hidden-link"}],
            },
        )
        paths = index(report)
        self.assertEqual(paths["wifi_inventory", "core", None]["state"], "reported")
        self.assertEqual(paths["wifi_inventory", "core", None]["at"], NOW - 2)
        self.assertEqual(paths["wifi_cache", "core", None]["state"], "no_recent")
        self.assertEqual(paths["wifi_survey", "core", None]["state"], "reported")
        self.assertEqual(paths["wifi_link", "core", None]["state"], "reported")
        self.assertEqual(paths["rf_power", "relay", None]["state"], "waiting")
        self.assertNotIn("hidden-", str(report))
        self.assertNotIn("noise_dbm", str(report))

    def test_survey_requires_a_current_adapter_check(self):
        for state in (
            "unknown",
            "stale",
            "no_interface",
            "sleeping",
            "unsupported",
            "no_iw",
        ):
            with self.subTest(state=state):
                reading = {
                    "state": state,
                    "measured_at": NOW,
                    "interfaces": [{"survey": [{"noise_dbm": -91, "busy_pct": 5}]}],
                }
                report = result(local=reading, relays=({**reading, "id": "relay"},))
                self.assertNotIn("wifi_survey", [row["kind"] for row in report["rows"]])

    def test_multi_channel_noise_is_survey_evidence_without_channel_details(self):
        reading = {
            "state": "unavailable",
            "measured_at": NOW,
            "interfaces": [
                {
                    "state": "unavailable",
                    "survey": [],
                    "noise_by_channel": [
                        {"frequency_mhz": 2412, "noise_dbm": None},
                        {"frequency_mhz": 5180, "noise_dbm": 0},
                    ],
                }
            ],
        }
        report = result(local=reading)
        self.assertTrue(index(report)["wifi_cache", "core", None]["has_survey"])
        self.assertEqual(
            index(report)["wifi_survey", "core", None]["state"], "reported"
        )
        self.assertNotIn("5180", repr(report))
        reading["state"] = "stale"
        self.assertNotIn(("wifi_survey", "core", None), index(result(local=reading)))

    def test_channel_airtime_alone_counts_without_disclosing_the_durations(self):
        rows = [
            {"frequency_mhz": 2412},
            {"frequency_mhz": 5180, "airtime_ms": {"active": 500, "tx": 0}},
        ]
        source = {
            "state": "waiting",
            "measured_at": NOW,
            "interfaces": [{"airtime_by_channel": rows, "survey": []}],
        }
        reading = result(local=source)
        self.assertEqual(
            index(reading)[("wifi_survey", "core", None)]["state"], "reported"
        )
        self.assertNotIn("5180", repr(reading))
        self.assertNotIn("airtime_ms", repr(reading))
        source["state"] = "stale"
        self.assertNotIn(("wifi_survey", "core", None), index(result(local=source)))

    def test_multi_channel_busy_requires_an_interval_for_survey_evidence(self):
        rows = [
            {"frequency_mhz": 2412, "busy_issue": "baseline"},
            {"frequency_mhz": 5180, "busy_issue": "no_reading"},
        ]
        local = {
            "state": "waiting",
            "measured_at": NOW,
            "interfaces": [{"survey": [], "busy_by_channel": rows}],
        }
        key = ("wifi_survey", "core", None)
        self.assertNotIn(key, index(result(local=local)))
        rows[0] = {"frequency_mhz": 2412, "active_ms": 500, "busy_ms": 0}
        self.assertEqual(index(result(local=local))[key]["state"], "reported")
        self.assertNotIn("busy_ms", repr(result(local=local)))
        local["state"] = "stale"
        self.assertNotIn(key, index(result(local=local)))

    def test_current_survey_is_independent_of_cache_access(self):
        for state, expected in (
            ("fresh", "reported"),
            ("waiting", "no_recent"),
            ("unavailable", "unavailable"),
        ):
            with self.subTest(state=state):
                point = {"noise_dbm": None, "busy_pct": 0}
                reading = {
                    "state": state,
                    "measured_at": NOW,
                    "interfaces": [{"state": state, "survey": [point]}],
                }
                paths = index(result(local=reading))
                self.assertEqual(paths["wifi_cache", "core", None]["state"], expected)
                self.assertEqual(
                    paths["wifi_survey", "core", None]["state"], "reported"
                )
                point["busy_pct"] = None
                self.assertNotIn(
                    ("wifi_survey", "core", None), index(result(local=reading))
                )

                point["channel_times_ms"] = {"active": 100, "ext_busy": 0}
                self.assertEqual(
                    index(result(local=reading))["wifi_survey", "core", None]["state"],
                    "reported",
                )
                del point["channel_times_ms"]
                point["channel_scan_ms"] = {"active": 100, "scan": 0}
                self.assertEqual(
                    index(result(local=reading))["wifi_survey", "core", None]["state"],
                    "reported",
                )
                del point["channel_scan_ms"]
                point["airtime_ms"] = {"active": 100, "tx": 0}
                self.assertEqual(
                    index(result(local=reading))["wifi_survey", "core", None]["state"],
                    "reported",
                )

    def test_relay_alias_collisions_do_not_merge_different_measurements(self):
        alias = "fixture-bridge"
        sample = {"id": alias, "state": "fresh", "measured_at": NOW}
        report = result(
            relays=({**sample, "state": "waiting", "interfaces": [], "backend": "iw"},),
            power_sources=[
                {
                    **sample,
                    "state": "learning",
                    "start_hz": 90_000_000,
                    "end_hz": 91_000_000,
                    "unit": "dBFS",
                }
            ],
            receiver_health={
                "receivers": [
                    {"id": alias, "state": "reporting"},
                    {"id": "expected-fixture", "state": "missing"},
                ]
            },
            sweep_sources=[{**sample, "backend": "sigmf", "covered_hz": 1_000_000}],
            radio_sources=[
                {
                    **sample,
                    "medium": "example-fsk",
                    "metrics": {"snr_db": 8},
                    "center_hz": 900_000_000,
                }
            ],
        )
        paths = index(report)
        self.assertEqual(len(paths), len(report["rows"]))
        self.assertCountEqual(
            [row["kind"] for row in report["rows"] if row["source"] == alias],
            ["wifi_cache", "rf_power", "rf_survey", "radio_metrics"],
        )
        self.assertEqual(paths["wifi_cache", "relay", alias]["basis"], "report")
        self.assertEqual(paths["rf_power", "relay", alias]["start_hz"], 90_000_000)
        self.assertEqual(
            paths["rf_power", "relay", "expected-fixture"]["state"], "missing"
        )
        self.assertEqual(paths["rf_survey", "relay", alias]["basis"], "survey_end")
        self.assertEqual(paths["rf_survey", "relay", alias]["covered_hz"], 1_000_000)
        radio = paths["radio_metrics", "relay", alias]
        self.assertEqual(radio["medium"], "example-fsk")
        self.assertNotIn("metrics", radio)
        self.assertNotIn("center_hz", radio)

    def test_stale_spectra_retain_timestamp_but_not_current_band_claims(self):
        alias = "expired-fixture"
        old = {"id": alias, "state": "stale", "measured_at": NOW - 80}
        paths = index(
            result(
                power_sources=[
                    {
                        **old,
                        "start_hz": 90_000_000,
                        "end_hz": 91_000_000,
                        "unit": "dBFS",
                    }
                ],
                sweep_sources=[{**old, "backend": "sigmf", "covered_hz": 1_000_000}],
            )
        )
        for kind in ("rf_power", "rf_survey"):
            row = paths[kind, "relay", alias]
            self.assertEqual((row["state"], row["at"]), ("stale", NOW - 80))
            self.assertTrue(
                row.keys().isdisjoint({"start_hz", "end_hz", "covered_hz", "unit"})
            )
        self.assertEqual(paths["rf_survey", "relay", alias]["method"], "sigmf")

    def test_cache_survey_availability_is_local_to_each_path(self):
        cache = {
            "state": "waiting",
            "id": "same",
            "measured_at": NOW,
            "interfaces": [{"name": "private-fixture", "survey": []}],
        }
        measured = {"survey": [{"noise_dbm": -92}]}
        relay = {**cache, "interfaces": [measured]}
        for alias in ("same", "independent"):
            report = result(local=cache, relays=({**relay, "id": alias},))
            rows = index(report)
            self.assertFalse(rows["wifi_cache", "core", None]["has_survey"])
            self.assertTrue(rows["wifi_cache", "relay", alias]["has_survey"])
            self.assertNotIn("private-fixture", repr(report))
            self.assertNotIn(("wifi_survey", "core", None), rows)
            self.assertNotIn(("rf_power", "relay", alias), rows)
        old = index(result(local={**relay, "state": "stale"}))
        self.assertNotIn("has_survey", old["wifi_cache", "core", None])

    def test_checked_link_without_readings_does_not_claim_coverage(self):
        for links, expected in (
            ([{"state": "no_association"}], "no_data"),
            ([{"state": "unavailable"}], "unavailable"),
        ):
            with self.subTest(links=links):
                reading = {"state": "checked", "checked_at": NOW, "links": links}
                paths = index(result(wifi_link=reading))
                self.assertEqual(paths["wifi_link", "core", None]["state"], expected)
