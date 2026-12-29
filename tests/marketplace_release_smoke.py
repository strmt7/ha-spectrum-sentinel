"""Install two exact source archives as stable tags in disposable Core.

Only catalog and download transport are fixtures. Nothing here publishes a tag,
connects to GitHub, or uses the config of a running Home Assistant instance.
"""

import argparse
import asyncio
import io
import json
import re
import secrets
import subprocess
import sys
import tempfile
import time
from contextlib import redirect_stdout
from dataclasses import dataclass
from hashlib import sha256
from importlib.metadata import version
from itertools import count
from pathlib import Path
from unittest.mock import patch
from zipfile import ZIP_STORED, ZipFile

from aiohttp import ClientSession
from core_target import require_core
from ha_fixture import (
    EVIDENCE_COMMAND,
    ORIGIN,
    check_single_entry,
    fixture_access_token,
    form_values,
    login_ws,
    ws_call,
)
from ha_lifecycle import hold_reload
from homeassistant import bootstrap, config_entries, loader
from homeassistant.auth.const import GROUP_ID_ADMIN, GROUP_ID_USER
from homeassistant.components import frontend
from homeassistant.components.marketplace.enums import RepositoryCategory
from homeassistant.components.marketplace.exceptions import MarketplaceError
from homeassistant.components.marketplace.utils.url import (
    github_archive,
    github_raw_file,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry
from homeassistant.setup import async_setup_component
from marketplace_panel import (
    existing_signal,
    installed_module,
    panel_url,
    signal_frames,
)
from marketplace_smoke import (
    COMPONENT,
    DOMAIN,
    MANIFEST,
    PANEL,
    REPOSITORY,
    SRC,
    catalog_repository,
    component_files,
)

PREVIOUS_COMMIT = "c7cfe54354ce7ba5005a74ff866dab6e676af640"
MAX_ARCHIVE = 17 * 1024 * 1024


@dataclass(frozen=True)
class Release:
    commit: str
    tag: str
    archive: bytes
    files: dict[str, bytes]

    @property
    def manifest(self):
        return json.loads(self.files[MANIFEST])

    @property
    def component(self):
        return {
            p: data for p, data in self.files.items() if p.startswith(COMPONENT + "/")
        }


def read_release(directory):
    receipt = json.loads((directory / "candidate.json").read_bytes())
    commit, tag = receipt["commit"], receipt["tag"]
    assert re.fullmatch(r"[0-9a-f]{40}", commit) and re.fullmatch(
        r"v[0-9]+\.[0-9]+\.[0-9]+", tag
    )
    archive_name = f"spectrum-sentinel-{tag[1:]}-source.zip"
    assert receipt["schema"] == 1 and receipt["archive"]["name"] == archive_name
    with (directory / archive_name).open("rb") as source:
        archive = source.read(MAX_ARCHIVE + 1)
    assert len(archive) == receipt["archive"]["bytes"] <= MAX_ARCHIVE
    assert sha256(archive).hexdigest() == receipt["archive"]["sha256"]
    prefix = f"ha-spectrum-sentinel-{commit}/"
    with ZipFile(io.BytesIO(archive)) as package:
        members = [member for member in package.infolist() if not member.is_dir()]
        assert len(members) == receipt["archive"]["files"] <= 512
        assert sum(member.file_size for member in members) <= 16 * 1024 * 1024
        assert all(member.filename.startswith(prefix) for member in members)
        files = {
            member.filename.removeprefix(prefix): package.read(member)
            for member in members
        }
    assert len(files) == len(members)
    release = Release(commit, tag, archive, files)
    assert release.manifest["version"] == tag[1:]
    assert len(release.component) == receipt["component"]["files"]
    assert (
        sha256(files[f"{COMPONENT}/panel.js"]).hexdigest()
        == receipt["component"]["panel_sha256"]
    )
    return release


async def setup_core(root):
    hass = HomeAssistant(str(root))
    hass.config.skip_pip = True
    loader.async_setup(hass)
    hass.config_entries = config_entries.ConfigEntries(hass, {})
    assert await bootstrap.async_load_base_functionality(hass)
    await bootstrap.async_process_ha_core_config(hass, {})
    assert await async_setup_component(
        hass, "http", {"http": {"server_host": ["127.0.0.1"]}}
    )
    return hass


async def catalog_release(repo, release, *, revision):
    manager = repo.marketplace
    catalog = {
        repo.data.id: {
            "full_name": REPOSITORY,
            "description": "Offline stable release fixture",
            "etag_repository": str(revision),
            "last_fetched": revision,
            "last_updated": "1970-01-01T00:00:01Z",
            "last_commit": release.commit,
            "last_version": release.tag,
            "releases": True,
            "manifest": json.loads(release.files["hacs.json"]),
            "manifest_name": release.manifest["name"],
            "domain": DOMAIN,
        }
    }
    with patch.object(
        manager.data_client, "_async_fetch", return_value=(catalog, None)
    ):
        await manager.async_get_category_repositories_from_catalog(
            RepositoryCategory.INTEGRATION
        )
    assert (
        repo.data.last_version == release.tag
        and repo.data.last_commit == release.commit
    )
    assert repo.display_available_version == release.tag


def invalid_manifest_archive(release):
    manifest = json.dumps({**release.manifest, "version": "not a version"}).encode()
    stream = io.BytesIO()
    with ZipFile(stream, "w", compression=ZIP_STORED) as output:
        for name, data in release.files.items():
            output.writestr(
                f"ha-spectrum-sentinel-{release.commit}/{name}",
                manifest if name == MANIFEST else data,
            )
    return stream.getvalue()


async def install_release(repo, release, *, archive=None, minimum=None):
    root_metadata = release.files["hacs.json"]
    if minimum is not None:
        root_metadata = json.dumps(
            {**json.loads(root_metadata), "homeassistant": minimum}
        ).encode()
    requests = {
        github_raw_file(
            repository=REPOSITORY, ref=release.tag, path="hacs.json"
        ): root_metadata,
        github_archive(
            repository=REPOSITORY, version=release.tag, variant="tags"
        ): release.archive if archive is None else archive,
        github_raw_file(
            repository=REPOSITORY, ref=release.tag, path=MANIFEST
        ): release.files[MANIFEST],
    }
    seen = []

    async def download(remote_file, **_):
        seen.append(remote_file)
        return requests[remote_file]

    with patch.object(repo.marketplace, "async_download_file", new=download):
        try:
            await repo.async_install_repository()
        finally:
            assert seen == list(requests)[: (1 if minimum is not None else 3)], seen
    assert repo.data.installed and repo.data.installed_version == release.tag
    assert repo.data.installed_commit == release.commit


async def configure_watched_receiver(hass):
    """Set up a watched sender, two radio opt-outs and a renamed entity."""
    key = secrets.token_urlsafe(32)
    flow = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert flow["type"] == "form"
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"],
        {
            "use_bluetooth": False,
            "use_local_wifi": False,
            "external_receivers": {
                "collector_enabled": True,
                "collector_key": key,
                "expected_receivers": "legacy-fixture",
            },
        },
    )
    assert result["type"] == "create_entry", result["type"]
    entry = result["result"]
    assert entry.state is config_entries.ConfigEntryState.LOADED
    digest = sha256(key.encode("ascii")).hexdigest()
    assert entry.data["key_digest"] == digest
    options = await hass.config_entries.options.async_init(entry.entry_id)
    saved = await hass.config_entries.options.async_configure(
        options["flow_id"],
        {
            "use_bluetooth": False,
            "use_local_wifi": False,
            "external_receivers": {
                "collector_enabled": True,
                "expected_receivers": "legacy-option",
            },
        },
    )
    assert saved["type"] == "create_entry"
    await asyncio.wait_for(hass.async_block_till_done(), 5)
    assert entry.state is config_entries.ConfigEntryState.LOADED
    assert entry.options["expected_receivers"] == ["legacy-option"]
    assert entry.options["key_digest"] == entry.runtime_data.digest == digest
    original = automation_entities(hass, entry)["power_receivers"][1]
    entity_registry.async_get(hass).async_update_entity(
        original, new_entity_id="sensor.fixture_receiver_count"
    )
    await asyncio.wait_for(hass.async_block_till_done(), 5)
    return entry, key


