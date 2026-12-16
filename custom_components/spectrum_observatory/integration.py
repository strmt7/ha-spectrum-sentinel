"""Home Assistant lifecycle, authenticated transport and sidebar registration."""

import asyncio
import json
import logging
import time
from collections import deque
from dataclasses import dataclass
from datetime import timedelta
from hashlib import file_digest, sha256
from hmac import compare_digest
from importlib import import_module
from pathlib import Path
from uuid import uuid4

import voluptuous as vol
from aiohttp import web
from homeassistant.components import frontend, panel_custom, websocket_api
from homeassistant.components.http import HomeAssistantView, StaticPathConfig
from homeassistant.const import Platform
from homeassistant.core import callback
from homeassistant.helpers.event import async_track_time_interval

from .config_flow import BLE, DIGEST, HA_SIGNAL, KEY_FORMAT, NAME, WIFI, preferences
from .ha_signal_source import ManagedSignalSource
from .observations import BluetoothCache, read_wifi_cache, run_iw
from .power import (
    DOMAIN,
    EVENT_POWER_RISE,
    SOURCE_ID,
    PowerFeed,
    PowerRise,
    SpectrumFrame,
)
from .radio_telemetry import RadioTelemetry
from .receiver_health import EXPECTED_RECEIVERS, ReceiverWatch
from .receiver_paths import describe_paths
from .remote_wifi import RemoteWifiFeed
from .sweeps import SweepFeed
from .wifi_hardware import WifiHardware
from .wifi_link import WifiLinks

PANEL = "spectrum-observatory"
ASSET = f"/{DOMAIN}/panel.js"
PANEL_MODULE_URL = f"{DOMAIN}_panel_module_url"
PLATFORMS = [Platform.SENSOR, Platform.BINARY_SENSOR]
MAX_BODY = 128 * 1024
MAX_TELEMETRY_BODY = 2 * 1024
TELEMETRY_REQUESTS_PER_SECOND = 8
RECENT_RISES = 24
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
        self.wifi = None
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
        self.async_publish()
        self.async_schedule_receiver_timer()
        if self.managed_signals is not None:
            self.managed_signals.async_tick()

    async def async_refresh(self):
        if self.options.get(BLE) and "bluetooth" in self.hass.config.components:
            if self.bluetooth is None:
                self.bluetooth = await self.hass.async_add_executor_job(
                    import_module, "homeassistant.components.bluetooth"
                )
            self.ble.record(
                self.bluetooth.async_discovered_service_info(
                    self.hass, connectable=False
                ),
                scanners=self.bluetooth.async_scanner_count(
                    self.hass, connectable=False
                ),
                at=time.time(),
                steady=time.monotonic(),
            )
        elif self.options.get(BLE):
            self.ble.clear()
        if self.wifi_hardware is not None:
            cache = await read_wifi_cache(run_iw, self.survey_counters)
            self.wifi = {
                "id": "Home Assistant",
                **cache,
                "measured_at": time.time(),
            }
        now = time.time()
        self.trends.append(
            {
                "at": now,
                "wifi": self.wifi_count(now),
                "ble": self.ble.snapshot(time.monotonic())["count"],
            }
        )
        self.async_publish()

    def _local_wifi(self, now):
        if self.wifi is not None and now - self.wifi["measured_at"] > 40:
            return {**self.wifi, "state": "stale", "interfaces": [], "count": None}
        return self.wifi

    def wifi_count(self, now):
        rows = (self._local_wifi(now), *self.remote_wifi.summary(now))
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
        local_wifi = self._local_wifi(now)
        relays = self.remote_wifi.summary(now)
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
            "sweep_sources": self.sweeps.summary(now),
            "sweep": self.sweeps.detail(sweep_source, now),
            "wifi_sources": ([local_wifi] if local_wifi is not None else []) + relays,
            "wifi_hardware": self.wifi_hardware.snapshot(steady)
            if self.wifi_hardware is not None
            else None,
            "wifi_link": self.wifi_link.snapshot(steady)
            if self.wifi_link is not None
            else None,
            "radio_sources": self.radio_telemetry.summary(steady),
            "ble": self.ble.snapshot(steady),
            "trends": list(self.trends),
        }
        data["receiver_paths"] = describe_paths(
            data,
            local_wifi=local_wifi,
            wifi_relays=relays,
            wifi_enabled=self.wifi_hardware is not None,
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


class CollectorView(HomeAssistantView):
    url = f"/api/{DOMAIN}/power"
    name = f"api:{DOMAIN}:power"
    requires_auth = False  # Dedicated collector authentication; no HA account token.
    max_body_size = MAX_BODY
    telemetry_only = False

    def __init__(self, hass):
        self.hass = hass

    async def post(self, request):
        runtime = self.hass.data.get(DOMAIN)
        if runtime is None or not runtime.ready or not (digest := runtime.digest):
            raise web.HTTPNotFound()
        key = request.headers.get("X-Spectrum-Key", "")
        if not KEY_FORMAT.fullmatch(key) or not compare_digest(
            sha256(key.encode("ascii")).hexdigest(), digest
        ):
            # A wrong collector key must not count as a failed HA login or ban the observer's IP.
            raise web.HTTPForbidden()
        if request.content_type != "application/json":
            raise web.HTTPUnsupportedMediaType()
        limit = self.max_body_size
        if request.content_length is not None and request.content_length > limit:
            raise web.HTTPRequestEntityTooLarge(
                max_size=limit, actual_size=request.content_length
            )
        if not runtime.admit(telemetry=self.telemetry_only):
            raise web.HTTPTooManyRequests(headers={"Retry-After": "1"})
        content = bytearray()
        try:
            async with asyncio.timeout(3):
                async for chunk in request.content.iter_chunked(min(limit, 8192)):
                    size = len(content) + len(chunk)
                    if size > limit:
                        raise web.HTTPRequestEntityTooLarge(
                            max_size=limit, actual_size=size
                        )
                    content.extend(chunk)
        except TimeoutError as err:
            raise web.HTTPRequestTimeout() from err
        # The entry or key may have been removed while the request body was in flight.
        if (
            self.hass.data.get(DOMAIN) is not runtime
            or not runtime.ready
            or runtime.digest != digest
        ):
            raise web.HTTPNotFound()
        evidence = None
        try:
            data = json.loads(content)
            if not isinstance(data, dict):
                raise ValueError("Expected a JSON object")
            now = time.time()
            if self.telemetry_only:
                runtime.radio_telemetry.accept(data, now, time.monotonic())
                return web.json_response({"accepted": True}, status=202)
            kind = data.get("kind", "power")
            if kind == "wifi_cache":
                runtime.remote_wifi.accept(data, now)
            elif kind == "power":
                evidence = runtime.power.accept(
                    SpectrumFrame.from_json(data, now), now, steady_now=time.monotonic()
                )
                runtime.async_schedule_receiver_timer()
            elif kind == "sweep":
                runtime.sweeps.accept(data, now)
            else:
                raise ValueError("Unsupported measurement kind")
        except (ValueError, RecursionError) as err:
            # Do not return the input itself, even for JSON parse failures.
            detail = (
                "Invalid or outdated measurement"
                if isinstance(err, (json.JSONDecodeError, UnicodeError, RecursionError))
                else str(err)
            )
            return web.json_response({"error": detail}, status=400)
        event = None
        if evidence is not None:
            event = runtime.async_record_power_rise(evidence, now)
        runtime.async_publish()
        if event is not None:
            self.hass.bus.async_fire(EVENT_POWER_RISE, dict(event))
        return web.json_response({"accepted": True}, status=202)


class RadioTelemetryView(CollectorView):
    url = f"/api/{DOMAIN}/telemetry"
    name = f"api:{DOMAIN}:telemetry"
    max_body_size = MAX_TELEMETRY_BODY
    telemetry_only = True


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/snapshot",
        vol.Optional("source"): vol.Match(SOURCE_ID),
        vol.Optional("sweep_source"): vol.Match(SOURCE_ID),
    }
)
@websocket_api.require_admin
@callback
def async_snapshot(hass, connection, message):
    runtime = hass.data.get(DOMAIN)
    if runtime is None or not runtime.ready:
        connection.send_error(
            message["id"], "not_loaded", "Spectrum Observatory is not configured"
        )
    else:
        connection.send_result(
            message["id"],
            runtime.snapshot(message.get("source"), message.get("sweep_source")),
        )


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/export_rise",
        vol.Required("evidence_id"): vol.Match(r"[0-9a-f]{32}\Z"),
    }
)
@websocket_api.require_admin
@callback
def async_export_rise(hass, connection, message):
    runtime = hass.data.get(DOMAIN)
    if runtime is None or not runtime.ready:
        connection.send_error(
            message["id"], "not_loaded", "Spectrum Observatory is not configured"
        )
        return
    export = runtime.export_rise(message["evidence_id"])
    if export is None:
        connection.send_error(
            message["id"], "not_found", "RF evidence is no longer retained"
        )
        return
    connection.send_result(message["id"], export)


