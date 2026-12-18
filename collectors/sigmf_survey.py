"""Import a bounded, timestamped SigMF I/Q slice as a non-alerting survey."""

import argparse
import json
import os
import re
import stat
import sys
import time
from datetime import datetime
from itertools import pairwise
from pathlib import Path

import numpy as np

from custom_components.spectrum_observatory.measurements import (
    bounded_number as _number,
)
from custom_components.spectrum_observatory.sweeps import MAX_SWEEP_BINS, Sweep

from .continuous import SpectrumWindow, integer_midpoint
from .upload import add_output_args, make_output

MAX_METADATA_BYTES = 512 * 1024
MAX_CAPTURES = 1024
MAX_CHANNELS = 16
MAX_AVERAGES = 64
READ_BLOCKS = 8
SAMPLE_INDEX_MAX = (1 << 63) - 1
FFT_SIZES = (128, 256, 512)
UTC_STAMP = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,18})?Z\Z"
)
FORMATS = {"ci8": np.dtype("i1"), "cu8": np.dtype("u1")}
for _component in ("i2", "u2", "i4", "u4", "f4", "f8"):
    for _suffix, _byte_order in (("le", "<"), ("be", ">")):
        FORMATS[f"c{_component[0]}{int(_component[1]) * 8}_{_suffix}"] = np.dtype(
            _byte_order + _component
        )


def _integer(value, lowest, highest, field):
    if type(value) is not int or not lowest <= value <= highest:
        raise ValueError(f"Invalid {field}")
    return value


def _regular_file(path):
    # Reject device nodes before the open; recheck the descriptor after it.
    if not stat.S_ISREG(path.stat().st_mode):
        raise ValueError("SigMF input must be a regular file")
    # Non-blocking open also avoids hanging on a concurrently replaced FIFO.
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0)
    fd = os.open(path, flags)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("SigMF input must be a regular file")
        return os.fdopen(fd, "rb")
    except (OSError, ValueError):
        os.close(fd)
        raise


def _unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate key in SigMF metadata")
        result[key] = value
    return result


def _metadata(path):
    if path.suffix != ".sigmf-meta":
        raise ValueError("Select the .sigmf-meta sidecar of a SigMF file pair")
    with _regular_file(path) as file:
        raw = file.read(MAX_METADATA_BYTES + 1)
    if len(raw) > MAX_METADATA_BYTES:
        raise ValueError("SigMF metadata exceeds the size limit")
    try:
        metadata = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_fields)
    except (UnicodeError, RecursionError, ValueError) as error:
        raise ValueError("Invalid SigMF JSON or duplicate metadata key") from error
    if not isinstance(metadata, dict):
        raise ValueError("Expected a SigMF metadata object")
    config, captures = metadata.get("global"), metadata.get("captures")
    if not isinstance(config, dict) or not isinstance(captures, list):
        raise ValueError("Expected SigMF global and captures fields")
    version = config.get("core:version")
    if not isinstance(version, str) or not re.fullmatch(r"1\.[0-9]+\.[0-9]+", version):
        raise ValueError("Expected SigMF 1.x recording metadata")
    extensions = config.get("core:extensions", [])
    if not isinstance(extensions, list) or any(
        not isinstance(item, dict) or item.get("optional") is not True
        for item in extensions
    ):
        raise ValueError("Invalid or unsupported required extension in SigMF metadata")
    if (
        "core:dataset" in config
        or config.get("core:metadata_only", False) is not False
        or _integer(
            config.get("core:trailing_bytes", 0), 0, SAMPLE_INDEX_MAX, "trailing bytes"
        )
    ):
        raise ValueError("This bridge requires a paired, headerless .sigmf-data file")
    if not 1 <= len(captures) <= MAX_CAPTURES:
        raise ValueError("Expected 1–1024 capture segments with tuning metadata")
    if any(
        not isinstance(row, dict)
        or _integer(
            row.get("core:header_bytes", 0), 0, SAMPLE_INDEX_MAX, "header bytes"
        )
        for row in captures
    ):
        raise ValueError("Embedded capture headers are not supported")
    return config, captures


def _recorded_at(value):
    if not isinstance(value, str) or not UTC_STAMP.fullmatch(value):
        raise ValueError("Selected capture requires core:datetime in UTC (ending in Z)")
    try:
        return datetime.fromisoformat(value).timestamp()
    except (ValueError, OverflowError, OSError) as error:
        raise ValueError("Invalid SigMF capture time") from error


def _load_window(file, *, dtype, channels, channel, blocks, fft_size):
    window = SpectrumWindow(fft_size)
    frame_bytes = 2 * channels * dtype.itemsize
    for start in range(0, blocks, READ_BLOCKS):
        length = min(READ_BLOCKS, blocks - start) * fft_size * frame_bytes
        raw = file.read(length)
        if len(raw) != length:
            raise ValueError("Sample data changed or ended during the capture read")
        pairs = np.frombuffer(raw, dtype=dtype).reshape(-1, channels, 2)
        values = pairs[:, channel].astype(np.float64)
        if dtype.kind == "f":
            if not np.isfinite(values).all() or np.max(np.abs(values)) > 1e4:
                raise ValueError("Non-finite or out-of-range floating-point I/Q")
        else:
            full_scale = float(integer_midpoint(dtype))
            if dtype.kind == "u":
                values -= full_scale
            values /= full_scale
        iq = values[:, 0] + 1j * values[:, 1]
        window.add(iq.reshape(-1, fft_size))
    return window