def automation_entities(hass, entry):
    """Use registry identities rather than translated display names."""
    registry = entity_registry.async_get(hass)
    entities = {}
    for domain, keys in (
        ("sensor", ("wifi_observations", "ble_advertisers", "power_receivers")),
        ("binary_sensor", ("sustained_power_rise", "expected_receiver_not_reporting")),
    ):
        for key in keys:
            entity_id = registry.async_get_entity_id(
                domain, DOMAIN, f"{entry.entry_id}_{key}"
            )
            assert entity_id and hass.states.get(entity_id) is not None, key
            item = registry.async_get(entity_id)
            assert item.config_entry_id == entry.entry_id
            entities[key] = (item.id, entity_id, item.device_id)
    assert len(
        entity_registry.async_entries_for_config_entry(registry, entry.entry_id)
    ) == len(entities)
    return entities


def check_automation(hass, entry, *, has_rise):
    entities = automation_entities(hass, entry)
    assert entities["power_receivers"][1] == "sensor.fixture_receiver_count"
    values = {key: hass.states.get(value[1]).state for key, value in entities.items()}
    assert values == {
        "wifi_observations": "unavailable",
        "ble_advertisers": "unavailable",
        "power_receivers": "1" if has_rise else "0",
        "sustained_power_rise": "on" if has_rise else "unavailable",
        "expected_receiver_not_reporting": "off" if has_rise else "unavailable",
    }, values