def _asset_digest(path):
    with path.open("rb") as asset:
        return file_digest(asset, "sha256").hexdigest()


async def async_register(hass):
    panel_file = Path(__file__).with_name("panel.js")
    digest = await hass.async_add_executor_job(_asset_digest, panel_file)
    hass.http.register_view(CollectorView(hass))
    hass.http.register_view(RadioTelemetryView(hass))
    await hass.http.async_register_static_paths(
        [StaticPathConfig(ASSET, str(panel_file), cache_headers=False)]
    )
    hass.data[PANEL_MODULE_URL] = f"{ASSET}?sha256={digest}"
    websocket_api.async_register_command(hass, async_snapshot)
    websocket_api.async_register_command(hass, async_export_rise)


async def _reload(hass, entry):
    await hass.config_entries.async_reload(entry.entry_id)


async def async_add_entry(hass, entry):
    if DOMAIN in hass.data:
        return False
    runtime = Runtime(hass, entry)
    hass.data[DOMAIN] = entry.runtime_data = runtime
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
        if runtime.managed_signals is not None:
            runtime.managed_signals.async_start()
            entry.async_on_unload(runtime.managed_signals.async_stop)
    except (Exception, asyncio.CancelledError):
        runtime.async_cancel_receiver_timer()
        if registered:
            frontend.async_remove_panel(hass, PANEL)
        hass.data.pop(DOMAIN, None)
        raise
    entry.async_on_unload(entry.add_update_listener(_reload))
    entry.async_on_unload(runtime.async_cancel_receiver_timer)
    entry.async_on_unload(
        async_track_time_interval(hass, runtime.async_tick, timedelta(seconds=10))
    )
    runtime.ready = True
    runtime.async_tick()
    return True


async def async_remove_entry(hass, entry):
    runtime = entry.runtime_data
    runtime.ready = False
    unloaded = False
    try:
        unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    finally:
        if not unloaded:
            runtime.ready = True
    if not unloaded:
        return False
    hass.data.pop(DOMAIN, None)
    frontend.async_remove_panel(hass, PANEL)
    return True
