"""Verify capture retention without starting a browser."""

import ast
import re
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tests.sidebar_browser import save_capture, screenshot


class SidebarCaptureTests(unittest.TestCase):
    def test_literal_capture_names_are_unique(self):
        """Check static names locally. Exclusive writes still cover generated names."""
        source = Path(__file__).with_name("sidebar_browser.py")
        tree = ast.parse(source.read_text(encoding="utf-8"))
        first = {}
        for node in ast.walk(tree):
            if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
                continue
            name = node.value.casefold()
            if not re.fullmatch(r"[a-z0-9][\w.-]*\.png", name):
                continue
            if name in first:
                self.fail(
                    f"Duplicate capture {name} on lines {first[name]} and {node.lineno}"
                )
            first[name] = node.lineno

    def test_unsettled_panel_fails_before_requesting_pixels(self):
        with patch("tests.sidebar_browser.request", return_value=False) as request:
            with self.assertRaisesRegex(AssertionError, "still animating"):
                screenshot("browser", "/session/example", 320, 1080)
        request.assert_called_once()
        self.assertEqual(request.call_args.args[1], "/session/example/execute/async")

    def test_duplicate_filename_preserves_first_fixture(self):
        with TemporaryDirectory() as output:
            path = Path(output) / "wifi-airtime-phone.png"
            save_capture(path, b"channel")
            with self.assertRaises(FileExistsError):
                save_capture(path, b"station")
            self.assertEqual(path.read_bytes(), b"channel")
