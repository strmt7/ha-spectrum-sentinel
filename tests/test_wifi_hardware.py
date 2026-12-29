"""Wi-Fi capability metadata is local, rate-limited, and independent of activity."""

import errno
import json
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from custom_components.spectrum_observatory import wifi_hardware, wifi_interface_flags
from custom_components.spectrum_observatory.nl80211 import (
    AntennaCounts,
    PhyChannel,
    PhyInventory,
)
from custom_components.spectrum_observatory.observations import BluetoothCache
from custom_components.spectrum_observatory.receiver_paths import describe_paths


@patch.object(wifi_hardware.sys, "platform", "linux")
class InventoryContinuityTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.inventory = wifi_hardware.WifiHardware()
        self.now = 10
        self.epoch = 1
        self.enterContext(
            patch.object(wifi_hardware, "monotonic", side_effect=lambda: self.now)
        )
        self.enterContext(
            patch.object(
                wifi_hardware.observation_clock,
                "suspend_epoch",
                side_effect=lambda: self.epoch,
            )
        )
        self.wall = self.enterContext(
            patch.object(wifi_hardware, "time", return_value=1000)
        )
        self.channels = (PhyChannel(0, 0, 2412000, False, tx_limit_mbm=1750),)
        self.flags = {"state": "reported", "counts": {"up": 1, "down": 0, "unknown": 0}}
        self.phy = self.enterContext(
            patch.object(
                wifi_hardware.nl80211,
                "read_phy_inventory",
                return_value=PhyInventory(
                    self.channels, (AntennaCounts(0, 3, 2, 1, None),)
                ),
            )
        )
        self.sysfs = self.enterContext(
            patch.object(wifi_interface_flags, "read_flags", return_value=self.flags)
        )

    def assert_stale(self, last_check=None):
        self.assertEqual(
            self.inventory.snapshot(self.now),
            {
                "state": "stale",
                "bands": [],
                "checked_at": last_check,
                "interfaces": {"state": "stale", "counts": None},
            },
        )

    async def test_interface_match_requires_continuity_across_the_inventory_check(self):
        radio = (4, 101, 0)
        peer = (5, 202, 0)
        replacement = (4, 102, 0)
        observe = self.inventory.observe_interfaces
        matches = self.inventory.matches_interface
        observe({radio, peer}, continuous=False)
        self.assertFalse(matches(radio, 10, 10))
        await self.inventory.async_refresh()
        observe({radio, peer}, continuous=True)
        self.assertFalse(matches(radio, 9, 10))
        self.assertTrue(matches(radio, 11, 12))
        self.assertFalse(matches(radio, 11, 10))
        self.assertFalse(matches(radio, 11, 11 + wifi_hardware.PHY_STALE_S))
        observe({replacement, peer}, continuous=True)
        self.assertFalse(matches(replacement, 12, 12))
        self.assertTrue(matches(peer, 12, 12))
        observe({radio, peer}, continuous=True)
        self.assertFalse(matches(radio, 13, 13))
        observe(set(), continuous=True)
        observe({radio, peer}, continuous=True)
        self.assertFalse(matches(peer, 14, 14))
        self.now += wifi_hardware.PHY_REFRESH_S
        await self.inventory.async_refresh()
        self.assertFalse(matches(radio, self.now, self.now))
        self.now += 1
        observe({radio, peer}, continuous=True)
        self.assertTrue(matches(radio, self.now, self.now))
        observe({radio, peer}, continuous=False)
        self.assertFalse(matches(peer, self.now, self.now))
        self.now += wifi_hardware.PHY_REFRESH_S
        await self.inventory.async_refresh()
        self.now += 1
        observe({radio, peer}, continuous=True)
        self.assertTrue(matches(radio, self.now, self.now))
        self.epoch += 1
        self.assertFalse(matches(radio, self.now, self.now))

    async def test_large_band_summary_runs_in_the_existing_driver_worker(self):
        threads = {}
        summarize = wifi_hardware._summarize
        rows = tuple(
            PhyChannel(phy, 1, 5000000 + 5000 * i, False)
            for phy in range(32)
            for i in range(128)
        )

        def read(*, deadline):
            threads["driver"] = threading.get_ident()
            return PhyInventory(rows)

        def observe(*args, **kwargs):
            threads["summary"] = threading.get_ident()
            return summarize(*args, **kwargs)

        self.phy.side_effect = read
        with patch.object(wifi_hardware, "_summarize", side_effect=observe):
            await self.inventory.async_refresh()
        self.assertNotEqual(threads["summary"], threading.get_ident())
        self.assertEqual(threads["driver"], threads["summary"])
        self.assertEqual(
            sum(row["reported"] for row in self.inventory.snapshot(11)["bands"]), 4096
        )
        self.phy.assert_called_once_with(deadline=70)
        self.sysfs.assert_called_once_with(deadline=70)

    async def test_replacement_during_inventory_cannot_inherit_a_match(self):
        old, new = (4, 101, 0), (4, 102, 0)
        self.inventory.observe_interfaces({old}, continuous=False)

        async def change_interface(worker, read, requested):
            self.inventory.observe_interfaces({new}, continuous=True)
            return worker(read, requested)

        with patch.object(
            wifi_hardware.wifi_worker, "async_read", side_effect=change_interface
        ):
            await self.inventory.async_refresh()
        self.assertFalse(self.inventory.matches_interface(new, 11, 11))
        self.assertFalse(self.inventory.matches_interface(old, 11, 11))
        self.assertEqual(self.phy.call_count, 1)

    async def test_modes_follow_original_phy_and_band_without_aliasing_frequency_groups(
        self,
    ):
        rows = (
            PhyChannel(0, 0, 2412000, False),
            PhyChannel(0, 1, 5180000, False),
            PhyChannel(0, 1, 5955000, False),
            PhyChannel(0, 3, 5955000, False),
            PhyChannel(1, 1, 5180000, False),
        )
        role = wifi_hardware.nl80211.RoleCapability
        streams = (wifi_hardware.nl80211.SpatialStreams("80", 2, 1),)
        caps = (
            role(0, 1, "ap", ("he",), streams),
            role(
                0,
                3,
                "client",
                ("he", "eht"),
                eht_streams=(wifi_hardware.nl80211.SpatialStreams("320", 2, None),),
            ),
        )
        general = (
            wifi_hardware.nl80211.BandModes(
                0, 1, ("ht", "vht"), (wifi_hardware.nl80211.BandStreams("ht", 2, None),)
            ),
        )
        self.phy.side_effect = [
            PhyInventory(rows, roles=caps, band_modes=general),
            PhyInventory(rows),
        ]
        for index, expected in enumerate(
            ([None, {"ap": ["he"]}, {"client": ["he", "eht"]}, None], [None] * 4)
        ):
            self.now = 10 + index * wifi_hardware.PHY_REFRESH_S
            await self.inventory.async_refresh()
            snapshot = self.inventory.snapshot(self.now)
            self.assertEqual(
                [band.get("modes_by_role") for band in snapshot["bands"]], expected
            )
            self.assertEqual(
                [band.get("band_modes") for band in snapshot["bands"]],
                [None, ["ht", "vht"], None, None] if index == 0 else [None] * 4,
            )
            self.assertEqual(
                [band.get("band_streams") for band in snapshot["bands"]],
                [None, {"ht": {"rx": 2, "tx": None}}, None, None]
                if index == 0
                else [None] * 4,
            )
            self.assertEqual(
                [band.get("eht_streams") for band in snapshot["bands"]],
                [None, None, {"client": {"320": {"rx": 2, "tx": None}}}, None]
                if index == 0
                else [None] * 4,
            )
            self.assertEqual(
                [band.get("he_streams") for band in snapshot["bands"]],
                [None, {"ap": {"80": {"rx": 2, "tx": 1}}}, None, None]
                if index == 0
                else [None] * 4,
            )
        self.assertEqual(self.phy.call_count, 2)

    async def test_s1g_report_requires_matching_band_and_preserves_partial_details(
        self,
    ):
        rows = (
            PhyChannel(0, 4, 915500, False),
            PhyChannel(0, 1, 915500, False),
            PhyChannel(0, 1, 5180000, False),
            PhyChannel(1, 4, 915500, False),
        )
        cap = wifi_hardware.nl80211.S1gCapability(0, 8, (1, 2, 8), 1, None, True, False)
        self.phy.side_effect = [
            PhyInventory(rows, s1g=(cap,)),
            PhyInventory(rows, s1g=(cap._replace(max_width_mhz=2),)),
            PhyInventory(
                (PhyChannel(0, 4, 915500, False, widths_mhz=frozenset({16})),),
                s1g=(cap,),
            ),
            PhyInventory(rows[1:], s1g=(cap,)),
            PhyInventory(rows),
        ]
        for index, width in enumerate((8, None, None, None, None)):
            self.now = 10 + index * wifi_hardware.PHY_REFRESH_S
            await self.inventory.async_refresh()
            bands = self.inventory.snapshot(self.now)["bands"]
            self.assertTrue(all("s1g" not in b for b in bands[1:]))
            if index < 3:
                self.assertEqual(
                    bands[0]["s1g"],
                    {
                        "max_width_mhz": width,
                        "short_gi_mhz": [1, 2, 8],
                        "rx": 1,
                        "tx": None,
                        "twt_request": True,
                        "twt_respond": False,
                    },
                )
            else:
                self.assertNotIn("s1g", bands[0])

    async def test_edmg_options_stay_with_the_matching_radio_and_expire_on_removal(
        self,
    ):
        rows = (
            PhyChannel(2, 0, 2412000, False),
            PhyChannel(2, 2, 58320000, True),
            PhyChannel(2, 1, 58320000, True),
            PhyChannel(8, 2, 58320000, False),
        )
        caps = (wifi_hardware.nl80211.EdmgCapability(2, 15, 5),)
        self.phy.side_effect = [
            PhyInventory(rows, edmg=caps),
            PhyInventory(rows),
            PhyInventory(rows[:1], edmg=caps),
        ]
        for index, expected in enumerate(
            (
                [None, {"channel_mask": 15, "bw_config": 5}, None],
                [None, None, None],
                [None],
            )
        ):
            self.now = 10 + index * wifi_hardware.PHY_REFRESH_S
            await self.inventory.async_refresh()
            snapshot = self.inventory.snapshot(self.now)
            self.assertEqual([band.get("edmg") for band in snapshot["bands"]], expected)
        self.assertEqual(self.phy.call_count, 3)

    async def test_independent_usb_changes_leave_other_radio_paths_intact(self):
        wifi_hardware.observation_clock.suspend_epoch.boundary = None
        cache = BluetoothCache(enabled=True)

        def scanner(kind):
            return SimpleNamespace(
                source="private-" + kind,
                details=SimpleNamespace(scanner_type=SimpleNamespace(value=kind)),
            )

        uart, usb = scanner("uart"), scanner("usb")
        onboard = PhyInventory(self.channels + (PhyChannel(0, 1, 5180000, False),))
        dual = PhyInventory(
            onboard.channels + (PhyChannel(7, 0, 2412000, False),),
            (AntennaCounts(7, 2, 2, 2, 2),),
        )
        self.phy.side_effect = [
            dual,
            dual,
            OSError(errno.EAGAIN, "changed"),
            onboard,
            dual,
        ]
        for step, (roster, phys) in enumerate(
            (
                ([uart], [0, 0, 7]),
                ([usb, uart], [0, 0, 7]),
                ([uart, usb], []),
                ([usb, uart], [0, 0]),
                ([uart], [0, 0, 7]),
            )
        ):
            self.now = 10 + step * wifi_hardware.PHY_REFRESH_S
            await self.inventory.async_refresh()
            await self.inventory.async_refresh()
            hw = self.inventory.snapshot(self.now)
            self.assertEqual([row["phy"] for row in hw["bands"]], phys)
            self.assertEqual("antennas" in hw, 7 in phys)
            self.assertEqual(self.phy.call_count, step + 1)
            cache.record(
                [
                    SimpleNamespace(
                        time=self.now,
                        source=uart.source,
                        rssi=-63,
                        address="private-device",
                    )
                ],
                scanners=len(roster),
                at=1000 + self.now,
                steady=self.now,
                scanner_inventory=roster,
            )
            report = describe_paths(
                {
                    "wifi_hardware": hw,
                    "wifi_link": None,
                    "ble": cache.snapshot(self.now),
                    "power_sources": [],
                    "receiver_health": {"receivers": []},
                    "sweep_sources": [],
                    "radio_sources": [],
                    "feed_enabled": True,
                },
                local_wifi=None,
                wifi_relays=(),
                wifi_enabled=True,
                ble_scanners=cache.scanner_paths(self.now),
            )
            self.assertNotIn("private-", json.dumps(report))
            rows = report["rows"]
            states = {r["kind"]: r["state"] for r in rows}
            self.assertEqual(
                states["wifi_inventory"], "reported" if phys else "unavailable"
            )
            self.assertEqual(states["wifi_interface"], "reported")
            scanners = {
                r["scanner_type"]: r for r in rows if r["kind"] == "ble_scanner"
            }
            self.assertEqual(
                set(scanners), {"uart", "usb"} if usb in roster else {"uart"}
            )
            self.assertEqual(scanners["uart"]["selected_dbm"], -63)
            if usb in roster:
                self.assertEqual(scanners["usb"]["state"], "no_selected")
                self.assertNotIn("selected_dbm", scanners["usb"])

    async def test_resume_clears_both_paths_until_the_next_scheduled_read(self):
        await self.inventory.async_refresh()
        initial = self.inventory.snapshot(10)
        self.assertEqual(initial["bands"][0]["tx_limits"]["low_mbm"], 1750)
        self.assertEqual(initial["interfaces"], self.flags)
        self.assertEqual(initial["antennas"][0]["allowed_rx"], 2)
        self.now = 11
        self.wall.return_value = 800
        self.assertEqual(self.inventory.snapshot(self.now), initial)
        self.epoch += 1
        self.assert_stale(1000)
        await self.inventory.async_refresh()
        self.assert_stale(1000)
        self.phy.assert_called_once_with(deadline=70)
        self.sysfs.assert_called_once_with(deadline=70)
        self.now = 70
        self.phy.return_value = PhyInventory((PhyChannel(1, 1, 5200000, True),))
        self.sysfs.return_value = {"state": "no_interface", "counts": None}
        await self.inventory.async_refresh()
        current = self.inventory.snapshot(70)
        self.assertNotIn("antennas", current)
        self.assertEqual(current["checked_at"], 800)
        self.assertEqual(current["interfaces"]["state"], "no_interface")
        self.assertEqual([row["band"] for row in current["bands"]], ["5 GHz"])
        self.assertIsNone(current["bands"][0]["tx_limits"])

    async def test_suspend_between_reads_skips_sysfs(self):
        def read(*, deadline):
            self.assertEqual(deadline, self.now + 60)
            self.epoch += 1
            return PhyInventory(self.channels)

        self.phy.side_effect = read
        await self.inventory.async_refresh()
        self.assert_stale()
        self.sysfs.assert_not_called()
        self.wall.assert_not_called()

    async def test_suspend_during_sysfs_discards_both_results(self):
        await self.inventory.async_refresh()
        self.now = 70

        def read(*, deadline):
            self.assertEqual(deadline, self.now + 60)
            self.epoch += 1
            return self.flags

        self.sysfs.side_effect = read
        await self.inventory.async_refresh()
        self.assert_stale(1000)
        self.wall.assert_called_once_with()
        self.sysfs.side_effect = None
        self.now = 130
        await self.inventory.async_refresh()
        self.assertEqual(self.inventory.snapshot(130)["state"], "reported")

    async def test_expired_queue_work_never_touches_kernel(self):
        with patch.object(wifi_hardware, "monotonic", side_effect=[10, 70, 70]):
            await self.inventory.async_refresh()
        self.assert_stale()
        self.phy.assert_not_called()
        self.sysfs.assert_not_called()

    async def test_expired_second_worker_does_not_read_flags(self):
        with patch.object(wifi_hardware, "monotonic", side_effect=[10, 10, 11, 70, 70]):
            await self.inventory.async_refresh()
        self.assert_stale()
        self.phy.assert_called_once_with(deadline=70)
        self.sysfs.assert_not_called()

    async def test_late_result_is_not_redated_or_retried_in_a_burst(self):
        with patch.object(wifi_hardware, "monotonic", side_effect=[10, 30, 40, 50, 70]):
            await self.inventory.async_refresh()
        self.assert_stale()
        self.wall.assert_not_called()
        self.now = 109
        await self.inventory.async_refresh()
        self.phy.assert_called_once_with(deadline=70)
        self.sysfs.assert_called_once_with(deadline=70)
        self.now = 110
        await self.inventory.async_refresh()
        self.assertEqual(self.phy.call_count, 2)
        self.assertEqual(self.sysfs.call_count, 2)
        self.assertEqual(self.inventory.snapshot(110)["state"], "reported")


