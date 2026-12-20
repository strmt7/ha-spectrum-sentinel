"""Kernel-shaped fixtures for the read-only Wi-Fi interface summary."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from custom_components.spectrum_observatory import wifi_interface_flags


@unittest.skipUnless(sys.platform == "linux", "Linux sysfs uses directory handles")
class WifiInterfaceFlagsTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.root / "phy").mkdir()
        self.net = self.root / "net"
        self.net.mkdir()

    def _interface(self, name, flags, *, wireless=True):
        device = self.root / name
        device.mkdir()
        (self.net / name).symlink_to(device, target_is_directory=True)
        if wireless:
            (device / "phy80211").symlink_to(self.root / "phy")
        if flags is not None:
            (device / "flags").write_bytes(flags)
        return device

    def test_expired_request_never_opens_the_interface_directory(self):
        with (
            patch.object(wifi_interface_flags, "monotonic", return_value=60),
            patch.object(wifi_interface_flags.os, "scandir") as scan,
        ):
            report = wifi_interface_flags.read_flags(self.net, deadline=60)
        scan.assert_not_called()
        self.assertEqual(report, {"state": "stale", "counts": None})

    def test_expiry_while_opening_flags_skips_read(self):
        self._interface("one", b"0x1\n")
        original = wifi_interface_flags.os.open

        def open_file(path, *args, **kwargs):
            fd = original(path, *args, **kwargs)
            if path == "flags":
                clock.return_value = 60
            return fd

        with (
            patch.object(wifi_interface_flags, "monotonic", return_value=59) as clock,
            patch.object(wifi_interface_flags.os, "open", side_effect=open_file),
            patch.object(wifi_interface_flags.os, "read") as read,
        ):
            report = wifi_interface_flags.read_flags(self.net, deadline=60)
        read.assert_not_called()
        self.assertEqual(report, {"state": "stale", "counts": None})

    def test_expiry_after_first_interface_discards_counts_and_closes_descriptors(self):
        self._interface("one", b"0x1\n")
        self._interface("two", b"0x1\n")
        original = wifi_interface_flags.os.read

        def read(fd, limit):
            raw = original(fd, limit)
            clock.return_value = 60
            return raw

        with (
            patch.object(wifi_interface_flags, "monotonic", return_value=59) as clock,
            patch.object(wifi_interface_flags.os, "read", side_effect=read) as reads,
            patch.object(
                wifi_interface_flags.os, "close", wraps=wifi_interface_flags.os.close
            ) as closes,
            patch.object(
                wifi_interface_flags.os, "open", wraps=wifi_interface_flags.os.open
            ) as opens,
        ):
            report = wifi_interface_flags.read_flags(self.net, deadline=60)
        self.assertEqual(report, {"state": "stale", "counts": None})
        self.assertEqual(reads.call_count, 1)
        self.assertEqual(opens.call_count, 2)
        self.assertEqual(closes.call_count, 2)

    def test_reads_only_wireless_flags_and_only_the_administrative_bit(self):
        self._interface("fixture-up", b"0x1\n")
        down = self._interface("fixture-down", b"0x10040\n")
        self._interface("fixture-ethernet", b"0x1\n", wireless=False)
        self.assertEqual(
            wifi_interface_flags.read_flags(self.net),
            {"state": "reported", "counts": {"up": 1, "down": 1, "unknown": 0}},
        )
        self.assertEqual((down / "flags").read_bytes(), b"0x10040\n")

    def test_disappearing_interface_does_not_retain_old_counts(self):
        self._interface("fixture", b"0x1\n")
        self.assertEqual(wifi_interface_flags.read_flags(self.net)["counts"]["up"], 1)
        (self.net / "fixture").unlink()
        self.assertEqual(
            wifi_interface_flags.read_flags(self.net),
            {"state": "no_interface", "counts": None},
        )

    def test_empty_and_unavailable_are_not_zero_readings(self):
        self._interface("fixture-ethernet", b"0x1\n", wireless=False)
        self.assertEqual(
            wifi_interface_flags.read_flags(self.net),
            {"state": "no_interface", "counts": None},
        )
        self.assertEqual(
            wifi_interface_flags.read_flags(self.root / "unavailable"),
            {"state": "unavailable", "counts": None},
        )

    def test_missing_malformed_oversized_and_symlinked_flags_stay_unknown(self):
        self._interface("fixture-up", b"0xffffffff\n")
        self._interface("fixture-bad", b"0x0\n0x1\n")
        self._interface("fixture-long", b"0x1" + b"0" * 200 + b"\n")
        self._interface("fixture-missing", None)
        alias = self._interface("fixture-alias", None)
        (alias / "flags").symlink_to(self.root / "fixture-up" / "flags")
        self.assertEqual(
            wifi_interface_flags.read_flags(self.net),
            {"state": "partial", "counts": {"up": 1, "down": 0, "unknown": 4}},
        )

    def test_inaccessible_entry_is_partial_even_without_any_wifi_counts(self):
        (self.net / "removed").symlink_to(self.root / "missing")
        self.assertEqual(
            wifi_interface_flags.read_flags(self.net),
            {"state": "partial", "counts": None},
        )

    def test_caps_the_directory_walk_without_claiming_complete_counts(self):
        for n in range(4):
            self._interface(f"fixture-{n}", b"0x0\n")
        with patch.object(wifi_interface_flags, "MAX_NETDEVS", 2):
            self.assertEqual(
                wifi_interface_flags.read_flags(self.net),
                {"state": "partial", "counts": {"up": 0, "down": 2, "unknown": 0}},
            )

    def test_device_directory_is_pinned_between_identification_and_flag_read(self):
        device = self._interface("fixture-moving", b"0x0\n")
        original = wifi_interface_flags.os.readlink

        def swap(path, *, dir_fd):
            result = original(path, dir_fd=dir_fd)
            device.rename(self.root / "original")
            device.mkdir()
            (device / "flags").write_bytes(b"0x1\n")
            return result

        with patch.object(wifi_interface_flags.os, "readlink", side_effect=swap):
            self.assertEqual(
                wifi_interface_flags.read_flags(self.net),
                {"state": "reported", "counts": {"up": 0, "down": 1, "unknown": 0}},
            )
