"""Exercise real DSP and the CLI with a native-format-only RX driver double."""

import io
import json
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from collectors import soapy_rx
from collectors.continuous import continuous_frames


class NativeStreamFormat(SimpleNamespace):
    pass


API = SimpleNamespace(
    SOAPY_SDR_RX=1,
    SOAPY_SDR_CF32="CF32",
    SOAPY_SDR_END_BURST=2,
    SOAPY_SDR_HAS_TIME=4,
    SOAPY_SDR_END_ABRUPT=8,
    NativeStreamFormat=NativeStreamFormat,
)
LEGACY = SimpleNamespace(
    **{name: value for name, value in vars(API).items() if name != "NativeStreamFormat"}
)
FFT = 128
RATE = 128_000
CENTER = 100_000_000


class NativeDevice:
    def __init__(self, formats=("CS16",), native=("CS16", 2048.0)):
        self.formats = formats
        self.native = native
        self.native_calls = 0
        self.cursor = 0
        self.frequency = CENTER
        self.rate = RATE
        self.format = None
        self.closed = False
        self.stops = 0

    def getNumChannels(self, direction):
        assert direction == API.SOAPY_SDR_RX
        return 1

    def getStreamFormats(self, direction, channel):
        assert (direction, channel) == (API.SOAPY_SDR_RX, 0)
        return self.formats

    def getNativeStreamFormat(self, direction, channel):
        assert (direction, channel) == (API.SOAPY_SDR_RX, 0)
        self.native_calls += 1
        name, scale = self.native
        return NativeStreamFormat(format=name, fullScale=scale)

    def hasGainMode(self, direction, channel):
        return False

    def setFrequency(self, direction, channel, value):
        self.frequency = value

    def setSampleRate(self, direction, channel, value):
        self.rate = value

    def setGain(self, direction, channel, gain):
        assert (direction, channel, gain) == (API.SOAPY_SDR_RX, 0, 10.0)

    def getFrequency(self, direction, channel):
        return self.frequency

    def getSampleRate(self, direction, channel):
        return self.rate

    def setupStream(self, direction, format_name, channels):
        assert (direction, channels) == (API.SOAPY_SDR_RX, [0])
        assert format_name == self.native[0]
        self.format = format_name
        return "fixture-rx"

    def closeStream(self, stream):
        assert stream == "fixture-rx"
        self.closed = True

    def activateStream(self, stream):
        assert stream == "fixture-rx"
        return 0

    def deactivateStream(self, stream):
        assert stream == "fixture-rx"
        self.stops += 1
        return 0

    def getStreamMTU(self, stream):
        return 61

    def readStream(self, stream, buffers, size, timeoutUs):
        assert stream == "fixture-rx"
        [buffer] = buffers
        assert size <= self.getStreamMTU(stream) and timeoutUs > 0
        assert (
            buffer.dtype
            == {
                "CU8": np.dtype("u1"),
                "CU16": np.dtype("u2"),
                "CU32": np.dtype("u4"),
                "CS8": np.dtype("i1"),
                "CS16": np.dtype("i2"),
                "CS32": np.dtype("i4"),
                "CF64": np.dtype("f8"),
                "CF32": np.dtype("f4"),
            }[self.native[0]]
        )
        assert buffer.flags.c_contiguous and buffer.shape == (size * 2,)
        count = min(47, size)
        idx = np.arange(self.cursor, self.cursor + count)
        iq = 0.5 * self.native[1] * np.exp(2j * np.pi * 13 * idx / FFT)
        stamp = round(self.cursor * 1e9 / self.rate)
        pairs = np.c_[iq.real, iq.imag]
        if buffer.dtype.kind == "u":
            pairs = (
                np.rint(pairs)
                + {"CU8": 128, "CU16": 32768, "CU32": 2**31}[self.native[0]]
            )
        buffer[: 2 * count] = (
            np.rint(pairs) if buffer.dtype.kind == "i" else pairs
        ).ravel()
        self.cursor += count
        return SimpleNamespace(ret=count, flags=API.SOAPY_SDR_HAS_TIME, timeNs=stamp)


