"""Exercise the pinned Core Marketplace installer with a fixture transport.

Use the network-isolated container and read-only source mount in verification.yml.
The catalog supplies a fixture commit; installed content is the checkout's
actual runtime bytes and manifest. This is not an Add-from-link or OAuth test.
"""

import asyncio
import json
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZipFile

from aiohttp import ClientSession
from core_target import require_core
from ha_fixture import form_values
from ha_lifecycle import check_failed_stop
from homeassistant import bootstrap, config_entries, loader
from homeassistant.components import frontend
from homeassistant.components.marketplace import base as marketplace
from homeassistant.components.marketplace.enums import RepositoryCategory
from homeassistant.components.marketplace.exceptions import MarketplaceError
from homeassistant.components.marketplace.repositories.base import RepositoryManifest
from homeassistant.components.marketplace.repositories.integration import (
    IntegrationRepository,
)
from homeassistant.components.marketplace.utils.url import (
    github_archive,
    github_raw_file,
)
from homeassistant.core import HomeAssistant

SRC = Path(__file__).resolve().parents[1]
DOMAIN = "spectrum_observatory"
COMPONENT = f"custom_components/{DOMAIN}"
MANIFEST = f"{COMPONENT}/manifest.json"
REPOSITORY = "offline-fixture/spectrum-observatory"
FIXTURE_COMMIT = "a" * 40
PANEL = "spectrum-observatory"


def component_files(root):
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted((root / COMPONENT).rglob("*"))
        if path.is_file() and "__pycache__" not in path.parts
    }


def repository_zip(work, files):
    """GitHub archives have one enclosing directory, not a flat component."""
    archive = work / "repository.zip"
    prefix = f"spectrum-observatory-{FIXTURE_COMMIT}/"
    with ZipFile(archive, "w", compression=ZIP_DEFLATED) as output:
        for name, data in files.items():
            output.writestr(prefix + name, data)
    return archive.read_bytes()


async def catalog_repository(hass, manifest, session):
    # Use the anonymous system flow before Core starts its network services or
    # Marketplace background sync. Feed the real catalog validator one entry.
    # Core's shared resolver requires multicast even for an unused session.
    with patch.object(marketplace, "async_get_clientsession", return_value=session):
        flow = await hass.config_entries.flow.async_init(
            "marketplace", context={"source": config_entries.SOURCE_SYSTEM}
        )
    assert flow["type"] == "create_entry", flow["type"]
    entry = flow["result"]
    assert entry.state is config_entries.ConfigEntryState.LOADED, entry.state
    manager = entry.runtime_data
    catalog = {
        "1": {
            "full_name": REPOSITORY,
            "description": "Offline install fixture",
            "etag_repository": "fixture",
            "last_fetched": 1,
            "last_updated": "1970-01-01T00:00:01Z",
            "last_commit": FIXTURE_COMMIT,
            "manifest": {},
            "manifest_name": manifest["name"],
            "domain": manifest["domain"],
        }
    }
    with patch.object(
        manager.data_client, "_async_fetch", return_value=(catalog, None)
    ):
        await manager.async_get_category_repositories_from_catalog(
            RepositoryCategory.INTEGRATION
        )
    repo = manager.repositories.get_by_full_name(REPOSITORY)
    assert isinstance(repo, IntegrationRepository)
    assert manager.repositories.is_default(repo.data.id)
    return repo


