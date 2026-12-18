"""Wi-Fi capability metadata is local, rate-limited, and independent of activity."""

import errno
import unittest
from unittest.mock import patch

from custom_components.spectrum_observatory import wifi_hardware, wifi_interface_flags
from custom_components.spectrum_observatory.nl80211 import PhyChannel


class HardwareTests(unittest.IsolatedAsyncioTestCase):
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
                first["tx_limits"], {"count": 2, "low_mbm": -125, "high_mbm": 0}
            )
            self.assertIsNone(second["tx_limits"])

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
            wifi_hardware.nl80211, "read_phy_channels", return_value=channels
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
            wifi_hardware.nl80211, "read_phy_channels", return_value=channels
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
            wifi_hardware.nl80211, "read_phy_channels", return_value=channels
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
                "read_phy_channels",
                side_effect=[sample, PermissionError(errno.EPERM, "fixture")],
            ) as probe,
            patch.object(wifi_hardware, "monotonic", side_effect=[10, 11, 12, 70, 71]),
        ):
            await inventory.async_refresh()
            first = inventory.report
            await inventory.async_refresh()
            self.assertIs(inventory.report, first)
            probe.assert_called_once_with()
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
                "read_phy_channels",
                return_value=(PhyChannel(0, 0, 2412000, False),),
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
                "read_phy_channels",
                return_value=(PhyChannel(0, 0, 2412000, False),),
            ),
            patch.object(wifi_hardware, "monotonic", side_effect=[10, 14]),
        ):
            await inventory.async_refresh()
        self.assertEqual(inventory.snapshot(134)["state"], "reported")
        self.assertEqual(inventory.snapshot(135)["state"], "stale")

    @patch.object(wifi_hardware.sys, "platform", "linux")
    async def test_no_reported_frequencies_is_distinct_from_access_error(self):
        inventory = wifi_hardware.WifiHardware()
        with patch.object(wifi_hardware.nl80211, "read_phy_channels", return_value=()):
            await inventory.async_refresh()
        self.assertEqual(inventory.report["state"], "not_reported")
        self.assertEqual(inventory.report["bands"], [])

    @patch.object(wifi_hardware.sys, "platform", "win32")
    async def test_non_linux_is_explicit_and_never_opens_netlink(self):
        inventory = wifi_hardware.WifiHardware()
        with (
            patch.object(wifi_hardware.nl80211, "read_phy_channels") as probe,
            patch.object(wifi_interface_flags, "read_flags") as flags,
        ):
            await inventory.async_refresh()
            probe.assert_not_called()
            flags.assert_not_called()
        self.assertEqual(inventory.report["state"], "unsupported")
        self.assertEqual(
            inventory.report["interfaces"], {"state": "unsupported", "counts": None}
        )

    @patch.object(wifi_hardware.sys, "platform", "linux")
    async def test_interface_metadata_is_independent_of_phy_access_and_expires(self):
        inventory = wifi_hardware.WifiHardware()
        report = {"state": "reported", "counts": {"up": 0, "down": 1, "unknown": 0}}
        with (
            patch.object(
                wifi_hardware.nl80211, "read_phy_channels", side_effect=PermissionError
            ),
            patch.object(
                wifi_interface_flags, "read_flags", return_value=report
            ) as probe,
            patch.object(wifi_hardware, "monotonic", side_effect=[10, 14, 15]),
        ):
            await inventory.async_refresh()
            await inventory.async_refresh()
            probe.assert_called_once_with()
        self.assertEqual(inventory.snapshot(134)["state"], "unavailable")
        self.assertEqual(inventory.snapshot(134)["interfaces"], report)
        self.assertEqual(
            inventory.snapshot(135)["interfaces"], {"state": "stale", "counts": None}
        )
