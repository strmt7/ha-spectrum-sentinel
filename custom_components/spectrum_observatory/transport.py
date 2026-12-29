"""Admin WebSocket commands and rate-limited collector intake for Core."""

import asyncio
import gzip
import json
import time
from hashlib import sha256
from hmac import compare_digest
from pathlib import Path

import voluptuous as vol
from aiohttp import web
from homeassistant.components import websocket_api
from homeassistant.components.http import HomeAssistantView
from homeassistant.core import callback

from . import observation_clock
from .config_flow import KEY_FORMAT
from .measurements import DOMAIN, SOURCE_ID
from .power import EVENT_POWER_RISE, SpectrumFrame
from .snapshots import VIEWS, validate_selection

MAX_BODY = 128 * 1024
MAX_TELEMETRY_BODY = 2 * 1024


class PanelModule(HomeAssistantView):
    """Keep the running module available while Marketplace replaces its files."""

    url = f"/{DOMAIN}/panel.js"
    name = f"{DOMAIN}:panel"
    requires_auth = False  # Public JavaScript only, like the previous static path.

    def __init__(self):
        # Read, hash and compress once in the executor. The URL and the body
        # must come from the same read even when the file changes on disk.
        source = Path(__file__).with_name("panel.js").read_bytes()
        self.digest = sha256(source).hexdigest()
        self._gzip = gzip.compress(source, compresslevel=5, mtime=0)

    async def get(self, request):
        headers = {
            "Cache-Control": "no-cache",
            "ETag": f'W/"{self.digest}"',
            "Vary": "Accept-Encoding",
        }
        if any(tag.value in ("*", self.digest) for tag in request.if_none_match or ()):
            return web.Response(status=304, headers=headers)

        # Browsers offer gzip directly. Use identity for other clients,
        # including those explicitly excluding gzip with a zero weight.
        encodings = request.headers.get("Accept-Encoding", "").lower().split(",")
        if any(item.strip() == "gzip" for item in encodings):
            headers["Content-Encoding"] = "gzip"
            body = self._gzip
        else:
            body = await asyncio.to_thread(gzip.decompress, self._gzip)
        return web.Response(
            body=body, content_type="text/javascript", charset="utf-8", headers=headers
        )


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
        if runtime is None or not runtime.active or not (digest := runtime.digest):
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
        epoch = observation_clock.suspend_epoch()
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
        if not runtime.active or runtime.digest != digest:
            raise web.HTTPNotFound()
        # The monotonic request timeout can pause while the host sleeps.
        if epoch != observation_clock.suspend_epoch():
            runtime.async_publish()
            runtime.async_schedule_receiver_timer()
            raise web.HTTPRequestTimeout()
        evidence = None
        try:
            data = json.loads(content)
            if not isinstance(data, dict):
                raise ValueError("Expected a JSON object")
            now = time.time()
            steady = time.monotonic()
            if self.telemetry_only:
                runtime.radio_telemetry.accept(data, now, steady)
                return web.json_response({"accepted": True}, status=202)
            kind = data.get("kind", "power")
            if kind == "wifi_cache":
                runtime.remote_wifi.accept(data, now, steady_now=steady)
            elif kind == "power":
                evidence = runtime.power.accept(
                    SpectrumFrame.from_json(data, now), now, steady_now=steady
                )
                runtime.async_schedule_receiver_timer()
            elif kind == "sweep":
                runtime.sweeps.accept(data, now, steady_now=steady)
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
        vol.Optional("view"): vol.All(str, vol.In(VIEWS)),
        vol.Optional("source"): vol.Match(SOURCE_ID),
        vol.Optional("sweep_source"): vol.Match(SOURCE_ID),
    }
)
@websocket_api.require_admin
@callback
def async_snapshot(hass, connection, message):
    runtime = hass.data.get(DOMAIN)
    if runtime is None or not runtime.active:
        connection.send_error(
            message["id"], "not_loaded", "Spectrum Observatory is not configured"
        )
        return
    view = message.get("view")
    source, sweep_source = message.get("source"), message.get("sweep_source")
    try:
        validate_selection(view, source, sweep_source)
    except ValueError as err:
        connection.send_error(message["id"], "invalid_format", str(err))
        return
    connection.send_result(
        message["id"], runtime.snapshot(source, sweep_source, view=view)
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
    if runtime is None or not runtime.active:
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


async def async_register_routes(hass):
    panel = await hass.async_add_executor_job(PanelModule)
    hass.http.register_view(panel)
    hass.http.register_view(CollectorView(hass))
    hass.http.register_view(RadioTelemetryView(hass))
    websocket_api.async_register_command(hass, async_snapshot)
    websocket_api.async_register_command(hass, async_export_rise)
    return f"{panel.url}?sha256={panel.digest}"
