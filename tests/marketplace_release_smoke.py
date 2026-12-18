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
from dataclasses import dataclass
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path
from unittest.mock import patch
from zipfile import ZIP_STORED, ZipFile

from aiohttp import ClientSession
from homeassistant import bootstrap, config_entries, loader
from homeassistant.components import frontend
from homeassistant.components.marketplace.enums import RepositoryCategory
from homeassistant.components.marketplace.exceptions import MarketplaceError
from homeassistant.components.marketplace.utils.url import (
    github_archive,
    github_raw_file,
)
from homeassistant.core import HomeAssistant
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

PINNED_CORE = "2026.12.2"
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


async def configure_previous(hass):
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
    return entry


def entry_fingerprint(entry):
    state = {
        "entry_id": entry.entry_id,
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
            entry = await configure_previous(hass)
            running = entry.runtime_data
            fingerprint = entry_fingerprint(entry)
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
            assert entry_fingerprint(entry) == fingerprint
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
                and entry_fingerprint(entry) == fingerprint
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
                and entry_fingerprint(entry) == fingerprint
            )
            print(
                f"PASS: stable {current.tag} wrote exact bytes and marked restart required",
                flush=True,
            )
            return fingerprint
    finally:
        await hass.async_stop(force=True)


async def restart(root, release):
    hass = await setup_core(root)
    try:
        [entry] = hass.config_entries.async_entries(DOMAIN)
        assert await hass.config_entries.async_setup(entry.entry_id)
        assert entry.state is config_entries.ConfigEntryState.LOADED
        flow = await hass.config_entries.options.async_init(entry.entry_id)
        shown = flow["data_schema"]({})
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
        assert collapsed == shown, (
            "Collapsed form lost existing receiver or passive options"
        )
        fingerprint = entry_fingerprint(entry)
        digest = entry.options["key_digest"]
        saved = await hass.config_entries.options.async_configure(
            flow["flow_id"], shown
        )
        assert saved["type"] == "create_entry"
        await asyncio.wait_for(hass.async_block_till_done(), 5)
        assert entry.state is config_entries.ConfigEntryState.LOADED
        assert entry_fingerprint(entry) == fingerprint, (
            "Saving defaults changed prior settings"
        )
        assert entry.runtime_data.digest == digest, (
            "Saving defaults replaced the receiver key"
        )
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
        return entry_fingerprint(entry)
    finally:
        await hass.async_stop(force=True)


def main():
    if not __debug__ or SRC != Path("/src") or version("homeassistant") != PINNED_CORE:
        raise RuntimeError(
            "Run in the pinned, isolated Core test container with assertions enabled"
        )
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--current", required=True, type=Path)
    parser.add_argument("--previous", type=Path)
    parser.add_argument("--restart-config", type=Path)
    args = parser.parse_args()
    current = read_release(args.current)
    if args.restart_config is not None:
        root = args.restart_config.resolve()
        assert root.name == "config" and root.parent.parent == Path("/tmp")
        assert (
            root.parent.name.startswith("spectrum-release-") and args.previous is None
        )
        print(json.dumps(asyncio.run(restart(root, current)), sort_keys=True))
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
        fingerprint = asyncio.run(upgrade(root, before, current))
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
            capture_output=True,
            text=True,
            timeout=35,
            check=False,
        )
        if restarted.returncode:
            raise RuntimeError(
                f"Fresh Core process did not load the new component: {restarted.stderr[-1600:]}"
            )
        assert json.loads(restarted.stdout) == fingerprint, (
            "Configuration changed across a cold restart"
        )
        print(
            "PASS: fresh Core loaded the candidate and kept the entry ID, options and credential digest",
            flush=True,
        )


if __name__ == "__main__":
    main()
