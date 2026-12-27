"""Exercise the actual relay projection with synthetic operating-system replies."""

import json
import time
import unittest
from argparse import Namespace
from dataclasses import replace
from unittest.mock import patch

from collectors import upload, wifi_cache
from custom_components.spectrum_observatory import observations, wifi_link
from custom_components.spectrum_observatory.nl80211 import (
    ChainSignal,
    StationLink,
    StationModulation,
    StationRate,
    StationSnapshot,
)
from custom_components.spectrum_observatory.remote_wifi import RemoteWifiFeed

CACHE = {"state": "no_interface", "interfaces": []}
FRAME = {**CACHE, "source": "relay", "measured_at": 100}
ROW = {
    "state": "reported",
    "id": "radio-2",
    "ack_dbm": -72,
    "interval_reason": "no_counters",
}


def report(*rows):
    return {**FRAME, "station": {"state": "checked", "links": list(rows)}}


class StationAdmission(unittest.TestCase):
    @staticmethod
    def full_tid_rows():
        maximum = 2**53 - 1
        counts = [
            {
                "tid": i,
                "rx_msdu": maximum,
                "tx_msdu": maximum,
                "retries": maximum,
                "failed": maximum,
            }
            for i in range(17)
        ]
        return [
            {"id": f"radio-{i}", "state": "reported", "tid_stats": counts}
            for i in range(1, 5)
        ]

    def test_tid_stats_full_four_link_report_stays_bounded(self):
        rows = self.full_tid_rows()
        payload = wifi_cache._station_frame({"state": "checked", "links": rows})
        wire = json.dumps({**FRAME, **payload}, separators=(",", ":"))
        self.assertLess(len(wire), 10 * 1024)
        feed = RemoteWifiFeed()
        feed.accept(json.loads(wire), 100)
        self.assertEqual(feed.summary(100)[0]["station"]["links"], rows)

    def test_large_cache_and_tid_counts_share_one_bounded_post(self):
        rows = self.full_tid_rows()
        station = wifi_cache._station_frame({"state": "checked", "links": rows})
        args = Namespace(
            stdout=False,
            ha_url="https://example.invalid",
            allow_insecure_loopback=False,
        )
        with (
            patch.object(upload.os, "getenv", return_value="x" * 32),
            patch.object(upload, "build_opener") as opener,
        ):
            post = upload.make_output(args, smaller_frames=wifi_cache._smaller_frames)
        send = opener.return_value.open
        send.return_value.__enter__.return_value.status = 202
        for size, relative_only in (
            (1, False),
            (200, False),
            (244, False),
            (256, False),
            (256, True),
        ):
            levels = ("80/100",) if relative_only else ("80/100", "-55.5 dBm")
            channels = observations.parse_wifi_cache(
                "".join(
                    f"BSS fixture\nfreq: {frequency}\nsignal: {level}\nlast seen: 1 ms ago\n"
                    for frequency in range(5005, 5005 + size * 5, 5)
                    for level in levels
                )
            )
            interfaces = [
                {
                    "name": row["id"],
                    "state": "fresh",
                    "channels": channels,
                    "survey": [],
                }
                for row in rows
            ]
            frame = {
                **FRAME,
                "kind": "wifi_cache",
                "backend": "nl80211",
                "state": "fresh",
                "interfaces": interfaces,
                "count": size * len(levels) * 4,
                **station,
            }
            original = upload._encode(frame)
            legacy = {k: v for k, v in frame.items() if k != "station_tid_stats"}
            if size == 200:
                # The optional counters alone would cause a 413.
                self.assertLessEqual(len(upload._encode(legacy)), 128 * 1024)
                self.assertGreater(len(original), 128 * 1024)
            send.reset_mock()
            with self.subTest(size=size, levels=levels), patch("sys.stderr") as stderr:
                if size == 256 and not relative_only:
                    with self.assertRaisesRegex(OSError, "128 KiB"):
                        post(frame)
                    send.assert_not_called()
                    continue
                with patch.object(upload, "_encode", wraps=upload._encode) as encode:
                    post(frame)
                    if size == 1:
                        encode.assert_called_once_with(frame)
                send.assert_called_once()
                body = send.call_args.args[0].data
                self.assertLessEqual(len(body), 128 * 1024)
                self.assertEqual(upload._encode(frame), original)
                if size == 1:
                    self.assertEqual(body, original)
                if size == 200:
                    stdout = upload.make_output(
                        Namespace(stdout=True),
                        smaller_frames=wifi_cache._smaller_frames,
                    )
                    with patch("builtins.print") as output:
                        stdout(frame)
                    output.assert_called_once_with(original.decode(), flush=True)
                if size == 244:
                    self.assertIn(
                        "omitting all traffic ID counts",
                        str(stderr.write.call_args_list),
                    )
                else:
                    stderr.write.assert_not_called()
                expected, actual = RemoteWifiFeed(), RemoteWifiFeed()
                expected.accept(legacy if size == 244 else frame, 100)
                actual.accept(json.loads(body), 100)
                self.assertEqual(actual.summary(100), expected.summary(100))

    def test_tid_stats_validate_before_admission_and_expire_with_link(self):
        first = {"tid": 0, "rx_msdu": 0}
        last = {"tid": 16, "failed": 2**53 - 1}
        feed = RemoteWifiFeed()

        def submit(rows, alias="radio-2"):
            feed.accept({**report(ROW), "station_tid_stats": {alias: rows}}, 100)

        with self.assertRaises(ValueError):
            submit([first], "radio-3")
        for bad in (
            None,
            {},
            [],
            [1],
            [{}],
            [{"tid": 1}],
            [{"rx_msdu": 0}],
            [first, first],
            [first] * 18,
            [{**first, "peer": 0}],
            *([{**first, "tid": x}] for x in (False, -1, 17, 0.0, "1", None, [])),
            *([{**first, "failed": x}] for x in (False, -1, 2**53, 0.0, "1", None, [])),
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                submit(bad)
        submit([last, first])
        last["failed"] = 0
        [link] = feed.summary(100)[0]["station"]["links"]
        self.assertEqual(link["tid_stats"], [first, {"tid": 16, "failed": 2**53 - 1}])
        self.assertEqual(
            feed.summary(100 + wifi_link.LINK_STALE_S)[0]["station"],
            {"state": "stale", "links": []},
        )

    def test_link_revisions_are_optional_unique_and_never_promote_empty_metrics(self):
        idle = {"id": "radio-3", "state": "no_metrics"}
        legacy = report(ROW, idle)
        revisions = {"radio-2": 1, "radio-3": 2**53 - 1}
        links = [{**row, "link_revision": revisions[row["id"]]} for row in (ROW, idle)]
        frame = wifi_cache._station_frame({"state": "checked", "links": links})
        self.assertEqual(frame["station"], legacy["station"])
        self.assertEqual(frame["station_link_revision"], revisions)
        feed = RemoteWifiFeed()
        for invalid in (
            None,
            {},
            {"missing": 8},
            {"radio-2": 1, "radio-3": 1},
            *({"radio-2": x} for x in (False, 1.0, "1", 0, -1, 2**53, [])),
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                feed.accept({**legacy, "station_link_revision": invalid}, 100)
        with self.assertRaises(ValueError):
            feed.accept(
                {
                    **report(ROW, {**idle, "state": "ambiguous"}),
                    "station_link_revision": revisions,
                },
                100,
            )
        feed.accept({**FRAME, **frame}, 100)
        self.assertEqual(feed.summary(100)[0]["station"]["links"], links)

    def test_activity_only_counts_omissions_from_live_contributing_reports(self):
        feed = RemoteWifiFeed()
        epoch = wifi_cache.observation_clock.suspend_epoch()
        waiting = [
            {"name": f"test{i}", "state": "waiting", "channels": []} for i in range(4)
        ]
        empty = dict(FRAME, state="waiting", interfaces=waiting, interface_total=9)
        feed.accept(empty, 100)
        channels = observations.parse_wifi_cache(
            "BSS fixture\nfreq: 2412\nsignal: -64 dBm\nlast seen: 1 ms ago\n"
        )
        rows = [*waiting[:3], {"name": "test3", "state": "fresh", "channels": channels}]
        frame = dict(FRAME, source="one", state="fresh", interfaces=rows)
        feed.accept(frame, 100)
        legacy = feed.trend_sample(100, epoch)
        self.assertEqual((legacy.count, legacy.omitted), (1, 0))
        feed.accept(dict(frame, measured_at=101, interface_total=6), 101)
        changed = feed.trend_sample(101, epoch)
        self.assertEqual(changed.contributors, legacy.contributors)
        self.assertEqual(changed.omitted, 2)
        feed.accept(dict(frame, source="two", measured_at=110, interface_total=5), 110)
        for at, count, omitted in ((110, 2, 3), (146, 1, 1), (155, None, 0)):
            sample = feed.trend_sample(at, epoch)
            self.assertEqual(sample.count, feed.count_update(at, epoch)[0])
            self.assertEqual((sample.count, sample.omitted), (count, omitted))
        reset = feed.trend_sample(110, epoch + 1)
        self.assertEqual((reset.count, reset.omitted), (None, 0))
        self.assertFalse(reset.contributors)

    def test_cache_start_cannot_extend_lifetime_or_consume_a_rejected_timestamp(self):
        feed = RemoteWifiFeed()
        data = {
            **FRAME,
            "state": "fresh",
            "interfaces": [
                {
                    "name": "test0",
                    "state": "fresh",
                    "channels": [
                        {
                            "frequency_mhz": 2412,
                            "count": 1,
                            "median_dbm": -60,
                            "strongest_dbm": -60,
                        }
                    ],
                }
            ],
        }
        epoch = wifi_cache.observation_clock.suspend_epoch()
        data["interfaces"][0]["channel_revision"] = 9999
        feed.accept(data, 100)
        initial = feed.summary(100)[0]["interfaces"][0]["channel_revision"]
        self.assertNotEqual(initial, 9999)
        legacy = feed.trend_sample(100, epoch).contributors
        for value in (None, False, [], {}, -1, 102, "99", float("nan"), float("inf")):
            with self.subTest(value=value), self.assertRaises(ValueError):
                feed.accept({**data, "measured_at": 101, "cache_since": value}, 101)
            self.assertEqual(feed.trend_sample(101, epoch).contributors, legacy)
        with self.assertRaises(ValueError):
            feed.accept({**FRAME, "measured_at": 101, "cache_since": 100}, 101)
        feed.accept({**data, "measured_at": 101, "cache_since": 1}, 110)
        self.assertNotEqual(feed.trend_sample(110, epoch).contributors, legacy)
        self.assertNotEqual(
            feed.summary(110)[0]["interfaces"][0]["channel_revision"], initial
        )
        self.assertTrue(feed.trend_sample(145, epoch).contributors)
        self.assertFalse(feed.trend_sample(146, epoch).contributors)
        self.assertFalse(feed.trend_sample(110, epoch + 1).contributors)
        feed.accept({**data, "measured_at": 147}, 147)
        self.assertEqual(feed.trend_sample(147, epoch).contributors, legacy)
        last = feed.summary(147)[0]["interfaces"][0]["channel_revision"]
        feed.accept({**data, "measured_at": 192}, 192)
        self.assertNotEqual(
            feed.summary(192)[0]["interfaces"][0]["channel_revision"], last
        )

    def test_station_airtime_extension_binds_to_one_live_row_and_expires_with_it(self):
        feed = RemoteWifiFeed()
        totals = {"tx_us": 2**40, "tx_delta_us": 0, "window_s": 20}
        station = {"id": "radio-2", "state": "no_metrics"}
        frame = {**report(station), "station_airtime": {"radio-2": totals}}
        for invalid in (
            {},
            {"radio-7": totals},
            {"radio-2": {}},
            {"radio-2": None},
            *(
                {"radio-2": {**totals, **extra}}
                for extra in (
                    {"rx_us": True},
                    {"tx_us": 2**53},
                    {"tx_delta_us": -1},
                    {"tx_delta_us": 2**40 + 1},
                    {"rx_delta_us": 1},
                    {"window_s": 40},
                    {"window_s": False},
                    {"interval_reason": "reset"},
                    {"peer": "private"},
                )
            ),
            {"radio-2": {"rx_us": 0}},
            {"radio-2": {"rx_us": 1, "interval_reason": "no_counters"}},
        ):
            with self.assertRaises(ValueError):
                feed.accept({**frame, "station_airtime": invalid}, 100)
        with self.assertRaises(ValueError):
            feed.accept({**FRAME, "station_airtime": frame["station_airtime"]}, 100)
        with self.assertRaises(ValueError):
            feed.accept(
                {**frame, **report({**station, "state": "no_association"})}, 100
            )
        for counters in (
            {"tx_retries": 10, "retry_delta": 1, "window_s": 19},
            {"tx_retries": 10, "interval_reason": "changed"},
            {"tx_retries": 10, "interval_reason": "unknown_identity"},
        ):
            with self.subTest(counters=counters), self.assertRaises(ValueError):
                feed.accept(
                    {
                        **frame,
                        **report({"id": "radio-2", "state": "reported", **counters}),
                    },
                    100,
                )
        feed.accept(frame, 100)
        totals["tx_us"] = 0
        [row] = feed.summary(139)[0]["station"]["links"]
        self.assertEqual(row["state"], "reported")
        self.assertEqual(row["airtime"]["tx_us"], 2**40)
        self.assertEqual(feed.summary(140)[0]["station"]["links"], [])

    def test_airtime_only_collector_keeps_legacy_station_schema(self):
        station = {
            "id": "radio-2",
            "state": "reported",
            "signal_dbm": None,
            "tx_failed": None,
            "interval_reason": "no_counters",
            "airtime": {"rx_us": 0, "interval_reason": "baseline"},
        }
        frame = wifi_cache._station_frame({"state": "checked", "links": [station]})
        self.assertEqual(
            frame["station"],
            {"state": "checked", "links": [{"id": "radio-2", "state": "no_metrics"}]},
        )
        feed = RemoteWifiFeed()
        feed.accept({**FRAME, **frame}, 100)
        self.assertEqual(
            feed.summary(100)[0]["station"]["links"][0]["airtime"], station["airtime"]
        )

    def test_receive_extension_requires_matching_alias_counters_and_check_window(self):
        feed = RemoteWifiFeed()
        receive = {
            "frames": 200,
            "frames_delta": 50,
            "fcs_errors": 0,
            "fcs_errors_delta": 0,
            "drops": 2**40,
            "drops_delta": 3,
            "window_s": 20,
        }
        station = {"id": "radio-2", "state": "no_metrics"}
        frame = {
            **report(station),
            "station_receive": {"radio-2": receive},
            "station_airtime": {
                "radio-2": {"tx_us": 9, "tx_delta_us": 5, "window_s": 20}
            },
        }
        for invalid in (
            {},
            {"radio-7": receive},
            {"radio-2": None},
            *(
                {"radio-2": {**receive, **extra}}
                for extra in (
                    {"frames": 2**32},
                    {"fcs_errors": 2**32},
                    {"drops": 2**53},
                    {"drops": False},
                    {"frames_delta": True},
                    {"frames_delta": 201},
                    {"fcs_errors_delta": -1},
                    {"drops_delta": 2**40 + 1},
                    {"window_s": 19},
                    {"peer": "private"},
                    {"interval_reason": "reset"},
                )
            ),
            {"radio-2": {"frames": 1, "fcs_errors_delta": 0, "window_s": 20}},
            {"radio-2": {"frames": 1, "interval_reason": "changed"}},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                feed.accept({**frame, "station_receive": invalid}, 100)
        feed.accept(frame, 100)
        receive["frames_delta"] = 0
        [row] = feed.summary(139)[0]["station"]["links"]
        self.assertEqual(row["receive"]["frames_delta"], 50)
        self.assertEqual(row["airtime"]["tx_delta_us"], 5)
        self.assertEqual(feed.summary(140)[0]["station"]["links"], [])

    def test_traffic_and_estimates_round_trip_without_changing_legacy_rows(self):
        empty = {"id": "radio-2", "state": "no_metrics"}
        for extra in (
            wifi_link._station_details(StationLink(2, "reported", expected_kbps=54788)),
            {"traffic": {"rx_bytes32": 0, "interval_reason": "totals_only"}},
            {
                "traffic": {
                    "rx_bytes": 2**53 - 1,
                    "rx_delta_bytes": 10,
                    "tx_bytes32": 1500,
                    "window_s": 20,
                },
                "packets": {"tx_packets": 9, "tx_delta_packets": 0, "window_s": 20},
                "expected_kbps": 1,
            },
        ):
            with self.subTest(extra=extra):
                feed = RemoteWifiFeed()
                row = {**empty, "state": "reported", **extra}
                projected = wifi_cache._station_frame(
                    {"state": "checked", "links": [row]}
                )
                self.assertEqual(projected["station"]["links"], [empty])
                feed.accept({**FRAME, **projected}, 100)
                self.assertEqual(feed.summary(139)[0]["station"]["links"], [row])
                self.assertEqual(feed.summary(140)[0]["station"]["links"], [])

    def test_cached_access_point_levels_stay_on_their_link_and_reject_bad_frames(self):
        key = "station_cached_ap"
        data = {"age_ms": 0, "score": 83, "chains": [{"index": 2, "signal_dbm": -59}]}
        base = {
            "state": "checked",
            "links": [ROW, {"id": "radio-3", "state": "no_metrics"}],
        }
        frame = {**FRAME, "station": base, key: {"radio-2": data}}
        feed = RemoteWifiFeed()
        feed.accept(frame, 100)
        bad = [
            None,
            {},
            {"score": 1},
            {"age_ms": 50},
            {**data, "ssid": "private"},
            {**data, "signal_mbm": -4000},
        ]
        for name, invalid in (
            ("age_ms", (-1, True, 0.5, 120001, None)),
            ("score", (False, -1, 101, 2.0, None)),
            ("signal_mbm", (True, -12701, 0, 1, -1.5, None)),
            (
                "chains",
                (
                    [],
                    {},
                    data["chains"] * 2,
                    [{"index": 0, "signal_avg_dbm": -80}],
                    [{"index": 0, "signal_dbm": 5, "signal_avg_dbm": None}],
                    [{"index": 1, "signal_dbm": -129}],
                    [{"index": 4, "signal_dbm": -50}],
                ),
            ),
        ):
            bad.extend(
                {"age_ms": value, "score": 1}
                if name == "age_ms"
                else {"age_ms": 1, name: value}
                for value in invalid
            )
        for groups in [
            {"radio-4": data},
            *({"radio-2": data, "radio-3": value} for value in bad),
        ]:
            with self.subTest(groups=groups), self.assertRaises(ValueError):
                feed.accept({**frame, "measured_at": 101, key: groups}, 101)
        data["chains"][0]["signal_dbm"] = -12
        self.assertEqual(
            feed.summary(102)[0]["station"]["links"],
            [
                {
                    **ROW,
                    "cached_ap": {
                        "age_ms": 0,
                        "score": 83,
                        "chains": [{"index": 2, "signal_dbm": -59}],
                    },
                },
                base["links"][1],
            ],
        )
        feed.accept({**FRAME, "measured_at": 103, "station": base}, 103)
        self.assertEqual(feed.summary(103)[0]["station"], base)

    def test_airtime_weight_is_optional_bounded_and_scoped_to_its_station(self):
        base = [{"id": f"radio-{i}", "state": "no_metrics"} for i in (2, 3)]
        rows = [
            {**base[0], "state": "reported", "airtime_weight": 1},
            {**base[1], "state": "reported", "airtime_weight": 65535},
        ]
        frame = wifi_cache._station_frame({"state": "checked", "links": rows})
        self.assertEqual(frame["station"]["links"], base)
        key = "station_airtime_weight"
        self.assertEqual(frame[key], {"radio-2": 1, "radio-3": 65535})
        feed = RemoteWifiFeed()
        feed.accept({**FRAME, **frame}, 100)
        update = {**FRAME, **frame, "measured_at": 101}
        for bad in (None, False, True, 0, -1, 1.0, "256", 65536):
            with (
                self.subTest(bad=bad),
                self.assertRaisesRegex(ValueError, "Invalid station airtime weight"),
            ):
                feed.accept({**update, key: {"radio-2": 256, "radio-3": bad}}, 101)
        for invalid in ({}, {"radio-1": 256}, {"radio-2": {"tx_us": 256}}):
            with self.assertRaises(ValueError):
                feed.accept({**update, key: invalid}, 101)
        self.assertEqual(feed.summary(139)[0]["station"]["links"], rows)
        self.assertEqual(feed.summary(140)[0]["station"]["links"], [])
        del frame[key]
        feed.accept({**FRAME, **frame, "measured_at": 141}, 141)
        self.assertEqual(feed.summary(141)[0]["station"]["links"], base)

    def test_bss_flags_are_canonical_and_expire_without_inferred_values(self):
        key = "station_bss_flags"
        flags = ["cts_protection", "short_preamble", "short_slot_time"]
        base = [{"id": f"radio-{i}", "state": "no_metrics"} for i in (2, 3)]
        rows = [
            {**base[0], "state": "reported", "bss_flags": flags},
            {**base[1], "state": "reported", "bss_flags": ["short_preamble"]},
        ]
        frame = wifi_cache._station_frame({"state": "checked", "links": rows})
        self.assertEqual(frame["station"]["links"], base)
        self.assertEqual(frame[key], {"radio-2": flags, "radio-3": ["short_preamble"]})
        feed = RemoteWifiFeed()
        for bad in (
            None,
            False,
            1,
            "short_slot_time",
            [],
            [False],
            [{}],
            ["cts"],
            flags * 2,
            flags[:1] * 2,
        ):
            with (
                self.subTest(bad=bad),
                self.assertRaisesRegex(ValueError, "Wi-Fi options"),
            ):
                feed.accept({**FRAME, **frame, key: {"radio-3": bad}}, 100)
        with self.assertRaises(ValueError):
            feed.accept({**FRAME, **frame, key: {"radio-4": flags}}, 100)
        frame[key]["radio-2"] = list(reversed(flags))
        feed.accept({**FRAME, **frame}, 100)
        frame[key]["radio-2"].clear()
        self.assertEqual(feed.summary(139)[0]["station"]["links"], rows)
        self.assertEqual(feed.summary(140)[0]["station"]["links"], [])

    def test_beacon_schedule_stays_on_its_radio_and_expires_with_station(self):
        base = [{"id": f"radio-{i}", "state": "no_metrics"} for i in (2, 3)]
        rows = [
            {
                **base[0],
                "state": "reported",
                "beacon_interval_tu": 65535,
                "dtim_period": 1,
            },
            {**base[1], "state": "reported", "dtim_period": 255},
        ]
        frame = wifi_cache._station_frame({"state": "checked", "links": rows})
        self.assertEqual(frame["station"]["links"], base)
        self.assertEqual(frame["station_beacon_interval_tu"], {"radio-2": 65535})
        self.assertEqual(frame["station_dtim_period"], {"radio-2": 1, "radio-3": 255})
        feed = RemoteWifiFeed()
        for key, limit in (
            ("station_beacon_interval_tu", 65536),
            ("station_dtim_period", 256),
        ):
            for bad in (None, False, True, 0, -1, 1.0, "3", limit):
                with self.subTest(key=key, bad=bad), self.assertRaises(ValueError):
                    feed.accept({**FRAME, **frame, key: {"radio-2": bad}}, 100)
            with self.assertRaises(ValueError):
                feed.accept({**FRAME, **frame, key: {"radio-1": 1}}, 100)
        feed.accept({**FRAME, **frame}, 100)
        self.assertEqual(feed.summary(139)[0]["station"]["links"], rows)
        self.assertEqual(feed.summary(140)[0]["station"]["links"], [])

    def test_connection_duration_is_optional_and_expires_with_its_source(self):
        empty = {"id": "radio-2", "state": "no_metrics"}
        for seconds in (0, 60, 2**32 - 1):
            feed = RemoteWifiFeed()
            row = {**empty, "state": "reported", "connected_s": seconds}
            frame = wifi_cache._station_frame({"state": "checked", "links": [row]})
            self.assertEqual(frame["station"]["links"], [empty])
            self.assertEqual(frame["station_connected_s"], {"radio-2": seconds})
            for invalid in (
                {"radio-2": None},
                {"radio-2": "1"},
                {"radio-2": True},
                {"radio-2": 1.0},
                {"radio-2": -1},
                {"radio-2": 2**32},
                {"radio-3": seconds},
                {},
            ):
                with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                    feed.accept({**FRAME, **frame, "station_connected_s": invalid}, 100)
            feed.accept({**FRAME, **frame}, 100)
            self.assertEqual(feed.summary(139)[0]["station"]["links"], [row])
            self.assertEqual(feed.summary(140)[0]["station"]["links"], [])

    def test_bad_traffic_extensions_cannot_consume_a_relay_timestamp(self):
        feed = RemoteWifiFeed()
        short = {"rx_bytes32": 7, "interval_reason": "totals_only"}
        for name, value in (
            *(("expected_kbps", v) for v in (0, -1, None, 1.5, True, "12", 2**32)),
            ("traffic", {**short, "rx_bytes": 7}),
            ("traffic", {**short, "rx_bytes32": 2**32}),
            ("traffic", {**short, "window_s": 20}),
            ("traffic", {**short, "rx_delta_bytes": 2}),
            ("traffic", {"rx_bytes32": 7, "interval_reason": "baseline"}),
            ("traffic", {"rx_bytes": 7, "interval_reason": "totals_only"}),
            ("traffic", {"rx_bytes": 2**53, "interval_reason": "baseline"}),
            ("traffic", {"tx_bytes": 7, "tx_delta_bytes": 8, "window_s": 20}),
            ("packets", {"rx_packets": 2**32, "interval_reason": "baseline"}),
            ("packets", {"rx_packets": False, "interval_reason": "baseline"}),
        ):
            with self.subTest(name=name, value=value), self.assertRaises(ValueError):
                feed.accept({**report(ROW), "station_" + name: {"radio-2": value}}, 100)
        frame = {
            **report(ROW),
            "station_packets": {
                "radio-2": {"tx_packets": 2, "tx_delta_packets": 1, "window_s": 21}
            },
            "station_traffic": {
                "radio-2": {"rx_bytes": 120, "rx_delta_bytes": 33, "window_s": 20}
            },
        }
        with self.assertRaises(ValueError):
            feed.accept(frame, 100)
        frame["station_packets"]["radio-2"]["window_s"] = 20
        feed.accept(frame, 100)

    def test_rate_only_report_round_trip_and_expiration(self):
        link = StationLink(
            2,
            "reported",
            rx_rate=StationRate(8667, 80, "vht", 9, 2),
            tx_rate=StationRate(540),
        )
        rates = {
            "rx": {
                "rate_100kbps": 8667,
                "width_mhz": 80,
                "mode": "vht",
                "mcs": 9,
                "streams": 2,
            },
            "tx": {"rate_100kbps": 540},
        }
        projection = wifi_cache._station_frame(
            {
                "state": "checked",
                "links": [
                    {
                        "id": "radio-2",
                        "state": "reported",
                        "interval_reason": "no_counters",
                        **wifi_link._station_details(link),
                    }
                ],
            }
        )
        self.assertEqual(
            projection["station"]["links"], [{"id": "radio-2", "state": "no_metrics"}]
        )
        self.assertEqual(projection["station_rates"], {"radio-2": rates})
        feed = RemoteWifiFeed()
        feed.accept({**FRAME, **projection}, 100)
        projection["station_rates"]["radio-2"]["rx"]["streams"] = 7
        [row] = feed.summary(139)[0]["station"]["links"]
        self.assertEqual(row, {"id": "radio-2", "state": "reported", "rates": rates})
        self.assertEqual(feed.summary(140)[0]["station"]["links"], [])

    def test_station_coding_survives_with_or_without_an_opposite_rate(self):
        for tx in (None, StationRate(540)):
            link = StationLink(
                2, "reported", rx_rate=StationRate(None, 40, "ht", 32), tx_rate=tx
            )
            details = wifi_link._station_details(link)
            coding = {"rx": {"mode": "ht", "width_mhz": 40, "mcs": 32}}
            self.assertEqual(details["coding"], coding)
            projection = wifi_cache._station_frame(
                {
                    "state": "checked",
                    "links": [{"id": "radio-2", "state": "reported", **details}],
                }
            )
            self.assertEqual(projection["station_coding"], {"radio-2": coding})
            self.assertEqual(
                projection["station"]["links"],
                [{"id": "radio-2", "state": "no_metrics"}],
            )
            self.assertEqual("station_rates" in projection, tx is not None)
            feed = RemoteWifiFeed()
            feed.accept({**FRAME, **projection}, 100)
            projection["station_coding"]["radio-2"]["rx"]["mcs"] = 0
            [row] = feed.summary(139)[0]["station"]["links"]
            self.assertEqual(row["coding"], coding)
            self.assertEqual(row["state"], "reported")
            self.assertEqual(
                row.get("rates"), {"tx": {"rate_100kbps": 540}} if tx else None
            )
            self.assertEqual(feed.summary(140)[0]["station"]["links"], [])

    def test_bad_coding_or_duplicate_direction_does_not_consume_timestamp(self):
        feed = RemoteWifiFeed()
        frame = {
            **report(ROW),
            "station_rates": {"radio-2": {"tx": {"rate_100kbps": 5}}},
        }
        valid = {"mode": "he", "mcs": 0, "streams": 1}
        for change in (
            {},
            {"mode": "he"},
            {"mcs": 0},
            {"width_mhz": 40},
            {**valid, "rate_100kbps": None},
            {**valid, "rate_100kbps": 5},
            {**valid, "streams": 0},
            {**valid, "mcs": False},
            {"mode": "ht", "mcs": 32},
            {"mode": "ht", "mcs": 77},
            {**valid, "peer": "private"},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                feed.accept(
                    {**frame, "station_coding": {"radio-2": {"rx": change}}}, 100
                )
        with self.assertRaises(ValueError):
            feed.accept({**frame, "station_coding": {"radio-2": {"tx": valid}}}, 100)
        feed.accept({**frame, "station_coding": {"radio-2": {"rx": valid}}}, 100)
        self.assertEqual(
            feed.summary(100)[0]["station"]["links"][0]["coding"], {"rx": valid}
        )

    def test_station_modulation_tracks_each_direction_and_expires_with_the_rate(self):
        link = StationLink(
            2,
            "reported",
            rx_rate=StationRate(
                540, 40, "ht", 2, modulation=StationModulation(short_gi=True)
            ),
            tx_rate=StationRate(
                None, None, "eht", 1, 2, StationModulation(1600, None, (996, 484, 242))
            ),
        )
        row = {"id": "radio-2", "state": "reported", **wifi_link._station_details(link)}
        projection = wifi_cache._station_frame({"state": "checked", "links": [row]})
        expected = {
            "rx": {"short_gi": True},
            "tx": {"guard_ns": 1600, "ru_tones": [996, 484, 242]},
        }
        self.assertEqual(projection["station_modulation"], {"radio-2": expected})
        self.assertEqual(
            projection["station_rates"]["radio-2"]["rx"],
            {"rate_100kbps": 540, "width_mhz": 40, "mode": "ht", "mcs": 2},
        )
        self.assertEqual(
            projection["station_coding"]["radio-2"]["tx"],
            {"mode": "eht", "mcs": 1, "streams": 2},
        )
        feed = RemoteWifiFeed()
        feed.accept({**FRAME, **projection}, 100)
        projection["station_modulation"]["radio-2"]["tx"]["ru_tones"][0] = 52
        [saved] = feed.summary(139)[0]["station"]["links"]
        self.assertEqual(saved["modulation"], expected)
        self.assertEqual(feed.summary(140)[0]["station"]["links"], [])

    def test_modulation_must_match_a_rate_in_the_same_report(self):
        feed = RemoteWifiFeed()
        he = {"mode": "he", "mcs": 1}
        ru = {"ru_tones": [106]}
        frame = {**report(ROW), "station_coding": {"radio-2": {"tx": he}}}
        for options in (
            None,
            {},
            {"guard_ns": None},
            {"guard_ns": 800.0},
            {"guard_ns": 0},
            {"guard_ns": 400},
            {"short_gi": True},
            {"ru_tones": [106.0]},
            {"ru_tones": [52, 26]},
            {"ru_tones": []},
            {"ru_tones": [996] * 5},
            {"ru_tones": [[52]]},
            {"ru_tones": "106"},
            {"peer": "private"},
        ):
            with self.subTest(options=options), self.assertRaises(ValueError):
                feed.accept(
                    {**frame, "station_modulation": {"radio-2": {"tx": options}}}, 100
                )
        for bad in (
            {"radio-3": {"tx": ru}},
            {"radio-2": {"rx": ru}},
            {"radio-2": {"other": ru}},
            {"radio-2": {}},
        ):
            with self.assertRaises(ValueError):
                feed.accept({**frame, "station_modulation": bad}, 100)
        for coding, invalid in (
            ({**he, "width_mhz": 40}, ru),
            ({"mode": "eht", "mcs": 14}, ru),
            ({"mode": "ht", "mcs": 2}, {"short_gi": 1}),
            ({"mode": "vht", "mcs": 2}, {"guard_ns": 800}),
        ):
            with self.assertRaises(ValueError):
                feed.accept(
                    {
                        **frame,
                        "station_coding": {"radio-2": {"tx": coding}},
                        "station_modulation": {"radio-2": {"tx": invalid}},
                    },
                    100,
                )
        feed.accept({**frame, "station_modulation": {"radio-2": {"tx": ru}}}, 100)
        with self.assertRaises(ValueError):
            feed.accept(
                {
                    **report(ROW),
                    "measured_at": 101,
                    "station_modulation": {"radio-2": {"tx": ru}},
                },
                101,
            )
        feed.accept({**frame, "measured_at": 101}, 101)
        self.assertNotIn("modulation", feed.summary(101)[0]["station"]["links"][0])

    def test_bad_station_rates_are_rejected_before_consuming_timestamp(self):
        feed = RemoteWifiFeed()
        frame = report(ROW)
        valid = {"rate_100kbps": 12010, "mode": "he", "mcs": 11, "streams": 2}
        for change in (
            {"rate_100kbps": 0},
            {"rate_100kbps": True},
            {"rate_100kbps": 2**32},
            {"rate_100kbps": 1.5},
            {"width_mhz": True},
            {"width_mhz": 20},
            {"mode": []},
            {"streams": None},
            {"streams": 0},
            {"streams": 9},
            {"mode": "ht"},
            {"width_mhz": 320},
            {"mode": "eht", "mcs": 14, "width_mhz": 40},
            {"mode": "s1g", "mcs": 10, "width_mhz": 8},
            {"mcs": False},
            {"mcs": 14},
            {"window_s": 20},
            {"name": "private"},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                feed.accept(
                    {
                        **frame,
                        "station_rates": {"radio-2": {"tx": {**valid, **change}}},
                    },
                    100,
                )
        for invalid in (
            None,
            {},
            {"radio-3": {"rx": valid}},
            {"radio-2": {}},
            {"radio-2": {"rx": None}},
            {"radio-2": {"tx": {"mcs": 1}}},
            {"radio-2": {"rx": valid, "other": valid}},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                feed.accept({**frame, "station_rates": invalid}, 100)
        extra = {"station_rates": {"radio-2": {"tx": valid}}}
        with self.assertRaises(ValueError):
            feed.accept({**FRAME, **extra}, 100)
        with self.assertRaises(ValueError):
            feed.accept(
                {**report({"id": "radio-2", "state": "no_association"}), **extra}, 100
            )
        feed.accept({**frame, **extra}, 100)
        self.assertEqual(
            feed.summary(100)[0]["station"]["links"][0]["rates"], {"tx": valid}
        )

    def test_beacon_extension_validates_event_width_and_shared_window(self):
        feed = RemoteWifiFeed()
        frame = report({"id": "radio-2", "state": "no_metrics"})
        frame["station_receive"] = {
            "radio-2": {"frames": 5, "frames_delta": 2, "window_s": 20}
        }
        counts = {
            "received": 2**40,
            "loss_events": 1,
            "loss_events_delta": 0,
            "window_s": 20,
        }
        for change in (
            {"received": 2**53},
            {"loss_events": 2**32},
            {"loss_events_delta": 2},
            {"window_s": 18},
            {"received_delta": False},
            {"missed": 1},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                feed.accept(
                    {**frame, "station_beacons": {"radio-2": {**counts, **change}}}, 100
                )
        feed.accept({**frame, "station_beacons": {"radio-2": counts}}, 100)
        [row] = feed.summary(100)[0]["station"]["links"]
        self.assertEqual(row["beacons"], counts)
        self.assertEqual(row["receive"]["frames_delta"], 2)

    def test_deadlines_include_transit_time_and_bound_future_skew(self):
        for measured, budget in [(61, 1), (100, 40), (105, 40)]:
            feed = RemoteWifiFeed()
            data = report(dict(ROW))
            feed.accept({**data, "measured_at": measured}, 100, steady_now=10)
            data["station"]["links"][0]["ack_dbm"] = 0
            self.assertEqual(
                feed.summary(10 + budget - 0.01)[0]["station"]["links"], [ROW]
            )
            self.assertEqual(
                feed.summary(10 + budget)[0]["station"], {"state": "stale", "links": []}
            )
            self.assertNotIn("station", feed.summary(15 + budget)[0])
            self.assertEqual(feed.summary(15 + budget)[0]["state"], "stale")

    def test_malformed_extension_does_not_replace_valid_report_or_advance_cutoff(self):
        feed = RemoteWifiFeed()
        feed.accept(report(ROW), 100)
        bad_rows = [
            {"id": "radio-0"},
            {"id": "radio-2147483648"},
            {"id": "radio-1 "},
            {"state": []},
            {"state": "unavailable"},
            {"ack_dbm": False},
            {"ack_dbm": 128},
            {"inactive_ms": 2**32},
            {"ack_dbm": None},
            {"chains": []},
            {"chains": [{"index": 3}]},
            {"chains": [{"index": 4, "signal_dbm": 0}]},
            {"chains": [{"index": 0, "signal_dbm": -1}] * 2},
            {"chains": [{"index": 0, "signal_dbm": -129}]},
            {"chains": [{"index": 1, "signal_dbm": 0, "peer": "private"}]},
            {"peer": "private"},
            {"interval_reason": {}},
            {"tx_retries": 0},
            {"window_s": 1},
            {"retry_delta": 0, "window_s": 20, "interval_reason": None},
            {
                "tx_failed": 0,
                "failed_delta": 1,
                "window_s": 20,
                "interval_reason": None,
            },
            *[
                {
                    "tx_failed": 1,
                    "failed_delta": 1,
                    "window_s": window,
                    "interval_reason": None,
                }
                for window in (None, False, 0, 40, float("nan"))
            ],
        ]
        for data in [
            report(ROW, ROW),
            report(),
            report(None),
            report(*[dict(ROW, id=f"radio-{i}") for i in range(1, 6)]),
            {**FRAME, "station": None},
            {
                **FRAME,
                "station": {"state": "checked", "links": [ROW], "peer": "private"},
            },
            *[report({**ROW, **bad}) for bad in bad_rows],
        ]:
            with self.subTest(data=data), self.assertRaises(ValueError):
                feed.accept({**data, "measured_at": 101}, 101)
            self.assertEqual(feed.summary(101)[0]["station"]["links"], [ROW])
        feed.accept({**FRAME, "measured_at": 101}, 101)
        self.assertNotIn("station", feed.summary(101)[0])


class RelayCollection(unittest.IsolatedAsyncioTestCase):
    async def test_relay_tracks_radio_changes_without_an_interface_id(self):
        frames = []
        args = Namespace(source="relay", once=False, interval=15, station_links=False)
        start = time.monotonic()

        async def run(*args):
            if args == ("dev",):
                return f"phy#{(0, 0, 987654, 987654)[len(frames)]}\nInterface test0\n"
            if args[2] == "scan":
                return "BSS fixture(on test0)\nfreq: 5180\nsignal: -64 dBm\nlast seen: 1 ms ago\n"
            return "frequency: 5180 MHz [in use]\nchannel active time: 50 ms\nchannel busy time: 5 ms\n"

        async def wait(_):
            if len(frames) == 4:
                raise StopAsyncIteration

        with (
            patch.object(wifi_cache, "run_iw", new=run),
            patch.object(wifi_cache, "time") as clock,
            patch.object(wifi_cache, "_wait_until", new=wait),
            self.assertRaises(StopAsyncIteration),
        ):
            clock.time.side_effect = [100, 115, 130, 145]
            clock.monotonic.side_effect = [
                start + t for t in (0, 15, 30, 45) for _ in range(2)
            ]
            await wifi_cache.collect(args, frames.append)
        self.assertEqual(
            [frame["cache_since"] for frame in frames], [100, 100, 130, 130]
        )
        for frame in frames:
            [row] = frame["interfaces"]
            self.assertNotIn("local_phy", row)
            self.assertEqual(row["survey"][0]["busy_issue"], "unknown_identity")
            self.assertIsNone(row["survey"][0]["busy_pct"])
        self.assertNotIn("987654", json.dumps(frames))

    async def test_same_name_replacement_survives_a_lost_report_without_sending_ids(
        self,
    ):
        frames = []
        args = Namespace(source="relay", once=False, interval=15, station_links=False)
        start = time.monotonic()

        async def run(*args):
            if args == ("dev",):
                identity = 0xABCDEF1234 + int(len(frames) >= 2)
                return f"Interface test0\n ifindex 9\n wdev 0x{identity:x}"
            if args == ("dev", "test0", "scan", "dump"):
                return "BSS fixture(on test0)\nfreq: 5180\nsignal: -64 dBm\nlast seen: 1 ms ago\n"
            self.assertEqual(args, ("dev", "test0", "survey", "dump"))
            raise PermissionError

        async def wait(_):
            if len(frames) == 7:
                raise StopAsyncIteration

        def deliver(frame):
            frames.append(frame)
            if len(frames) == 5:
                raise OSError("no confirmation")

        with (
            patch.object(wifi_cache, "run_iw", new=run),
            patch.object(wifi_cache, "time") as clock,
            patch.object(wifi_cache, "_wait_until", new=wait),
            patch("sys.stderr"),
            self.assertRaises(StopAsyncIteration),
        ):
            offsets = [0, 15, 30, 45, 60, 75, 120]
            clock.time.side_effect = [100 + t for t in offsets]
            clock.monotonic.side_effect = [start + t for t in offsets for _ in range(2)]
            await wifi_cache.collect(args, deliver)
        self.assertEqual(
            [f["cache_since"] for f in frames], [100, 100, 130, 130, 130, 175, 220]
        )
        for frame in frames:
            self.assertEqual(frame["count"], 1)
            self.assertEqual(frame["interfaces"], frames[0]["interfaces"])
            self.assertEqual(
                set(frame),
                {
                    "kind",
                    "source",
                    "measured_at",
                    "state",
                    "interfaces",
                    "backend",
                    "count",
                    "cache_since",
                },
            )
        feed = RemoteWifiFeed()
        keys = []
        revisions = []
        for i in (0, 1, 3, 5, 6):
            at = frames[i]["measured_at"]
            feed.accept(frames[i], at)
            self.assertNotIn("cache_since", json.dumps(feed.summary(at)))
            revisions.append(feed.summary(at)[0]["interfaces"][0]["channel_revision"])
            keys.append(
                feed.trend_sample(
                    at, wifi_cache.observation_clock.suspend_epoch()
                ).contributors
            )
        self.assertEqual(keys[0], keys[1])
        self.assertEqual(len(set(keys)), 4)
        self.assertEqual(revisions[0], revisions[1])
        self.assertEqual(len(set(revisions)), 4)
        args.once = True
        with patch.object(wifi_cache, "run_iw", new=run):
            self.assertEqual(await wifi_cache.collect(args, frames.append), 0)
        self.assertEqual(frames[-1]["interfaces"], frames[0]["interfaces"])
        self.assertNotIn("cache_since", frames[-1])
        for identity in (0xABCDEF1234, 0xABCDEF1235):
            self.assertNotIn(str(identity), json.dumps(frames))
            self.assertNotIn(hex(identity), json.dumps(frames))

    async def run_once(self, enabled, frames):
        args = Namespace(source="relay", once=True, station_links=enabled)
        with patch.object(wifi_cache, "read_wifi_cache", return_value=CACHE):
            self.assertEqual(await wifi_cache.collect(args, frames.append), 0)

    @patch.object(wifi_link.sys, "platform", "linux")
    async def test_station_coverage_round_trip_is_independent_of_cache_coverage(self):
        frames = []
        links = tuple(StationLink(i, "no_association") for i in range(1, 5))
        with patch.object(
            wifi_link.nl80211,
            "read_station_snapshot",
            return_value=StationSnapshot(links, 7, 4),
        ):
            await self.run_once(True, frames)
        [frame] = frames
        self.assertEqual(set(frame["station"]), {"state", "links"})
        self.assertEqual(frame["station_interface_total"], 7)
        self.assertNotIn("interface_total", frame)
        feed = RemoteWifiFeed()
        now = frame["measured_at"]
        feed.accept(frame, now)
        self.assertEqual(feed.summary(now)[0]["station"]["interface_total"], 7)
        self.assertNotIn("interface_total", feed.summary(now + 40)[0]["station"])
        for total in (None, True, 4, 5.5, "6", 2**31):
            with self.subTest(total=total), self.assertRaises(ValueError):
                feed.accept(
                    dict(frame, measured_at=now + 41, station_interface_total=total),
                    now + 41,
                )
        for partial in (FRAME, report(ROW)):
            with self.assertRaises(ValueError):
                RemoteWifiFeed().accept(dict(partial, station_interface_total=7), 100)

    @patch.object(wifi_link.sys, "platform", "linux")
    async def test_no_default_access_and_failed_driver_leaves_cache_intact(self):
        frames = []
        with patch.object(
            wifi_link.nl80211, "read_station_snapshot", side_effect=PermissionError
        ) as reader:
            await self.run_once(False, frames)
            reader.assert_not_called()
            self.assertNotIn("station", frames[0])
            with (
                patch.object(wifi_cache, "time") as clock,
                patch.object(wifi_link, "monotonic", return_value=12),
            ):
                clock.time.return_value = 100
                clock.monotonic.return_value = 10
                await self.run_once(True, frames)
            reader.assert_called_once_with(offset=0, deadline=50)
        feed = RemoteWifiFeed()
        feed.accept(frames[1], frames[1]["measured_at"])
        [row] = feed.summary(frames[1]["measured_at"])
        self.assertEqual(row["station"], {"state": "unavailable", "links": []})
        self.assertEqual(row["state"], CACHE["state"])

    @patch.object(wifi_link.sys, "platform", "linux")
    async def test_collector_throttle_never_redates_or_sends_identity(self):
        frames = []
        first = StationLink(
            2,
            "reported",
            2412000,
            -68,
            None,
            15,
            0,
            b"private",
            chains=(ChainSignal(3, None, -69),),
            inactive_ms=0,
            ack_avg_dbm=-60,
        )
        first = replace(
            first,
            rx_duration_us=2**40,
            tx_duration_us=20,
            rx_mpdus=10,
            fcs_errors=0,
            beacon_loss_count=0,
        )
        second = replace(
            first,
            tx_retries=17,
            rx_duration_us=2**40 + 2000,
            rx_mpdus=90,
            tx_rate=StationRate(12010, 80, "he", 11, 2),
            beacon_loss_count=1,
            rx_dropped_misc=5,
        )
        args = Namespace(source="relay", once=False, interval=20, station_links=True)

        async def stop(_):
            if len(frames) == 3:
                raise StopAsyncIteration

        with (
            patch.object(wifi_cache, "read_wifi_cache", return_value=CACHE),
            patch.object(wifi_cache, "_wait_until", side_effect=stop),
            patch.object(wifi_cache, "time") as clock,
            patch.object(wifi_link, "monotonic", side_effect=[1, 1, 2, 20, 21, 21, 22]),
            patch.object(
                wifi_link.nl80211,
                "read_station_snapshot",
                side_effect=[
                    StationSnapshot((first,), 1),
                    StationSnapshot((second,), 1),
                ],
            ) as reader,
            self.assertRaises(StopAsyncIteration),
        ):
            clock.time.side_effect = [100, 119, 120]
            clock.monotonic.return_value = 1
            await wifi_cache.collect(args, frames.append)
        self.assertEqual(reader.call_count, 2)
        self.assertNotIn("station", frames[1])
        self.assertNotIn("station_airtime", frames[1])
        self.assertNotIn("station_receive", frames[1])
        self.assertNotIn("station_beacons", frames[1])
        self.assertNotIn("station_rates", frames[1])
        self.assertNotIn("rates", frames[2]["station"]["links"][0])
        self.assertNotIn("beacons", frames[2]["station"]["links"][0])
        self.assertEqual(
            frames[2]["station_beacons"]["radio-2"]["loss_events_delta"], 1
        )
        self.assertNotIn("receive", frames[2]["station"]["links"][0])
        self.assertEqual(
            frames[0]["station_receive"]["radio-2"],
            {"frames": 10, "fcs_errors": 0, "interval_reason": "baseline"},
        )
        self.assertNotIn("airtime", frames[2]["station"]["links"][0])
        self.assertIn("station_airtime", frames[2])
        self.assertNotIn("private", json.dumps(frames))
        self.assertNotIn("2412000", json.dumps(frames))
        feed = RemoteWifiFeed()
        for frame in frames:
            feed.accept(frame, frame["measured_at"])
        [row] = feed.summary(120)[0]["station"]["links"]
        self.assertEqual(
            (row["retry_delta"], row["failed_delta"], row["window_s"]), (2, 0, 20)
        )
        self.assertEqual(
            row["chains"], [{"index": 3, "signal_dbm": None, "signal_avg_dbm": -69}]
        )
        self.assertEqual(row["inactive_ms"], 0)
        self.assertEqual(row["ack_avg_dbm"], -60)
        self.assertEqual(row["rates"]["tx"]["rate_100kbps"], 12010)
        self.assertEqual(
            row["receive"],
            {
                "frames": 90,
                "frames_delta": 80,
                "fcs_errors": 0,
                "fcs_errors_delta": 0,
                "drops": 5,
                "window_s": 20,
            },
        )
        self.assertEqual(
            row["airtime"],
            {
                "rx_us": 2**40 + 2000,
                "tx_us": 20,
                "rx_delta_us": 2000,
                "tx_delta_us": 0,
                "window_s": 20,
            },
        )


class StationCLI(unittest.TestCase):
    def test_interval_floor_before_output_setup(self):
        for flags, expected in [
            ([], 15),
            (["--station-links"], 20),
            (["--station-links", "--interval", "30"], 30),
        ]:
            with (
                patch("sys.argv", ["relay", "--source", "relay", "--stdout", *flags]),
                patch.object(
                    wifi_cache, "make_output", side_effect=KeyboardInterrupt
                ) as setup,
                self.assertRaises(KeyboardInterrupt),
            ):
                wifi_cache.main()
            self.assertEqual(setup.call_args.args[0].interval, expected)
            self.assertIs(
                setup.call_args.kwargs["smaller_frames"], wifi_cache._smaller_frames
            )
        with (
            patch(
                "sys.argv",
                [
                    "relay",
                    "--source",
                    "relay",
                    "--stdout",
                    "--station-links",
                    "--interval",
                    "19.99",
                ],
            ),
            patch("sys.stderr") as stderr,
            self.assertRaises(SystemExit) as caught,
        ):
            wifi_cache.main()
        self.assertEqual(caught.exception.code, 2)
        self.assertIn("at least 20 seconds", str(stderr.write.call_args_list))
