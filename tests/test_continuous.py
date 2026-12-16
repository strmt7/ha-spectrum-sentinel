"""Exercise the DSP and streaming control without opening a hardware device."""

import unittest
from itertools import islice
from threading import Event
from types import SimpleNamespace

import numpy as np

from collectors.continuous import LatestPublisher, continuous_frames
from collectors.soapy_rx import make_frame

API = SimpleNamespace(
    SOAPY_SDR_END_BURST=2, SOAPY_SDR_HAS_TIME=4, SOAPY_SDR_END_ABRUPT=8
)


class SampleDriver:
    """Deterministic stand-in for the Soapy RX API with limited transfer size."""

    def __init__(self, status=(), sample_rate=128_000):
        self.status = iter(status)
        self.calls = []
        self.offset = 0
        self.rate = sample_rate

    def activateStream(self, stream):
        self.calls.append(("start", stream))
        return 0

    def deactivateStream(self, stream):
        self.calls.append(("stop", stream))
        return 0

    def getStreamMTU(self, stream):
        return 255

    def readStream(self, stream, buffers, size, timeoutUs):
        if size > self.getStreamMTU(stream):
            raise ValueError("read exceeds device MTU")
        self.calls.append(("read", stream))
        count, flags, jump_ns = next(self.status, (73, API.SOAPY_SDR_HAS_TIME, 0))
        timestamp = round(self.offset * 1e9 / self.rate) + jump_ns
        if count > 0:
            count = min(count, size)
            i = np.arange(self.offset, self.offset + count)
            buffers[0][:count] = np.exp(2j * np.pi * 16 * i / 128)
            self.offset += count
        return SimpleNamespace(ret=count, flags=flags, timeNs=timestamp)


class ContinuousTests(unittest.TestCase):
    def test_short_tone_survives_peak_hold_without_changing_averaging_method(self):
        blocks = np.zeros((8, 128), dtype=np.complex64)
        blocks[2] = np.exp(2j * np.pi * 10 * np.arange(128) / 128)
        data = make_frame(blocks, "dish", 100_000_000, 128_000, 10.0)
        index = int(np.argmax(data["peak_hold_db"]))
        self.assertEqual(data["start_hz"] + index * data["step_hz"], 100_010_000)
        self.assertAlmostEqual(data["peak_hold_db"][index], 0.0, delta=0.02)
        self.assertAlmostEqual(data["values_db"][index], -9.03, delta=0.02)
        self.assertEqual(data["acquisition"]["mode"], "burst")

    def test_keeps_rx_active_across_windows_and_drains_partial_reads(self):
        receiver = SampleDriver()
        generator = continuous_frames(
            API, receiver, "rx", "dish", 100_000_000, receiver.rate, 128, 0.5
        )
        try:
            a, b = list(islice(generator, 2))
            self.assertEqual(
                [a["acquisition"]["sequence"], b["acquisition"]["sequence"]], [1, 2]
            )
            self.assertEqual(a["acquisition"]["session"], b["acquisition"]["session"])
            self.assertEqual(a["acquisition"]["window_s"], 0.5)
            self.assertEqual(a["acquisition"]["report_interval_s"], 0.5)
            self.assertEqual(a["acquisition"]["mode"], "continuous")
            i = int(np.argmax(a["values_db"]))
            self.assertEqual(a["start_hz"] + i * a["step_hz"], 100_016_000)
            self.assertEqual(a["values_db"][i], 0)
            self.assertEqual(receiver.calls.count(("start", "rx")), 1)
            self.assertNotIn(("stop", "rx"), receiver.calls)
        finally:
            generator.close()
        self.assertEqual(receiver.calls.count(("stop", "rx")), 1)

    def test_overflow_and_timestamp_jump_do_not_publish_partial_windows(self):
        driver = SampleDriver(
            [
                (73, API.SOAPY_SDR_HAS_TIME, 0),
                (-4, 0, 0),
                (65, API.SOAPY_SDR_HAS_TIME, 0),
                (64, API.SOAPY_SDR_HAS_TIME, 122000),
            ]
        )
        errors = []
        generator = continuous_frames(
            API,
            driver,
            "rx",
            "dish",
            100_000_000,
            driver.rate,
            128,
            0.5,
            on_gap=errors.append,
        )
        try:
            data = next(generator)
        finally:
            generator.close()
        self.assertEqual(data["acquisition"]["sequence"], 3)
        self.assertEqual(len(errors), 2)
        self.assertIn("timestamp", str(errors[1]))
        self.assertEqual(data["acquisition"]["window_s"], 0.5)

    def test_permanent_failure_exits_and_releases_stream(self):
        class Broken(SampleDriver):
            def readStream(self, stream, buffers, size, timeoutUs):
                return SimpleNamespace(ret=-2, flags=0)

        driver = Broken()
        generator = continuous_frames(
            API, driver, "rx", "dish", 100_000_000, driver.rate, 128, 0.5
        )
        with self.assertRaisesRegex(OSError, "consecutive"):
            next(generator)
        self.assertIn(("stop", "rx"), driver.calls)

    def test_slow_output_replaces_pending_frame_not_measurement_thread(self):
        entered, resume = Event(), Event()
        submitted = []

        def submit(frame):
            submitted.append(frame)
            if frame == 1:
                entered.set()
                if not resume.wait(2):
                    raise TimeoutError("test publisher timed out")

        with LatestPublisher(submit) as out:
            out.offer(1)
            try:
                self.assertTrue(entered.wait(2))
                out.offer(2)
                out.offer(3)
            finally:
                resume.set()
        self.assertEqual(submitted, [1, 3])