async def install(repo, work, manifest, files):
    metadata = github_raw_file(
        repository=REPOSITORY, ref=FIXTURE_COMMIT, path="hacs.json"
    )
    downloads = {
        metadata: files.get("hacs.json"),
        github_archive(repository=REPOSITORY, version=FIXTURE_COMMIT): repository_zip(
            work, files
        ),
        github_raw_file(
            repository=REPOSITORY, ref=FIXTURE_COMMIT, path=MANIFEST
        ): files[MANIFEST],
    }
    requested = []

    async def download(remote_file, **kwargs):
        requested.append(remote_file)
        return downloads[remote_file]

    root = work / "config"
    with patch.object(repo.marketplace, "async_download_file", new=download):
        try:
            # An explicit ref checks hacs.json even on the non-catalog fallback.
            await repo.async_install_repository(ref=FIXTURE_COMMIT)
        except MarketplaceError as err:
            if "hacs.json" in files:
                raise
            assert err.translation_key == "version_without_repository_manifest", err
            assert requested == [metadata, metadata], requested
            assert not repo.data.installed and not (root / COMPONENT).exists()
            raise
    assert "hacs.json" in files, "Installed without hacs.json"
    assert requested == list(downloads), requested
    assert repo.data.installed and repo.data.installed_commit == FIXTURE_COMMIT
    assert repo.data.installed_version is None
    assert isinstance(repo.repository_manifest, RepositoryManifest)
    assert repo.repository_manifest.name == json.loads(files["hacs.json"])["name"]
    assert not repo.repository_manifest.content_in_root
    assert repo.integration_manifest == manifest and repo.data.domain == DOMAIN
    assert repo.content.path.remote == COMPONENT
    assert Path(repo.content.path.local) == root / COMPONENT
    assert "hacs.json" in repo.treefiles and "README.md" in repo.treefiles


async def check_entry(hass, root, manifest):
    integration = (await loader.async_get_custom_components(hass))[DOMAIN]
    assert integration.file_path == root / COMPONENT
    assert integration.manifest["version"] == manifest["version"]
    flow = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert flow["type"] == "form" and flow["step_id"] == "user"
    defaults = form_values(flow)
    assert defaults["use_local_wifi"] is True, "Nearby Wi-Fi must be automatic on Linux"
    assert defaults["use_bluetooth"] is True
    assert "collector_enabled" not in defaults, (
        "Optional external receivers must not block first run"
    )
    assert defaults["external_receivers"]["collector_enabled"] is False
    assert "collector_key" not in defaults["external_receivers"]
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"],
        {
            "use_bluetooth": False,
            "use_ha_signal_strength": False,
            "use_mesh_diagnostics": False,
            "use_local_wifi": False,
        },
    )
    assert result["type"] == "create_entry", result["type"]
    entry = result["result"]
    assert entry.state is config_entries.ConfigEntryState.LOADED, entry.state
    assert "hassio" not in hass.config.components
    runtime = entry.runtime_data
    assert runtime.managed_signals is None and runtime.wifi_hardware is None
    paths = runtime.snapshot()["receiver_paths"]["rows"]
    assert runtime.mesh is None
    for kind, scope in (
        ("ha_signal", "ha_entity"),
        ("mesh_cache", "ha_mesh"),
        ("wifi_cache", "core"),
        ("ble_cache", "ha"),
    ):
        [path] = [row for row in paths if row["kind"] == kind]
        assert path["state"] == "disabled" and path["scope"] == scope
        assert path["source"] is path["at"] is path["basis"] is None
        if kind == "mesh_cache":
            assert path["family"] == "mesh"
    [wifi_interface] = [row for row in paths if row["kind"] == "wifi_interface"]
    assert wifi_interface["state"] == "disabled" and "counts" not in wifi_interface

    # A first visit to options must not restart even an all-off installation.
    # A real edit and a return to the setup values must both take effect.
    for enabled in (False, True, False):
        options = await hass.config_entries.options.async_init(entry.entry_id)
        fields = form_values(options)
        changed = fields["use_ha_signal_strength"] != enabled
        fields["use_ha_signal_strength"] = enabled
        saved = await hass.config_entries.options.async_configure(
            options["flow_id"], fields
        )
        assert saved["type"] == "create_entry"
        await asyncio.wait_for(hass.async_block_till_done(), 5)
        assert entry.state is config_entries.ConfigEntryState.LOADED
        assert (entry.runtime_data is not runtime) == changed
        runtime = entry.runtime_data
        assert (runtime.managed_signals is not None) == enabled
        assert runtime.current_options and not runtime.digest
    print("PASS: unchanged setup kept history in place and real edits reloaded")

    module = sys.modules[f"custom_components.{DOMAIN}.config_flow"]
    assert Path(module.__file__) == root / COMPONENT / "config_flow.py"
    panel = hass.data[frontend.DATA_PANELS][PANEL]
    url = panel.config["_panel_custom"]["module_url"]
    assert panel.require_admin and url.partition("?")[0] == f"/{DOMAIN}/panel.js"

    failed = []
    tick = type(runtime).async_tick

    def fail_after_tick(attempt):
        failed.append(attempt)
        tick(attempt)
        raise RuntimeError("Fixture failure after initial receiver scheduling")

    with patch.object(type(runtime), "async_tick", new=fail_after_tick):
        assert not await hass.config_entries.async_reload(entry.entry_id)
    assert entry.state is config_entries.ConfigEntryState.SETUP_ERROR, entry.state
    [failed_runtime] = failed
    assert DOMAIN not in hass.data, "Failed activation retained the singleton runtime"
    assert not frontend.async_panel_exists(hass, PANEL)
    assert not failed_runtime.ready and failed_runtime.receiver_timer is None
    assert (
        failed_runtime.refresh_task is not None and failed_runtime.refresh_task.done()
    )
    assert await hass.config_entries.async_reload(entry.entry_id)
    assert entry.state is config_entries.ConfigEntryState.LOADED
    assert entry.runtime_data is not failed_runtime
    assert frontend.async_panel_exists(hass, PANEL)
    print("PASS: failed activation released the panel and runtime; retry loaded")

    assert await hass.config_entries.async_unload(entry.entry_id)
    assert not frontend.async_panel_exists(hass, PANEL)
    await hass.config_entries.async_remove(entry.entry_id)
    assert hass.config_entries.async_get_entry(entry.entry_id) is None


