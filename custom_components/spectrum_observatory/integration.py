"""Home Assistant lifecycle, authenticated transport and sidebar registration."""

import asyncio
import logging
import time
from collections import deque
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import timedelta
from hashlib import file_digest
from importlib import import_module
from pathlib import Path
from uuid import uuid4

from homeassistant.components import frontend, panel_custom
from homeassistant.components.http import StaticPathConfig
from homeassistant.const import Platform
from homeassistant.core import callback
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers.event import async_track_time_interval

from .config_flow import BLE, DIGEST, HA_SIGNAL, MESH, NAME, WIFI, preferences
from .ha_signal_source import ManagedSignalSource
from .measurements import DOMAIN
from .mesh_observations import MeshCache
from .observations import BluetoothCache, read_wifi_cache, run_iw
from .power import PowerFeed, PowerRise
from .radio_telemetry import RadioTelemetry
from .receiver_health import EXPECTED_RECEIVERS, ReceiverWatch
from .receiver_paths import describe_paths
from .remote_wifi import RemoteWifiFeed
from .sweeps import SweepFeed
from .transport import async_register_routes
from .wifi_hardware import WifiHardware
from .wifi_link import WifiLinks

PANEL = "spectrum-observatory"
ASSET = f"/{DOMAIN}/panel.js"
PANEL_MODULE_URL = f"{DOMAIN}_panel_module_url"
PLATFORMS = [Platform.SENSOR, Platform.BINARY_SENSOR]
TELEMETRY_REQUESTS_PER_SECOND = 8
RECENT_RISES = 24
_BLE_READ_ERRORS = (
    AttributeError,
    KeyError,
    OSError,
    RuntimeError,
    TypeError,
    ValueError,
)
_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class _RecordedRise:
    evidence_id: str
    detection: PowerRise
    received_at: float
    receiver_coverage: str

    def event_data(self) -> dict:
        return {
            **self.detection.event_data(),
            "received_at": self.received_at,
            "receiver_coverage": self.receiver_coverage,
        }


