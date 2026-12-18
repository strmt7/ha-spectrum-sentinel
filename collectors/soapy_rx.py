"""Receive-only burst or continuous collector for dedicated SoapySDR receivers."""

import argparse
import hashlib
import math
import re
import sys
import time
from contextlib import closing
from importlib import import_module
from itertools import islice
from numbers import Real

import numpy as np

from custom_components.spectrum_observatory.measurements import SOURCE_ID

from .continuous import (
    MAX_CONSECUTIVE_GAPS,
    LatestPublisher,
    StreamDeactivationError,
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
MAX_SNAPSHOT_RATE = 32_000_000
MAX_GAIN_STAGES = 16
SELECTOR_FIELD = re.compile(r"[A-Za-z_][A-Za-z0-9_-]{0,63}\Z")
SELECTOR_DRIVER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}\Z")


class _SnapshotValue(argparse.Action):
    """Do not let a repeated argument silently amend a snapshot request."""

    def __call__(self, parser, namespace, values, option_string=None):
        seen = vars(namespace).setdefault("_snapshot_options", set())
        if self.dest in seen:
            parser.error(f"Specify {option_string} only once for a dedicated snapshot")
        seen.add(self.dest)
        setattr(namespace, self.dest, self.const if self.nargs == 0 else values)


class _SnapshotFlag(_SnapshotValue):
    def __init__(self, option_strings, dest, default=False, required=False, help=None):
        super().__init__(
            option_strings,
            dest,
            nargs=0,
            const=True,
            default=default,
            required=required,
            help=help,
        )


def _scoped_selector(value):
    if len(value) > 512 or any(ord(char) < 32 or ord(char) == 127 for char in value):
        raise ValueError(
            "The receiver selector is too long or contains a control character"
        )
    parts = value.split(",")
    if len(parts) > 16:
        raise ValueError("Too many receiver selector fields")
    selector = {}
    for part in parts:
        key, sep, field = part.partition("=")
        key, field = key.strip(), field.strip()
        if not sep or not field or not SELECTOR_FIELD.fullmatch(key) or key in selector:
            raise ValueError("Use unique, nonempty name=value receiver selector fields")
        selector[key] = field
    if not SELECTOR_DRIVER.fullmatch(selector.get("driver", "")):
        raise ValueError("A nonempty explicit driver is required for sidecar RX")
    return selector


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


def gain_stages(device, rx, channel):
    """Read advertised RX gain elements once, before setting up a burst stream."""
    list_gains = getattr(device, "listGains", None)
    if list_gains is None:
        return ()
    try:
        advertised = list_gains(rx, channel)
        if isinstance(advertised, (str, bytes, dict)):
            raise ValueError
        names = tuple(islice(advertised, MAX_GAIN_STAGES + 1))
        if (
            len(names) > MAX_GAIN_STAGES
            or any(
                not isinstance(name, str)
                or not name.isprintable()
                or not 1 <= len(name) <= 128
                or not name.strip()
                for name in names
            )
            or len(set(names)) != len(names)
        ):
            raise ValueError
        result = []
        for name in sorted(names):
            value = device.getGain(rx, channel, name)
            if (
                isinstance(value, bool)
                or not isinstance(value, Real)
                or not math.isfinite(value)
            ):
                raise ValueError
            result.append((name, float(value)))
        return tuple(result)
    except (
        AttributeError,
        OSError,
        RuntimeError,
        TypeError,
        ValueError,
        OverflowError,
    ):
        # Native exception messages may contain device settings. Never publish
        # a partial set under the fallback reference for unnamed stages.
        raise ValueError("Invalid or unavailable RX gain stage readback") from None


def burst_reference(channel, gain_db, sample_format, stages=()):
    """Compare RX settings without retaining device selectors or hardware IDs."""
    # Preserve v1 when there are no named stages. Use hex for stage names
    # so delimiters in driver-provided labels cannot alias another profile.
    settings = "|".join(
        (
            "soapy-burst-v2" if stages else "soapy-burst-v1",
            str(channel),
            float(gain_db or 0.0).hex(),
            sample_format.name,
            float(sample_format.scale).hex(),
            *(
                f"{name.encode('utf-8').hex()}={float(value or 0.0).hex()}"
                for name, value in stages
            ),
        )
    )
    return hashlib.sha256(settings.encode("ascii")).hexdigest()[:32]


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
    with LatestPublisher(output, max_age_s=args.window_s) as publisher, closing(frames):
        for frame in frames:
            publisher.offer(frame)


