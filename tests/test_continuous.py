"""Exercise the DSP and streaming control without opening a hardware device."""

import unittest
from itertools import chain, islice, repeat
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from collectors.continuous import (
    LatestPublisher,
    SpectrumWindow,
    continuous_frames,
    read_burst,
)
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

    def test_native_clock_must_advance_over_repeated_single_sample_reads(self):
        class StalledClock(SampleDriver):
            def readStream(self, stream, buffers, size, timeoutUs):
                result = super().readStream(stream, buffers, size, timeoutUs)
                result.timeNs = 0
                return result

        driver = StalledClock(repeat((1, API.SOAPY_SDR_HAS_TIME, 0)), sample_rate=1024)
        gaps = []
        frames = continuous_frames(
            API,
            driver,
            "rx",
            "dish",
            100_000_000,
            driver.rate,
            128,
            0.5,
            on_gap=gaps.append,
        )
        try:
            with self.assertRaisesRegex(OSError, "consecutive incomplete windows"):
                next(frames)
        finally:
            frames.close()
        self.assertTrue(gaps)
        self.assertTrue(all("timestamp" in str(gap) for gap in gaps))

    def test_native_clock_preserves_anchor_across_untimestamped_reads(self):
        statuses = chain(
            ((73, API.SOAPY_SDR_HAS_TIME, 0), (73, 0, 0)),
            repeat((73, API.SOAPY_SDR_HAS_TIME, 2_000_000)),
        )
        driver = SampleDriver(statuses)
        gaps = []
        frames = continuous_frames(
            API,
            driver,
            "rx",
            "dish",
            100_000_000,
            driver.rate,
            128,
            0.5,
            on_gap=gaps.append,
        )
        try:
            frame = next(frames)
        finally:
            frames.close()
        self.assertEqual(frame["acquisition"]["sequence"], 2)
        [gap] = gaps
        self.assertIn("timestamp", str(gap))

    def test_burst_cannot_read_past_the_end_of_an_incomplete_burst(self):
        blocks = np.empty((1, 128), dtype=np.complex64)
        driver = SampleDriver(((63, API.SOAPY_SDR_END_BURST, 0),))
        with self.assertRaisesRegex(OSError, "Discontinuous RX read"):
            read_burst(API, driver, "rx", blocks)
        self.assertEqual(driver.offset, 63)
        self.assertIn(("stop", "rx"), driver.calls)

    def test_burst_can_end_exactly_after_the_final_requested_sample(self):
        blocks = np.empty((1, 128), dtype=np.complex64)
        driver = SampleDriver(((128, API.SOAPY_SDR_END_BURST, 0),))
        read_burst(API, driver, "rx", blocks)
        self.assertEqual(driver.offset, 128)
        self.assertIn(("stop", "rx"), driver.calls)

    def test_burst_checks_timestamps_across_untimestamped_partial_reads(self):
        blocks = np.empty((1, 128), dtype=np.complex64)
        for jump in (0, 2_000_000):
            driver = SampleDriver(
                (
                    (47, API.SOAPY_SDR_HAS_TIME, 0),
                    (47, 0, 0),
                    (34, API.SOAPY_SDR_HAS_TIME | API.SOAPY_SDR_END_BURST, jump),
                )
            )
            if jump:
                with self.assertRaisesRegex(OSError, "timestamp discontinuity"):
                    read_burst(API, driver, "rx", blocks, rate=driver.rate)
            else:
                read_burst(API, driver, "rx", blocks, rate=driver.rate)
            self.assertEqual(driver.calls.count(("stop", "rx")), 1)

    def test_burst_rejects_a_complete_read_that_finishes_after_the_deadline(self):
        blocks = np.empty((1, 128), dtype=np.complex64)
        for completion in (1.99, 2.01):
            driver = SampleDriver(((128, 0, 0),))
            clock = [0.0]
            original_read = driver.readStream

            def read(
                *args,
                original_read=original_read,
                clock=clock,
                completion=completion,
                **kwargs,
            ):
                result = original_read(*args, **kwargs)
                clock[0] = completion
                return result

            with (
                patch.object(driver, "readStream", side_effect=read),
                patch(
                    "collectors.continuous.time.monotonic",
                    side_effect=lambda clock=clock: clock[0],
                ),
            ):
                if completion > 2:
                    with self.assertRaisesRegex(TimeoutError, "Incomplete IQ window"):
                        read_burst(API, driver, "rx", blocks)
                else:
                    read_burst(API, driver, "rx", blocks)
            self.assertEqual(driver.calls.count(("stop", "rx")), 1)

    def test_sustained_slow_reads_exhaust_cumulative_slack(self):
        now = 0.0

        class SlowDriver(SampleDriver):
            def readStream(self, stream, buffers, size, timeoutUs):
                nonlocal now
                result = super().readStream(stream, buffers, size, timeoutUs)
                now += 2.1 * result.ret / self.rate
                return result

        driver = SlowDriver(sample_rate=1024)
        gaps = []
        clock = SimpleNamespace(monotonic=lambda: now, time=lambda: 1_800_000_000 + now)
        with patch("collectors.continuous.time", clock):
            frames = continuous_frames(
                API,
                driver,
                "rx",
                "dish",
                100_000_000,
                driver.rate,
                128,
                0.5,
                on_gap=gaps.append,
            )
            try:
                sequence = [
                    frame["acquisition"]["sequence"] for frame in islice(frames, 7)
                ]
            finally:
                frames.close()
        self.assertTrue(gaps, sequence)
        self.assertTrue(all(isinstance(error, TimeoutError) for error in gaps))
        self.assertGreater(sequence[-1], len(sequence))

    def test_reports_actual_cadence_when_fft_block_duration_does_not_divide_request(
        self,
    ):
        driver = SampleDriver(sample_rate=127_950)
        frames = continuous_frames(
            API, driver, "rx", "dish", 100_000_000, driver.rate, 128, 0.5
        )
        try:
            frame = next(frames)["acquisition"]
        finally:
            frames.close()
        self.assertEqual(frame["report_interval_s"], frame["window_s"])
        self.assertEqual(frame["report_interval_s"], driver.offset / driver.rate)
        self.assertGreater(frame["report_interval_s"], 0.5)

    def test_fast_buffered_windows_cannot_bank_time_for_a_later_stall(self):
        now = 0.0
        ready_windows = 8
        rate = 1024
        loaded = ready_windows * (rate // 2)

        class BufferedThenStalled(SampleDriver):
            stalled = False

            def readStream(self, stream, buffers, size, timeoutUs):
                nonlocal now
                buffered = self.offset < loaded
                result = super().readStream(stream, buffers, size, timeoutUs)
                if not buffered:
                    if not self.stalled:
                        self.stalled = True
                        now += 2.75
                    else:
                        now += result.ret / self.rate
                return result

        driver = BufferedThenStalled(sample_rate=rate)
        clock = SimpleNamespace(monotonic=lambda: now, time=lambda: 1_800_000_000 + now)
        gaps = []
        with patch("collectors.continuous.time", clock):
            frames = continuous_frames(
                API,
                driver,
                "rx",
                "dish",
                100_000_000,
                rate,
                128,
                0.5,
                on_gap=gaps.append,
            )
            try:
                seq = [
                    frame["acquisition"]["sequence"]
                    for frame in islice(frames, ready_windows + 1)
                ]
            finally:
                frames.close()
        self.assertEqual(seq[:-1], list(range(1, ready_windows + 1)))
        self.assertEqual(seq[-1], ready_windows + 2)
        [gap] = gaps
        self.assertIsInstance(gap, TimeoutError)

    def test_incomplete_fft_cannot_broadcast_across_bins(self):
        window = SpectrumWindow(128)
        for shape in ((1, 1), (0, 128), (128,), (1, 127)):
            with self.subTest(shape=shape), self.assertRaises(OSError):
                window.add(np.ones(shape, dtype=np.complex64))
        self.assertEqual(window.count, 0)
        self.assertFalse(window.total.any())
        self.assertFalse(window.peak.any())

    def test_burst_rejects_detached_or_wrong_width_buffers_before_activation(self):
        driver = SampleDriver()
        for blocks in (
            np.zeros((2, 256), np.complex64)[:, ::2],
            np.zeros((2, 128), np.float32),
        ):
            with self.subTest(dtype=blocks.dtype), self.assertRaises(ValueError):
                read_burst(API, driver, "rx", blocks)
        self.assertFalse(driver.calls)

    def test_invalid_mtu_never_reaches_a_read(self):
        for mtu in (-1, True, 2.5):
            driver = SampleDriver()
            with patch.object(driver, "getStreamMTU", return_value=mtu):
                with self.subTest(mtu=mtu), self.assertRaisesRegex(OSError, "MTU"):
                    read_burst(API, driver, "rx", np.empty((1, 128), np.complex64))
            self.assertEqual(driver.calls, [("start", "rx"), ("stop", "rx")])

    def test_invalid_driver_metadata_never_advances_a_burst(self):
        for field, value in (
            ("ret", True),
            ("ret", 129),
            ("flags", 0.5),
            ("timeNs", float("nan")),
        ):
            driver = SampleDriver()
            original = driver.readStream

            def malformed(*args, original=original, field=field, value=value, **kwargs):
                result = original(*args, **kwargs)
                setattr(result, field, value)
                return result

            driver.readStream = malformed
            with self.subTest(field=field, value=value), self.assertRaises(OSError):
                read_burst(
                    API,
                    driver,
                    "rx",
                    np.empty((1, 128), np.complex64),
                    rate=driver.rate,
                )
            self.assertEqual(driver.calls[-1], ("stop", "rx"))

    def test_disconnect_expires_pending_without_replaying_it(self):
        entered, resume = Event(), Event()
        submitted = []

        def submit(frame):
            submitted.append(frame)
            entered.set()
            if not resume.wait(2):
                raise AssertionError("test blocked")
            raise OSError("offline")

        with patch("collectors.continuous.time.monotonic", return_value=10) as clock:
            with LatestPublisher(submit, max_age_s=1) as out:
                out.offer(1)
                try:
                    self.assertTrue(entered.wait(2))
                    out.offer(2)
                    clock.return_value = 11
                finally:
                    resume.set()
        self.assertEqual(submitted, [1])
        self.assertEqual(out.skipped, 2)
        with self.assertRaises(RuntimeError):
            out.offer(3)

    def test_worker_failure_is_visible_to_owner(self):
        def broken(frame):
            raise ValueError("encoder failed")

        with self.assertRaisesRegex(RuntimeError, "publisher"):
            with LatestPublisher(broken, max_age_s=1) as out:
                out.offer(1)

    def test_slow_output_replaces_pending_frame_not_measurement_thread(self):
        entered, resume = Event(), Event()
        submitted = []

        def submit(frame):
            submitted.append(frame)
            if frame == 1:
                entered.set()
                if not resume.wait(2):
                    raise TimeoutError("test publisher timed out")

        with LatestPublisher(submit, max_age_s=1) as out:
            out.offer(1)
            try:
                self.assertTrue(entered.wait(2))
                out.offer(2)
                out.offer(3)
            finally:
                resume.set()
        self.assertEqual(submitted, [1, 3])
        self.assertEqual(out.skipped, 1)