def check_disabled_radios(frame):
    assert frame["ble"]["state"] == "disabled" and not frame["wifi_sources"]
    assert frame["wifi_hardware"] is None and frame["wifi_link"] is None
    rows = frame["receiver_paths"]["rows"]
    for kind in (
        "wifi_cache",
        "wifi_inventory",
        "wifi_interface",
        "wifi_link",
        "ble_cache",
    ):
        [row] = [row for row in rows if row["kind"] == kind]
        assert row["state"] == "disabled" and row["at"] is None, kind


async def send_rise(client, key):
    """Use the watched sender saved in options, with no sidebar connected."""
    now = time.time()
    for index in range(11):
        payload = {
            "source": "legacy-option",
            "measured_at": now - (10 - index) / 8,
            "start_hz": 2_400_000_000,
            "step_hz": 10_000,
            "unit": "dB relative",
            "values_db": [-83, -81] if index < 8 else [-51, -53],
        }
        async with client.post(
            f"{ORIGIN}/api/{DOMAIN}/power",
            json=payload,
            headers={"X-Spectrum-Key": key},
        ) as response:
            assert response.status == 202, response.status


async def pending_restart(hass, client, before, current):
    """Observe v0.16.0's real static path after Marketplace writes the update."""
    async with await login_ws(client, hass, GROUP_ID_ADMIN) as admin:
        ids = count(1)
        url = await panel_url(admin, ids)
        old = sha256(before.component[f"{COMPONENT}/panel.js"]).hexdigest()
        assert url == f"{ORIGIN}/{DOMAIN}/panel.js?sha256={old}"
        async with client.get(url) as response:
            assert response.status == 200
            served = await response.read()
        # The old process opens the file by path on each request. Preserve
        # this case so that the new client can still read the old server.
        assert served == current.component[f"{COMPONENT}/panel.js"]
        assert sha256(served).hexdigest() != old
        command = f"{DOMAIN}/snapshot"
        number = next(ids)
        await admin.send_json({"id": number, "type": command, "view": "summary"})
        rejected = await admin.receive_json(timeout=6)
        assert rejected["id"] == number and not rejected["success"]
        assert rejected["error"]["code"] == "invalid_format"
        frame = await ws_call(admin, next(ids), command)
        assert "view" not in frame and "power" in frame and "sweep" in frame
        check_disabled_radios(frame)
        [signal] = [
            r for r in frame["receiver_paths"]["rows"] if r["kind"] == "ha_signal"
        ]
        assert signal["signal_dbm"] == -72
        print(
            "PASS: pending v0.16.0 restart served the new panel over the old snapshot API"
        )
        assert frame["alarm"] is True and len(frame["recent_rises"]) == 1
        return {"error": rejected["error"], "frame": frame, "previous_sha256": old}


