"""Inspect an existing Atheros FFT file or import a recent bin survey."""

import argparse
import json
import math
import os
import re
import stat
import struct
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from custom_components.spectrum_observatory.sweeps import (
    HT40_RANGES,
    Sweep,
    chipset_bin_step,
    chipset_center_index,
)

from .upload import add_output_args, make_output

MAX_CAPTURE_BYTES = 1 << 20
MAX_RECORDS = 4096
MAX_TLV_BODY = 4096
MAX_MOUNTINFO_BYTES = 2 << 20
_TLV = struct.Struct(">BH")
_ATH9K_HEADER = 17
_ATH10K_HEADER = 26
_UTC_STAMP = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?Z"
)
_CAPTURE_FILESYSTEMS = {
    b"9p",
    b"btrfs",
    b"cifs",
    b"erofs",
    b"exfat",
    b"ext2",
    b"ext3",
    b"ext4",
    b"f2fs",
    b"iso9660",
    b"nfs",
    b"nfs4",
    b"ntfs3",
    b"overlay",
    b"ramfs",
    b"smb3",
    b"squashfs",
    b"tmpfs",
    b"udf",
    b"vfat",
    b"virtiofs",
    b"xfs",
    b"zfs",
}


@dataclass(frozen=True, slots=True)
class BinSurvey:
    backend: str
    center_hz: int
    step_hz: float
    values_db: tuple[float, ...]

    @property
    def first_bin_hz(self):
        return (
            self.center_hz
            - chipset_center_index(self.backend, len(self.values_db)) * self.step_hz
        )

    @property
    def peak_hz(self):
        return self.first_bin_hz + self.values_db.index(0) * self.step_hz

    def inspect(self):
        return {
            "backend": self.backend,
            **(
                {
                    "omitted_center_bins": [63, 64, 65],
                    "half": self.backend.rsplit("_", 1)[1],
                }
                if self.backend in HT40_RANGES
                else {}
            ),
            "center_hz": self.center_hz,
            "first_bin_hz": self.first_bin_hz,
            "step_hz": self.step_hz,
            "bin_count": len(self.values_db),
            "peak_hz": self.peak_hz,
            "unit": "dB relative",
            "values_db": self.values_db,
        }


def _decode(typ, body, half):
    if typ != 2 and half is not None:
        raise ValueError("--half only applies to ath9k HT40")
    if typ == 1 and len(body) == _ATH9K_HEADER + 56:
        if body[0] > 7:
            raise ValueError("Invalid ath9k bin exponent")
        backend = "ath9k_fft"
        center_mhz = struct.unpack_from(">H", body, 1)[0]
        magnitudes = body[_ATH9K_HEADER:]
        # The hardware exposes the middle 56 of a 64-point, 22 MHz FFT.
        span_hz = 56 * (22_000_000 / 64)
    elif typ == 2 and len(body) == 24 + 128:
        if half not in ("lower", "upper"):
            raise ValueError("Select --half lower or upper for ath9k HT40")
        direction, primary = struct.unpack_from(">BH", body)
        if (
            direction not in (2, 3)
            or body[23] > 7
            or not (2300 <= primary <= 2600 or 4800 <= primary <= 6000)
        ):
            raise ValueError("Unsupported ath9k HT40 channel or exponent")
        # nl80211 HT40MINUS / HT40PLUS describe the secondary channel.
        center_mhz = primary + (-10 if direction == 2 else 10)
        backend = f"ath9k_ht40_{half}"
        start, end = HT40_RANGES[backend]
        magnitudes = body[24 + start : 24 + end]
        span_hz = len(magnitudes) * (44_000_000 // 128)
    elif typ == 3 and len(body) >= _ATH10K_HEADER:
        backend = "ath10k_fft"
        width, center_mhz, secondary = struct.unpack_from(">BHH", body)
        magnitudes = body[_ATH10K_HEADER:]
        if secondary or body[_ATH10K_HEADER - 1] > 7:
            raise ValueError("Unsupported ath10k FFT geometry or exponent")
        span_hz = width * 1_000_000
    else:
        raise ValueError("Unsupported selected FFT record type or size")
    center_hz = center_mhz * 1_000_000
    step_hz = chipset_bin_step(backend, center_hz, len(magnitudes), span_hz)
    peak = max(magnitudes)
    if not peak:
        raise ValueError("Selected FFT record has no nonzero magnitudes")
    # The exponent is common to the record, so it cancels in the ratio. These
    # codes are not calibrated dBm. Zero codes are plotted at a labeled floor.
    powers = tuple(
        round(20 * math.log10(value / peak), 3) if value else -120.0
        for value in magnitudes
    )
    return BinSurvey(backend, center_hz, step_hz, powers)


def decode_record(raw, index, *, half=None):
    """Select one zero-based TLV; never infer wall time from the device counter."""
    if not isinstance(raw, bytes) or not 0 < len(raw) <= MAX_CAPTURE_BYTES:
        raise ValueError("FFT capture must contain 1 byte to 1 MiB")
    if type(index) is not int or not 0 <= index < MAX_RECORDS:
        raise ValueError("FFT record index exceeds the work limit")
    pos = count = 0
    selected = None
    while pos < len(raw):
        if count >= MAX_RECORDS:
            raise ValueError("FFT capture exceeds the record limit")
        if len(raw) - pos < _TLV.size:
            raise ValueError("Truncated FFT record header")
        typ, length = _TLV.unpack_from(raw, pos)
        pos += _TLV.size
        if not 0 < length <= min(MAX_TLV_BODY, len(raw) - pos):
            raise ValueError("Invalid or truncated FFT record body")
        if count == index:
            selected = typ, raw[pos : pos + length]
        count += 1
        pos += length
    if selected is None:
        raise ValueError("FFT record index is not in the file")
    return _decode(*selected, half)


def _regular(info):
    if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= MAX_CAPTURE_BYTES:
        raise ValueError("Use a nonempty regular FFT capture file of at most 1 MiB")
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)


