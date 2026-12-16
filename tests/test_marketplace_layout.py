"""Repository contract for the opt-in Home Assistant Marketplace route."""

import json
import struct
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOMAIN = "spectrum_observatory"
PROJECT = "https://github.com/strmt7/ha-spectrum-sentinel"


class MarketplaceLayoutTests(unittest.TestCase):
    def test_metadata_chooses_the_normal_component_directory(self):
        metadata = json.loads((ROOT / "hacs.json").read_text(encoding="utf-8"))
        self.assertEqual(metadata["name"], "Spectrum Sentinel")
        self.assertEqual(metadata["homeassistant"], "2026.12.2")
        self.assertFalse(metadata.get("content_in_root", False))
        self.assertFalse(metadata.get("zip_release", False))
        self.assertNotIn("filename", metadata)
        children = {
            p.name
            for p in (ROOT / "custom_components").iterdir()
            if p.is_dir() and p.name != "__pycache__"
        }
        self.assertEqual(children, {DOMAIN})

    def test_manifest_points_to_the_project_without_requiring_collector_setup(self):
        component = ROOT / "custom_components" / DOMAIN
        manifest = json.loads((component / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["domain"], DOMAIN)
        self.assertEqual(manifest["documentation"], f"{PROJECT}#readme")
        self.assertEqual(manifest["issue_tracker"], f"{PROJECT}/issues")
        self.assertTrue(manifest["config_flow"])
        self.assertEqual(manifest["requirements"], [])
        self.assertIsInstance(manifest["codeowners"], list)
        self.assertEqual(
            list(manifest),
            ["domain", "name", *sorted(manifest.keys() - {"domain", "name"})],
        )
        for member in (
            "__init__.py",
            "config_flow.py",
            "panel.js",
            "translations/en.json",
        ):
            with self.subTest(member=member):
                self.assertTrue((component / member).is_file())

    def test_brand_icon_is_bundled_in_the_integration_payload(self):
        icon = (ROOT / "custom_components" / DOMAIN / "brand/icon.png").read_bytes()
        self.assertEqual(icon[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(icon[12:16], b"IHDR")
        self.assertEqual(struct.unpack(">II", icon[16:24]), (256, 256))
        self.assertLess(len(icon), 128 * 1024)

    def test_project_license_is_bundled_in_the_integration_payload(self):
        root_license = (ROOT / "LICENSE").read_bytes()
        self.assertTrue(root_license.startswith(b"MIT License\n"))
        installed = ROOT / "custom_components" / DOMAIN / "LICENSE"
        self.assertTrue(
            installed.is_file(), "The Marketplace install needs the license notice"
        )
        self.assertEqual(installed.read_bytes(), root_license)