async def check_running_module(root, client, admin, ids, digest):
    """Simulate a later file replacement on the disposable installation only."""
    path = root / COMPONENT / "panel.js"
    original = await asyncio.to_thread(path.read_bytes)
    assert sha256(original).hexdigest() == digest
    try:
        await asyncio.to_thread(path.write_bytes, b"// pending replacement")
        assert await installed_module(client, admin, ids) == digest
    finally:
        await asyncio.to_thread(path.write_bytes, original)


def entry_fingerprint(hass, entry):
    state = {
        "entry_id": entry.entry_id,
        "automation": automation_entities(hass, entry),
        "data": dict(entry.data),
        "options": dict(entry.options),
    }
    return sha256(json.dumps(state, sort_keys=True).encode()).hexdigest()


async def upgrade(root, before, current):
    hass = await setup_core(root)
    try:
        async with ClientSession() as session:
            repo = await catalog_repository(hass, before.manifest, session)
            await catalog_release(repo, before, revision=2)
            await install_release(repo, before)
            assert (
                not repo.pending_restart and component_files(root) == before.component
            )
            existing_signal(hass, "-72")
            entry, key = await configure_watched_receiver(hass)
            await send_rise(session, key)
            check_automation(hass, entry, has_rise=True)
            assert len(entry.runtime_data.recent_rises) == 1
            running = entry.runtime_data
            fingerprint = entry_fingerprint(hass, entry)
            assert (
                loader.async_get_loaded_integration(hass, DOMAIN).manifest["version"]
                == before.tag[1:]
            )
            print(
                f"PASS: stable {before.tag} installed from its exact source archive",
                flush=True,
            )

            await catalog_release(repo, current, revision=3)
            assert repo.pending_update
            try:
                await install_release(repo, current, minimum="9999.1.0")
            except MarketplaceError as error:
                assert error.translation_key == "requires_newer_home_assistant", error
            else:
                raise AssertionError("Marketplace accepted a higher Core requirement")
            assert (
                component_files(root) == before.component
                and repo.data.installed_version == before.tag
                and repo.data.installed_commit == before.commit
            )
            assert entry_fingerprint(hass, entry) == fingerprint
            print(
                "PASS: incompatible release rejected without changing the installed files",
                flush=True,
            )

            checked_invalid_file = False
            check_written = repo.async_check_written_content

            async def observe_manifest_check():
                nonlocal checked_invalid_file
                written = await asyncio.to_thread((root / MANIFEST).read_bytes)
                checked_invalid_file = json.loads(written)["version"] == "not a version"
                await check_written()

            try:
                with patch.object(
                    repo, "async_check_written_content", new=observe_manifest_check
                ):
                    await install_release(
                        repo, current, archive=invalid_manifest_archive(current)
                    )
            except MarketplaceError as error:
                assert error.translation_key == "installed_manifest_without_version", (
                    error
                )
            else:
                raise AssertionError(
                    "Marketplace accepted an unusable written manifest"
                )
            assert checked_invalid_file, (
                "The negative test never reached post-write validation"
            )
            assert (
                component_files(root) == before.component
                and repo.data.installed_version == before.tag
                and repo.data.installed_commit == before.commit
            )
            assert (
                entry.runtime_data is running
                and entry_fingerprint(hass, entry) == fingerprint
            )
            print(
                "PASS: failed archive update restored every byte of the prior installation",
                flush=True,
            )

            await install_release(repo, current)
            assert repo.pending_restart and not repo.pending_update
            assert component_files(root) == current.component
            assert (
                entry.runtime_data is running
                and entry_fingerprint(hass, entry) == fingerprint
            )
            print(
                f"PASS: stable {current.tag} wrote exact bytes and marked restart required",
                flush=True,
            )
            pending = await pending_restart(hass, session, before, current)
            return fingerprint, key, pending
    finally:
        await hass.async_stop(force=True)


