"""Verify capture retention without starting a browser."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from tests.sidebar_browser import save_capture


class SidebarCaptureTests(unittest.TestCase):
    def test_duplicate_filename_preserves_first_fixture(self):
        with TemporaryDirectory() as output:
            path = Path(output) / "wifi-airtime-phone.png"
            save_capture(path, b"channel")
            with self.assertRaises(FileExistsError):
                save_capture(path, b"station")
            self.assertEqual(path.read_bytes(), b"channel")
