"""Common helpers for the network-isolated Home Assistant smoke tests."""

from aiohttp import ClientWSTimeout

DOMAIN = "spectrum_observatory"
RF_EVENT = f"{DOMAIN}_power_rise"
EVIDENCE_COMMAND = f"{DOMAIN}/export_rise"
ABSENT_EVIDENCE = "0" * 32
ORIGIN = "http://127.0.0.1:8123"


async def ws_call(ws, number, command, *, error=None, **fields):
    await ws.send_json({"id": number, "type": command, **fields})
    response = await ws.receive_json(timeout=6)
    assert response["id"] == number, response
    if error is not None:
        assert response["success"] is False and response["error"]["code"] == error, (
            response
        )
        return None
    assert response["success"], response
    return response["result"]


async def login_ws(client, hass, group):
    user = await hass.auth.async_create_user("Isolated smoke test", group_ids=[group])
    refresh = await hass.auth.async_create_refresh_token(user, ORIGIN)
    token = hass.auth.async_create_access_token(refresh)
    ws = await client.ws_connect(
        ORIGIN + "/api/websocket", timeout=ClientWSTimeout(ws_close=5)
    )
    assert (await ws.receive_json())["type"] == "auth_required"
    await ws.send_json({"type": "auth", "access_token": token})
    assert (await ws.receive_json())["type"] == "auth_ok"
    return ws