def main(argv=None, *, dedicated_snapshot=False):
    parser = argparse.ArgumentParser(
        description=(
            "Take one RX snapshot using a dedicated receiver"
            if dedicated_snapshot
            else __doc__
        ),
        allow_abbrev=not dedicated_snapshot,
    )
    value_action = _SnapshotValue if dedicated_snapshot else "store"
    flag_action = _SnapshotFlag if dedicated_snapshot else "store_true"
    parser.add_argument(
        "--device",
        required=True,
        action=value_action,
        help="Soapy selector e.g. driver=rtlsdr,serial=...; use a dedicated receiver",
    )
    parser.add_argument(
        "--source",
        required=True,
        action=value_action,
        help="Unique receiver name (letters, digits, hyphen and underscore)",
    )
    parser.add_argument("--center-hz", type=float, required=True, action=value_action)
    parser.add_argument("--rate-hz", type=float, required=True, action=value_action)
    parser.add_argument(
        "--gain-db",
        type=float,
        required=True,
        action=value_action,
        help="Fixed RX gain accepted by the device",
    )
    parser.add_argument(
        "--channel",
        type=int,
        default=0,
        action=value_action,
        help="Receiver channel index",
    )
    parser.add_argument(
        "--fft-size",
        type=int,
        choices=[128, 256, 512],
        default=512,
        action=value_action,
    )
    parser.add_argument(
        "--averages",
        type=int,
        choices=range(1, 65),
        default=16,
        metavar="1–64",
        action=value_action,
    )
    if dedicated_snapshot:
        parser.add_argument(
            "--dedicated",
            action=flag_action,
            required=True,
            help="Confirm that the mapped receiver is dedicated to this snapshot",
        )
        parser.set_defaults(interval=3.0, continuous=False, window_s=1.0, once=True)
    else:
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
    add_output_args(parser, value_action=value_action, flag_action=flag_action)
    args = parser.parse_args(argv)
    if not args.device.strip():
        parser.error("--device requires an explicit receiver selector")
    selector = args.device
    max_rate = MAX_SNAPSHOT_RATE if dedicated_snapshot else 400e6
    if dedicated_snapshot:
        try:
            selector = _scoped_selector(args.device)
        except ValueError as err:
            parser.error(str(err))
        if args.rate_hz > max_rate:
            parser.error(f"Snapshot rate must not exceed {MAX_SNAPSHOT_RATE} samples/s")
    if (
        not SOURCE_ID.fullmatch(args.source)
        or not 2 <= args.interval <= 15
        or not 0.5 <= args.window_s <= 5
        or args.channel < 0
        or not 1e3 <= args.center_hz <= 100e9
        or not 1e3 <= args.rate_hz <= max_rate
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

    devices = soapy.Device.enumerate(selector)
    if len(devices) != 1:
        parser.error(
            f"Expected exactly one matching dedicated receiver, found {len(devices)}"
        )
    device = soapy.Device(devices[0])
    rx = soapy.SOAPY_SDR_RX
    channel = args.channel
    if channel >= device.getNumChannels(rx):
        parser.error("The requested RX channel does not exist")
    gain_control = device.hasGainMode(rx, channel)
    if gain_control:
        device.setGainMode(rx, channel, False)
    device.setSampleRate(rx, channel, args.rate_hz)
    device.setFrequency(rx, channel, args.center_hz)
    device.setGain(rx, channel, args.gain_db)
    if gain_control:
        try:
            automatic = device.getGainMode(rx, channel)
        except (AttributeError, OSError, RuntimeError, TypeError, ValueError):
            parser.error("Cannot verify RX gain mode after requesting fixed gain")
        if type(automatic) not in (int, bool) or automatic not in (0, 1):
            parser.error("Invalid RX gain mode after requesting fixed gain")
        if automatic:
            parser.error(
                "The receiver still reports automatic gain after requesting fixed gain"
            )
    center = device.getFrequency(rx, channel)
    rate = device.getSampleRate(rx, channel)
    if dedicated_snapshot and not 1e3 <= rate <= max_rate:
        parser.error("The receiver returned an unsupported snapshot sample rate")
    if not (
        1e3 <= center - rate / 2 < center + rate / 2 <= 100e9
        and rate / args.fft_size >= 1
    ):
        parser.error(
            "The receiver's actual tuning/rate falls outside the telemetry grid"
        )
    try:
        sample_format = choose_rx_format(soapy, device, rx, channel)
        if not args.continuous:
            reference = burst_reference(
                channel, args.gain_db, sample_format, gain_stages(device, rx, channel)
            )
    except ValueError as error:
        parser.error(str(error))
    stream = device.setupStream(rx, sample_format.name, [channel])
    try:
        if args.continuous:
            return _stream(
                soapy, device, stream, args, center, rate, submit, sample_format
            )
        blocks = np.empty((args.averages, args.fft_size), dtype=np.complex64)
        consecutive_gaps = 0
        while True:
            started = time.monotonic()
            try:
                read_burst(
                    soapy,
                    device,
                    stream,
                    blocks,
                    rate=rate,
                    sample_format=sample_format,
                )
                consecutive_gaps = 0
            except OSError as err:
                consecutive_gaps += 1
                print(f"Snapshot not delivered: {err}", file=sys.stderr)
                if args.once or isinstance(err, StreamDeactivationError):
                    return 1
                if consecutive_gaps >= MAX_CONSECUTIVE_GAPS:
                    raise OSError(
                        f"RX stopped after {consecutive_gaps} consecutive incomplete bursts"
                    ) from err
            else:
                try:
                    frame = make_frame(
                        blocks,
                        args.source,
                        center,
                        rate,
                        time.time(),
                        unit=sample_format.unit,
                    )
                    frame["acquisition"]["reference_id"] = reference
                    submit(frame)
                except OSError as err:
                    print(f"Snapshot not delivered: {err}", file=sys.stderr)
                    if args.once:
                        return 1
                else:
                    if args.once:
                        return 0
            time.sleep(max(0, args.interval - (time.monotonic() - started)))
    except KeyboardInterrupt:
        return 130 if dedicated_snapshot else 0
    except OSError as err:
        print(f"Receiver stopped: {err}", file=sys.stderr)
        return 1
    finally:
        device.closeStream(stream)


if __name__ == "__main__":
    raise SystemExit(main())
