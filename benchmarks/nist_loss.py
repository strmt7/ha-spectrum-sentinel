"""Evaluate packet-loss forecasting with the public NIST conducted coexistence study."""

import argparse
import hashlib
import importlib.util
import io
import json
from pathlib import Path
from typing import BinaryIO
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zipfile import BadZipFile, ZipFile

from .link_loss import Observation, evaluate

ARCHIVE_URL = "https://data.nist.gov/od/ds/ark:/88434/mds2-2789/LTE_WiFi_data.zip"
RANGE_URL = (
    "https://nist-oar-cache.s3.amazonaws.com/prd/gen0/mds2-2789/LTE_WiFi_data.zip"
)
ARCHIVE_BYTES = 1_188_877_341
WIRE_LIMIT = 512 * 1024
REQUEST_LIMIT = 40
HOLDOUT = "lte-wifi"
_WORKBOOKS = (
    (
        "lte-pair",
        "lte-pair-first",
        "B- two LTE Links/LTE1_DL_data_under_LTE2_interference.xlsx",
        17_937,
        "5e420bb9c9d4b2097291fa76b92259224f2c3c777f92a6feeb22af1f76be7a70",
    ),
    (
        "lte-pair",
        "lte-pair-second",
        "B- two LTE Links/LTE2_DL_data_under_LTE1_interference.xlsx",
        18_069,
        "439483984c12ad1c735958ee70b838c36242f31b96efb76ecdd2cfcfd1b307c4",
    ),
    (
        HOLDOUT,
        "cross-tech-lte",
        "C- one LTE and one Wi-Fi link/LTE_DL_data_under_WiFi_Interference.xlsx",
        18_249,
        "db7aa4dc8df8a5f11cb6fa3c68309d44dc99163e3562634865f0dfa327b048b1",
    ),
    (
        HOLDOUT,
        "cross-tech-wifi",
        "C- one LTE and one Wi-Fi link/WiFi_DL_data_under_LTE_interference.xlsx",
        17_950,
        "fd96dc4a42412fff8f89844d3313918df4cd179f670159bbdab00680a83a7750",
    ),
)


class _NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Refuse before the standard handler drains the redirect body.
        fp.close()
        raise OSError("NIST archive redirect refused")


def _open_range(request: Request, *, timeout: int):
    return build_opener(_NoRedirects()).open(request, timeout=timeout)


class _BoundedFile(io.RawIOBase):
    """Limit ZIP directory and member reads for both transport types."""

    def __init__(self, size: int):
        super().__init__()
        self.size = size
        self.offset = 0
        self.transferred = 0
        self.reads = 0

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self.offset

    def seek(self, offset: int, whence: int = 0) -> int:
        if self.closed:
            raise ValueError("Reader is closed")
        if whence not in (0, 1, 2):
            raise ValueError("Invalid seek origin")
        result = (0, self.offset, self.size)[whence] + offset
        if result < 0:
            raise OSError("Invalid archive offset")
        self.offset = result
        return result

    def read(self, size: int = -1) -> bytes:
        if self.closed:
            raise ValueError("Reader is closed")
        available = self.size - self.offset
        length = available if size < 0 else min(size, available)
        if length <= 0:
            return b""
        if self.transferred + length + 1 > WIRE_LIMIT or self.reads >= REQUEST_LIMIT:
            raise OSError("NIST archive read budget exceeded")
        self.reads += 1
        data = self._read_slice(self.offset, length)
        self.transferred += len(data)
        if len(data) != length:
            raise OSError("NIST archive read had the wrong length")
        self.offset += length
        return data

    def _read_slice(self, start: int, length: int) -> bytes:
        raise NotImplementedError


class LocalFile(_BoundedFile):
    def __init__(self, stream: BinaryIO, size: int):
        super().__init__(size)
        self.stream = stream

    def _read_slice(self, start: int, length: int) -> bytes:
        self.stream.seek(start)
        return self.stream.read(length)


