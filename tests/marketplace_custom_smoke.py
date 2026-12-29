"""Verify Marketplace custom-link commands in Core with a GitHub HTTP fixture.

Run with the pinned, network-isolated Core image. The source candidate is
read-only and no real GitHub sign-in, credentials, or radio are used.
"""

import argparse
import asyncio
import io
import json
import re
import sys
import tempfile
from base64 import b64encode
from contextlib import redirect_stdout
from hashlib import sha256
from itertools import count
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from aiohttp import ClientSession, web
from core_target import require_core
from ha_fixture import check_single_entry, form_values, login_ws, ws_call
from ha_lifecycle import check_failed_stop
from homeassistant import config_entries, loader
from homeassistant.auth.const import GROUP_ID_ADMIN, GROUP_ID_USER
from homeassistant.bootstrap import async_setup_hass
from homeassistant.components.marketplace import base as marketplace
from homeassistant.components.marketplace.enums import RepositoryCategory
from homeassistant.const import CONF_TOKEN
from homeassistant.helpers import entity_registry
from homeassistant.runner import RuntimeConfig
from marketplace_panel import (
    bluetooth_frames,
    existing_signal,
    installed_module,
    mesh_frames,
    signal_frames,
    wifi_frames,
)
from marketplace_smoke import (
    COMPONENT,
    DOMAIN,
    MANIFEST,
    PANEL,
    SRC,
    check_entry,
    component_files,
)
from yarl import URL

SLUG = "strmt7/ha-spectrum-sentinel"
LINK = f"https://github.com/{SLUG}"
API = f"/api.github.com/repos/{SLUG}"
ADD = "marketplace/repositories/add"
BRANCH = "main"
BRANCH_ZIP = f"/github.com/{SLUG}/archive/refs/heads/{BRANCH}.zip"
FIXTURE_CREDENTIAL = "fixture-not-a-credential"
REPLAY_HOSTS = {
    "api.github.com",
    "data-v2.hacs.xyz",
    "github.com",
    "raw.githubusercontent.com",
}
LIMIT = 16 * 1024 * 1024


def load_candidate(directory):
    receipt = json.loads((directory / "candidate.json").read_bytes())
    commit, tree, archive = receipt["commit"], receipt["tree"], receipt["archive"]
    assert receipt["schema"] == 1 and re.fullmatch(r"[a-f0-9]{40}", commit)
    assert re.fullmatch(r"[a-f0-9]{40}", tree) and tree != commit
    assert re.fullmatch(
        r"spectrum-sentinel-[0-9]+\.[0-9]+\.[0-9]+-source\.zip", archive["name"]
    )
    with (directory / archive["name"]).open("rb") as stream:
        raw = stream.read(LIMIT + 1)
    assert len(raw) == archive["bytes"] <= LIMIT
    assert sha256(raw).hexdigest() == archive["sha256"]
    prefix = f"ha-spectrum-sentinel-{commit}/"
    with ZipFile(io.BytesIO(raw)) as z:
        members = [member for member in z.infolist() if not member.is_dir()]
        assert len(members) == archive["files"] <= 512
        assert sum(m.file_size for m in members) <= LIMIT
        assert all(m.filename.startswith(prefix) for m in members)
        files = {m.filename.removeprefix(prefix): z.read(m) for m in members}
    assert len(files) == archive["files"]
    assert {
        p: b for p, b in files.items() if p.startswith(COMPONENT + "/")
    } == component_files(SRC)
    assert files["hacs.json"] == (SRC / "hacs.json").read_bytes()
    return commit, tree, raw, files