class HardwareTests(unittest.IsolatedAsyncioTestCase):
    def test_spectral_density_uses_distinct_non_disabled_consistent_centers(self):
        channels = (
            PhyChannel(0, 3, 5955000, False, psd_limit_dbm=-5),
            PhyChannel(0, 1, 5955000, False, psd_limit_dbm=-5),
            PhyChannel(0, 3, 5975000, False, psd_limit_dbm=0),
            PhyChannel(0, 3, 5995000, True, psd_limit_dbm=-10),
            PhyChannel(0, 3, 6015000, False, psd_limit_dbm=10),
            PhyChannel(0, 1, 6015000, False, psd_limit_dbm=2),
            PhyChannel(1, 3, 5955000, False, tx_limit_mbm=1000),
        )
        for sequence in (channels, tuple(reversed(channels))):
            first, second = wifi_hardware._summarize(sequence)
            self.assertEqual(
                first["psd_limits"],
                {
                    "count": 2,
                    "low_dbm": -5,
                    "high_dbm": 0,
                    "lowest": {"khz": 5955000},
                    "highest": {"khz": 5975000},
                },
            )
            self.assertIsNone(first["tx_limits"])
            self.assertNotIn("psd_limits", second)

    def test_full_inventory_matches_independent_set_comparison(self):
        channels = []
        enabled = {}
        for phy in range(128):
            # Some radios have identical lists, others have overlapping gaps.
            enabled[phy] = set()
            for index in range(32):
                khz = 5180000 + index * 5000 + (phy % (index + 1))
                disabled = (phy + index) % 7 == 0
                channels.append(PhyChannel(phy, phy % 4, khz, disabled))
                if not disabled:
                    enabled[phy].add(khz)
        rows = wifi_hardware._summarize(tuple(reversed(channels)))
        self.assertEqual(len(rows), 128)
        for row in rows:
            phy = row["phy"]
            others = set().union(*(s for k, s in enabled.items() if k != phy))
            self.assertEqual(row["shared_centers"], len(enabled[phy] & others))
            self.assertEqual(
                row["reported"] - row["disabled"] - row["shared_centers"],
                len(enabled[phy] - others),
            )

    def test_channel_map_keeps_disabled_flags_and_exact_gaps_on_each_adapter(self):
        channels = (
            PhyChannel(0, 3, 5965001, False, no_ir=True),
            PhyChannel(0, 1, 5965001, True, radar_required=True),
            PhyChannel(0, 3, 5985000, False),
            PhyChannel(2, 1, 5965001, False),
        )
        for sequence in (channels, channels[::-1]):
            first, second = wifi_hardware._summarize(sequence)
            self.assertEqual(
                first["channel_map"],
                [(5965001, True, True, True), (5985000, False, False, False)],
            )
            self.assertEqual(second["channel_map"], [(5965001, False, False, False)])
            self.assertEqual(first["shared_centers"], 0)

    def test_compare_exact_centers_after_merging_every_radio(self):
        channels = (
            PhyChannel(0, 0, 2412000, False, no_ir=True),
            PhyChannel(0, 1, 2412000, False),
            PhyChannel(0, 0, 2437000, False),
            PhyChannel(0, 0, 2462000, False),
            PhyChannel(8, 9, 2412000, False),
            PhyChannel(8, 9, 2437001, False),
            PhyChannel(8, 9, 2462000, False),
            PhyChannel(8, 0, 2462000, True),
            PhyChannel(11, 2, 2412000, False, radar_required=True),
            PhyChannel(11, 2, 5180000, False),
        )
        for sequence in (channels, tuple(reversed(channels))):
            rows = wifi_hardware._summarize(sequence)
            self.assertEqual(
                [
                    (r["phy"], r["reported"], r["disabled"], r["shared_centers"])
                    for r in rows
                ],
                [(0, 3, 0, 1), (8, 3, 1, 1), (11, 1, 0, 1), (11, 1, 0, 0)],
            )
        self.assertNotIn("shared_centers", wifi_hardware._summarize(channels[:4])[0])

    def test_limit_range_counts_distinct_consistent_non_disabled_centers(self):
        channels = (
            PhyChannel(0, 1, 5200000, False, tx_limit_mbm=0),
            PhyChannel(0, 3, 5200000, False, tx_limit_mbm=0),
            PhyChannel(0, 1, 5220000, False, tx_limit_mbm=-125),
            PhyChannel(0, 1, 5240000, False, tx_limit_mbm=3000),
            PhyChannel(0, 3, 5240000, True),
            PhyChannel(0, 1, 5260000, False, tx_limit_mbm=1800),
            PhyChannel(0, 3, 5260000, False, tx_limit_mbm=1700),
            PhyChannel(0, 1, 5280000, False),
            PhyChannel(1, 1, 5200000, True, tx_limit_mbm=500),
        )
        for sequence in (channels, tuple(reversed(channels))):
            first, second = wifi_hardware._summarize(sequence)
            self.assertEqual(first["reported"], 5)
            self.assertEqual(
                first["tx_limits"],
                {
                    "count": 2,
                    "low_mbm": -125,
                    "high_mbm": 0,
                    "lowest": {"khz": 5220000},
                    "highest": {"khz": 5200000},
                },
            )
            self.assertIsNone(second["tx_limits"])

    def test_power_centers_keep_independent_conflicts_and_missing_limits(self):
        def channel(khz, tx, psd, *, disabled=False, phy=0):
            return PhyChannel(phy, 1, khz, disabled, tx_limit_mbm=tx, psd_limit_dbm=psd)

        rows = (
            channel(5180001, 0, -6),
            channel(5180001, 0, -5),
            channel(5200000, 1900, 0),
            channel(5200000, 2000, 0),
            channel(5220000, None, None),
            channel(5240000, -125, 2),
            channel(5260000, 2500, 3),
            channel(5260000, None, None, disabled=True),
            channel(5240000, 2100, 1, phy=1),
        )
        for sequence in (rows, rows[::-1]):
            first, second = wifi_hardware._summarize(sequence)
            self.assertEqual(
                first["power_centers"],
                [
                    (5180001, 0, None),
                    (5200000, None, 0),
                    (5220000, None, None),
                    (5240000, -125, 2),
                ],
            )
            self.assertEqual(first["tx_limits"]["count"], 2)
            self.assertEqual(first["psd_limits"]["count"], 2)
            self.assertNotIn("power_centers", second)
            self.assertEqual(second["tx_limits"]["low_mbm"], 2100)

    def test_limit_ties_count_centers_once_and_stay_with_the_adapter(self):
        channels = (
            PhyChannel(0, 7, 902501, False, tx_limit_mbm=1000, psd_limit_dbm=1),
            PhyChannel(0, 7, 903501, False, tx_limit_mbm=1000, psd_limit_dbm=-2),
            PhyChannel(0, 7, 904501, False, tx_limit_mbm=2000, psd_limit_dbm=1),
            PhyChannel(1, 7, 904501, False, tx_limit_mbm=1000),
        )
        for sequence in (channels, tuple(reversed(channels))):
            a, b = wifi_hardware._summarize((*sequence, channels[0]))
            self.assertEqual(a["tx_limits"]["lowest"], {"count": 2})
            self.assertEqual(a["tx_limits"]["highest"], {"khz": 904501})
            self.assertEqual(a["psd_limits"]["lowest"], {"khz": 903501})
            self.assertEqual(a["psd_limits"]["highest"], {"count": 2})
            self.assertNotIn("lowest", b["tx_limits"])
            self.assertNotIn("highest", b["tx_limits"])

    def test_dfs_coverage_excludes_disabled_and_non_radar_centers(self):
        def channel(mhz, state, ms, *, radar=True, disabled=False, band=1):
            return PhyChannel(
                0,
                band,
                mhz * 1000,
                disabled,
                radar_required=radar,
                dfs_state=state,
                cac_ms=ms,
            )

        rows = (
            channel(5260, 0, 60000),
            channel(5260, 0, 60000, band=3),
            channel(5280, 1, None),
            channel(5300, 2, 600000),
            channel(5320, 2, 60000),
            channel(5320, 1, 60000, band=3),
            channel(5500, 0, 500, disabled=True),
            channel(5180, 1, 100, radar=False),
        )
        for sequence in (rows, rows[::-1]):
            (row,) = wifi_hardware._summarize(sequence)
            self.assertEqual(row["radar_required"], 5)
            self.assertEqual(
                row["dfs"],
                {
                    "total": 4,
                    "needs_check": 1,
                    "unavailable": 1,
                    "checked": 1,
                    "check_duration": {"count": 3, "low_ms": 60000, "high_ms": 600000},
                    "centers": [
                        (5260000, 0, 60000),
                        (5280000, 1, None),
                        (5300000, 2, 600000),
                        (5320000, None, 60000),
                    ],
                },
            )
        (row,) = wifi_hardware._summarize((channel(5260, None, None), *rows[-2:]))
        self.assertNotIn("dfs", row)
        (row,) = wifi_hardware._summarize((channel(5260, None, 60000),))
        self.assertEqual(row["dfs"]["check_duration"]["count"], 1)
        self.assertEqual(row["dfs"]["needs_check"], 0)
        self.assertEqual(row["dfs"]["centers"], [(5260000, None, 60000)])

    def test_dfs_elapsed_stays_with_one_state_and_adapter(self):
        def channel(khz, state, elapsed, *, phy=0, radar=True, disabled=False):
            return PhyChannel(
                phy,
                1,
                khz,
                disabled,
                radar_required=radar,
                dfs_state=state,
                dfs_elapsed_ms=elapsed,
            )

        rows = (
            channel(5260001, 0, 0),
            channel(5260002, 1, 50),
            channel(5260002, 1, 60),
            channel(5280000, 2, 70),
            channel(5280000, 0, 70),
            channel(5300000, None, 80),
            channel(5320000, 2, 90, disabled=True),
            channel(5500000, 0, 100, radar=False),
            channel(5260001, 1, 200, phy=1),
        )
        for sequence in (rows, rows[::-1]):
            first, second = wifi_hardware._summarize(sequence)
            self.assertEqual(first["dfs"]["state_elapsed_ms"], [(5260001, 0, 0)])
            self.assertEqual(second["dfs"]["state_elapsed_ms"], [(5260001, 1, 200)])
            self.assertEqual(first["dfs"]["unavailable"], 1)
            self.assertNotIn("check_duration", first["dfs"])

    def test_radar_duration_conflict_does_not_change_state_or_another_radio(self):
        rows = (
            PhyChannel(
                0, 1, 5260001, False, radar_required=True, dfs_state=0, cac_ms=60000
            ),
            PhyChannel(
                0, 1, 5260001, False, radar_required=True, dfs_state=0, cac_ms=600000
            ),
            PhyChannel(
                1, 1, 5260001, False, radar_required=True, dfs_state=2, cac_ms=60000
            ),
        )
        for sequence in (rows, rows[::-1]):
            first, second = wifi_hardware._summarize(sequence)
            self.assertEqual(first["dfs"]["centers"], [(5260001, 0, None)])
            self.assertNotIn("check_duration", first["dfs"])
            self.assertEqual(second["dfs"]["centers"], [(5260001, 2, 60000)])

    def test_width_counts_exclude_conflicts_and_disabled_centers_independently(self):
        def row(phy, band, khz, *widths, disabled=False, flags=()):
            return PhyChannel(
                phy,
                band,
                khz,
                disabled,
                widths_mhz=frozenset(widths),
                restrictions=frozenset(flags),
            )

        channels = (
            row(0, 4, 915000, 1, 2, 4, 8, 16),
            row(0, 9, 915000, 1, flags=("no_4mhz", "no_8mhz", "no_16mhz")),
            row(0, 4, 915500, 1, 4, 8),
            row(0, 4, 916500, 16),
            row(0, 9, 916500, disabled=True),
            row(8, 4, 915000, 16),
            row(9, 4, 915000, flags=("no_4mhz",)),
        )
        for rows in (channels, channels[::-1]):
            first, second, negative_only = wifi_hardware._summarize(rows)
            self.assertEqual(
                first["width_counts_mhz"], {"1": 2, "2": 1, "4": 1, "8": 1}
            )
            self.assertEqual(
                first["restrictions"], {"no_4mhz": 1, "no_8mhz": 1, "no_16mhz": 1}
            )
            self.assertEqual(
                first["frequency_rules"],
                [
                    {
                        "centers_khz": [915000],
                        "widths_mhz": [1, 2],
                        "restrictions": ["no_16mhz", "no_4mhz", "no_8mhz"],
                    },
                    {
                        "centers_khz": [915500],
                        "widths_mhz": [1, 4, 8],
                        "restrictions": [],
                    },
                ],
            )
            self.assertEqual(
                second["frequency_rules"],
                [{"centers_khz": [915000], "widths_mhz": [16], "restrictions": []}],
            )
            self.assertEqual(second["width_counts_mhz"], {"16": 1})
            self.assertNotIn("width_counts_mhz", negative_only)

    def test_frequency_restrictions_merge_per_radio_and_skip_disabled_centers(self):
        def row(phy, band, mhz, *flags, disabled=False):
            return PhyChannel(
                phy, band, mhz * 1000, disabled, restrictions=frozenset(flags)
            )

        channels = (
            row(0, 3, 5955, "indoor_only", "no_320mhz"),
            row(0, 1, 5955, "indoor_only", "no_eht"),
            row(0, 3, 5975, "no_320mhz"),
            row(0, 3, 5995, "no_160mhz"),
            row(0, 1, 5995, disabled=True),
            row(8, 3, 5955, "no_he"),
            row(9, 3, 5955),
        )
        for rows in (channels, channels[::-1]):
            first, second, legacy = wifi_hardware._summarize(rows)
            self.assertEqual(
                first["restrictions"], {"indoor_only": 1, "no_320mhz": 2, "no_eht": 1}
            )
            self.assertEqual(first["reported"] - first["disabled"], 2)
            self.assertEqual(second["restrictions"], {"no_he": 1})
            self.assertNotIn("restrictions", legacy)
            self.assertNotIn("frequency_rules", legacy)

    def test_equal_rules_share_a_list_without_inventing_intermediate_centers(self):
        channels = tuple(
            PhyChannel(8, 4, khz, False, widths_mhz=frozenset({1, 2}))
            for khz in (917500, 915001, 917500)
        )
        (row,) = wifi_hardware._summarize(channels)
        self.assertEqual(
            row["frequency_rules"],
            [
                {
                    "centers_khz": [915001, 917500],
                    "widths_mhz": [1, 2],
                    "restrictions": [],
                }
            ],
        )
        self.assertEqual(row["width_counts_mhz"], {"1": 2, "2": 2})

    @patch.object(wifi_hardware.sys, "platform", "linux")
    async def test_separates_phy_groups_and_disabled_counts(self):
        channels = (
            PhyChannel(0, 0, 2412000, False),
            PhyChannel(0, 0, 2437000, False),
            PhyChannel(1, 3, 5955000, True),
            PhyChannel(1, 3, 5975000, True),
            PhyChannel(1, 12, 7600000, False),
        )
        inventory = wifi_hardware.WifiHardware()
        self.assertEqual(inventory.report["state"], "waiting")
        with patch.object(
            wifi_hardware.nl80211,
            "read_phy_inventory",
            return_value=PhyInventory(channels),
        ):
            await inventory.async_refresh()
        report = inventory.report
        self.assertEqual(report["state"], "reported")
        checked_at = report["checked_at"]
        assert checked_at is not None
        self.assertGreater(checked_at, 0)
        self.assertNotIn("count", report)
        self.assertEqual(
            report["bands"],
            [
                {
                    "phy": 0,
                    "band": "2.4 GHz",
                    "low_khz": 2412000,
                    "high_khz": 2437000,
                    "channel_map": [
                        (2412000, False, False, False),
                        (2437000, False, False, False),
                    ],
                    "shared_centers": 0,
                    "reported": 2,
                    "disabled": 0,
                    "no_ir": 0,
                    "radar_required": 0,
                    "tx_limits": None,
                },
                {
                    "phy": 1,
                    "band": "6 GHz",
                    "low_khz": 5955000,
                    "high_khz": 5975000,
                    "channel_map": [
                        (5955000, True, False, False),
                        (5975000, True, False, False),
                    ],
                    "shared_centers": 0,
                    "reported": 2,
                    "disabled": 2,
                    "no_ir": 0,
                    "radar_required": 0,
                    "tx_limits": None,
                },
                {
                    "phy": 1,
                    "band": "Band 12",
                    "low_khz": 7600000,
                    "high_khz": 7600000,
                    "channel_map": [(7600000, False, False, False)],
                    "shared_centers": 0,
                    "reported": 1,
                    "disabled": 0,
                    "no_ir": 0,
                    "radar_required": 0,
                    "tx_limits": None,
                },
            ],
        )

    @patch.object(wifi_hardware.sys, "platform", "linux")
    async def test_groups_by_center_even_if_the_driver_mixes_band_ids(self):
        channels = (
            PhyChannel(0, 1, 5200000, False),
            PhyChannel(0, 1, 5965000, True, no_ir=True),
            PhyChannel(0, 1, 5985000, True),
            PhyChannel(0, 3, 5965000, False, no_ir=True, radar_required=True),
        )
        inventory = wifi_hardware.WifiHardware()
        with patch.object(
            wifi_hardware.nl80211,
            "read_phy_inventory",
            return_value=PhyInventory(channels),
        ):
            await inventory.async_refresh()
        self.assertEqual(
            [
                (row["band"], row["low_khz"], row["reported"], row["disabled"])
                for row in inventory.report["bands"]
            ],
            [("5 GHz", 5200000, 1, 0), ("6 GHz", 5965000, 2, 2)],
        )

        merged = inventory.report["bands"][1]
        self.assertEqual((merged["no_ir"], merged["radar_required"]), (1, 1))

    @patch.object(wifi_hardware.sys, "platform", "linux")
    async def test_unmapped_frequencies_do_not_form_an_invented_band_span(self):
        channels = (
            PhyChannel(0, 12, 3650000, False),
            PhyChannel(0, 12, 7600000, True),
        )
        inventory = wifi_hardware.WifiHardware()
        with patch.object(
            wifi_hardware.nl80211,
            "read_phy_inventory",
            return_value=PhyInventory(channels),
        ):
            await inventory.async_refresh()
        self.assertEqual(
            [
                (row["low_khz"], row["high_khz"], row["reported"])
                for row in inventory.report["bands"]
            ],
            [(3650000, 3650000, 1), (7600000, 7600000, 1)],
        )

    @patch.object(wifi_hardware.sys, "platform", "linux")
    async def test_throttles_refresh_and_does_not_hold_failed_inventory_out_as_current(
        self,
    ):
        inventory = wifi_hardware.WifiHardware()
        sample = (PhyChannel(0, 0, 2412000, False),)
        with (
            patch.object(
                wifi_hardware.nl80211,
                "read_phy_inventory",
                side_effect=[
                    PhyInventory(sample),
                    PermissionError(errno.EPERM, "fixture"),
                ],
            ) as probe,
            patch.object(
                wifi_hardware,
                "monotonic",
                side_effect=[10, 10, 10, 10, 11, 12, 70, 70, 70, 70, 71],
            ),
        ):
            await inventory.async_refresh()
            first = inventory.report
            await inventory.async_refresh()
            self.assertIs(inventory.report, first)
            probe.assert_called_once_with(deadline=70)
            await inventory.async_refresh()
        self.assertEqual(probe.call_count, 2)
        self.assertEqual(inventory.report["state"], "unavailable")
        self.assertEqual(inventory.report["bands"], [])

    @patch.object(wifi_hardware.sys, "platform", "linux")
    async def test_overdue_inventory_stops_presenting_old_capabilities(self):
        inventory = wifi_hardware.WifiHardware()
        with (
            patch.object(
                wifi_hardware.nl80211,
                "read_phy_inventory",
                return_value=PhyInventory((PhyChannel(0, 0, 2412000, False),)),
            ),
            patch.object(wifi_hardware, "monotonic", return_value=10),
        ):
            await inventory.async_refresh()
        self.assertEqual(inventory.snapshot(130)["state"], "reported")
        overdue = inventory.snapshot(131)
        self.assertEqual(overdue["state"], "stale")
        self.assertEqual(overdue["bands"], [])

    @patch.object(wifi_hardware.sys, "platform", "linux")
    async def test_freshness_starts_when_the_driver_read_finishes(self):
        inventory = wifi_hardware.WifiHardware()
        with (
            patch.object(
                wifi_hardware.nl80211,
                "read_phy_inventory",
                return_value=PhyInventory((PhyChannel(0, 0, 2412000, False),)),
            ),
            patch.object(wifi_hardware, "monotonic", side_effect=[10, 10, 11, 12, 14]),
        ):
            await inventory.async_refresh()
        self.assertEqual(inventory.snapshot(134)["state"], "reported")
        self.assertEqual(inventory.snapshot(135)["state"], "stale")

    @patch.object(wifi_hardware.sys, "platform", "linux")
    async def test_interface_roles_survive_missing_channels_but_expire_with_inventory(
        self,
    ):
        inventory = wifi_hardware.WifiHardware()
        roles = wifi_hardware.nl80211.InterfaceRoles
        with (
            patch.object(
                wifi_hardware.nl80211,
                "read_phy_inventory",
                return_value=PhyInventory(
                    interface_roles=(
                        roles(0, ("client",)),
                        roles(8, ("ap", "ap_vlan"), ("ap_vlan",)),
                    )
                ),
            ) as probe,
            patch.object(
                wifi_interface_flags,
                "read_flags",
                return_value={"state": "no_interface", "counts": None},
            ),
            patch.object(wifi_hardware, "monotonic", return_value=10),
        ):
            await inventory.async_refresh()
            await inventory.async_refresh()
            probe.assert_called_once_with(deadline=70)
        report = inventory.snapshot(11)
        self.assertEqual(report["state"], "reported")
        self.assertEqual(report["bands"], [])
        self.assertEqual(
            report["interface_roles"],
            [
                {"phy": 0, "roles": ["client"]},
                {"phy": 8, "roles": ["ap", "ap_vlan"], "software": ["ap_vlan"]},
            ],
        )
        self.assertNotIn("interface_roles", inventory.snapshot(131))

    @patch.object(wifi_hardware.sys, "platform", "linux")
    async def test_queue_only_report_uses_inventory_lifetime(self):
        inventory = wifi_hardware.WifiHardware()
        queue = wifi_hardware.nl80211.AdapterQueue(
            0, backlog_packets=0, packet_limit=128
        )
        with (
            patch.object(
                wifi_hardware.nl80211,
                "read_phy_inventory",
                return_value=PhyInventory(tx_queues=(queue,)),
            ) as probe,
            patch.object(
                wifi_interface_flags,
                "read_flags",
                return_value={"state": "no_interface", "counts": None},
            ),
            patch.object(wifi_hardware, "monotonic", return_value=10),
        ):
            await inventory.async_refresh()
            await inventory.async_refresh()
            probe.assert_called_once_with(deadline=70)
        report = inventory.snapshot(11)
        self.assertEqual(report["state"], "reported")
        self.assertEqual(report["bands"], [])
        self.assertEqual(
            report["tx_queues"], [{"phy": 0, "backlog_packets": 0, "packet_limit": 128}]
        )
        self.assertNotIn("tx_queues", inventory.snapshot(131))

    @patch.object(wifi_hardware.sys, "platform", "linux")
    async def test_physical_radio_only_report_expires_with_the_inventory(self):
        inventory = wifi_hardware.WifiHardware()
        unit = wifi_hardware.nl80211.PhysicalRadio(7, 0, ((902000, 928000),), 2)
        with (
            patch.object(
                wifi_hardware.nl80211,
                "read_phy_inventory",
                return_value=PhyInventory(physical_radios=(unit,)),
            ) as probe,
            patch.object(
                wifi_interface_flags,
                "read_flags",
                return_value={"state": "no_interface", "counts": None},
            ),
            patch.object(wifi_hardware, "monotonic", return_value=10),
        ):
            await inventory.async_refresh()
            await inventory.async_refresh()
            probe.assert_called_once_with(deadline=70)
        report = inventory.snapshot(11)
        self.assertEqual(report["state"], "reported")
        self.assertEqual(report["bands"], [])
        self.assertEqual(
            report["physical_radios"],
            [{"phy": 7, "index": 0, "ranges_khz": [[902000, 928000]], "antennas": 2}],
        )
        self.assertNotIn("physical_radios", inventory.snapshot(131))

    @patch.object(wifi_hardware.sys, "platform", "linux")
    async def test_antenna_only_driver_preserves_empty_frequency_inventory(self):
        inventory = wifi_hardware.WifiHardware()
        with (
            patch.object(
                wifi_hardware.nl80211,
                "read_phy_inventory",
                return_value=PhyInventory(
                    antennas=(AntennaCounts(7, None, None, 2, 1),)
                ),
            ) as probe,
            patch.object(
                wifi_interface_flags,
                "read_flags",
                return_value={"state": "no_interface", "counts": None},
            ),
            patch.object(wifi_hardware, "monotonic", return_value=10),
        ):
            await inventory.async_refresh()
            await inventory.async_refresh()
            probe.assert_called_once_with(deadline=70)
        report = inventory.snapshot(11)
        self.assertEqual(report["state"], "reported")
        self.assertEqual(report["bands"], [])
        self.assertEqual(
            report["antennas"],
            [
                {
                    "phy": 7,
                    "available_rx": None,
                    "allowed_rx": None,
                    "available_tx": 2,
                    "allowed_tx": 1,
                }
            ],
        )
        self.assertNotIn("antennas", inventory.snapshot(131))

    @patch.object(wifi_hardware.sys, "platform", "linux")
    async def test_no_reported_frequencies_is_distinct_from_access_error(self):
        inventory = wifi_hardware.WifiHardware()
        with patch.object(
            wifi_hardware.nl80211, "read_phy_inventory", return_value=PhyInventory()
        ):
            await inventory.async_refresh()
        self.assertEqual(inventory.report["state"], "not_reported")
        self.assertEqual(inventory.report["bands"], [])

    @patch.object(wifi_hardware.sys, "platform", "win32")
    async def test_non_linux_is_explicit_and_never_opens_netlink(self):
        inventory = wifi_hardware.WifiHardware()
        with (
            patch.object(wifi_hardware.nl80211, "read_phy_inventory") as probe,
            patch.object(wifi_interface_flags, "read_flags") as flags,
        ):
            await inventory.async_refresh()
            probe.assert_not_called()
            flags.assert_not_called()
        self.assertEqual(inventory.report["state"], "unsupported")
        self.assertEqual(inventory.snapshot(10_000_000)["state"], "unsupported")
        self.assertEqual(
            inventory.report["interfaces"], {"state": "unsupported", "counts": None}
        )

    @patch.object(wifi_hardware.sys, "platform", "linux")
    async def test_interface_metadata_is_independent_of_phy_access_and_expires(self):
        inventory = wifi_hardware.WifiHardware()
        report = {"state": "reported", "counts": {"up": 0, "down": 1, "unknown": 0}}
        with (
            patch.object(
                wifi_hardware.nl80211, "read_phy_inventory", side_effect=PermissionError
            ),
            patch.object(
                wifi_interface_flags, "read_flags", return_value=report
            ) as probe,
            patch.object(
                wifi_hardware, "monotonic", side_effect=[10, 10, 11, 12, 14, 15]
            ),
        ):
            await inventory.async_refresh()
            await inventory.async_refresh()
            probe.assert_called_once_with(deadline=70)
        self.assertEqual(inventory.snapshot(134)["state"], "unavailable")
        self.assertEqual(inventory.snapshot(134)["interfaces"], report)
        self.assertEqual(
            inventory.snapshot(135)["interfaces"], {"state": "stale", "counts": None}
        )