def _linux_file_path(fd):
    # O_PATH has not opened the file for data. Inspect its *actual* mount,
    # including a moved mount or bind mount, before making a readable handle.
    with open(f"/proc/self/fdinfo/{fd}", "rb") as stream:
        match = re.search(rb"^mnt_id:[ \t]+([0-9]+)$", stream.read(4096), re.M)
    if match is None:
        raise ValueError("Cannot verify the FFT capture filesystem")
    with open("/proc/self/mountinfo", "rb") as stream:
        mounts = stream.read(MAX_MOUNTINFO_BYTES + 1)
    if len(mounts) > MAX_MOUNTINFO_BYTES:
        raise ValueError("Mount table exceeds the FFT file verification limit")
    for row in mounts.splitlines():
        if row.split(b" ", 1)[0] != match[1]:
            continue
        _, sep, right = row.partition(b" - ")
        if sep and right:
            if right.split(b" ", 1)[0] not in _CAPTURE_FILESYSTEMS:
                raise ValueError(
                    "Unsupported FFT capture filesystem; use an ordinary file on a supported mount"
                )
            return f"/proc/self/fd/{fd}"
        break
    raise ValueError("Cannot verify the FFT capture filesystem")


def _read_stream(stream, expected=None):
    before = os.fstat(stream.fileno())
    identity = _regular(before)
    if expected is not None and identity != expected:
        raise ValueError("FFT capture changed before reading")
    if stream.tell() != 0:
        raise ValueError("Read the FFT capture from the beginning of the file")
    raw = stream.read(MAX_CAPTURE_BYTES + 1)
    after = os.fstat(stream.fileno())
    if (
        _regular(after) != identity
        or before.st_ctime_ns != after.st_ctime_ns
        or len(raw) != before.st_size
    ):
        raise ValueError("FFT capture changed while reading")
    return raw


def read_capture_stream(stream):
    """Read a caller-opened regular capture; reject pipes and device streams."""
    if sys.platform.startswith("linux"):
        _linux_file_path(stream.fileno())
    return _read_stream(stream)


def load_capture(path):
    """Open a capture by path using Linux's metadata-only file descriptor."""
    if not sys.platform.startswith("linux"):
        raise ValueError(
            "Use --capture - with an already opened regular file on this platform"
        )
    fd = os.open(path, os.O_PATH | os.O_NOFOLLOW)
    try:
        file_path = _linux_file_path(fd)
        identity = _regular(os.fstat(fd))
        with os.fdopen(os.open(file_path, os.O_RDONLY | os.O_NONBLOCK), "rb") as stream:
            return _read_stream(stream, identity)
    finally:
        os.close(fd)


def survey_report(sample, source, recorded_at):
    """Render one past sample as survey-only data; never create a live frame."""
    if not isinstance(recorded_at, str) or not _UTC_STAMP.fullmatch(recorded_at):
        raise ValueError("Use the selected record's known UTC time (ending in Z)")
    at = datetime.fromisoformat(recorded_at).timestamp()
    low = sample.first_bin_hz - sample.step_hz / 2
    high = low + len(sample.values_db) * sample.step_hz
    return Sweep.from_json(
        {
            "kind": "sweep",
            "backend": sample.backend,
            "source": source,
            "unit": "dB relative",
            "segments": [[low, high, at, list(sample.values_db)]],
        },
        at,
    ).report()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    inspect_mode = modes.add_parser(
        "inspect", help="Print a bin spectrum without inventing a date"
    )
    survey_mode = modes.add_parser(
        "survey", help="Report one recorded spectrum as a non-alerting survey"
    )
    for mode in (inspect_mode, survey_mode):
        mode.add_argument(
            "--capture",
            type=Path,
            required=True,
            help="Linux capture file path or '-' for an already-open regular file on stdin",
        )
        mode.add_argument(
            "--index", type=int, required=True, help="Zero-based record index"
        )
        mode.add_argument(
            "--half",
            choices=("lower", "upper"),
            help="Required for ath9k HT40 only. Select one frequency half, excluding the center three bins",
        )
    survey_mode.add_argument(
        "--recorded-at",
        required=True,
        help="Known UTC observation time of the selected record",
    )
    survey_mode.add_argument("--source", required=True, help="Unique survey source ID")
    add_output_args(survey_mode)
    args = parser.parse_args()
    try:
        raw = (
            read_capture_stream(sys.stdin.buffer)
            if args.capture == Path("-")
            else load_capture(args.capture)
        )
        recording = decode_record(raw, args.index, half=args.half)
        if args.mode == "inspect":
            print(json.dumps(recording.inspect(), allow_nan=False))
            return
        output = make_output(args)
        report = survey_report(recording, args.source, args.recorded_at)
        if not args.stdout:
            Sweep.from_json(report, time.time())
        output(report)
    except (OSError, OverflowError, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
