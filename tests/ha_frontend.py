"""Start a disposable test home with the packaged frontend and synthetic data.

The hosted browser signs in normally. Core runs with no network interfaces
except loopback. Only its ordinary HTTP listener reaches the fixture socket.
"""

import asyncio
import os
import re
import shutil
import socket
import sys
import tempfile
from pathlib import Path

from aiohttp import ClientSession, UnixConnector
from core_target import require_core
from ha_fixture import DOMAIN, ORIGIN, form_values, login_ws, ws_call
from homeassistant.auth.const import GROUP_ID_ADMIN
from homeassistant.auth.providers.homeassistant import async_get_provider
from homeassistant.components import onboarding
from homeassistant.components.onboarding.const import STEPS
from homeassistant.config_entries import ConfigEntryState
from homeassistant.setup import async_setup_component
from marketplace_panel import existing_signal
from marketplace_release_smoke import (
    automation_entities,
    configure_watched_receiver,
    entry_fingerprint,
    read_release,
    send_rise,
    setup_core,
)
from marketplace_smoke import COMPONENT, PANEL, SRC, component_files

SOCKET = Path("/fixture/frontend.sock")


async def test_home(hass, password):
    """Model an existing home. Do not start location or discovery services."""
    provider = async_get_provider(hass)
    await provider.async_initialize()
    await provider.async_add_auth("operator", password)
    account = await hass.auth.async_create_user("Operator", group_ids=[GROUP_ID_ADMIN])
    credentials = await provider.async_get_or_create_credentials(
        {"username": "operator"}
    )
    await hass.auth.async_link_user(account, credentials)
    assert account.is_admin
    store = onboarding.OnboardingStorage(
        hass, onboarding.STORAGE_VERSION, onboarding.STORAGE_KEY, private=True
    )
    await store.async_save({"done": list(STEPS)})
    assert await async_setup_component(hass, "frontend", {})
    assert onboarding.async_is_onboarded(hass)
    await hass.async_start()

    signal = existing_signal(hass)
    entry, key = await configure_watched_receiver(hass)
    options = await hass.config_entries.options.async_init(entry.entry_id)
    values = form_values(options)
    values["signal_selection"]["signal_entities"] = [signal]
    saved = await hass.config_entries.options.async_configure(
        options["flow_id"], values
    )
    assert saved["type"] == "create_entry"
    await asyncio.wait_for(hass.async_block_till_done(), 8)
    assert entry.state is ConfigEntryState.LOADED
    assert len(entry.options["signal_registry_ids"]) == 1
    async with ClientSession() as client:
        await send_rise(client, key)
    return entry


async def check_listener(hass):
    """Check HTML and WebSocket traffic before handing off to Chrome."""
    async with ClientSession(connector=UnixConnector(path=str(SOCKET))) as client:
        async with client.get(f"{ORIGIN}/{PANEL}", allow_redirects=False) as response:
            assert response.status == 200 and response.content_type == "text/html"
            assert "home-assistant" in await response.text()
        async with await login_ws(client, hass, GROUP_ID_ADMIN) as admin:
            frame = await ws_call(admin, 1, DOMAIN + "/snapshot", view="summary")
            assert len(frame["recent_rises"]) == 1 and frame["feed_enabled"]


async def exercise(hass, entry, commands):
    """Verify persisted results independently of what the form rendered."""
    runtime = entry.runtime_data
    before = entry_fingerprint(hass, entry)
    identities = automation_entities(hass, entry)
    options = dict(entry.options)
    print("READY", flush=True)
    if await commands.readline() != b"unchanged\n":
        raise RuntimeError("The first save did not finish")
    await asyncio.wait_for(hass.async_block_till_done(), 8)
    assert entry.runtime_data is runtime and entry_fingerprint(hass, entry) == before
    assert len(runtime.snapshot()["recent_rises"]) == 1
    print("PRESERVED", flush=True)
    if await commands.readline() != b"changed\n":
        raise RuntimeError("The second save did not finish")
    await asyncio.wait_for(hass.async_block_till_done(), 8)
    assert entry.state is ConfigEntryState.LOADED
    assert entry.runtime_data is not runtime and not runtime.active
    assert entry.options == {**options, "use_ha_signal_strength": False}
    assert automation_entities(hass, entry) == identities
    assert not entry.runtime_data.snapshot()["recent_rises"]
    print("RESET", flush=True)
    if await commands.readline() != b"finished\n":
        raise RuntimeError("The return to the panel did not finish")


async def run(root):
    commands = asyncio.StreamReader(limit=100)
    await asyncio.get_running_loop().connect_read_pipe(
        lambda: asyncio.StreamReaderProtocol(commands), sys.stdin
    )
    password = (await commands.readline()).strip().decode("ascii")
    if not re.fullmatch(r"[a-zA-Z0-9_-]{43}", password):
        raise ValueError("Missing test account input")
    hass = await setup_core(root)
    try:
        entry = await test_home(hass, password)
        # Expose only ordinary HTTP, never a Supervisor or Docker socket.
        listener = await asyncio.create_subprocess_exec(
            "socat",
            f"UNIX-LISTEN:{SOCKET},mode=0600,fork,max-children=24",
            "TCP4:127.0.0.1:8123",
            stdin=asyncio.subprocess.DEVNULL,
        )
        try:
            async with asyncio.timeout(5):
                while not await hass.async_add_executor_job(SOCKET.is_socket):
                    if listener.returncode is not None:
                        raise RuntimeError("Test listener failed to start")
                    await asyncio.sleep(0.05)
            await check_listener(hass)
            await exercise(hass, entry, commands)
        finally:
            if listener.returncode is None:
                listener.terminate()
            await listener.wait()
    finally:
        await hass.async_stop(force=True)


def main():
    require_core()
    assert os.geteuid() and {name for _, name in socket.if_nameindex()} == {"lo"}
    assert not SOCKET.exists()
    release = read_release(Path("/candidate"))
    with tempfile.TemporaryDirectory(prefix="spectrum-browser-", dir="/tmp") as name:
        root = Path(name)
        shutil.copytree(SRC / COMPONENT, root / COMPONENT)
        assert component_files(root) == release.component
        asyncio.run(asyncio.wait_for(run(root), 150))


if __name__ == "__main__":
    main()
