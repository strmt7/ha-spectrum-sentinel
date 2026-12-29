"""Common helpers for the network-isolated Home Assistant smoke tests."""

import probatio
from aiohttp import ClientWSTimeout
from homeassistant import config_entries
from homeassistant.helpers import config_validation as cv

DOMAIN = "spectrum_observatory"
RF_EVENT = f"{DOMAIN}_power_rise"
EVIDENCE_COMMAND = f"{DOMAIN}/export_rise"
ABSENT_EVIDENCE = "0" * 32
ORIGIN = "http://127.0.0.1:8123"


async def check_single_entry(hass, entry):
    """Core should decline a second setup without disturbing the current one."""
    runtime = entry.runtime_data
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] == "abort"
    assert result["reason"] == "single_instance_allowed", result["reason"]
    assert result["translation_domain"] == "homeassistant"
    assert entry.unique_id == DOMAIN
    assert hass.config_entries.async_entries(DOMAIN) == [entry]
    assert entry.runtime_data is runtime


def form_values(flow):
    """Read the fields offered to a user, including collapsed sections."""
    schema = flow["data_schema"]
    if not isinstance(schema, list):
        schema = probatio.to_field_list(schema, custom_serializer=cv.custom_serializer)
    return _initial_values(schema)


def _initial_values(fields):
    # Only the control types used by this integration. The independent
    # frontend test runs Home Assistant's own initializer on the HTTP result.
    values = {}
    for field in fields:
        name = field["name"]
        description = field.get("description", {})
        if field.get("type") == "expandable":
            assert "default" not in field and "suggested_value" not in description, name
            values[name] = _initial_values(field["schema"])
        elif "suggested_value" in description:
            values[name] = description["suggested_value"]
        elif "default" in field:
            values[name] = field["default"]
        else:
            assert not field.get("required"), name
    return values


async def ws_call(ws, number, command, *, error=None, **fields):
    await ws.send_json({"id": number, "type": command, **fields})
    response = await ws.receive_json(timeout=6)
    assert response["id"] == number, response
    if error is not None:
        assert response["success"] is False and response["error"]["code"] == error, (
            response
        )
        return response["error"]
    assert response["success"], response
    return response["result"]


async def fixture_access_token(hass, group):
    """Create an isolated Core user for the lifetime of this test home."""
    user = await hass.auth.async_create_user("Isolated smoke test", group_ids=[group])
    refresh = await hass.auth.async_create_refresh_token(user, ORIGIN)
    return hass.auth.async_create_access_token(refresh)


async def login_ws(client, hass, group):
    token = await fixture_access_token(hass, group)
    ws = await client.ws_connect(
        ORIGIN + "/api/websocket", timeout=ClientWSTimeout(ws_close=5)
    )
    assert (await ws.receive_json())["type"] == "auth_required"
    await ws.send_json({"type": "auth", "access_token": token})
    assert (await ws.receive_json())["type"] == "auth_ok"
    return ws