async def settings_replay(hass, entry, client, admin, key, signal):
    """Exercise the same HTTP options form and snapshots as the installed UI."""
    url = f"{ORIGIN}/api/config/config_entries/options/flow"
    token = await fixture_access_token(hass, GROUP_ID_ADMIN)
    headers = {"Authorization": f"Bearer {token}"}
    ids = count(1)

    async def post(payload, flow=None):
        target = url if flow is None else f"{url}/{flow['flow_id']}"
        async with client.post(target, headers=headers, json=payload) as response:
            assert response.status == 200, response.status
            return await response.json()

    async def open_form():
        flow = await post({"handler": entry.entry_id})
        assert flow["type"] == "form" and flow["step_id"] == "init"
        assert entry.runtime_data.digest not in json.dumps(flow)
        assert key not in json.dumps(flow)
        return flow

    async def read(error=None):
        return await ws_call(
            admin, next(ids), DOMAIN + "/snapshot", view="summary", error=error
        )

    async def export(event, error=None):
        return await ws_call(
            admin,
            next(ids),
            EVIDENCE_COMMAND,
            evidence_id=event["evidence_id"],
            error=error,
        )

    translations = await ws_call(
        admin,
        next(ids),
        "frontend/get_translations",
        language="en",
        category="options",
        integration=DOMAIN,
    )
    warning = translations["resources"][
        f"component.{DOMAIN}.options.step.init.description"
    ]
    assert "events" in warning and "history" in warning and "baseline" in warning
    before = await read()
    runtime = entry.runtime_data
    expected_digest = runtime.digest
    assert expected_digest
    original = entry_fingerprint(hass, entry)
    identities = automation_entities(hass, entry)
    flow = await open_form()
    initial_form = flow["data_schema"]
    # These are the defaults sent to the frontend, not a local invocation
    # of the Python schema. Include explicit false and collapsed sections.
    fields = form_values(flow)
    assert fields["use_ha_signal_strength"] is True
    assert not fields["use_bluetooth"] and not fields["use_local_wifi"]
    assert fields["external_receivers"] == {
        "collector_enabled": True,
        "expected_receivers": "legacy-option",
        "clear_receiver_watch": False,
    }
    assert fields["signal_selection"] == {"signal_entities": []}
    saved = await post(fields, flow)
    assert saved["type"] == "create_entry" and "data" not in saved
    await asyncio.wait_for(hass.async_block_till_done(), 5)
    unchanged = await read()
    assert entry.runtime_data is runtime and original == entry_fingerprint(hass, entry)
    [event] = before["recent_rises"]
    assert unchanged["recent_rises"] == [event]
    saved_file = await export(event)
    assert saved_file["evidence_id"] == event["evidence_id"]
    check_automation(hass, entry, has_rise=True)
    flow = await open_form()
    async with hold_reload(hass, entry) as reload_started:
        changed = await post(
            {
                **fields,
                "use_ha_signal_strength": False,
                "signal_selection": {"signal_entities": [signal]},
            },
            flow,
        )
        assert changed["type"] == "create_entry"
        await asyncio.wait_for(reload_started.wait(), 5)
        reloading = await read("not_loaded")
        await export(event, "not_loaded")

    assert entry.state is config_entries.ConfigEntryState.LOADED
    assert not runtime.active and not runtime.digest
    assert (
        entry.runtime_data is not runtime
        and entry.runtime_data.digest == expected_digest
    )
    assert entry.options["use_ha_signal_strength"] is False
    reopened = await open_form()
    assert form_values(reopened) == {
        **fields,
        "use_ha_signal_strength": False,
        "signal_selection": {"signal_entities": [signal], "automatic_signals": False},
    }
    async with client.delete(
        f"{url}/{reopened['flow_id']}", headers=headers
    ) as response:
        assert response.status == 200
    assert automation_entities(hass, entry) == identities
    check_automation(hass, entry, has_rise=False)
    reset = await read()
    await export(event, "not_found")
    assert not reset["recent_rises"] and reset["alarm"] is None
    assert reset["feed_enabled"] and not reset["power_sources"]
    await send_rise(client, key)
    resumed = await read()
    [fresh] = resumed["recent_rises"]
    assert fresh["evidence_id"] != event["evidence_id"]
    fresh_file = await export(fresh)
    check_automation(hass, entry, has_rise=True)
    async with await login_ws(client, hass, GROUP_ID_USER) as ordinary:
        denied = await ws_call(
            ordinary, 1, DOMAIN + "/snapshot", view="summary", error="unauthorized"
        )
    restored = await read()
    assert restored["recent_rises"] == [fresh]
    for frame in (before, unchanged, reset, resumed, restored):
        check_disabled_radios(frame)
        [sensor] = [
            row for row in frame["receiver_paths"]["rows"] if row["kind"] == "ha_signal"
        ]
        if frame is before or frame is unchanged:
            assert sensor["signal_dbm"] == -55
        else:
            assert sensor["state"] == "disabled" and "signal_dbm" not in sensor
    result = {
        "frontend": version("home-assistant-frontend"),
        "forms": [initial_form, reopened["data_schema"]],
        "frames": [
            before,
            unchanged,
            {"error": reloading},
            reset,
            resumed,
            {"error": denied},
            restored,
        ],
        "files": [saved_file, fresh_file],
    }
    payload = json.dumps(result)
    assert (
        expected_digest not in payload and key not in payload and token not in payload
    )
    return result


