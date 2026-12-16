"""Receive-only burst or continuous collector for dedicated SoapySDR receivers."""

import argparse
import math
import sys
import time
from contextlib import closing
from importlib import import_module

import numpy as np

from custom_components.spectrum_observatory.power import SOURCE_ID

from .continuous import (
    LatestPublisher,
    StreamFormat,
    continuous_frames,
    make_frame,
    read_burst,
)
from .upload import add_output_args, make_output

INTERLEAVED = {
    name: np.dtype(dtype)
    for name, dtype in (
        ("CF64", "f8"),
        ("CS32", "i4"),
        ("CS16", "i2"),
        ("CS8", "i1"),
    )
}


def choose_rx_format(api, device, rx, channel):
    """Preserve CF32, otherwise use a nonpacked format advertised for this RX channel."""
    advertised = tuple(device.getStreamFormats(rx, channel))
    if not advertised or api.SOAPY_SDR_CF32 in advertised:
        return StreamFormat(api.SOAPY_SDR_CF32)
    usable = [name for name in INTERLEAVED if name in advertised]
    if not usable:
        raise ValueError("No supported RX stream format (CF32, CF64, CS8, CS16, CS32)")
    # Older Python bindings expose the C++ output reference, not this typed wrapper.
    if hasattr(api, "NativeStreamFormat"):
        native = device.getNativeStreamFormat(rx, channel)
        if native.format in usable:
            layout = INTERLEAVED[native.format]
            scale = native.fullScale
            ceil = int(np.iinfo(layout).max) + 1 if layout.kind == "i" else math.inf
            if (
                not math.isfinite(scale)
                or not 0 < scale <= ceil
                or (layout.kind == "i" and scale < 1)
            ):
                raise ValueError("Invalid native RX full-scale value")
            return StreamFormat(native.format, layout, scale)
    name = usable[0]
    layout = INTERLEAVED[name]
    if layout.kind == "f":
        return StreamFormat(name, layout, unit="dB relative")
    return StreamFormat(
        name, layout, float(int(np.iinfo(layout).max) + 1), "dB relative"
    )


def _stream(soapy, device, stream, args, center, rate, output, sample_format):
    def report_gap(error):
        print(f"Dropped RX window: {error}", file=sys.stderr)

    frames = continuous_frames(
        soapy,
        device,
        stream,
        args.source,
        center,
        rate,
        args.fft_size,
        args.window_s,
        on_gap=report_gap,
        sample_format=sample_format,
    )
    if args.once:
        with closing(frames):
            output(next(frames))
        return 0
    with LatestPublisher(output) as publisher, closing(frames):
        for frame in frames:
            publisher.offer(frame)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--device",
        required=True,
        help="Soapy selector e.g. driver=rtlsdr,serial=...; use a dedicated receiver",
    )
    parser.add_argument(
        "--source",
        required=True,
        help="Unique receiver name (letters, digits, hyphen and underscore)",
    )
    parser.add_argument("--center-hz", type=float, required=True)
    parser.add_argument("--rate-hz", type=float, required=True)
    parser.add_argument(
        "--gain-db",
        type=float,
        required=True,
        help="Fixed RX gain accepted by the device",
    )
    parser.add_argument("--channel", type=int, default=0, help="Receiver channel index")
    parser.add_argument("--fft-size", type=int, choices=[128, 256, 512], default=512)
    parser.add_argument(
        "--averages", type=int, choices=range(1, 65), default=16, metavar="1–64"
    )
    parser.add_argument(
        "--interval", type=float, default=3.0, help="Seconds between bursts (2–15)"
    )
    parser.add_argument(
        "--continuous",
        action="store_true",
        help="Keep a compatible RX stream active without planned gaps",
    )
    parser.add_argument(
        "--window-s",
        type=float,
        default=1.0,
        help="Seconds of samples per continuous report (0.5–5)",
    )
    parser.add_argument(
        "--once", action="store_true", help="Take one snapshot and exit"
    )
    add_output_args(parser)
    args = parser.parse_args()
    if not args.device.strip():
        parser.error("--device requires an explicit receiver selector")
    if (
        not SOURCE_ID.fullmatch(args.source)
        or not 2 <= args.interval <= 15
        or not 0.5 <= args.window_s <= 5
        or args.channel < 0
        or not 1e3 <= args.center_hz <= 100e9
        or not 1e3 <= args.rate_hz <= 400e6
        or not math.isfinite(args.gain_db)
    ):
        parser.error(
            "Invalid source, frequency, sample rate, gain, channel or interval/window"
        )
    try:
        submit = make_output(args)
    except ValueError as err:
        parser.error(str(err))
    try:
        soapy = import_module("SoapySDR")
    except ImportError as err:
        parser.error(
            f"Install the SoapySDR Python bindings on the collector host ({err})"
        )

    devices = soapy.Device.enumerate(args.device)
    if len(devices) != 1:
        parser.error(
            f"Expected exactly one matching dedicated receiver, found {len(devices)}"
        )
    device = soapy.Device(devices[0])
    rx = soapy.SOAPY_SDR_RX
    channel = args.channel
    if channel >= device.getNumChannels(rx):
        parser.error("The requested RX channel does not exist")
    if device.hasGainMode(rx, channel):
        device.setGainMode(rx, channel, False)
    device.setSampleRate(rx, channel, args.rate_hz)
    device.setFrequency(rx, channel, args.center_hz)
    device.setGain(rx, channel, args.gain_db)
    center = device.getFrequency(rx, channel)
    rate = device.getSampleRate(rx, channel)
    if not (
        1e3 <= center - rate / 2 < center + rate / 2 <= 100e9
        and rate / args.fft_size >= 1
    ):
        parser.error(
            "The receiver's actual tuning/rate falls outside the telemetry grid"
        )
    try:
        sample_format = choose_rx_format(soapy, device, rx, channel)
    except ValueError as error:
        parser.error(str(error))
    stream = device.setupStream(rx, sample_format.name, [channel])
    try:
        if args.continuous:
            return _stream(
                soapy, device, stream, args, center, rate, submit, sample_format
            )
        blocks = np.empty((args.averages, args.fft_size), dtype=np.complex64)
        while True:
            started = time.monotonic()
            try:
                read_burst(soapy, device, stream, blocks, sample_format=sample_format)
                submit(
                    make_frame(
                        blocks,
                        args.source,
                        center,
                        rate,
                        time.time(),
                        unit=sample_format.unit,
                    )
                )
            except OSError as err:
                print(f"Snapshot not delivered: {err}", file=sys.stderr)
                if args.once:
                    return 1
            else:
                if args.once:
                    return 0
            time.sleep(max(0, args.interval - (time.monotonic() - started)))
    except KeyboardInterrupt:
        return 0
    except OSError as err:
        print(f"Receiver stopped: {err}", file=sys.stderr)
        return 1
    finally:
        device.closeStream(stream)


if __name__ == "__main__":
    raise SystemExit(main())