class Runtime:
    def __init__(self, hass, entry):
        self.hass = hass
        self.entry = entry
        self.options = preferences(entry)
        self.ready = False
        expected = self.options.get(EXPECTED_RECEIVERS, ())
        self.power = PowerFeed(expected=expected)
        self.watch = ReceiverWatch(expected, started=time.monotonic())
        self.receiver_timer = None
        self.sweeps = SweepFeed()
        self.remote_wifi = RemoteWifiFeed()
        self.radio_telemetry = RadioTelemetry()
        self.managed_signals = (
            ManagedSignalSource(hass) if self.options.get(HA_SIGNAL, True) else None
        )
        self.mesh = MeshCache(hass) if self.options.get(MESH, True) else None
        self.wifi = None
        self.wifi_checked: float | None = None
        self.wifi_hardware = WifiHardware() if self.options.get(WIFI) else None
        self.wifi_link = WifiLinks() if self.options.get(WIFI) else None
        self.survey_counters = {}
        self.ble = BluetoothCache(enabled=bool(self.options.get(BLE)))
        self.trends = deque(maxlen=120)
        self.recent_rises: deque[_RecordedRise] = deque(maxlen=RECENT_RISES)
        self.listeners = set()
        self.requests = deque(maxlen=32)
        self.telemetry_requests = deque(maxlen=TELEMETRY_REQUESTS_PER_SECOND)
        self.refresh_task = None
        self.wifi_hardware_task = None
        self.wifi_link_task = None
        self.bluetooth = None

    @property
    def digest(self):
        # Core replaces the immutable options mapping before the reload listener
        # runs. Don't accept reports against a previous configuration epoch.
        if preferences(self.entry) is not self.options:
            return ""
        return self.options.get(DIGEST, "")

    @callback
    def async_listen(self, listener):
        self.listeners.add(listener)
        return lambda: self.listeners.discard(listener)

    @callback
    def async_publish(self):
        if not self.ready:
            return
        for listener in tuple(self.listeners):
            try:
                listener()
            except Exception:
                _LOGGER.exception("A Spectrum Observatory entity failed to update")

    @callback
    def async_record_power_rise(self, evidence: PowerRise, received_at: float) -> dict:
        record = _RecordedRise(
            uuid4().hex, evidence, received_at, self.receiver_health()["state"]
        )
        self.recent_rises.appendleft(record)
        return record.event_data()

    def _rise_context(self, event, now, steady):
        return self.radio_telemetry.matching_rise(
            event["measured_at"], event["frequency_hz"], now=now, steady=steady
        )

    def _rise_summary(self, record, now, steady):
        event = record.event_data()
        return {
            **event,
            "evidence_id": record.evidence_id,
            "radio_context": self._rise_context(event, now, steady),
        }

    def export_rise(self, evidence_id: str) -> dict | None:
        record = next(
            (row for row in self.recent_rises if row.evidence_id == evidence_id), None
        )
        if record is None:
            return None
        now = time.time()
        steady = time.monotonic()
        event = record.event_data()
        return {
            "kind": "rf_rise_evidence",
            "version": 1,
            "evidence_id": record.evidence_id,
            "exported_at": now,
            "rise": event,
            "spectrum": record.detection.spectrum_data(),
            "context_basis": "reported_timestamp_and_bin_center",
            "radio_context": self._rise_context(event, now, steady),
        }

    def receiver_health(self, steady=None):
        now = time.monotonic() if steady is None else steady
        return self.watch.snapshot(self.power, now, enabled=bool(self.digest))

    @callback
    def async_cancel_receiver_timer(self):
        if self.receiver_timer is not None:
            self.receiver_timer.cancel()
            self.receiver_timer = None

    @callback
    def async_schedule_receiver_timer(self):
        self.async_cancel_receiver_timer()
        if not self.ready:
            return
        now = time.monotonic()
        deadlines = (
            self.power.next_expiry(now),
            self.watch.deadline(self.power, now, enabled=bool(self.digest)),
        )
        deadline = min(
            (value for value in deadlines if value is not None), default=None
        )
        if deadline is not None:
            delay = max(0.001, deadline - time.monotonic())
            self.receiver_timer = self.hass.loop.call_later(
                delay, self._async_receiver_expired
            )

    @callback
    def _async_receiver_expired(self):
        self.receiver_timer = None
        self.async_publish()
        self.async_schedule_receiver_timer()

    @callback
    def async_tick(self, _=None):
        if not self.ready or preferences(self.entry) is not self.options:
            return
        if self.refresh_task is None or self.refresh_task.done():
            self.refresh_task = self.entry.async_create_background_task(
                self.hass, self.async_refresh(), f"{DOMAIN} refresh"
            )
        # A pending driver inventory must not occupy the observation slot.
        if self.wifi_hardware is not None and (
            self.wifi_hardware_task is None or self.wifi_hardware_task.done()
        ):
            self.wifi_hardware_task = self.entry.async_create_background_task(
                self.hass,
                self.wifi_hardware.async_refresh(),
                f"{DOMAIN} Wi-Fi driver inventory",
            )
        if self.wifi_link is not None and (
            self.wifi_link_task is None or self.wifi_link_task.done()
        ):
            self.wifi_link_task = self.entry.async_create_background_task(
                self.hass,
                self.wifi_link.async_refresh(),
                f"{DOMAIN} Wi-Fi link counters",
            )
        if self.mesh is not None:
            self.mesh.refresh(at=time.time(), steady=time.monotonic())
        self.async_publish()
        self.async_schedule_receiver_timer()
        if self.managed_signals is not None:
            self.managed_signals.async_tick()

    async def async_refresh(self):
        if not self.ready:
            return
        if self.options.get(BLE) and "bluetooth" in self.hass.config.components:
            if self.bluetooth is None:
                self.bluetooth = await self.hass.async_add_executor_job(
                    import_module, "homeassistant.components.bluetooth"
                )
                if not self.ready:
                    return
            self._read_bluetooth_cache()
        elif self.options.get(BLE):
            self.ble.clear()
        if self.wifi_hardware is not None:
            cache = await read_wifi_cache(run_iw, self.survey_counters)
            if not self.ready:
                return
            self.wifi = {
                "id": "Home Assistant",
                **cache,
                "measured_at": time.time(),
            }
            self.wifi_checked = time.monotonic()
        now = time.time()
        self.trends.append(
            {
                "at": now,
                "wifi": self.wifi_count(time.monotonic()),
                "ble": self.ble.snapshot(time.monotonic())["count"],
            }
        )
        self.async_publish()

    @callback
    def _read_bluetooth_cache(self):
        try:
            infos = self.bluetooth.async_discovered_service_info(
                self.hass, connectable=False
            )
            count = self.bluetooth.async_scanner_count(self.hass, connectable=False)
            if type(count) is not int or count < 0:
                raise ValueError("Invalid Bluetooth scanner count")
            inventory = scanner_state = None
            list_scanners = getattr(self.bluetooth, "async_current_scanners", None)
            if count and callable(list_scanners):
                try:
                    inventory = list_scanners(self.hass)
                except _BLE_READ_ERRORS:
                    scanner_state = "unavailable"
            self.ble.record(
                infos,
                scanners=count,
                at=time.time(),
                steady=time.monotonic(),
                scanner_inventory=inventory,
                scanner_state=scanner_state,
            )
        except _BLE_READ_ERRORS:
            # The cache may disappear during startup or removal. Keep Wi-Fi
            # and RF monitoring independent of a successful Bluetooth check.
            self.ble.unavailable(time.time(), time.monotonic())

    def _local_wifi(self, steady):
        if (
            self.wifi is not None
            and self.wifi_checked is not None
            and steady - self.wifi_checked > 40
        ):
            return {**self.wifi, "state": "stale", "interfaces": [], "count": None}
        return self.wifi

    def wifi_count(self, steady):
        rows = (self._local_wifi(steady), *self.remote_wifi.summary(steady))
        counts = [
            row["count"] for row in rows if row is not None and row["count"] is not None
        ]
        return sum(counts) if counts else None

    def snapshot(self, source=None, sweep_source=None):
        now = time.time()
        steady = time.monotonic()
        sources = self.power.summary(steady)
        if source is None:
            source = next(
                (
                    row["id"]
                    for state in ("elevated", "candidate", "observing", "learning")
                    for row in sources
                    if row["state"] == state
                ),
                None,
            )
        local_wifi = self._local_wifi(steady)
        relays = self.remote_wifi.summary(steady)
        data = {
            "at": now,
            "alarm": self.power.alarm(steady),
            "feed_enabled": bool(self.digest),
            "power_sources": sources,
            "power": self.power.detail(source, steady),
            "receiver_health": self.receiver_health(steady),
            "recent_rises": [
                self._rise_summary(record, now, steady) for record in self.recent_rises
            ],
            "sweep_sources": self.sweeps.summary(steady),
            "sweep": self.sweeps.detail(sweep_source, steady),
            "wifi_sources": ([local_wifi] if local_wifi is not None else []) + relays,
            "wifi_hardware": self.wifi_hardware.snapshot(steady)
            if self.wifi_hardware is not None
            else None,
            "wifi_link": self.wifi_link.snapshot(steady)
            if self.wifi_link is not None
            else None,
            "radio_sources": self.radio_telemetry.summary(steady),
            "ble": self.ble.snapshot(steady),
            "ble_signal_history": self.ble.signal_history(steady),
            "trends": list(self.trends),
        }
        data["receiver_paths"] = describe_paths(
            data,
            local_wifi=local_wifi,
            wifi_relays=relays,
            wifi_enabled=self.wifi_hardware is not None,
            ble_scanners=self.ble.scanner_paths(steady),
            mesh=self.mesh.rows(steady)
            if self.mesh is not None
            else ({"family": "mesh", "state": "disabled"},),
            ha_signals=(
                (self.managed_signals.summary(steady) or ({"state": "waiting"},))
                if self.managed_signals is not None
                else ({"state": "disabled"},)
            ),
        )
        return data

    def admit(self, *, telemetry=False):
        requests = self.telemetry_requests if telemetry else self.requests
        now = time.monotonic()
        if len(requests) == requests.maxlen and now - requests[0] < 1:
            return False
        requests.append(now)
        return True


