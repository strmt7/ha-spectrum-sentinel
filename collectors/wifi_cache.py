"""Relay existing Linux Wi-Fi cache observations; never trigger a scan."""

import argparse
import asyncio
import sys
import time

from custom_components.spectrum_observatory import observation_clock
from custom_components.spectrum_observatory.measurements import SOURCE_ID
from custom_components.spectrum_observatory.nl80211 import InterfaceRotation
from custom_components.spectrum_observatory.observations import (
    WIFI_STALE_S,
    cache_contributors,
    read_wifi_cache,
    run_iw,
)
from custom_components.spectrum_observatory.wifi_link import (
    LINK_REFRESH_S,
    STATION_EXTENSIONS,
    WifiLinks,
)

from .upload import add_output_args, make_output


async def _wait_until(deadline):
    # An event loop may wake a timer a clock tick early.
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        await asyncio.sleep(remaining)


def _station_frame(report):
    """Keep the original station schema readable by older receivers."""
    rows = []
    frame = {"station": {"state": report["state"], "links": rows}}
    for link in report["links"]:
        row = dict(link)
        for name in STATION_EXTENSIONS:
            if name in row:
                frame.setdefault("station_" + name, {})[row["id"]] = row.pop(name)
        if row["state"] == "reported" and not any(
            value is not None
            for key, value in row.items()
            if key not in ("id", "state", "interval_reason")
        ):
            row = {"id": row["id"], "state": "no_metrics"}
        rows.append(row)
    if "interface_total" in report:
        frame["station_interface_total"] = report["interface_total"]
    return frame


def _smaller_frames(frame):
    """Keep complete readings when a large cache and station data share a POST."""
    # Receivers derive both labels from frequency_mhz. Leave stdout unchanged.
    interfaces = []
    for interface in frame["interfaces"]:
        channels = []
        for channel in interface["channels"]:
            row = dict(channel)
            row.pop("band", None)
            row.pop("channel", None)
            # A relative-only result already implies absent dBm readings.
            if "relative_signal" in row:
                for key in ("median_dbm", "strongest_dbm"):
                    if row.get(key) is None:
                        row.pop(key, None)
            channels.append(row)
        interfaces.append({**interface, "channels": channels})
    compact = {**frame, "interfaces": interfaces}
    yield compact
    if "station_tid_stats" in compact:
        # Never send an arbitrary subset of links or traffic IDs.
        print(
            "Wi-Fi report exceeds 128 KiB, omitting all traffic ID counts",
            file=sys.stderr,
        )
        yield {k: v for k, v in compact.items() if k != "station_tid_stats"}


async def collect(args, output):
    previous = {}
    rotation = InterfaceRotation()
    station = WifiLinks() if args.station_links else None
    previous_epoch = None
    contributors = None
    since = None
    valid_until = 0
    while True:
        epoch = observation_clock.suspend_epoch()
        if previous_epoch != epoch:
            previous.clear()
            rotation.interrupt()
            previous_epoch = epoch
            contributors = None
        start = time.monotonic()
        deadline = start + WIFI_STALE_S
        measured_at = time.time()
        extra = {}
        if station is not None:
            # Never stamp an earlier, rate-limited check with a new frame time.
            report = await station.async_refresh(deadline=deadline)
            if report is not None:
                extra.update(_station_frame(report))
        data = None
        local_ids = {}
        if epoch == observation_clock.suspend_epoch():
            data = await read_wifi_cache(
                run_iw,
                previous,
                deadline=deadline,
                rotation=rotation,
                local_ids=local_ids,
            )
        if (
            data is None
            or time.monotonic() >= deadline
            or epoch != observation_clock.suspend_epoch()
        ):
            # The station and cache share one frame timestamp and deadline.
            previous.clear()
            rotation.interrupt()
            if station is not None:
                station.expire()
            data = {"state": "unavailable", "interfaces": []}
            extra.clear()
        # Repeat the start time so losing the first frame cannot hide a swap.
        # Neither the comparison keys nor a persistent device ID leave this host.
        current = cache_contributors(data, local_ids)
        if current is not None and not args.once:
            if (
                since is None
                or current != contributors
                or start >= valid_until
                or measured_at < since
            ):
                since = measured_at
            extra["cache_since"] = since
        contributors = current
        valid_until = deadline
        frame = {
            "kind": "wifi_cache",
            "source": args.source,
            "measured_at": measured_at,
            **extra,
            **data,
        }
        try:
            await asyncio.to_thread(output, frame)
        except OSError as err:
            # The next delivered interval must not start at an unconfirmed frame.
            contributors = None
            previous.clear()
            rotation.interrupt()
            if station is not None:
                station.discard_baseline()
            print(f"Wi-Fi report not delivered: {err}", file=sys.stderr)
            if args.once:
                return 1
        else:
            if args.once:
                return 0
        deadline = start + args.interval
        if station is not None and station.next_due is not None:
            deadline = max(deadline, station.next_due)
        await _wait_until(deadline)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, help="Unique collector name")
    parser.add_argument(
        "--interval", type=float, help="Seconds between cache reads (10-30, default 15)"
    )
    parser.add_argument(
        "--station-links",
        action="store_true",
        help="Include managed Linux link diagnostics (20-30 seconds, default 20)",
    )
    parser.add_argument("--once", action="store_true")
    add_output_args(parser)
    args = parser.parse_args()
    if args.interval is None:
        args.interval = LINK_REFRESH_S if args.station_links else 15
    if args.station_links and args.interval < LINK_REFRESH_S:
        parser.error("Station links require an interval of at least 20 seconds")
    if not SOURCE_ID.fullmatch(args.source) or not 10 <= args.interval <= 30:
        parser.error("Invalid source or interval")
    try:
        output = make_output(args, smaller_frames=_smaller_frames)
    except ValueError as err:
        parser.error(str(err))
    try:
        return asyncio.run(collect(args, output))
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
