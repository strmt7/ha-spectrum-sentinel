"""Reproduce the wireless source counts without fetching or unpacking Linux."""

import hashlib
import io
import runpy
import tarfile
import tempfile
import unittest
from pathlib import Path

READER = (
    Path(__file__).resolve().parents[1]
    / "docs/evidence/device-compatibility/linux_inventory.py"
)


class WirelessInventoryTests(unittest.TestCase):
    def test_driver_references_and_shared_stack_are_counted_separately(self):
        inventory = runpy.run_path(str(READER))["inventory"]
        files = {
            "drivers/net/wireless/example/Kconfig": b"config WLAN_VENDOR_EXAMPLE\n",
            "drivers/net/wireless/example/nested/radio.c": (
                b".get_station = sample,\n.get_station = sample,\n"
                b".get_survey = NULL,\nstation->pertid = NULL;\n"
            ),
            "drivers/net/wireless/example/common.h": (
                b"NL80211_TID_STATS_TX_MSDU NL80211_TID_STATS_RX_MSDU\n"
            ),
            "drivers/net/wireless/example/other.c": b"pertid_extra\n",
            "drivers/net/wireless/example/README": b"pertid\n",
            "net/mac80211/sta_info.c": b"station->pertid\n",
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "source.tar.xz"
            with tarfile.open(path, "w:xz") as tree:
                for name, content in files.items():
                    member = tarfile.TarInfo("linux-test/" + name)
                    member.size = len(content)
                    tree.addfile(member, io.BytesIO(content))
            summary = io.StringIO()
            with self.assertRaisesRegex(ValueError, "digest mismatch"):
                inventory(path, "0" * 64, summary=summary)
            self.assertEqual(summary.getvalue(), "")
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            rows = inventory(path, digest, summary=summary)
            self.assertEqual(rows, {"example": {"get_station": {b"sample"}}})
            self.assertIn("headers: 3.", summary.getvalue())
            self.assertIn("NL80211_TID_STATS_: 2.", summary.getvalue())
            self.assertEqual(list(path.parent.iterdir()), [path])