def _asset_digest(path):
    with path.open("rb") as asset:
        return file_digest(asset, "sha256").hexdigest()


async def async_register(hass):
    panel_file = Path(__file__).with_name("panel.js")
    digest = await hass.async_add_executor_job(_asset_digest, panel_file)
    await hass.http.async_register_static_paths(
        [StaticPathConfig(ASSET, str(panel_file), cache_headers=False)]
    )
    async_register_routes(hass)
    hass.data[PANEL_MODULE_URL] = f"{ASSET}?sha256={digest}"


async def _reload(hass, entry):
    await hass.config_entries.async_reload(entry.entry_id)


async def async_add_entry(hass, entry):
    if DOMAIN in hass.data:
        return False
    runtime = Runtime(hass, entry)
    hass.data[DOMAIN] = entry.runtime_data = runtime
    resources = ExitStack()
    registered = False
    try:
        await panel_custom.async_register_panel(
            hass,
            PANEL,
            "spectrum-observatory-panel",
            sidebar_title=NAME,
            sidebar_icon="mdi:chart-bell-curve-cumulative",
            module_url=hass.data[PANEL_MODULE_URL],
            require_admin=True,
            embed_iframe=False,
        )
        registered = True
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
        if preferences(entry) is not runtime.options:
            raise ConfigEntryNotReady(
                "Spectrum Observatory options changed during setup"
            )
        if runtime.managed_signals is not None:
            resources.callback(runtime.managed_signals.async_stop)
            runtime.managed_signals.async_start()
        resources.callback(runtime.ble.clear)
        resources.callback(entry.add_update_listener(_reload))
        resources.callback(runtime.async_cancel_receiver_timer)
        resources.callback(
            async_track_time_interval(hass, runtime.async_tick, timedelta(seconds=10))
        )
        runtime.ready = True
        runtime.async_tick()
    except (Exception, asyncio.CancelledError):
        runtime.ready = False
        for task in (
            runtime.refresh_task,
            runtime.wifi_hardware_task,
            runtime.wifi_link_task,
        ):
            if task is not None:
                task.cancel()
        try:
            resources.close()
        except Exception:
            _LOGGER.exception(
                "Could not remove an observation subscription after setup failure"
            )
        try:
            if registered and not await hass.config_entries.async_unload_platforms(
                entry, PLATFORMS
            ):
                _LOGGER.error(
                    "Could not unload every Spectrum Observatory platform after setup failure"
                )
        except Exception:
            _LOGGER.exception("Could not roll back Spectrum Observatory platforms")
        finally:
            if hass.data.get(DOMAIN) is runtime:
                hass.data.pop(DOMAIN)
                if registered:
                    frontend.async_remove_panel(hass, PANEL)
            if getattr(entry, "runtime_data", None) is runtime:
                del entry.runtime_data
        raise
    entry.async_on_unload(resources.pop_all().close)
    return True


async def async_remove_entry(hass, entry):
    runtime = entry.runtime_data
    was_ready = runtime.ready
    runtime.ready = False
    runtime.async_cancel_receiver_timer()
    unloaded = False
    try:
        unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    finally:
        if not unloaded and hass.data.get(DOMAIN) is runtime:
            runtime.ready = was_ready
            runtime.async_schedule_receiver_timer()
            runtime.async_publish()
    if not unloaded:
        return False
    hass.data.pop(DOMAIN, None)
    frontend.async_remove_panel(hass, PANEL)
    return True