def assert_tone(test, frame):
    index = int(np.argmax(frame["values_db"]))
    test.assertEqual(
        frame["start_hz"] + index * frame["step_hz"], CENTER + 13 * RATE / FFT
    )
    test.assertAlmostEqual(frame["values_db"][index], -6.02, delta=0.13)


class SoapyFormatTests(unittest.TestCase):
    def receiver_cli(self, device):

        class Factory:
            @staticmethod
            def enumerate(_selector):
                return [{}]

            def __new__(cls, _settings):
                return device

        library = SimpleNamespace(**vars(API), Device=Factory)
        argv = [
            "--device",
            "fixture",
            "--source",
            "fixture",
            "--center-hz",
            str(CENTER),
            "--rate-hz",
            str(RATE),
            "--gain-db",
            "10",
            "--fft-size",
            str(FFT),
            "--stdout",
        ]
        return library, argv

    def test_wedged_burst_stops_after_five_failures_and_cancel_closes_in_order(self):
        for failure, options, status, attempts in (
            (OSError("wedged"), [], 1, 5),
            (KeyboardInterrupt(), [], 0, 1),
            (KeyboardInterrupt(), ["--continuous"], 0, 1),
        ):
            device = NativeDevice()
            library, argv = self.receiver_cli(device)
            events = []
            with (
                self.subTest(failure=failure, options=options),
                patch.dict(sys.modules, {"SoapySDR": library}),
                patch.object(
                    device,
                    "activateStream",
                    side_effect=lambda _, events=events: events.append("start") or 0,
                ),
                patch.object(
                    device,
                    "deactivateStream",
                    side_effect=lambda _, events=events: events.append("stop") or 0,
                ),
                patch.object(
                    device,
                    "closeStream",
                    side_effect=lambda _, events=events: events.append("close"),
                ),
                patch.object(device, "readStream", side_effect=failure),
                patch.object(
                    soapy_rx.time,
                    "sleep",
                    side_effect=[None] * 4 + [KeyboardInterrupt()],
                ) as sleep,
                redirect_stdout(io.StringIO()) as stdout,
                redirect_stderr(io.StringIO()),
            ):
                self.assertEqual(soapy_rx.main(argv + options), status)
                self.assertEqual(sleep.call_count, attempts - 1)
                self.assertEqual(events, ["start", "stop"] * attempts + ["close"])
                self.assertEqual(stdout.getvalue(), "")

    def test_missing_handle_stops_before_activation_or_close(self):
        for result in (None, RuntimeError("setup")):
            device = NativeDevice()
            library, argv = self.receiver_cli(device)
            with (
                self.subTest(result=result),
                patch.dict(sys.modules, {"SoapySDR": library}),
                patch.object(device, "setupStream", side_effect=[result]) as setup,
                patch.object(device, "activateStream") as start,
                patch.object(device, "closeStream") as close,
                redirect_stdout(io.StringIO()) as stdout,
                redirect_stderr(io.StringIO()),
            ):
                self.assertEqual(soapy_rx.main(argv), 1)
                setup.assert_called_once()
                start.assert_not_called()
                close.assert_not_called()
                self.assertEqual(stdout.getvalue(), "")

    def test_activation_failure_is_terminal_before_any_read(self):
        for options in ([], ["--continuous"], ["--once"]):
            for status in (
                -1,
                False,
                0.0,
                None,
                OSError("start"),
                RuntimeError("start"),
            ):
                device = NativeDevice()
                library, argv = self.receiver_cli(device)
                with (
                    self.subTest(options=options, status=status),
                    patch.dict(sys.modules, {"SoapySDR": library}),
                    patch.object(
                        device, "activateStream", side_effect=[status]
                    ) as start,
                    patch.object(device, "readStream") as read,
                    patch.object(device, "closeStream") as close,
                    patch.object(
                        soapy_rx.time, "sleep", side_effect=KeyboardInterrupt
                    ) as sleep,
                    redirect_stdout(io.StringIO()) as stdout,
                    redirect_stderr(io.StringIO()) as stderr,
                ):
                    self.assertEqual(soapy_rx.main(argv + options), 1)
                    start.assert_called_once()
                    read.assert_not_called()
                    sleep.assert_not_called()
                    self.assertEqual(device.stops, 0)
                    close.assert_called_once_with("fixture-rx")
                    self.assertEqual(stdout.getvalue(), "")
                    self.assertIn("Could not activate RX stream", stderr.getvalue())

    def test_single_report_waits_for_confirmed_cleanup(self):
        for options in (["--once"], ["--once", "--continuous"]):
            for stop_status, close_error in (
                (0, None),
                (-1, None),
                (False, None),
                (0.0, None),
                (RuntimeError("stop"), None),
                (0, RuntimeError("close")),
            ):
                device = NativeDevice()
                library, argv = self.receiver_cli(device)
                events = []

                def record_stop(_, events=events, status=stop_status):
                    events.append("stop")
                    if isinstance(status, Exception):
                        raise status
                    return status

                def record_close(_, events=events, error=close_error):
                    events.append("close")
                    if error:
                        raise error

                with (
                    self.subTest(options=options, stop=stop_status, close=close_error),
                    patch.dict(sys.modules, {"SoapySDR": library}),
                    patch.object(device, "deactivateStream", side_effect=record_stop),
                    patch.object(device, "closeStream", side_effect=record_close),
                    patch.object(
                        soapy_rx,
                        "make_output",
                        return_value=lambda _, events=events: events.append("publish"),
                    ),
                    redirect_stderr(io.StringIO()) as stderr,
                ):
                    success = (
                        type(stop_status) is int
                        and stop_status == 0
                        and close_error is None
                    )
                    self.assertEqual(soapy_rx.main(argv + options), 0 if success else 1)
                    self.assertEqual(
                        events, ["stop", "close"] + (["publish"] if success else [])
                    )
                    if not success:
                        self.assertIn(
                            "close RX" if close_error else "deactivate RX",
                            stderr.getvalue(),
                        )

    def test_periodic_capture_never_reuses_a_stream_after_deactivation_fails(self):
        device = NativeDevice()
        library, argv = self.receiver_cli(device)
        with (
            patch.dict(sys.modules, {"SoapySDR": library}),
            patch.object(
                device, "activateStream", wraps=device.activateStream
            ) as activate,
            patch.object(device, "deactivateStream", return_value=-1) as stop,
            patch.object(
                soapy_rx.time, "sleep", side_effect=KeyboardInterrupt
            ) as sleep,
            redirect_stdout(io.StringIO()) as stdout,
            redirect_stderr(io.StringIO()) as stderr,
        ):
            self.assertEqual(soapy_rx.main(argv), 1)
        activate.assert_called_once()
        stop.assert_called_once()
        sleep.assert_not_called()
        self.assertTrue(device.closed)
        self.assertEqual(stdout.getvalue(), "")
        self.assertIn("deactivate", stderr.getvalue())

    def test_blank_device_selector_never_enumerates_or_tunes(self):
        class Device:
            @staticmethod
            def enumerate(_selector):
                raise AssertionError("Blank selector reached device enumeration")

        library = SimpleNamespace(**vars(API), Device=Device)
        argv = [
            "soapy_rx",
            "--device",
            "   ",
            "--source",
            "fixture",
            "--center-hz",
            str(CENTER),
            "--rate-hz",
            str(RATE),
            "--gain-db",
            "10",
            "--stdout",
        ]
        with (
            patch.dict(sys.modules, {"SoapySDR": library}),
            patch.object(sys, "argv", argv),
            redirect_stderr(io.StringIO()) as errors,
        ):
            with self.assertRaises(SystemExit) as stopped:
                soapy_rx.main()
        self.assertEqual(stopped.exception.code, 2)
        self.assertIn("explicit receiver selector", errors.getvalue())

    def test_missing_optional_bindings_get_actionable_error(self):
        argv = [
            "soapy_rx",
            "--device",
            "fixture",
            "--source",
            "fixture",
            "--center-hz",
            str(CENTER),
            "--rate-hz",
            str(RATE),
            "--gain-db",
            "10",
            "--stdout",
        ]
        with (
            patch.dict(sys.modules, {"SoapySDR": None}),
            patch.object(sys, "argv", argv),
            redirect_stderr(io.StringIO()) as errors,
        ):
            with self.assertRaises(SystemExit) as stopped:
                soapy_rx.main()
        self.assertEqual(stopped.exception.code, 2)
        self.assertIn("Install the SoapySDR Python bindings", errors.getvalue())

    def test_cf32_is_preferred_and_preserves_legacy_unadvertised_path(self):
        for formats in (("CS16", "CF32"), ()):
            with self.subTest(formats=formats):
                device = NativeDevice(formats=formats)
                fmt = soapy_rx.choose_rx_format(API, device, API.SOAPY_SDR_RX, 0)
                self.assertEqual(fmt.name, "CF32")
                self.assertIsNone(fmt.component_dtype)
                self.assertEqual(fmt.scale, 1)
                self.assertEqual(device.native_calls, int(bool(formats)))
        for api, scale in ((LEGACY, 8), (API, 1)):
            device = NativeDevice(("CF32",), ("CF32", scale))
            self.assertEqual(
                soapy_rx.choose_rx_format(api, device, API.SOAPY_SDR_RX, 0),
                soapy_rx.StreamFormat("CF32"),
            )
            self.assertEqual(device.native_calls, int(api is API))

    def test_native_cf32_normalizes_burst_and_changes_reference(self):
        references = []
        for scale in (0.25, 65536):
            dev = NativeDevice(("CF32", "CS16"), ("CF32", scale))
            library, argv = self.receiver_cli(dev)
            with (
                patch.dict(sys.modules, {"SoapySDR": library}),
                redirect_stdout(io.StringIO()) as output,
            ):
                self.assertEqual(soapy_rx.main([*argv, "--averages", "2", "--once"]), 0)
            frame = json.loads(output.getvalue())
            assert_tone(self, frame)
            self.assertEqual(frame["unit"], "dBFS")
            self.assertEqual(dev.native_calls, 1)
            references.append(frame["acquisition"]["reference_id"])
        self.assertNotEqual(*references)

    def test_invalid_format_reports_never_open_stream_or_expose_driver_text(self):
        seen = []

        def too_many():
            while True:
                seen.append(1)
                if len(seen) > 65:
                    raise AssertionError("Format iterator was not bounded")
                yield "CF32"

        for formats in (
            None,
            "CF32",
            b"CF32",
            {"CF32": 1},
            ("CF32", None),
            [" "],
            ["X" * 65],
            too_many(),
        ):
            dev = NativeDevice(formats)
            with self.assertRaisesRegex(ValueError, "format list"):
                soapy_rx.choose_rx_format(API, dev, API.SOAPY_SDR_RX, 0)
            self.assertEqual(dev.native_calls, 0)
        self.assertEqual(len(seen), 65)
        for method in ("getStreamFormats", "getNativeStreamFormat"):
            dev = NativeDevice(("CF32",))
            library, argv = self.receiver_cli(dev)
            with (
                patch.dict(sys.modules, {"SoapySDR": library}),
                patch.object(dev, method, side_effect=RuntimeError("private selector")),
                redirect_stderr(io.StringIO()) as errors,
                self.assertRaises(SystemExit) as stopped,
            ):
                soapy_rx.main([*argv, "--once"])
            self.assertEqual(stopped.exception.code, 2)
            self.assertIn("Invalid or unavailable", errors.getvalue())
            self.assertNotIn("private selector", errors.getvalue())
            self.assertIsNone(dev.format)

    def test_native_scale_and_layout_are_not_guessed(self):
        for formats, native in (
            (("CS12",), ("CS12", 2048.0)),
            (("CU12",), ("CU12", 2048.0)),
            (("CU4",), ("CU4", 8.0)),
            (("CU8",), ("CU8", 255.0)),
            (("CU16",), ("CU16", 2048.0)),
            (("CU32",), ("CU32", float("nan"))),
            (("CS16",), ("CS16", 0.0)),
            (("CS16",), ("CS16", float("nan"))),
            (("CS16",), ("CS16", 65536.0)),
            (("CF32",), ("CF32", True)),
            (("CF32",), ("CF32", 1e-50)),
            (("CF32",), ("CF32", 1e50)),
            (("CF32",), ("CF32", float("nan"))),
            (("CF64",), ("CF64", None)),
            (("CF64",), ("CF64", float("inf"))),
        ):
            with self.subTest(formats=formats, native=native):
                device = NativeDevice(formats, native)
                with self.assertRaises(ValueError):
                    soapy_rx.choose_rx_format(API, device, API.SOAPY_SDR_RX, 0)
                self.assertIsNone(device.format)

    def test_legacy_bindings_use_advertised_encoding_storage_scale(self):
        result = soapy_rx.choose_rx_format(LEGACY, NativeDevice(), API.SOAPY_SDR_RX, 0)
        self.assertEqual(
            (result.name, result.scale, result.unit), ("CS16", 32768.0, "dB relative")
        )
        floats = NativeDevice(("CF64",), ("CF64", 1.0))
        relative = soapy_rx.choose_rx_format(LEGACY, floats, API.SOAPY_SDR_RX, 0)
        self.assertEqual(
            (relative.name, relative.scale, relative.unit), ("CF64", 1.0, "dB relative")
        )
        self.assertEqual(floats.native_calls, 0)

    def test_nonpacked_alternative_is_available_even_with_a_packed_native_format(self):
        receiver = NativeDevice(("CS12", "CS16"), ("CS12", 2048.0))
        fmt = soapy_rx.choose_rx_format(API, receiver, API.SOAPY_SDR_RX, 0)
        self.assertEqual((fmt.name, fmt.scale), ("CS16", 32768.0))

    def test_unsigned_offset_binary_extremes_and_midpoint(self):
        for kind, zero in (("CU8", 128), ("CU16", 32768), ("CU32", 2**31)):
            for api, scale, unit in (
                (API, zero - 1, "dBFS"),
                (LEGACY, zero, "dB relative"),
            ):
                with self.subTest(kind=kind, scale=scale):
                    device = NativeDevice((kind,), (kind, zero - 1))
                    fmt = soapy_rx.choose_rx_format(api, device, 1, 0)
                    self.assertEqual((fmt.scale, fmt.unit), (scale, unit))
                    stream = device.setupStream(1, fmt.name, [0])
                    blocks = np.empty((1, 3), dtype=np.complex64)

                    def fill(stream, buffers, size, timeoutUs, zero=zero):
                        buffers[0][:] = [
                            0,
                            2 * zero - 1,
                            zero,
                            zero,
                            zero + 1,
                            zero - 1,
                        ]
                        return SimpleNamespace(ret=3, flags=0)

                    with patch.object(device, "readStream", side_effect=fill):
                        soapy_rx.read_burst(
                            api, device, stream, blocks, sample_format=fmt
                        )
                    expected = np.array([complex(-zero, zero - 1), 0, 1 - 1j]) / scale
                    np.testing.assert_array_equal(
                        blocks[0], expected.astype(np.complex64)
                    )

    def test_unsigned_native_does_not_change_existing_converted_streams(self):
        for name in ("CF32", "CS16", "CF64"):
            dev = NativeDevice(("CU8", name), ("CU8", 128))
            self.assertEqual(soapy_rx.choose_rx_format(API, dev, 1, 0).name, name)

    def test_continuous_capture_accepts_native_sized_partial_buffers(self):
        for kind, scale in (
            ("CU8", 128.0),
            ("CU16", 32768.0),
            ("CU32", 2**31),
            ("CS8", 128.0),
            ("CS16", 2048.0),
            ("CS32", 2**20),
            ("CF64", 1.0),
            ("CF32", 65536.0),
        ):
            with self.subTest(kind=kind):
                device = NativeDevice((kind,), (kind, scale))
                fmt = soapy_rx.choose_rx_format(API, device, API.SOAPY_SDR_RX, 0)
                stream = device.setupStream(API.SOAPY_SDR_RX, fmt.name, [0])
                frames = continuous_frames(
                    API,
                    device,
                    stream,
                    "fixture",
                    CENTER,
                    RATE,
                    FFT,
                    0.5,
                    sample_format=fmt,
                )
                try:
                    frame = next(frames)
                    self.assertEqual(frame["acquisition"]["sequence"], 1)
                    self.assertEqual(frame["unit"], "dBFS")
                    self.assertEqual(device.cursor, RATE // 2)
                    assert_tone(self, frame)
                finally:
                    frames.close()
                self.assertEqual(device.stops, 1)

    def test_gain_distribution_is_order_independent_and_distinct_from_total(self):
        def collect(names, values):
            dev = NativeDevice()
            library, argv = self.receiver_cli(dev)
            with (
                patch.dict(sys.modules, {"SoapySDR": library}),
                patch.object(
                    dev, "listGains", create=True, return_value=names
                ) as listed,
                patch.object(
                    dev,
                    "getGain",
                    create=True,
                    side_effect=lambda rx, ch, name: values[name],
                ) as read,
                redirect_stdout(io.StringIO()) as output,
            ):
                self.assertEqual(soapy_rx.main([*argv, "--averages", "2", "--once"]), 0)
            listed.assert_called_once_with(API.SOAPY_SDR_RX, 0)
            self.assertEqual(
                [c.args for c in read.call_args_list],
                [(API.SOAPY_SDR_RX, 0, name) for name in sorted(names)],
            )
            self.assertTrue(dev.closed)
            frame = json.loads(output.getvalue())
            assert_tone(self, frame)
            self.assertEqual(
                set(frame["acquisition"]), {"mode", "window_s", "reference_id"}
            )
            self.assertNotIn("LNA", output.getvalue())
            return frame["acquisition"]["reference_id"]

        first = collect(["VGA", "LNA"], {"VGA": 2, "LNA": 8})
        self.assertEqual(first, collect(["LNA", "VGA"], {"VGA": 2.0, "LNA": 8.0}))
        self.assertNotEqual(first, collect(["LNA", "VGA"], {"VGA": 8, "LNA": 2}))
        self.assertNotEqual(first, collect(["LNA"], {"LNA": 10}))
        self.assertEqual(
            collect([], {}),
            soapy_rx.burst_reference(0, 10, soapy_rx.StreamFormat("CS16", scale=2048)),
        )
        self.assertEqual(
            collect(["LNA|A=1"], {"LNA|A=1": -0.0}),
            collect(["LNA|A=1"], {"LNA|A=1": 0.0}),
        )

    def test_invalid_gain_inventory_is_bounded_before_stage_access(self):
        def oversized():
            yield from map(str, range(soapy_rx.MAX_GAIN_STAGES + 1))
            self.fail("read beyond the stage limit")

        for names in (
            oversized(),
            ["LNA", "LNA"],
            ["x" * 129],
            ["bad\nname"],
            [" "],
            [False],
            None,
            "LNA",
            {"LNA": 2},
        ):
            device = NativeDevice()
            with (
                self.subTest(names=names),
                patch.object(device, "listGains", create=True, return_value=names),
                patch.object(device, "getGain", create=True) as read,
                self.assertRaisesRegex(ValueError, "stage readback"),
            ):
                soapy_rx.gain_stages(device, API.SOAPY_SDR_RX, 0)
            read.assert_not_called()

    def test_incomplete_gain_readback_rejects_before_stream_setup(self):
        for value in (
            RuntimeError("private selector"),
            None,
            False,
            "1",
            float("nan"),
            float("inf"),
            1 << 4096,
        ):
            device = NativeDevice()
            library, argv = self.receiver_cli(device)
            with (
                self.subTest(value=value),
                patch.dict(sys.modules, {"SoapySDR": library}),
                patch.object(
                    device, "listGains", create=True, return_value=["LNA", "VGA"]
                ),
                patch.object(device, "getGain", create=True, side_effect=[2, value]),
                patch.object(device, "setupStream") as setup,
                redirect_stdout(io.StringIO()) as output,
                redirect_stderr(io.StringIO()) as errors,
                self.assertRaises(SystemExit) as stopped,
            ):
                soapy_rx.main([*argv, "--once"])
            self.assertEqual(stopped.exception.code, 2)
            self.assertIn("stage readback", errors.getvalue())
            self.assertNotIn("private selector", errors.getvalue())
            self.assertEqual(output.getvalue(), "")
            setup.assert_not_called()

    def test_missing_or_invalid_gain_mode_stops_before_stream_setup(self):
        for result in (None, 2, "false", RuntimeError("private selector")):
            dev = NativeDevice()
            library, argv = self.receiver_cli(dev)
            with (
                self.subTest(result=result),
                patch.dict(sys.modules, {"SoapySDR": library}),
                patch.object(dev, "hasGainMode", return_value=True),
                patch.object(dev, "setGainMode", create=True),
                patch.object(dev, "getGainMode", create=True, side_effect=[result]),
                patch.object(dev, "setupStream") as setup,
                redirect_stderr(io.StringIO()) as errors,
                self.assertRaises(SystemExit) as stopped,
            ):
                soapy_rx.main([*argv, "--once"])
            self.assertEqual(stopped.exception.code, 2)
            self.assertIn("RX gain mode", errors.getvalue())
            self.assertNotIn("private selector", errors.getvalue())
            setup.assert_not_called()

    def test_automatic_gain_still_active_prevents_stream_setup(self):
        device = NativeDevice()
        library, argv = self.receiver_cli(device)
        with (
            patch.dict(sys.modules, {"SoapySDR": library}),
            patch.object(device, "hasGainMode", return_value=True),
            patch.object(device, "setGainMode", create=True) as manual,
            patch.object(device, "getGainMode", create=True, return_value=True),
            patch.object(device, "setupStream") as setup,
            redirect_stderr(io.StringIO()) as errors,
            self.assertRaises(SystemExit) as stopped,
        ):
            soapy_rx.main([*argv, "--once"])
        self.assertEqual(stopped.exception.code, 2)
        self.assertIn("automatic gain", errors.getvalue())
        manual.assert_called_once_with(API.SOAPY_SDR_RX, 0, False)
        setup.assert_not_called()

    def test_burst_reference_tracks_requested_settings_across_restarts(self):
        def run(gain, scale, selector):
            dev = NativeDevice(native=("CS16", scale))
            library, argv = self.receiver_cli(dev)
            argv[argv.index("--gain-db") + 1] = str(gain)
            argv[argv.index("--device") + 1] = selector
            with (
                patch.dict(sys.modules, {"SoapySDR": library}),
                patch.object(dev, "setGain") as configured,
                redirect_stdout(io.StringIO()) as output,
            ):
                self.assertEqual(soapy_rx.main([*argv, "--averages", "2", "--once"]), 0)
            configured.assert_called_once_with(API.SOAPY_SDR_RX, 0, gain)
            return json.loads(output.getvalue())["acquisition"]["reference_id"]

        ref = run(10, 2048.0, "fixture")
        self.assertRegex(ref, r"^[0-9a-f]{32}$")
        self.assertEqual(ref, run(10.0, 2048, "driver=test,serial=ignored"))
        self.assertNotEqual(ref, run(20, 2048, "fixture"))
        self.assertNotEqual(ref, run(10, 4096, "fixture"))
        fmt = soapy_rx.StreamFormat("CS16", scale=2048)
        self.assertNotEqual(ref, soapy_rx.burst_reference(1, 10, fmt))
        self.assertNotEqual(
            ref,
            soapy_rx.burst_reference(0, 10, soapy_rx.StreamFormat("CS32", scale=2048)),
        )

    def test_burst_cli_uses_native_capture_when_cf32_is_not_advertised(self):
        dev = NativeDevice()

        class Device:
            @staticmethod
            def enumerate(selector):
                return [{"driver": selector}]

            def __new__(cls, args):
                assert args == {"driver": "fixture"}
                return dev

        library = SimpleNamespace(**vars(API), Device=Device)
        argv = [
            "soapy_rx",
            "--device",
            "fixture",
            "--source",
            "fixture",
            "--center-hz",
            str(CENTER),
            "--rate-hz",
            str(RATE),
            "--gain-db",
            "10",
            "--fft-size",
            str(FFT),
            "--averages",
            "2",
            "--once",
            "--stdout",
        ]
        with (
            patch.dict(sys.modules, {"SoapySDR": library}),
            patch.object(sys, "argv", argv),
            redirect_stdout(io.StringIO()) as output,
        ):
            self.assertEqual(soapy_rx.main(), 0)
        self.assertEqual(dev.format, "CS16")
        self.assertTrue(dev.closed)
        self.assertEqual(dev.stops, 1)
        assert_tone(self, json.loads(output.getvalue()))