class RangeFile(_BoundedFile):
    """Exact HTTPS ranges from the verified public storage endpoint."""

    def __init__(self, url: str, size: int):
        super().__init__(size)
        self.url = url

    def _read_slice(self, start: int, length: int) -> bytes:
        bounds = f"{start}-{start + length - 1}"
        req = Request(
            self.url,
            headers={
                "Range": f"bytes={bounds}",
                "Accept-Encoding": "identity",
                "User-Agent": "Spectrum Sentinel offline benchmark",
            },
        )
        with _open_range(req, timeout=15) as reply:
            if (
                reply.status != 206
                or reply.headers.get("Content-Range") != f"bytes {bounds}/{self.size}"
                or reply.headers.get("Content-Encoding", "identity") != "identity"
            ):
                raise OSError("NIST server did not return the requested range")
            return reply.read(length + 1)


def _load(archive: ZipFile) -> tuple[list[Observation], list[dict]]:
    from openpyxl import load_workbook

    samples = []
    provenance = []
    for scenario, run, path, size, digest in _WORKBOOKS:
        info = archive.getinfo(path)
        if info.file_size != size or info.compress_size > WIRE_LIMIT:
            raise ValueError(f"NIST workbook size mismatch: {run}")
        with archive.open(info) as stream:
            workbook = stream.read(size + 1)
        if len(workbook) != size or hashlib.sha256(workbook).hexdigest() != digest:
            raise ValueError(f"NIST workbook fingerprint mismatch: {run}")
        book = load_workbook(
            io.BytesIO(workbook), read_only=True, data_only=True, keep_links=False
        )
        try:
            sheet = book.active
            if sheet is None:
                raise ValueError(f"Missing NIST sheet: {run}")
            rows = sheet.iter_rows(values_only=True)
            header = next(rows, ())
            if (
                len(header) != 4
                or header[0] != "Time (seconds)"
                or header[2] != "iperf packet loss rate (%)"
            ):
                raise ValueError(f"Unexpected NIST loss columns: {run}")
            start = len(samples)
            for line in rows:
                if all(value is None for value in line):
                    continue
                samples.append(Observation(scenario, run, line[0], line[2]))
            if len(samples) - start != 330:
                raise ValueError(f"Unexpected NIST loss row count: {run}")
        finally:
            book.close()
        provenance.append({"topology": scenario, "run": run, "sha256": digest})
    return samples, provenance


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--archive",
        type=Path,
        help="Use an existing copy of the exact NIST ZIP instead of bounded range requests",
    )
    parser.add_argument(
        "--compact",
        action="store_true",
        help="Also fit offline logistic and decision stump controls",
    )
    parser.add_argument(
        "--lead-control",
        action="store_true",
        help="Compare five-second and zero-gap histories on identical future targets",
    )
    args = parser.parse_args(argv)
    try:
        # Check the optional extra before making any network request.
        if importlib.util.find_spec("openpyxl") is None:
            raise ValueError(
                "Install the optional requirements-benchmark.txt packages in an isolated environment"
            )
        if args.archive is not None:
            if (
                not args.archive.is_file()
                or args.archive.stat().st_size != ARCHIVE_BYTES
            ):
                raise ValueError("Expected a regular copy of the exact NIST archive")
            with (
                args.archive.open("rb") as stream,
                LocalFile(stream, ARCHIVE_BYTES) as local,
                ZipFile(local) as archive,
            ):
                rows, sources = _load(archive)
            transferred = 0
        else:
            with (
                RangeFile(RANGE_URL, ARCHIVE_BYTES) as remote,
                ZipFile(remote) as archive,
            ):
                rows, sources = _load(archive)
                transferred = remote.transferred
        report = evaluate(rows, holdout=HOLDOUT)
        if args.compact:
            from .compact_loss import compare

            report["compact"] = compare(rows, holdout=HOLDOUT)
        if args.lead_control:
            from .compact_loss import compare_leads

            report["lead_control"] = compare_leads(rows, holdout=HOLDOUT)
        report["dataset"] = {
            "doi": "10.18434/mds2-2789",
            "archive": ARCHIVE_URL,
            "captures": "conducted laboratory measurements; only loss workbook columns used",
            "archive_range_bytes": transferred,
            "workbooks": sources,
        }
    except (OSError, BadZipFile, ValueError, KeyError) as err:
        parser.error(str(err))
    print(json.dumps(report, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
