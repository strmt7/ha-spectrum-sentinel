"""Privacy-preserving summaries of existing OS and HA observation caches."""

import asyncio
import os
import re
import sys
from statistics import median

from . import nl80211

WIFI_AGE_MS = 120_000
BLE_AGE_S = 60
BLE_CHECK_STALE_S = 40
MAX_INTERFACES = nl80211.MAX_INTERFACES
WIFI_BACKENDS = ("iw", "nl80211")
MAX_IW_OUTPUT = 768 * 1024
_IFACE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,14}\Z")
_FREQ = re.compile(r"freq:\s+(\d{1,6})(?:\s+MHz)?")
_SIGNAL = re.compile(r"signal:\s+(-?\d+(?:\.\d+)?)\s+dBm")
_AGE = re.compile(r"last seen:\s+(\d{1,10})\s+ms ago")
_SURVEY_FREQ = re.compile(r"frequency:\s+(\d{1,6})\s+MHz(\s+\[in use\])?")
_SURVEY_NOISE = re.compile(r"noise:\s+(-?\d{1,3})\s+dBm")
_SURVEY_TIME = re.compile(r"channel (active|busy) time:\s+(\d{1,20})\s+ms")


def wifi_channel(frequency: int) -> tuple[str, int | None]:
    if frequency == 2484:
        return "2.4 GHz", 14
    if frequency == 5935:
        return "6 GHz", 2
    for lo, hi, origin, step, band in (
        (2412, 2472, 2407, 5, "2.4 GHz"),
        (4910, 4980, 4000, 5, "4.9 GHz"),
        (5005, 5895, 5000, 5, "5 GHz"),
        (5955, 7115, 5950, 5, "6 GHz"),
        (58320, 69120, 56160, 2160, "60 GHz"),
    ):
        if lo <= frequency <= hi and (frequency - origin) % step == 0:
            return band, (frequency - origin) // step
    return "Other", None


def parse_wifi_cache(text: str) -> list[dict]:
    """Read timestamped BSS entries. Never return SSIDs, BSSIDs or frame contents."""
    return _summarize_channels(_iw_records(text))


def _iw_records(text):
    freq = signal = age = None
    in_bss = False
    for line in (*text.splitlines(), "BSS end"):
        if line.startswith("BSS "):
            if freq is not None and signal is not None and age is not None:
                yield freq, signal, age
            freq = signal = age = None
            in_bss = True
        elif in_bss:
            line = line.strip()
            if match := _FREQ.fullmatch(line):
                freq = int(match[1])
            elif match := _SIGNAL.fullmatch(line):
                signal = float(match[1])
            elif match := _AGE.fullmatch(line):
                age = int(match[1])


def _summarize_channels(records):
    groups: dict[int, list[float]] = {}
    for freq, signal, age in records:
        if (
            100 <= freq <= 100_000
            and -127 <= signal <= 0
            and 0 <= age <= WIFI_AGE_MS
            and (freq in groups or len(groups) < 256)
        ):
            groups.setdefault(freq, []).append(signal)
    rows = []
    for freq, values in sorted(groups.items()):
        band, channel = wifi_channel(freq)
        rows.append(
            {
                "band": band,
                "frequency_mhz": freq,
                "channel": channel,
                "count": len(values),
                "median_dbm": round(median(values), 2),
                "strongest_dbm": max(values),
            }
        )
    return rows


def _wifi_reading(state, interfaces=(), *, backend=None):
    visible = [row for interface in interfaces for row in interface["channels"]]
    return {
        "state": state,
        "backend": backend,
        "interfaces": list(interfaces),
        "count": sum(row["count"] for row in visible) if visible else None,
    }


def _survey(text, previous):
    """Use the operating channel only. Reset deltas after counter or channel changes."""
    frequency = noise = None
    times = {}
    for line in text.splitlines():
        line = line.strip()
        if match := _SURVEY_FREQ.fullmatch(line):
            if frequency is not None:
                break
            if match[2] and 100 <= int(match[1]) <= 100_000:
                frequency = int(match[1])
        elif frequency is not None:
            if (match := _SURVEY_NOISE.fullmatch(line)) and -127 <= int(match[1]) <= 0:
                noise = int(match[1])
            elif match := _SURVEY_TIME.fullmatch(line):
                times[match[1]] = int(match[2])
    return _survey_reading(
        frequency, noise, times.get("active"), times.get("busy"), previous
    )


def _survey_reading(frequency, noise, active_time, busy_time, previous):
    if frequency is None or not 100 <= frequency <= 100_000:
        return [], None
    if noise is not None and not -127 <= noise <= 0:
        noise = None
    point = (
        (frequency, active_time, busy_time)
        if active_time is not None and busy_time is not None
        else None
    )
    if point is None and noise is None:
        return [], None
    percent = None
    if point is not None and previous is not None and previous[0] == frequency:
        active, busy = point[1] - previous[1], point[2] - previous[2]
        if active > 0 and 0 <= busy <= active:
            percent = round(100 * busy / active, 1)
    return [
        {"frequency_mhz": frequency, "noise_dbm": noise, "busy_pct": percent}
    ], point


