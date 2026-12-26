"""A passive link report never invents missing metrics or joins across a roam."""

import errno
import unittest
from dataclasses import replace
from unittest.mock import patch

from custom_components.spectrum_observatory import wifi_link
from custom_components.spectrum_observatory.nl80211 import StationLink, StationSnapshot

IDENTITY = bytes(range(16))
FIRST = StationLink(8, "reported", 2_437_000, -64, -68, 21, 4, IDENTITY)


class WifiLinkTests(unittest.IsolatedAsyncioTestCase):
    @patch.object(wifi_link.sys, "platform", "linux")
    async def test_link_revision_tracks_interface_across_rotation_but_not_reuse(self):
        source = wifi_link.WifiLinks()
        identity = (8, 2**60, 7)
        with (
            patch.object(wifi_link, "monotonic") as clock,
            patch.object(wifi_link.nl80211, "read_station_snapshot") as query,
        ):

            async def check(at, member=identity, link=FIRST):
                clock.return_value = at
                query.return_value = StationSnapshot(
                    (link,), 1, members=frozenset({member} if member else ())
                )
                report = await source.async_refresh()
                self.assertNotIn(str(identity[1]), repr(report))
                return report["links"][0].get("link_revision")

            first = await check(10)
            self.assertTrue(1 <= first < 2**53)
            self.assertEqual(
                first, await check(30, link=replace(FIRST, association=b"roam"))
            )
            self.assertIsNone(await check(50, link=replace(FIRST, index=2)))
            self.assertEqual(first, await check(70))
            replacement = await check(90, (8, 2**60 + 1, 7))
            moved = await check(110, (8, 2**60 + 1, 8))
            self.assertIsNone(await check(130, None))
            restored = await check(150)
            gap = await check(190)
            source.discard_baseline()
            restarted = await check(210)
            self.assertEqual(
                len({first, replacement, moved, restored, gap, restarted}), 6
            )
            self.assertIsNone(await check(230, link=StationLink(8, "ambiguous")))
            self.assertEqual(
                restarted, await check(250, link=StationLink(8, "no_association"))
            )

    def test_interval_reasons_do_not_expose_association_or_invent_deltas(self):
        for row, elapsed, reason in (
            (FIRST, 40, "gap"),
            (replace(FIRST, cache_frequency_khz=None), 20, "unknown_identity"),
            (replace(FIRST, association=None), 20, "unknown_identity"),
            (replace(FIRST, tx_failed=None, tx_retries=None), 20, "no_counters"),
            (replace(FIRST, tx_retries=2), 20, "reset"),
            (replace(FIRST, association=b"other"), 20, "changed"),
        ):
            self.assertEqual(
                wifi_link._deltas(row, FIRST, elapsed), (None, None, reason)
            )
        self.assertEqual(
            wifi_link._deltas(replace(FIRST, tx_retries=None), FIRST, 20),
            (None, 0, None),
        )

    @patch.object(wifi_link.sys, "platform", "linux")
    async def test_counter_delta_with_same_association_includes_real_zero(self):
        source = wifi_link.WifiLinks()
        self.assertEqual(
            source.snapshot(0), {"state": "waiting", "checked_at": None, "links": []}
        )
        newer = replace(FIRST, tx_retries=28)
        with (
            patch.object(
                wifi_link, "monotonic", side_effect=[10, 10, 11, 12, 30, 30, 31]
            ),
            patch.object(wifi_link, "time", side_effect=[100, 120]),
            patch.object(
                wifi_link.nl80211,
                "read_station_snapshot",
                side_effect=[
                    StationSnapshot((FIRST,), 1),
                    StationSnapshot((newer,), 1),
                ],
            ) as query,
        ):
            await source.async_refresh()
            [initial] = source.snapshot(11)["links"]
            self.assertIsNone(initial["window_s"])
            await source.async_refresh()
            query.assert_called_once_with(offset=0, deadline=50)
            await source.async_refresh()
        self.assertEqual(
            source.snapshot(31),
            {
                "state": "checked",
                "checked_at": 120,
                "links": [
                    {
                        "id": "radio-8",
                        "state": "reported",
                        "signal_dbm": -64,
                        "signal_avg_dbm": -68,
                        "tx_retries": 28,
                        "tx_failed": 4,
                        "retry_delta": 7,
                        "failed_delta": 0,
                        "window_s": 20,
                    }
                ],
            },
        )
        self.assertEqual(
            source.snapshot(71), {"state": "stale", "checked_at": 120, "links": []}
        )

    @patch.object(wifi_link.sys, "platform", "linux")
    async def test_refuses_delta_across_reassociation_retune_reset_or_missing_identity(
        self,
    ):
        newer = replace(FIRST, tx_retries=28, tx_failed=7)
        for next_read in (
            replace(newer, association=bytes(reversed(IDENTITY))),
            replace(newer, association=None),
            replace(newer, cache_frequency_khz=5_955_000),
            replace(newer, tx_failed=0),
        ):
            with self.subTest(next_read=next_read):
                source = wifi_link.WifiLinks()
                with (
                    patch.object(
                        wifi_link.nl80211,
                        "read_station_snapshot",
                        side_effect=[
                            StationSnapshot((FIRST,), 1),
                            StationSnapshot((next_read,), 1),
                        ],
                    ),
                    patch.object(
                        wifi_link, "monotonic", side_effect=[10, 10, 11, 30, 30, 31]
                    ),
                ):
                    await source.async_refresh()
                    await source.async_refresh()
                [row] = source.snapshot(31)["links"]
                self.assertIsNone(row["window_s"])
                self.assertIsNone(row["retry_delta"])
                self.assertIsNone(row["failed_delta"])
                self.assertEqual(row["tx_retries"], next_read.tx_retries)

    @patch.object(wifi_link.sys, "platform", "linux")
    async def test_failure_hides_readings_and_breaks_the_next_comparison(self):
        source = wifi_link.WifiLinks()
        expected = replace(FIRST, tx_retries=22)
        with (
            patch.object(
                wifi_link.nl80211,
                "read_station_snapshot",
                side_effect=[
                    StationSnapshot((FIRST,), 1),
                    PermissionError(errno.EPERM, "fixture denied"),
                    StationSnapshot((expected,), 1),
                ],
            ),
            patch.object(
                wifi_link, "monotonic", side_effect=[10, 10, 11, 30, 30, 31, 50, 50, 51]
            ),
        ):
            await source.async_refresh()
            await source.async_refresh()
            failed = source.snapshot(31)
            self.assertEqual((failed["state"], failed["links"]), ("unavailable", []))
            await source.async_refresh()
        [row] = source.snapshot(51)["links"]
        self.assertIsNone(row["retry_delta"])

    @patch.object(wifi_link.sys, "platform", "linux")
    async def test_failed_inventory_and_shrink_do_not_skip_a_group(self):
        source = wifi_link.WifiLinks()
        group = StationSnapshot(
            tuple(replace(FIRST, index=i) for i in range(1, 5)), 6, 4
        )
        single = StationSnapshot((FIRST,), 1)
        with (
            patch.object(wifi_link, "monotonic") as clock,
            patch.object(
                wifi_link.nl80211,
                "read_station_snapshot",
                side_effect=[group, PermissionError(), group, group, single, group],
            ) as query,
        ):
            for step, offset in enumerate((0, 0, 0, 0, 4, 0)):
                clock.return_value = step * 20
                report = await source.async_refresh()
                self.assertEqual(query.call_args.kwargs["offset"], offset)
                if step in (1, 4):
                    self.assertNotIn("interface_total", report)
                else:
                    self.assertEqual(report["interface_total"], 6)
                if step == 2:
                    self.assertTrue(
                        all(row["retry_delta"] is None for row in report["links"])
                    )

    @patch.object(wifi_link.sys, "platform", "linux")
    async def test_optional_details_do_not_carry_over_to_next_driver_check(self):
        source = wifi_link.WifiLinks()
        extra = {
            "inactive_ms": 0,
            "ack_dbm": -72,
            "ack_avg_dbm": -69,
            "beacon_avg_dbm": -70,
        }
        with (
            patch.object(
                wifi_link.nl80211,
                "read_station_snapshot",
                side_effect=[
                    StationSnapshot((replace(FIRST, **extra),), 1),
                    StationSnapshot((FIRST,), 1),
                ],
            ),
            patch.object(wifi_link, "monotonic", side_effect=[10, 10, 11, 30, 30, 31]),
        ):
            await source.async_refresh()
            [initial] = source.snapshot(11)["links"]
            self.assertEqual({key: initial[key] for key in extra}, extra)
            await source.async_refresh()
            [later] = source.snapshot(31)["links"]
            self.assertFalse(later.keys() & extra.keys())
            self.assertEqual(later["retry_delta"], 0)
            self.assertEqual(later["signal_dbm"], -64)

    def test_station_airtime_never_bridges_an_unverified_interval(self):
        def airtime(link, previous, elapsed):
            return wifi_link._counter_group(link, previous, elapsed, wifi_link.AIRTIME)

        old = replace(FIRST, rx_duration_us=10, tx_duration_us=90)
        current = replace(old, rx_duration_us=20)
        for link, previous, elapsed, reason in (
            (current, None, 0, "baseline"),
            (current, old, 40, "gap"),
            (replace(current, association=None), old, 20, "unknown_identity"),
            (replace(current, association=b"other"), old, 20, "changed"),
            (replace(current, cache_frequency_khz=2412000), old, 20, "changed"),
            (replace(current, tx_duration_us=1), old, 20, "reset"),
            (
                replace(current, tx_duration_us=None),
                replace(old, rx_duration_us=None),
                20,
                "baseline",
            ),
        ):
            result = airtime(link, previous, elapsed)
            self.assertEqual(result["interval_reason"], reason)
            self.assertTrue(
                {"window_s", "rx_delta_us", "tx_delta_us"}.isdisjoint(result)
            )
        self.assertEqual(
            airtime(replace(current, tx_retries=0), old, 20),
            {
                "rx_us": 20,
                "tx_us": 90,
                "rx_delta_us": 10,
                "tx_delta_us": 0,
                "window_s": 20,
            },
        )
        self.assertEqual(
            airtime(replace(current, tx_duration_us=None), old, 20),
            {"rx_us": 20, "rx_delta_us": 10, "window_s": 20},
        )
        self.assertIsNone(airtime(FIRST, old, 20))

    def test_traffic_compares_only_continuous_wide_counters_and_separates_packets(self):
        first = replace(FIRST, rx_bytes=2**40, tx_bytes32=3, tx_packets=5)
        current = replace(first, rx_bytes=2**40 + 300, tx_bytes32=900, tx_packets=5)

        def traffic(**changes):
            return wifi_link._counter_group(
                replace(current, **changes), first, 20, wifi_link.TRAFFIC
            )

        self.assertEqual(
            traffic(),
            {
                "rx_bytes": 2**40 + 300,
                "rx_delta_bytes": 300,
                "tx_bytes32": 900,
                "window_s": 20,
            },
        )
        self.assertEqual(
            traffic(rx_bytes=None),
            {"tx_bytes32": 900, "interval_reason": "totals_only"},
        )
        self.assertEqual(
            traffic(rx_bytes=None, tx_bytes32=None, tx_bytes=900)["interval_reason"],
            "baseline",
        )
        self.assertEqual(traffic(association=b"other")["interval_reason"], "changed")
        self.assertEqual(traffic(rx_bytes=9)["interval_reason"], "reset")
        self.assertEqual(
            wifi_link._counter_group(
                replace(current, rx_bytes=9), first, 20, wifi_link.PACKETS
            ),
            {"tx_packets": 5, "tx_delta_packets": 0, "window_s": 20},
        )

    def test_beacon_events_stop_at_roam_and_do_not_reset_frame_counts(self):
        first = replace(FIRST, rx_beacon=10, beacon_loss_count=2, rx_mpdus=40)
        current = replace(first, rx_beacon=14, rx_mpdus=42)

        def beacons(**changes):
            return wifi_link._counter_group(
                replace(current, **changes), first, 20, wifi_link.BEACONS
            )

        self.assertEqual(
            beacons(),
            {
                "received": 14,
                "received_delta": 4,
                "loss_events": 2,
                "loss_events_delta": 0,
                "window_s": 20,
            },
        )
        self.assertEqual(beacons(association=b"other")["interval_reason"], "changed")
        self.assertEqual(beacons(rx_beacon=1)["interval_reason"], "reset")
        self.assertEqual(beacons(beacon_loss_count=0)["interval_reason"], "reset")
        self.assertEqual(
            beacons(rx_beacon=None, beacon_loss_count=3),
            {"loss_events": 3, "loss_events_delta": 1, "window_s": 20},
        )
        counts = wifi_link._counter_group(
            replace(current, rx_beacon=1), first, 20, wifi_link.RECEIVE
        )
        self.assertEqual(counts["frames_delta"], 2)

    def test_receive_counts_keep_zeroes_and_never_cross_resets_or_roams(self):
        first = replace(FIRST, rx_mpdus=100, fcs_errors=3, rx_dropped_misc=2**40)
        current = replace(first, rx_mpdus=145, rx_dropped_misc=2**40 + 2, tx_retries=0)

        def receive(link, elapsed=20):
            return wifi_link._counter_group(link, first, elapsed, wifi_link.RECEIVE)

        self.assertEqual(
            receive(current),
            {
                "frames": 145,
                "frames_delta": 45,
                "fcs_errors": 3,
                "fcs_errors_delta": 0,
                "drops": 2**40 + 2,
                "drops_delta": 2,
                "window_s": 20,
            },
        )
        for patch_fields, elapsed, reason in (
            ({"rx_mpdus": 0}, 20, "reset"),
            ({"fcs_errors": 1}, 20, "reset"),
            ({"rx_dropped_misc": 0}, 20, "reset"),
            ({"association": None}, 20, "unknown_identity"),
            ({"association": b"new"}, 20, "changed"),
            ({"cache_frequency_khz": 2412000}, 20, "changed"),
            ({}, 40, "gap"),
        ):
            result = receive(replace(current, **patch_fields), elapsed)
            self.assertEqual(result["interval_reason"], reason)
            self.assertFalse(
                any(key.endswith("_delta") or key == "window_s" for key in result)
            )
        self.assertEqual(
            receive(replace(current, rx_mpdus=None, rx_dropped_misc=None)),
            {"fcs_errors": 3, "fcs_errors_delta": 0, "window_s": 20},
        )
        self.assertIsNone(receive(FIRST))

    @patch.object(wifi_link.sys, "platform", "win32")
    async def test_non_linux_does_not_try_netlink(self):
        source = wifi_link.WifiLinks()
        with (
            patch.object(wifi_link.nl80211, "read_station_snapshot") as query,
            patch.object(wifi_link, "monotonic", side_effect=[10, 11]),
        ):
            await source.async_refresh()
        query.assert_not_called()
        self.assertEqual(source.snapshot(11)["state"], "unsupported")
        self.assertEqual(source.snapshot(10_000)["state"], "unsupported")
