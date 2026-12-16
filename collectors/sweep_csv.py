"""Read one stock rtl_power or hackrf_sweep CSV report; never controls a radio."""

import argparse
import csv
import io
import os
import re
import stat
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from custom_components.spectrum_observatory.sweeps import (
    MAX_SWEEP_BINS,
    MAX_SWEEP_SEGMENTS,
    Sweep,
)

from .upload import add_output_args, make_output

MAX_TEXT = 512 * 1024
FORMATS = ("rtl_power", "hackrf_sweep")
_DECIMAL = re.compile(r"[+-]?(?:[0-9]{1,13}(?:\.[0-9]{1,12})?|\.[0-9]{1,12})\Z")
_INTEGER = re.compile(r"[0-9]{1,14}\Z")
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}\Z")
_TIME = re.compile(r"[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?\Z")
_OFFSET = re.compile(r"([+-])([0-9]{2}):([0-9]{2})\Z")


def _timezone(offset):
    if offset == "Z":
        return timezone.utc
    match = _OFFSET.fullmatch(offset)
    if not match or int(match[2]) >= 24 or int(match[3]) >= 60:
        raise ValueError("Specify the source clock's UTC offset as Z or ±HH:MM")
    minutes = int(match[2]) * 60 + int(match[3])
    return timezone(timedelta(minutes=minutes if match[1] == "+" else -minutes))


def _timestamp(date, clock, zone):
    if not _DATE.fullmatch(date) or not _TIME.fullmatch(clock):
        raise ValueError("Invalid date or time field")
    return datetime.fromisoformat(f"{date}T{clock}").replace(tzinfo=zone).timestamp()


def _frequency_bins(lo, hi, width, values, backend):
    # Both stock writers round the step to 0.01 Hz. rtl_power also rounds its integer edges.
    edge_rounding = 2 if backend == "rtl_power" else 0.000001

    def fits(count):
        return abs(hi - lo - width * count) <= count * 0.005 + edge_rounding

    if width <= 0 or hi <= lo:
        raise ValueError("invalid reported bin geometry")
    full = fits(len(values))
    # Osmocom's csv_dbm() emits i2 in its inclusive loop and again on the line-ending write.
    repeated = backend == "rtl_power" and len(values) >= 2 and values[-1] == values[-2]
    short = repeated and fits(len(values) - 1)
    if short:
        if full:
            raise ValueError("ambiguous rtl_power terminal bin at this resolution")
        return values[:-1]
    if not full:
        raise ValueError("reported bin geometry does not match the number of readings")
    return values


def parse_csv(text, backend, source, offset):
    """Validate the declared bin geometry and preserve the reported frequency edges."""
    if backend not in FORMATS or len(text) > MAX_TEXT:
        raise ValueError("Unsupported or oversized sweep input")
    zone = _timezone(offset)
    segments = []
    total_bins = 0
    first_rtl_timestamp = None
    for number, row in enumerate(csv.reader(io.StringIO(text), strict=True), start=1):
        fields = [col.strip() for col in row]
        if not any(fields):
            continue
        max_fields = 6 + MAX_SWEEP_BINS - total_bins + (backend == "rtl_power")
        if len(segments) >= MAX_SWEEP_SEGMENTS or not 7 <= len(fields) <= max_fields:
            raise ValueError(f"CSV row {number}: sweep too large or no power bins")
        try:
            date, stamp, low, high, step, samples, *values = fields
            at = _timestamp(date, stamp, zone)
            if (
                not all(_INTEGER.fullmatch(v) for v in (low, high, samples))
                or int(samples) < 1
            ):
                raise ValueError("invalid frequency edge or sample count")
            if not _DECIMAL.fullmatch(step) or not all(
                _DECIMAL.fullmatch(v) for v in values
            ):
                raise ValueError("invalid finite decimal bin width or power")
            lo, hi = int(low), int(high)
            values = _frequency_bins(lo, hi, float(step), values, backend)
            if total_bins + len(values) > MAX_SWEEP_BINS:
                raise ValueError("sweep bin limit reached")
            if backend == "rtl_power":
                first_rtl_timestamp = (
                    at if first_rtl_timestamp is None else first_rtl_timestamp
                )
                if at != first_rtl_timestamp:
                    raise ValueError("expected one rtl_power reporting interval")
            segments.append([lo, hi, at, [float(value) for value in values]])
            total_bins += len(values)
        except (ValueError, OverflowError) as error:
            raise ValueError(f"CSV row {number}: {error}") from error
    if not segments:
        raise ValueError("No sweep rows found")
    report = {
        "kind": "sweep",
        "backend": backend,
        "source": source,
        "unit": "dB relative",
        "segments": segments,
    }
    # Offline inspection may show a historical recording, but upload readiness is checked against the live clock.
    return Sweep.from_json(report, max(seg[2] for seg in segments)).report()


def _read_named_csv(path: Path) -> str:
    def check(info):
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("CSV input must be a regular file")
        if info.st_size > MAX_TEXT:
            raise ValueError("CSV input exceeds the size limit")

    def open_readonly(name, flags):
        nonblocking = getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOCTTY", 0)
        return os.open(name, flags | nonblocking)

    check(path.stat())
    with open(path, "rb", opener=open_readonly) as source:
        check(os.fstat(source.fileno()))
        return source.read(MAX_TEXT + 1).decode("ascii")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--format", choices=FORMATS, required=True)
    parser.add_argument(
        "--source", required=True, help="Unique survey receiver identifier"
    )
    parser.add_argument(
        "--input", default="-", help="CSV file or '-' for stdin (default)"
    )
    parser.add_argument(
        "--utc-offset",
        required=True,
        help="Capture machine offset at recording time (Z or ±HH:MM)",
    )
    add_output_args(parser)
    args = parser.parse_args()
    try:
        output = make_output(args)
        if args.input == "-":
            text = sys.stdin.read(MAX_TEXT + 1)
        else:
            text = _read_named_csv(Path(args.input))
        report = parse_csv(text, args.format, args.source, args.utc_offset)
        if not args.stdout:
            Sweep.from_json(report, time.time())
        output(report)
    except (OSError, ValueError, csv.Error) as error:
        print(f"Could not import sweep: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