def analyze_recording(
    meta,
    source,
    *,
    capture_index=0,
    all_captures=False,
    channel=0,
    fft_size=512,
    averages=32,
):
    """Read one capture by index or explicitly combine all distinct tunings."""
    if type(fft_size) is not int or fft_size not in FFT_SIZES:
        raise ValueError("Unsupported FFT size")
    _integer(averages, 1, MAX_AVERAGES, "FFT block limit")
    config, captures = _metadata(meta)
    data_type = config.get("core:datatype")
    if not isinstance(data_type, str) or data_type not in FORMATS:
        raise ValueError("Unsupported SigMF datatype: complex I/Q required")
    dtype = FORMATS[data_type]
    channels = _integer(
        config.get("core:num_channels", 1), 1, MAX_CHANNELS, "channel count"
    )
    _integer(channel, 0, channels - 1, "receiver channel")
    _integer(capture_index, 0, len(captures) - 1, "capture index")
    if type(all_captures) is not bool or (all_captures and capture_index):
        raise ValueError("Invalid capture selection")
    indices = range(len(captures)) if all_captures else [capture_index]
    if len(indices) * SpectrumWindow(fft_size).bins > MAX_SWEEP_BINS:
        raise ValueError("Too many survey bins. Choose a smaller FFT or one capture")
    # Keep both total work and the maximum per-capture read bounded.
    block_limit = min(averages, MAX_AVERAGES // len(indices))
    offset = _integer(
        config.get("core:offset", 0), 0, SAMPLE_INDEX_MAX, "dataset offset"
    )
    starts = [
        _integer(
            row.get("core:sample_start"), offset, SAMPLE_INDEX_MAX, "capture start"
        )
        - offset
        for row in captures
    ]
    if any(before >= after for before, after in pairwise(starts)):
        raise ValueError("Capture starts must be strictly increasing")
    rate = _number(config.get("core:sample_rate"), fft_size, 400e6, "sample rate")
    tunings = []
    centers = set()
    for index in indices:
        capture = captures[index]
        center = _number(
            capture.get("core:frequency"), 1000, 100e9, "capture center frequency"
        )
        at = _recorded_at(capture.get("core:datetime"))
        if not 1000 <= center - rate / 2 < center + rate / 2 <= 100e9:
            raise ValueError("Capture range falls outside the supported frequency grid")
        if center in centers:
            raise ValueError("Repeated tuning. Choose a single capture index")
        centers.add(center)
        tunings.append((index, center, at))
    newest = max(at for _, _, at in tunings)
    segments = []
    frame_bytes = 2 * channels * dtype.itemsize
    with _regular_file(meta.with_suffix(".sigmf-data")) as file:
        rows, remainder = divmod(os.fstat(file.fileno()).st_size, frame_bytes)
        if remainder:
            raise ValueError(
                "Dataset byte count does not align to complete I/Q samples"
            )
        if starts[-1] > rows:
            raise ValueError("Capture starts after the end of the dataset")
        for index, center, at in tunings:
            start = starts[index]
            end = starts[index + 1] if index + 1 < len(starts) else rows
            blocks = min(block_limit, (end - start) // fft_size)
            if not blocks:
                raise ValueError("Selected capture has no complete FFT block")
            file.seek(start * frame_bytes)
            window = _load_window(
                file,
                dtype=dtype,
                channels=channels,
                channel=channel,
                blocks=blocks,
                fft_size=fft_size,
            )
            frame = window.frame(source, center, rate, at)
            powers = frame["values_db"]
            step = frame["step_hz"]
            low = frame["start_hz"] - step / 2
            segments.append([low, low + len(powers) * step, at, powers])
    report = {
        "kind": "sweep",
        "backend": "sigmf",
        "unit": "dB relative" if dtype.kind == "f" else "dBFS",
        "source": source,
        "segments": segments,
    }
    return Sweep.from_json(report, newest).report()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--meta", type=Path, required=True, help="Paired .sigmf-meta file"
    )
    parser.add_argument("--source", required=True, help="Unique survey source ID")
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument(
        "--capture-index", type=int, help="Zero-based capture segment (default 0)"
    )
    selection.add_argument(
        "--all-captures",
        action="store_true",
        help="One survey across distinct tunings, sharing a 64-block budget",
    )
    parser.add_argument(
        "--channel", type=int, default=0, help="Zero-based interleaved channel"
    )
    parser.add_argument("--fft-size", type=int, choices=FFT_SIZES, default=512)
    parser.add_argument(
        "--averages",
        type=int,
        default=32,
        help="Maximum complete FFT blocks per capture (1–64)",
    )
    add_output_args(parser)
    args = parser.parse_args()
    try:
        output = make_output(args)
        report = analyze_recording(
            args.meta,
            args.source,
            capture_index=args.capture_index or 0,
            all_captures=args.all_captures,
            channel=args.channel,
            fft_size=args.fft_size,
            averages=args.averages,
        )
        if not args.stdout:
            Sweep.from_json(report, time.time())
        output(report)
    except (OSError, ValueError) as error:
        print(f"Could not import SigMF survey: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