async def run(work, session):
    component = component_files(SRC)
    manifest = json.loads(component[MANIFEST])
    assert manifest["domain"] == DOMAIN and manifest["config_flow"]
    assert component[f"{COMPONENT}/panel.js"]
    assert component[f"{COMPONENT}/translations/en.json"]
    files = {
        "README.md": (SRC / "README.md").read_bytes(),
        "hacs.json": (SRC / "hacs.json").read_bytes(),
        **component,
    }
    root = work / "config"
    root.mkdir()
    hass = HomeAssistant(str(root))
    try:
        # Set up only the Core services needed by the two flows, not default_config.
        hass.config.skip_pip = True
        loader.async_setup(hass)
        hass.config_entries = config_entries.ConfigEntries(hass, {})
        assert await bootstrap.async_load_base_functionality(hass)
        await bootstrap.async_process_ha_core_config(hass, {})
        assert DOMAIN not in await loader.async_get_custom_components(hass)
        repo = await catalog_repository(hass, manifest, session)
        print(
            f"Core: {DOMAIN} {manifest['version']}; commit without a release",
            flush=True,
        )
        negative = files.copy()
        del negative["hacs.json"]
        try:
            await install(repo, work, manifest, negative)
        except MarketplaceError as err:
            print(
                f"REJECTED: archive without hacs.json: {err.translation_key}",
                flush=True,
            )
            assert DOMAIN not in await loader.async_get_custom_components(hass)
        else:
            raise AssertionError("Marketplace accepted a missing repository manifest")

        await install(repo, work, manifest, files)
        assert not repo.pending_restart
        assert component_files(root) == component, "Installation differs from source"
        await check_entry(hass, root, manifest)
        await repo.uninstall()
        assert not repo.data.installed and not (root / COMPONENT).exists()
        await install(repo, work, manifest, files)
        assert component_files(root) == component, (
            "Reinstalled bytes differ from source"
        )
        await check_failed_stop(hass, disable=True)
        await repo.uninstall()
        assert not repo.data.installed and not (root / COMPONENT).exists()
        print(
            f"PASS: Marketplace installed {len(component)} files; loader, flow, "
            "panel, unload, uninstall and clean file reinstall"
        )
    finally:
        await hass.async_stop(force=True)


async def main():
    require_core()
    with tempfile.TemporaryDirectory(dir="/tmp", prefix="spectrum-market-") as temp:
        async with ClientSession() as session:
            await run(Path(temp), session)


if __name__ == "__main__":
    asyncio.run(main())
