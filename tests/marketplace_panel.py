"""Follow the installed module and one synthetic report through real Core."""

import asyncio
import gzip
import json
from hashlib import sha256

from ha_fixture import DOMAIN, ORIGIN, ws_call
from homeassistant.helpers import entity_registry
from marketplace_smoke import PANEL

ATTRIBUTES = {
    "device_class": "signal_strength",
    "unit_of_measurement": "dBm",
    "friendly_name": "hidden-fixture-label",
}


def existing_signal(hass, value="-64"):
    registry = entity_registry.async_get(hass)
    key = registry.async_get_or_create(
        "sensor",
        "fixture_radio",
        "private_fixture",
        suggested_object_id="private_fixture",
    ).entity_id
    hass.states.async_set(key, value, ATTRIBUTES)
    return key


async def panel_url(admin, ids):
    panel = (await ws_call(admin, next(ids), "get_panels"))[PANEL]
    url = panel["config"]["_panel_custom"]["module_url"]
    assert panel["require_admin"] and url.partition("?")[0] == f"/{DOMAIN}/panel.js"
    return ORIGIN + url


async def installed_module(client, admin, ids):
    url = await panel_url(admin, ids)
    async with client.get(
        url, headers={"Accept-Encoding": "gzip"}, auto_decompress=False
    ) as response:
        assert response.status == 200 and response.content_type == "text/javascript"
        assert response.headers["Content-Encoding"] == "gzip"
        assert "Accept-Encoding" in response.headers["Vary"]
        assert "no-cache" in response.headers["Cache-Control"]
        etag = response.headers["ETag"]
        compressed = await response.read()
        source = gzip.decompress(compressed)
        assert len(compressed) < len(source)
        digest = sha256(source).hexdigest()
        assert url == f"{ORIGIN}/{DOMAIN}/panel.js?sha256={digest}"
    async with client.get(url, headers={"If-None-Match": etag}) as response:
        assert response.status == 304 and await response.read() == b""
        assert response.headers["ETag"] == etag
    async with client.get(
        url,
        headers={
            "Accept-Encoding": "gzip;q=0, identity",
            "If-None-Match": '"previous"',
        },
    ) as response:
        assert response.status == 200 and "Content-Encoding" not in response.headers
        assert await response.read() == source
    return digest


async def signal_frames(hass, entry, admin, ids, key):
    first_at = hass.states.get(key).last_reported.timestamp()
    frames = []
    for value in (-64, None, -55):
        if value is None:
            hass.states.async_set(key, "unavailable", ATTRIBUTES)
            # The change listener must interrupt the reading before another poll.
            await asyncio.sleep(0)
        elif frames:
            hass.states.async_set(key, str(value), ATTRIBUTES)
            entry.runtime_data.async_tick()
        frame = await ws_call(admin, next(ids), DOMAIN + "/snapshot", view="summary")
        assert frame["view"] == "summary" and frame["alarm"] is None
        payload = json.dumps(frame)
        assert key not in payload and ATTRIBUTES["friendly_name"] not in payload
        [sensor] = [
            row for row in frame["receiver_paths"]["rows"] if row["kind"] == "ha_signal"
        ]
        assert sensor["basis"] == "ha_report" and sensor["source"] == "HA signal 1"
        assert "previous_report" not in sensor
        if value is None:
            assert sensor["state"] == "unavailable" and "signal_dbm" not in sensor
            assert sensor["reading_issue"] == "unavailable"
            assert sensor["at"] == first_at
        else:
            assert sensor["state"] == "reported" and sensor["signal_dbm"] == value
            assert sensor["at"] == hass.states.get(key).last_reported.timestamp()
            if frames:
                assert sensor["resumed_after_gap"] and sensor["at"] > first_at
        frames.append(frame)

    return frames