def _interface_reading(interfaces, backend):
    states = {item["state"] for item in interfaces}
    state = next(
        (s for s in ("fresh", "waiting", "unavailable") if s in states), "no_interface"
    )
    return _wifi_reading(state, interfaces, backend=backend)


async def _read_native_cache(previous):
    old = dict(previous)
    previous.clear()
    try:
        snapshots = await asyncio.to_thread(nl80211.read_snapshot)
    except OSError:
        return _wifi_reading("unavailable", backend="nl80211")
    interfaces = []
    for snap in snapshots:
        name = f"radio-{snap.index}"
        channels = _summarize_channels(snap.records or ())
        state = (
            "unavailable"
            if snap.records is None
            else "fresh"
            if channels
            else "waiting"
        )
        survey, counts = (
            _survey_reading(*snap.survey, old.get(snap.index))
            if snap.survey
            else ([], None)
        )
        if counts is not None:
            previous[snap.index] = counts
        interfaces.append(
            {"name": name, "state": state, "channels": channels, "survey": survey}
        )
    return _interface_reading(interfaces, "nl80211")


async def read_wifi_cache(run, previous=None):
    """Read the cache and any channel survey counters without starting a scan."""
    previous = {} if previous is None else previous
    if sys.platform != "linux" and run is run_iw:
        return _wifi_reading("unsupported")
    try:
        text = await run("dev")
    except FileNotFoundError:
        if run is run_iw:
            return await _read_native_cache(previous)
        previous.clear()
        return _wifi_reading("no_iw")
    except (OSError, TimeoutError):
        previous.clear()
        return _wifi_reading("unavailable", backend="iw")
    names = list(
        dict.fromkeys(
            line.split()[1]
            for line in text.splitlines()
            if line.strip().startswith("Interface ")
            and len(line.split()) == 2
            and _IFACE.fullmatch(line.split()[1])
        )
    )[:MAX_INTERFACES]
    if not names:
        previous.clear()
        return _wifi_reading("no_interface", backend="iw")
    old = dict(previous)
    previous.clear()

    async def read_interface(name):
        try:
            dump = await run("dev", name, "scan", "dump")
            channels = await asyncio.to_thread(parse_wifi_cache, dump)
        except (OSError, TimeoutError):
            channels, state = [], "unavailable"
        else:
            state = "fresh" if channels else "waiting"
        try:
            survey, point = _survey(
                await run("dev", name, "survey", "dump"), old.get(name)
            )
        except (OSError, TimeoutError):
            survey, point = [], None
        if point is not None:
            previous[name] = point
        return {"name": name, "state": state, "channels": channels, "survey": survey}

    interfaces = await asyncio.gather(*(read_interface(name) for name in names))
    return _interface_reading(interfaces, "iw")


async def run_iw(*args):
    """Run a small, time- and size-bounded read-only iw command without a shell."""
    if args != ("dev",) and not (
        len(args) == 4
        and args[0] == "dev"
        and _IFACE.fullmatch(args[1])
        and args[2:] in (("scan", "dump"), ("survey", "dump"))
    ):
        raise ValueError("Not an allowed cache command")
    proc = await asyncio.create_subprocess_exec(
        "iw",
        *args,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        env={**os.environ, "LC_ALL": "C"},
    )
    try:
        buf = bytearray()
        async with asyncio.timeout(2):
            while chunk := await proc.stdout.read(16 * 1024):
                buf.extend(chunk)
                if len(buf) > MAX_IW_OUTPUT:
                    raise OSError("Oversized iw output")
            if await proc.wait() != 0:
                raise OSError("Could not read the Wi-Fi cache")
        return buf.decode("utf-8", errors="replace")
    finally:
        if proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            # Drain the pipe before waiting, including on limit or cancellation.
            await proc.communicate()


def bluetooth_summary(infos, scanners, now):
    """Summarize fresh HA discovery records, without returning names or addresses."""
    values = [
        info.rssi
        for info in infos
        if 0 <= now - info.time <= BLE_AGE_S and -127 <= info.rssi <= 20
    ]
    if not scanners:
        return {
            "state": "no_scanner",
            "count": None,
            "scanners": 0,
            "median_dbm": None,
            "strongest_dbm": None,
        }
    return {
        "state": "fresh" if values else "waiting",
        "count": len(values),
        "scanners": scanners,
        "median_dbm": round(median(values), 2) if values else None,
        "strongest_dbm": max(values, default=None),
    }


class BluetoothCache:
    """Keep the passive check result only while existing polls renew it."""

    def __init__(self, *, enabled):
        self._enabled = enabled
        self.clear()

    def clear(self):
        self._checked: float | None = None
        self._report = {
            "state": "not_setup" if self._enabled else "disabled",
            "count": None,
            "scanners": None,
        }

    def record(self, infos, *, scanners, at, steady):
        if not self._enabled:
            return
        self._report = {**bluetooth_summary(infos, scanners, steady), "measured_at": at}
        self._checked = steady

    def snapshot(self, steady):
        if self._checked is not None and steady - self._checked >= BLE_CHECK_STALE_S:
            return {
                "state": "stale",
                "count": None,
                "scanners": None,
                "measured_at": self._report["measured_at"],
            }
        return self._report
