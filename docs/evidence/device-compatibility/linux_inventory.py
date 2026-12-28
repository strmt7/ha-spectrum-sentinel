"""Reproduce the wireless source inventory from a verified Linux release archive."""

import argparse
import hashlib
import re
import sys
import tarfile
from collections import defaultdict
from pathlib import Path

CALLBACK = re.compile(
    rb"(?m)^[ \t]*\.(get_survey|dump_survey|get_antenna|get_station|sta_statistics)"
    rb"\s*=\s*([a-zA-Z_]\w*)\s*,"
)


def inventory(archive, expected, *, summary=None):
    """Count literal callback registrations without extracting or executing files."""
    rows = defaultdict(lambda: defaultdict(set))
    vendors = set()
    files = traffic_files = 0
    with archive.open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != expected:
            raise ValueError("Kernel archive digest mismatch")
        source.seek(0)
        # Skip the TarInfo cache for the rest of the Linux source tree.
        with tarfile.open(fileobj=source, mode="r|*", stream=True) as tree:
            for member in tree:
                if not member.isfile():
                    continue
                match = re.fullmatch(
                    r"linux-[^/]+/drivers/net/wireless/([\w-]+)/(.+)", member.name
                )
                if not match:
                    continue
                family, filename = match.groups()
                if filename != "Kconfig" and not filename.endswith((".c", ".h")):
                    continue
                with tree.extractfile(member) as stream:
                    content = stream.read()
                if filename == "Kconfig":
                    if re.search(rb"(?m)^config WLAN_VENDOR_\w+", content):
                        vendors.add(family)
                    continue
                files += 1
                if re.search(rb"\bpertid\b|NL80211_TID_STATS_", content):
                    traffic_files += 1
                for field, function in CALLBACK.findall(content):
                    if function != b"NULL":
                        rows[family][field.decode()].add(function)
    if not vendors:
        raise ValueError("No wireless vendor declarations found")
    if summary is not None:
        print(
            f"Wireless C files and headers: {files}. "
            f"Files mentioning pertid or NL80211_TID_STATS_: {traffic_files}.",
            file=summary,
        )
    return {family: rows[family] for family in sorted(vendors)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("sha256")
    args = parser.parse_args()
    rows = inventory(args.archive, args.sha256, summary=sys.stderr)
    print(
        "| Linux directory | get_survey | dump_survey | get_antenna | get_station | sta_statistics |"
    )
    print("| --- | ---: | ---: | ---: | ---: | ---: |")
    for family, callbacks in rows.items():
        counts = [
            len(callbacks[k])
            for k in (
                "get_survey",
                "dump_survey",
                "get_antenna",
                "get_station",
                "sta_statistics",
            )
        ]
        print("|", family, "|", " | ".join(map(str, counts)), "|")


if __name__ == "__main__":
    main()