class Replay:
    """Replay only the public metadata, files and archive used by the test."""

    def __init__(self, commit, tree, archive, files):
        self.commit = commit
        self.tree = tree
        self.archive = archive
        self.files = files
        self.include_manifest = True
        self.requests = []
        self.unexpected = []

    async def serve(self, request):
        path = request.path
        query = list(request.query.items())
        self.requests.append((path, query))
        if path.startswith("/data-v2.hacs.xyz/"):
            # A custom link must work with an empty catalog.
            return web.json_response({})
        if path == "/api.github.com/rate_limit":
            return web.json_response(
                {
                    "resources": {
                        "core": {"limit": 5000, "remaining": 4999, "reset": 1800000000}
                    }
                }
            )
        if path == API or path.startswith(API + "/"):
            # Verify the native client carries the synthetic credential. The
            # warning/connection failures must not reach a repository endpoint.
            scheme, _, credential = request.headers.get("Authorization", "").partition(
                " "
            )
            if (
                scheme.lower() not in {"bearer", "token"}
                or credential != FIXTURE_CREDENTIAL
            ):
                self.unexpected.append((path, "missing fixture authentication"))
                raise web.HTTPUnauthorized()
        if path == API and not query:
            return web.json_response(
                {
                    "id": 123456,
                    "name": "ha-spectrum-sentinel",
                    "full_name": SLUG,
                    "description": "Offline Spectrum Sentinel fixture",
                    "default_branch": BRANCH,
                    "private": False,
                    "archived": False,
                    "disabled": False,
                    "fork": False,
                    "owner": {"login": SLUG.split("/")[0]},
                    "pushed_at": "2026-12-16T00:00:00Z",
                    "stargazers_count": 0,
                    "topics": [],
                    "html_url": LINK,
                }
            )
        if path == API + "/releases" and not query:
            return web.json_response([])
        if path == f"{API}/branches/{BRANCH}" and not query:
            return web.json_response({"name": BRANCH, "commit": {"sha": self.commit}})
        if path == f"{API}/git/trees/{BRANCH}" and query == [("recursive", "true")]:
            # Core only needs these tree entry fields to validate its content paths.
            tree: list[dict[str, int | str]] = [
                {"path": directory, "type": "tree", "mode": "040000"}
                for directory in (
                    "custom_components",
                    COMPONENT,
                    f"{COMPONENT}/brand",
                    f"{COMPONENT}/translations",
                )
            ]
            tree += [
                {"path": name, "type": "blob", "mode": "100644", "size": len(content)}
                for name, content in self.files.items()
                if self.include_manifest or name != "hacs.json"
            ]
            return web.json_response(
                {"sha": self.tree, "truncated": False, "tree": tree}
            )
        if path.startswith(API + "/contents/") and query == [("ref", BRANCH)]:
            name = path.removeprefix(API + "/contents/")
            if name in {"hacs.json", MANIFEST}:
                if name == "hacs.json" and not self.include_manifest:
                    raise web.HTTPNotFound()
                content = self.files[name]
                return web.json_response(
                    {
                        "name": name.rsplit("/", 1)[-1],
                        "path": name,
                        "type": "file",
                        "encoding": "base64",
                        "size": len(content),
                        "content": b64encode(content).decode("ascii"),
                    }
                )
        if path.startswith(f"/raw.githubusercontent.com/{SLUG}/"):
            ref, _, name = path.removeprefix(
                f"/raw.githubusercontent.com/{SLUG}/"
            ).partition("/")
            if (
                ref in {BRANCH, self.commit[:7]}
                and name in {"README.md", "hacs.json", MANIFEST}
                and not query
            ):
                if name == "hacs.json" and not self.include_manifest:
                    raise web.HTTPNotFound()
                return web.Response(body=self.files[name])
        if path == f"/github.com/{SLUG}/archive/refs/tags/{BRANCH}.zip" and not query:
            raise web.HTTPNotFound()
        if path == BRANCH_ZIP and not query:
            return web.Response(body=self.archive, content_type="application/zip")
        self.unexpected.append((path, query))
        return web.json_response({"message": "Unexpected fixture path"}, status=404)


async def setup_defaults(hass):
    flow = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert flow["type"] == "form" and flow["step_id"] == "user"
    defaults = form_values(flow)
    for field in (
        "use_bluetooth",
        "use_ha_signal_strength",
        "use_mesh_diagnostics",
        "use_local_wifi",
    ):
        assert defaults[field] is True, field
    assert defaults["external_receivers"]["collector_enabled"] is False
    result = await hass.config_entries.flow.async_configure(flow["flow_id"], defaults)
    assert result["type"] == "create_entry", result["type"]
    entry = result["result"]
    assert entry.state is config_entries.ConfigEntryState.LOADED, entry.state
    assert not entry.runtime_data.digest
    return entry