async def restart(root, release, key):
    hass = await setup_core(root)
    try:
        assert await async_setup_component(hass, "config", {})
        [entry] = hass.config_entries.async_entries(DOMAIN)
        signal = existing_signal(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        assert entry.state is config_entries.ConfigEntryState.LOADED
        await check_single_entry(hass, entry)
        runtime = entry.runtime_data
        assert runtime.wifi_hardware is None and runtime.wifi_link is None
        check_automation(hass, entry, has_rise=False)
        async with ClientSession() as client:
            async with await login_ws(client, hass, GROUP_ID_USER) as ordinary:
                await ws_call(
                    ordinary,
                    1,
                    DOMAIN + "/snapshot",
                    view="summary",
                    error="unauthorized",
                )
            async with await login_ws(client, hass, GROUP_ID_ADMIN) as admin:
                ids = count(1)
                frames = await signal_frames(hass, entry, admin, ids, signal)
                for frame in frames:
                    check_disabled_radios(frame)
                    assert frame["feed_enabled"] and not frame["recent_rises"]
                    assert (
                        not frame["power_sources"]
                        and frame["receiver_health"]["state"] == "waiting"
                    )
                panel_digest = await installed_module(client, admin, ids)
                await check_running_module(root, client, admin, ids, panel_digest)
                initial = await ws_call(admin, next(ids), DOMAIN + "/snapshot")
            await send_rise(client, key)
            async with await login_ws(client, hass, GROUP_ID_ADMIN) as admin:
                resumed = await ws_call(admin, 1, DOMAIN + "/snapshot")
            for frame in (initial, resumed):
                assert "view" not in frame and "power" in frame and "sweep" in frame
                check_disabled_radios(frame)
            assert initial["alarm"] is None and not initial["recent_rises"]
            assert resumed["alarm"] is True and len(resumed["recent_rises"]) == 1
        check_automation(hass, entry, has_rise=True)
        [event] = runtime.recent_rises
        flow = await hass.config_entries.options.async_init(entry.entry_id)
        shown = form_values(flow)
        assert shown["use_bluetooth"] is False, (
            "Upgrade changed the Bluetooth preference"
        )
        assert shown["use_local_wifi"] is False, (
            "Upgrade changed an existing Wi-Fi preference"
        )
        assert shown["external_receivers"]["collector_enabled"] is True
        assert shown["external_receivers"]["expected_receivers"] == "legacy-option"
        assert shown["external_receivers"]["clear_receiver_watch"] is False
        assert "collector_key" not in shown["external_receivers"]
        collapsed = flow["data_schema"](
            {"use_bluetooth": False, "use_local_wifi": False}
        )
        assert collapsed == {
            key: value
            for key, value in shown.items()
            if key not in {"external_receivers", "signal_selection"}
        }
        fingerprint = entry_fingerprint(hass, entry)
        digest = entry.options["key_digest"]
        saved = await hass.config_entries.options.async_configure(
            flow["flow_id"], collapsed
        )
        assert saved["type"] == "create_entry"
        await asyncio.wait_for(hass.async_block_till_done(), 5)
        assert entry.state is config_entries.ConfigEntryState.LOADED
        assert entry_fingerprint(hass, entry) == fingerprint, (
            "Saving defaults changed prior settings"
        )
        assert entry.runtime_data.digest == digest, (
            "Saving defaults replaced the receiver key"
        )
        assert entry.runtime_data is runtime and list(runtime.recent_rises) == [event]
        check_automation(hass, entry, has_rise=True)
        assert component_files(root) == release.component
        installed = loader.async_get_loaded_integration(hass, DOMAIN)
        assert installed.manifest["version"] == release.tag[1:]
        panel = hass.data[frontend.DATA_PANELS][PANEL]
        digest = sha256(release.files[f"{COMPONENT}/panel.js"]).hexdigest()
        assert (
            panel.require_admin
            and panel.config["_panel_custom"]["module_url"]
            == f"/{DOMAIN}/panel.js?sha256={digest}"
        ), "Cold start did not reference the candidate panel bytes"
        assert panel_digest == digest
        async with ClientSession() as client:
            async with await login_ws(client, hass, GROUP_ID_ADMIN) as admin:
                settings = await settings_replay(
                    hass, entry, client, admin, key, signal
                )
        return {
            "fingerprint": fingerprint,
            "settings": settings,
            "frames": frames,
            "full": [initial, resumed],
            "panel_sha256": digest,
        }
    finally:
        await hass.async_stop(force=True)


def main():
    require_core()
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--current", required=True, type=Path)
    parser.add_argument("--previous", type=Path)
    parser.add_argument("--restart-config", type=Path)
    parser.add_argument(
        "--panel-replay",
        action="store_true",
        help="Write synthetic upgrade responses to stdout",
    )
    args = parser.parse_args()
    current = read_release(args.current)
    if args.restart_config is not None:
        root = args.restart_config.resolve()
        assert root.name == "config" and root.parent.parent == Path("/tmp")
        assert (
            root.parent.name.startswith("spectrum-release-") and args.previous is None
        )
        with redirect_stdout(sys.stderr):
            recording = asyncio.run(restart(root, current, sys.stdin.read(100)))
        print(json.dumps(recording, allow_nan=False))
        return
    if args.previous is None:
        parser.error("--previous is required for an upgrade rehearsal")
    before = read_release(args.previous)
    assert before.commit == PREVIOUS_COMMIT and current.commit != before.commit
    assert component_files(SRC) == current.component, (
        "Candidate runtime files must match the checked source"
    )
    with tempfile.TemporaryDirectory(dir="/tmp", prefix="spectrum-release-") as work:
        root = Path(work) / "config"
        root.mkdir()
        with redirect_stdout(sys.stderr):
            fingerprint, key, pending = asyncio.run(upgrade(root, before, current))
        restarted = subprocess.run(
            [
                sys.executable,
                "-B",
                __file__,
                "--current",
                str(args.current),
                "--restart-config",
                str(root),
            ],
            # Keep the disposable sender key out of arguments, logs and artifacts.
            input=key,
            capture_output=True,
            text=True,
            timeout=35,
            check=False,
        )
        if restarted.returncode:
            raise RuntimeError(
                f"Fresh Core process did not load the new component: {restarted.stderr[-1600:]}"
            )
        recording = json.loads(restarted.stdout)
        assert recording.pop("fingerprint") == fingerprint, (
            "Configuration changed across a cold restart"
        )
        print(
            "PASS: fresh Core loaded the candidate and kept the entry ID, options and credential digest",
            file=sys.stderr,
            flush=True,
        )
        print(
            "PASS: cold restart retained five entity identities and opt-outs, cleared old events and accepted a new rise",
            file=sys.stderr,
        )
        print(
            "PASS: running panel bytes survived a second replacement until restart",
            file=sys.stderr,
        )
        print(
            "PASS: installed HTTP options kept an event on save and retired it on a source change",
            file=sys.stderr,
        )
        if args.panel_replay:
            print(json.dumps({**recording, "pending": pending}, allow_nan=False))


if __name__ == "__main__":
    main()
