"""Relay existing Linux Wi-Fi cache observations; never trigger a scan."""

import argparse
import asyncio
import sys
import time

from custom_components.spectrum_observatory.measurements import SOURCE_ID
from custom_components.spectrum_observatory.observations import read_wifi_cache, run_iw

from .upload import add_output_args, make_output


async def collect(args, output):
    previous = {}
    while True:
        start = time.monotonic()
        data = await read_wifi_cache(run_iw, previous)
        frame = {
            "kind": "wifi_cache",
            "source": args.source,
            "measured_at": time.time(),
            **data,
        }
        try:
            await asyncio.to_thread(output, frame)
        except OSError as err:
            print(f"Wi-Fi report not delivered: {err}", file=sys.stderr)
            if args.once:
                return 1
        else:
            if args.once:
                return 0
        await asyncio.sleep(max(0, args.interval - (time.monotonic() - start)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, help="Unique collector name")
    parser.add_argument(
        "--interval", type=float, default=15, help="Seconds between cache reads (10–30)"
    )
    parser.add_argument("--once", action="store_true")
    add_output_args(parser)
    args = parser.parse_args()
    if not SOURCE_ID.fullmatch(args.source) or not 10 <= args.interval <= 30:
        parser.error("Invalid source or interval")
    try:
        output = make_output(args)
    except ValueError as err:
        parser.error(str(err))
    try:
        return asyncio.run(collect(args, output))
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