async def ready_entry(hass):
    """Wait for the first independent checks before changing simulated inputs."""
    entry = await setup_defaults(hass)
    runtime = entry.runtime_data
    await asyncio.wait_for(
        asyncio.gather(
            runtime.refresh_task, runtime.wifi_hardware_task, runtime.wifi_link_task
        ),
        10,
    )
    return entry


async def remove_entry(hass, entry, admin, ids):
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.config_entries.async_remove(entry.entry_id)
    assert PANEL not in await ws_call(admin, next(ids), "get_panels")


async def first_use(hass, client, admin, ids):
    """Keep the first checks for different installations independent."""
    entry = await ready_entry(hass)
    await check_single_entry(hass, entry)
    digest = await installed_module(client, admin, ids)
    empty = await ws_call(admin, next(ids), DOMAIN + "/snapshot", view="summary")
    assert empty["alarm"] is None and not empty["feed_enabled"]
    assert not empty["power_sources"] and not empty["recent_rises"]
    paths = empty["receiver_paths"]["rows"]
    assert all(row["state"] != "reported" for row in paths)
    [signal] = [row for row in paths if row["kind"] == "ha_signal"]
    assert signal["state"] == "waiting" and signal["source"] is None
    assert signal["at"] is None and "signal_dbm" not in signal
    assert empty["ble"]["state"] == "not_setup"
    [cache] = [row for row in paths if row["kind"] == "wifi_cache"]
    assert cache["state"] == "no_interface"
    bluetooth = await bluetooth_frames(hass, entry, admin, ids)
    await remove_entry(hass, entry, admin, ids)
    print(
        "PASS: Marketplace defaults without adapters had no measured power or signals"
    )

    entry = await ready_entry(hass)
    wifi = await wifi_frames(hass, entry, admin, ids)
    await remove_entry(hass, entry, admin, ids)

    entry = await ready_entry(hass)
    mesh = await mesh_frames(hass, entry, client, admin, ids)
    await remove_entry(hass, entry, admin, ids)

    key = existing_signal(hass)
    entry = await setup_defaults(hass)
    assert await installed_module(client, admin, ids) == digest
    frames = await signal_frames(hass, entry, admin, ids, key)

    await remove_entry(hass, entry, admin, ids)
    hass.states.async_remove(key)
    entity_registry.async_get(hass).async_remove(key)
    print(
        "PASS: Marketplace defaults followed an existing signal through loss and recovery"
    )
    return {
        "panel_sha256": digest,
        "empty": empty,
        "frames": frames,
        "bluetooth": bluetooth,
        "wifi": wifi,
        "mesh": mesh,
    }


