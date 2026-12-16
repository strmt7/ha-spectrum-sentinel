"""Bounded continuous RX windows, per-bin power statistics, and latest-only output."""

import math
import sys
import time
from contextlib import contextmanager
from dataclasses import dataclass
from threading import Condition, Thread
from uuid import uuid4

import numpy as np

CHUNK_BLOCKS = 128
MAX_CONSECUTIVE_GAPS = 5
MAX_STAGED_SAMPLES = 65_536
CONTINUOUS_SLACK_S = 2.0


@dataclass(frozen=True, slots=True)
class StreamFormat:
    """The Soapy RX buffer layout and reference used for reported power."""

    name: str
    component_dtype: np.dtype | None = None
    scale: float = 1.0
    unit: str = "dBFS"


class SpectrumWindow:
    """Accumulate complete FFT blocks without retaining previous I/Q samples."""

    def __init__(self, size):
        window = np.hanning(size).astype(np.float32)
        self.weights = window / window.sum()
        self.crop = size // 10
        self.bins = size - 2 * self.crop
        self.total = np.zeros(self.bins, dtype=np.float64)
        self.peak = np.zeros(self.bins, dtype=np.float64)
        self.count = 0

    def add(self, iq):
        if not np.isfinite(iq).all():
            raise OSError("Receiver produced invalid IQ values")
        spectra = np.fft.fftshift(np.fft.fft(iq * self.weights, axis=1), axes=1)
        cropped = spectra[:, self.crop : self.crop + self.bins]
        magnitude = np.abs(cropped)
        power = np.square(magnitude, dtype=np.float64)
        self.total += power.sum(axis=0, dtype=np.float64)
        np.maximum(self.peak, power.max(axis=0), out=self.peak)
        self.count += iq.shape[0]

    def frame(
        self,
        source,
        center,
        rate,
        measured_at,
        *,
        session=None,
        sequence=None,
        report_interval=None,
        unit="dBFS",
    ):
        if not self.count:
            raise ValueError("No complete FFT block")
        size = len(self.weights)
        step = rate / size
        acquisition = {"mode": "burst", "window_s": self.count * size / rate}
        if session is not None:
            acquisition.update(mode="continuous", session=session, sequence=sequence)
        if report_interval is not None:
            acquisition["report_interval_s"] = report_interval

        def to_db(power):
            return np.round(10 * np.log10(np.maximum(power, 1e-16)), 2).tolist()

        return {
            "source": source,
            "measured_at": measured_at,
            "start_hz": center + (self.crop - size // 2) * step,
            "step_hz": step,
            "unit": unit,
            "values_db": to_db(self.total / self.count),
            "peak_hold_db": to_db(self.peak),
            "acquisition": acquisition,
        }


def make_frame(blocks, source, center, rate, measured_at, *, unit="dBFS"):
    """Compute both mean linear power and within-window peak power per FFT bin."""
    window = SpectrumWindow(blocks.shape[1])
    window.add(blocks)
    return window.frame(source, center, rate, measured_at, unit=unit)


class StreamDeactivationError(OSError):
    """The RX stream must be closed rather than activated again."""


@contextmanager
def active_stream(device, stream):
    status = device.activateStream(stream)
    if status != 0:
        raise OSError(f"Could not activate RX stream (code {status})")
    try:
        yield
    finally:
        try:
            status = device.deactivateStream(stream)
        except (OSError, RuntimeError) as error:
            raise StreamDeactivationError("Could not deactivate RX stream") from error
        if status != 0:
            raise StreamDeactivationError(
                f"Could not deactivate RX stream (code {status})"
            )


def _check_iq_components(values):
    """Check normalized real-valued components before FFT or narrowing."""
    if not np.isfinite(values).all() or np.max(np.abs(values)) > 1e4:
        raise OSError("Invalid I/Q amplitude in RX buffer")


class _StreamReader:
    def __init__(
        self, api, device, stream, *, rate=None, sample_format=None, burst=False
    ):
        self.device = device
        self.stream = stream
        self.rate = rate
        self.burst = burst
        self.mtu = device.getStreamMTU(stream)
        self.abrupt_flag = api.SOAPY_SDR_END_ABRUPT
        self.burst_flag = api.SOAPY_SDR_END_BURST
        self.has_time = api.SOAPY_SDR_HAS_TIME
        self.timestamp_origin: tuple[int, int] | None = None
        self.samples_read = 0
        self.sample_format = sample_format
        self.staging: np.ndarray | None = None

    def reset_timing(self):
        self.timestamp_origin = None
        self.samples_read = 0

    def read_into(self, samples, deadline):
        """Fill one buffer completely; never pad failed or incomplete hardware reads."""
        offset = 0
        while offset < samples.size:
            remaining = int((deadline - time.monotonic()) * 1e6)
            if remaining <= 0:
                raise TimeoutError("Incomplete IQ window")
            size = samples.size - offset
            if self.mtu > 0:
                size = min(size, self.mtu)
            encoding = self.sample_format
            pairs = None
            scale = 1.0
            if encoding is not None and encoding.component_dtype is not None:
                size = min(size, MAX_STAGED_SAMPLES)
                staging = self.staging
                if staging is None or len(staging) < size:
                    staging = np.empty((size, 2), dtype=encoding.component_dtype)
                    self.staging = staging
                pairs = staging[:size]
                buffer = pairs.ravel()
                scale = encoding.scale
            else:
                buffer = samples[offset : offset + size]
            result = self.device.readStream(
                self.stream,
                [buffer],
                size,
                timeoutUs=remaining,
            )
            premature_end = bool(result.flags & self.burst_flag) and (
                not self.burst or offset + result.ret < samples.size
            )
            if (
                not 0 < result.ret <= size
                or result.flags & self.abrupt_flag
                or premature_end
            ):
                raise OSError(
                    f"Discontinuous RX read (code {result.ret}, flags {result.flags})"
                )
            if self.rate is not None and result.flags & self.has_time:
                if self.timestamp_origin is None:
                    self.timestamp_origin = (result.timeNs, self.samples_read)
                else:
                    stamp, count = self.timestamp_origin
                    period = 1e9 / self.rate
                    expected = (self.samples_read - count) * period
                    if abs((result.timeNs - stamp) - expected) > max(200, 2 * period):
                        raise OSError("RX sample timestamp discontinuity")
            dest = samples[offset : offset + result.ret]
            if pairs is not None:
                values = pairs[: result.ret].astype(np.float64)
                try:
                    with np.errstate(over="raise", invalid="raise"):
                        values /= scale
                except FloatingPointError as error:
                    raise OSError("Invalid I/Q amplitude in RX buffer") from error
                _check_iq_components(values)
                dest.real = values[:, 0]
                dest.imag = values[:, 1]
            else:
                _check_iq_components(dest.real)
                _check_iq_components(dest.imag)
            self.samples_read += result.ret
            offset += result.ret


def read_burst(api, device, stream, blocks, *, rate=None, sample_format=None):
    with active_stream(device, stream):
        reader = _StreamReader(
            api, device, stream, rate=rate, sample_format=sample_format, burst=True
        )
        deadline = time.monotonic() + 2
        reader.read_into(blocks.ravel(), deadline)
        if time.monotonic() >= deadline:
            raise TimeoutError("Incomplete IQ window")


def continuous_frames(
    api,
    device,
    stream,
    source,
    center,
    rate,
    size,
    window_s,
    *,
    on_gap=None,
    sample_format=None,
):
    """Keep RX active across valid windows. Sequence holes expose discarded windows."""
    if not 0.5 <= window_s <= 5:
        raise ValueError("Continuous RX windows must be 0.5–5 seconds")
    blocks = math.ceil(rate * window_s / size)
    duration = blocks * size / rate
    buf = np.empty((min(CHUNK_BLOCKS, blocks), size), dtype=np.complex64)
    session = uuid4().hex
    sequence = consecutive_gaps = 0
    reader = _StreamReader(api, device, stream, rate=rate, sample_format=sample_format)
    with active_stream(device, stream):
        due = time.monotonic()
        while True:
            sequence += 1
            window = SpectrumWindow(size)
            due += duration
            deadline = due + CONTINUOUS_SLACK_S
            try:
                for start in range(0, blocks, len(buf)):
                    chunk = buf[: min(len(buf), blocks - start)]
                    reader.read_into(chunk.ravel(), deadline)
                    window.add(chunk)
                completed = time.monotonic()
                if completed > deadline:
                    raise TimeoutError(
                        "Receiver or processor did not keep up with the sample stream"
                    )
            except OSError as error:
                reader.reset_timing()
                due = time.monotonic()
                consecutive_gaps += 1
                if on_gap is not None:
                    on_gap(error)
                if consecutive_gaps >= MAX_CONSECUTIVE_GAPS:
                    raise OSError(
                        f"RX stopped after {consecutive_gaps} consecutive incomplete windows"
                    ) from error
                continue
            consecutive_gaps = 0
            # A fast or buffered read must not bank extra slack for later stalls.
            due = min(due, completed)
            yield window.frame(
                source,
                center,
                rate,
                time.time(),
                session=session,
                sequence=sequence,
                report_interval=duration,
                unit=sample_format.unit if sample_format else "dBFS",
            )


class LatestPublisher:
    """One outbound worker and at most one pending frame while the collector keeps reading."""

    def __init__(self, output):
        self._output = output
        self._condition = Condition()
        self._pending = None
        self._closed = False
        self._worker = Thread(target=self._send, name="spectrum-publisher", daemon=True)

    def __enter__(self):
        self._worker.start()
        return self

    def offer(self, frame):
        with self._condition:
            self._pending = frame
            self._condition.notify()

    def _send(self):
        while True:
            with self._condition:
                self._condition.wait_for(
                    lambda: self._pending is not None or self._closed
                )
                if self._pending is None:
                    return
                frame = self._pending
                self._pending = None
            try:
                self._output(frame)
            except OSError as error:
                print(f"Frame not delivered: {error}", file=sys.stderr)

    def __exit__(self, *_):
        with self._condition:
            self._closed = True
            self._condition.notify()
        self._worker.join(timeout=5)
        if self._worker.is_alive():
            with self._condition:
                self._pending = None
            print("Publisher still blocked; discarded pending output.", file=sys.stderr)
