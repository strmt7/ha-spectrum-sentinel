"""Require a software-only check and explicit bounded sidecar RX."""

import io
import json
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from types import ModuleType, SimpleNamespace
from unittest.mock import patch

from test_soapy_formats import API, NativeDevice, assert_tone

from collectors import soapy_sidecar


class SoftwareBindings(ModuleType):
    SOAPY_SDR_RX = 1

    def __init__(self):
        super().__init__("SoapySDR")

    @staticmethod
    def getABIVersion():
        return "0.8"

    @staticmethod
    def getLibVersion():
        return "0.8.1"

    @staticmethod
    def listModules():
        return ["/opt/private/install/moduleX.so", "/other/install/moduleX.so"]

    def __getattr__(self, name):
        if name in {"Device", "loadModules", "loadModule", "unloadModules"}:
            raise AssertionError(f"Diagnostic attempted driver access: {name}")
        raise AttributeError(name)


class SidecarTests(unittest.TestCase):
    def test_default_reports_software_only_without_probing_receivers(self):
        with (
            patch.dict(sys.modules, {"SoapySDR": SoftwareBindings()}),
            redirect_stdout(io.StringIO()) as out,
        ):
            self.assertEqual(soapy_sidecar.main([]), 0)
        self.assertEqual(
            json.loads(out.getvalue()),
            {
                "schema": 1,
                "mode": "software_only",
                "runtime": "software_ready",
                "soapy_abi": "0.8",
                "soapy_library": "0.8.1",
                "modules": ["moduleX.so"],
            },
        )
        self.assertNotIn("private", out.getvalue())

    def test_inventory_is_bounded_even_for_duplicate_or_infinite_module_lists(self):
        def paths():
            for _ in range(129):
                yield "/private/same.so"
            self.fail("inventory overread")

        with (
            patch.dict(sys.modules, {"SoapySDR": SoftwareBindings()}),
            patch.object(SoftwareBindings, "listModules", return_value=paths()),
        ):
            self.assertEqual(
                soapy_sidecar.software_report(),
                {"schema": 1, "mode": "software_only", "runtime": "inventory_limit"},
            )

    def test_inventory_rejects_path_overflow_without_partial_disclosure(self):
        with (
            patch.dict(sys.modules, {"SoapySDR": SoftwareBindings()}),
            patch.object(
                SoftwareBindings,
                "listModules",
                return_value=["ok.so", "/" + "private/" * 600 + "test.so"],
            ),
        ):
            self.assertEqual(
                soapy_sidecar.software_report(),
                {"schema": 1, "mode": "software_only", "runtime": "inventory_limit"},
            )

    def test_wrong_abi_has_a_distinct_failure(self):
        class WrongABI(SoftwareBindings):
            @staticmethod
            def getABIVersion():
                return "0.9"

        with (
            patch.dict(sys.modules, {"SoapySDR": WrongABI()}),
            redirect_stdout(io.StringIO()) as out,
        ):
            self.assertNotEqual(soapy_sidecar.main(["check"]), 0)
        self.assertEqual(json.loads(out.getvalue())["runtime"], "incompatible_abi")

    @staticmethod
    def snapshot(selector):
        return [
            "snapshot",
            "--dedicated",
            "--device",
            selector,
            "--source",
            "fixture",
            "--center-hz",
            "100000000",
            "--rate-hz",
            "128000",
            "--gain-db",
            "10",
            "--stdout",
        ]

    def test_bad_selector_or_missing_permission_never_enumerates(self):
        base = self.snapshot("driver=example,serial=fixture")
        options = [
            self.snapshot("serial=fixture"),
            self.snapshot("driver=,serial=fixture"),
            self.snapshot("driver=example,driver=another"),
            self.snapshot("driver=example,serial=fixture,serial=duplicate"),
            self.snapshot("garbage,driver=example"),
            self.snapshot("driver=example\n"),
            [x for x in base if x != "--dedicated"],
            base + ["--continuous"],
            ["64000000" if x == "128000" else x for x in base],
        ]
        with patch.dict(sys.modules, {"SoapySDR": SoftwareBindings()}):
            for argv in options:
                with self.subTest(argv=argv), redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit) as exited:
                        soapy_sidecar.main(argv)
                    self.assertEqual(exited.exception.code, 2)

    def test_scoped_snapshot_passes_a_single_driver_filter(self):
        seen = []

        class Device:
            @staticmethod
            def enumerate(selector):
                seen.append(selector)
                return []

        api = SimpleNamespace(Device=Device)
        with (
            patch.dict(sys.modules, {"SoapySDR": api}),
            redirect_stderr(io.StringIO()) as out,
        ):
            with self.assertRaises(SystemExit) as halted:
                soapy_sidecar.main(self.snapshot("driver=example,serial=fixture"))
        self.assertEqual(halted.exception.code, 2)
        self.assertEqual(seen, [{"driver": "example", "serial": "fixture"}])
        self.assertIn("found 0", out.getvalue())

    def test_conflicting_device_options_do_not_override_the_receiver(self):
        seen = []

        class Device:
            @staticmethod
            def enumerate(selector):
                seen.append(selector)
                return []

        argv = self.snapshot("driver=example,serial=first") + [
            "--device=driver=example,serial=second",
        ]
        with (
            patch.dict(sys.modules, {"SoapySDR": SimpleNamespace(Device=Device)}),
            redirect_stderr(io.StringIO()),
        ):
            with self.assertRaises(SystemExit) as halted:
                soapy_sidecar.main(argv)
        self.assertEqual(halted.exception.code, 2)
        self.assertEqual(seen, [])

    def test_repeated_snapshot_options_never_enumerate(self):
        seen = []

        class Device:
            @staticmethod
            def enumerate(selector):
                seen.append(selector)
                return []

        common = self.snapshot("driver=example,serial=fixture")
        cases = {
            "channel": common + ["--channel", "0", "--channel=1"],
            "center": common + ["--center-hz=100100000"],
            "rate": common + ["--rate-hz=256000"],
            "gain": common + ["--gain-db=20"],
            "source": common + ["--source=other"],
            "size": common + ["--fft-size=128", "--fft-size=256"],
            "averages": common + ["--averages=2", "--averages=4"],
            "dedication": common + ["--dedicated"],
            "stdout": common + ["--stdout"],
            "origin": common[:-1]
            + ["--ha-url=https://one.example", "--ha-url=https://two.example"],
            "loopback": common
            + ["--allow-insecure-loopback", "--allow-insecure-loopback"],
        }
        with patch.dict(sys.modules, {"SoapySDR": SimpleNamespace(Device=Device)}):
            for key, args in cases.items():
                with self.subTest(key=key), redirect_stderr(io.StringIO()) as err:
                    seen.clear()
                    with self.assertRaises(SystemExit) as halted:
                        soapy_sidecar.main(args)
                    self.assertEqual(halted.exception.code, 2)
                    self.assertEqual(seen, [])
                    self.assertIn("only once", err.getvalue())

    @staticmethod
    def binding_for(receiver):
        class Device:
            @staticmethod
            def enumerate(selector):
                assert selector == {"driver": "fixture", "serial": "example"}
                return [selector]

            def __new__(cls, selector):
                assert selector["driver"] == "fixture"
                return receiver

        return SimpleNamespace(**vars(API), Device=Device)

    def test_one_snapshot_emits_a_real_fft_and_releases_the_fixture(self):
        radio = NativeDevice()
        argv = self.snapshot("driver=fixture,serial=example") + [
            "--fft-size",
            "128",
            "--averages",
            "2",
        ]
        with (
            patch.dict(sys.modules, {"SoapySDR": self.binding_for(radio)}),
            redirect_stdout(io.StringIO()) as out,
        ):
            self.assertEqual(soapy_sidecar.main(argv), 0)
        [frame] = out.getvalue().splitlines()
        assert_tone(self, json.loads(frame))
        self.assertTrue(radio.closed)
        self.assertEqual(radio.stops, 1)

    def test_interrupt_is_not_reported_as_a_successful_snapshot(self):
        class InterruptedRX(NativeDevice):
            def readStream(self, *args, **kwargs):
                raise KeyboardInterrupt

        radio = InterruptedRX()
        argv = self.snapshot("driver=fixture,serial=example")
        with (
            patch.dict(sys.modules, {"SoapySDR": self.binding_for(radio)}),
            redirect_stdout(io.StringIO()) as out,
        ):
            self.assertEqual(soapy_sidecar.main(argv), 130)
        self.assertEqual(out.getvalue(), "")
        self.assertTrue(radio.closed)
        self.assertEqual(radio.stops, 1)