async def exercise(config, replay, session, origin):
    forward = session._request

    async def request(method, url, **kwargs):
        target = URL(url)
        assert (
            method.upper() in {"GET", "HEAD"}
            and target.scheme == "https"
            and target.host in REPLAY_HOSTS
            and target.port == 443
        )
        return await forward(
            method,
            URL(f"{origin}/{target.host}{target.raw_path_qs}", encoded=True),
            **kwargs,
        )

    with (
        patch.object(marketplace, "async_get_clientsession", return_value=session),
        patch.object(session, "_request", new=request),
    ):
        hass = await async_setup_hass(
            RuntimeConfig(config_dir=str(config), skip_pip=True)
        )
        assert hass is not None
        try:
            flow = await hass.config_entries.flow.async_init(
                "marketplace", context={"source": config_entries.SOURCE_SYSTEM}
            )
            assert flow["type"] == "create_entry", flow["type"]
            entry = flow["result"]
            assert entry.state is config_entries.ConfigEntryState.LOADED
            manager = entry.runtime_data
            assert await loader.async_get_custom_components(hass) == {}
            await hass.async_start()
            fields = {"repository": LINK, "category": "integration"}
            async with (
                ClientSession() as client,
                await login_ws(client, hass, GROUP_ID_ADMIN) as admin,
            ):
                async with await login_ws(client, hass, GROUP_ID_USER) as ordinary:
                    await ws_call(ordinary, 1, ADD, error="unauthorized", **fields)
                ids = count(1)
                await ws_call(
                    admin, next(ids), ADD, error="warning_not_accepted", **fields
                )
                await ws_call(admin, next(ids), "marketplace/warning/accept")
                await ws_call(
                    admin, next(ids), ADD, error="github_not_connected", **fields
                )
                assert manager.repositories.get_by_full_name(SLUG) is None
                # Load the same entry shape as a completed connection, with no
                # token exchange. Native Core rebuilds its real GitHub client.
                hass.config_entries.async_update_entry(
                    entry, data={**entry.data, CONF_TOKEN: FIXTURE_CREDENTIAL}
                )
                assert await hass.config_entries.async_reload(entry.entry_id)
                manager = entry.runtime_data
                assert manager.github_connected
                replay.include_manifest = False
                missing_id = next(ids)
                await admin.send_json({"id": missing_id, "type": ADD, **fields})
                missing = await admin.receive_json(timeout=6)
                assert missing["id"] == missing_id and not missing["success"], missing
                assert missing["error"]["code"] == "add_failed", missing
                assert (
                    missing["error"]["translation_key"]
                    == "repository_manifest_not_in_root"
                ), missing
                assert (
                    manager.repositories.get_by_full_name(SLUG) is None
                    and not (config / COMPONENT).exists()
                )
                replay.include_manifest = True
                await ws_call(admin, next(ids), ADD, **fields)
                repo = manager.repositories.get_by_full_name(SLUG)
                assert (
                    repo is not None
                    and repo.data.category is RepositoryCategory.INTEGRATION
                )
                assert repo.data.id in manager.common.custom_repositories
                assert repo.data.default_branch == BRANCH
                assert (
                    not manager.repositories.is_default(repo.data.id)
                    and repo.data.last_version is None
                )
                await ws_call(
                    admin,
                    next(ids),
                    "marketplace/repository/install",
                    repository=repo.data.id,
                )
                assert repo.data.installed and repo.data.installed_version is None
                assert repo.data.installed_commit == replay.commit[:7]
                assert not repo.pending_restart
                assert component_files(config) == component_files(SRC)
                recording = await first_use(hass, client, admin, ids)
                await check_entry(hass, config, json.loads(replay.files[MANIFEST]))
                await check_failed_stop(hass, disable=False)
                assert PANEL not in await ws_call(admin, next(ids), "get_panels")
                await ws_call(
                    admin,
                    next(ids),
                    DOMAIN + "/snapshot",
                    view="summary",
                    error="not_loaded",
                )
                await ws_call(
                    admin,
                    next(ids),
                    "marketplace/repository/uninstall",
                    repository=repo.data.id,
                )
                assert not repo.data.installed and not (config / COMPONENT).exists()
                return recording
        finally:
            await hass.async_stop(force=True)


async def run(work, replay):
    app = web.Application()
    app.router.add_route("*", "/{path:.*}", replay.serve)
    runner = web.AppRunner(app)
    await runner.setup()
    try:
        await web.TCPSite(runner, "127.0.0.1", 0).start()
        [(host, port)] = runner.addresses
        assert host == "127.0.0.1"
        config = work / "config"
        config.mkdir()
        (config / "configuration.yaml").write_text(
            "homeassistant:\n  name: Custom link test\nhttp:\n  server_host: 127.0.0.1\nfrontend:\n",
            encoding="utf-8",
        )
        async with ClientSession() as session:
            recording = await exercise(
                config, replay, session, f"http://127.0.0.1:{port}"
            )
        assert not replay.unexpected, replay.unexpected
        assert (API + "/releases", []) in replay.requests
        assert (BRANCH_ZIP, []) in replay.requests
    finally:
        await runner.cleanup()
    print(
        "PASS: real Marketplace Add from link, default-branch install, setup and uninstall with GitHub transport replay"
    )
    return recording


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--panel-replay",
        action="store_true",
        help="Write synthetic sidebar frames to stdout",
    )
    args = parser.parse_args()
    require_core()
    replay = Replay(*load_candidate(Path("/candidate")))
    with tempfile.TemporaryDirectory(
        dir="/tmp", prefix="spectrum-custom-link-"
    ) as work:
        with redirect_stdout(sys.stderr):
            recording = asyncio.run(run(Path(work), replay))
    if args.panel_replay:
        print(json.dumps(recording, allow_nan=False))


if __name__ == "__main__":
    main()
