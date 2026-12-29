"""Home Assistant history, automation entities and config entry lifecycle tests."""

import asyncio
import json
import secrets
import sys
import time
from contextlib import asynccontextmanager
from hashlib import sha256
from types import SimpleNamespace
from unittest.mock import patch

import probatio
from ha_fixture import (
    ABSENT_EVIDENCE,
    DOMAIN,
    EVIDENCE_COMMAND,
    ORIGIN,
    form_values,
    ws_call,
)
from homeassistant import config_entries
from homeassistant.components import frontend
from homeassistant.const import Platform
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry


async def check_rise_retention(hass, entry, admin, ids):
    """Populate real detections without a wall-clock wait between fixtures."""
    runtime = entry.runtime_data
    frame_type = sys.modules[f"custom_components.{DOMAIN}.power"].SpectrumFrame
    now, steady = time.time(), time.monotonic()
    oldest = None
    edges = 0
    windows = 8 + 25 * 4
    for index in range(windows):
        at = now - (windows - 1 - index) / 8
        quiet = index < 8 or (index - 8) % 4 == 0
        frame = frame_type.from_json(
            {
                "source": "isolated",
                "measured_at": at,
                "start_hz": 2_400_000_000,
                "step_hz": 10_000,
                "unit": "dB relative",
                "values_db": [-83, -81] if quiet else [-51, -53],
            },
            now,
        )
        if (rise := runtime.power.accept(frame, now, steady_now=steady)) is not None:
            runtime.async_record_power_rise(rise, now)
            edges += 1
            if oldest is None:
                first = await ws_call(admin, next(ids), DOMAIN + "/snapshot")
                [row] = first["recent_rises"]
                oldest = row["evidence_id"]
    assert edges == 25 and oldest is not None
    history = await ws_call(admin, next(ids), DOMAIN + "/snapshot")
    retained = [row["evidence_id"] for row in history["recent_rises"]]
    assert len(retained) == len(set(retained)) == 24 and oldest not in retained
    # First-run preferences live in entry.data. Even an identical copy in
    # entry.options would trigger a reload and discard all 24 events.
    before = entry.options
    assert not before
    for collapsed in (True, False):
        flow = await hass.config_entries.options.async_init(entry.entry_id)
        fields = form_values(flow)
        if collapsed:
            fields.pop("external_receivers")
            fields.pop("signal_selection")
        result = await hass.config_entries.options.async_configure(
            flow["flow_id"], fields
        )
        assert result["type"] == "create_entry"
        await asyncio.wait_for(hass.async_block_till_done(), 5)
        assert entry.runtime_data is runtime, (
            "Unchanged options reloaded the integration"
        )
        assert entry.options is before and runtime.current_options
        current = await ws_call(admin, next(ids), DOMAIN + "/snapshot", view="summary")
        assert [row["evidence_id"] for row in current["recent_rises"]] == retained
    print(
        "PASS: unchanged initial options preserved the running receiver and 24 events"
    )
    await ws_call(
        admin, next(ids), EVIDENCE_COMMAND, error="not_found", evidence_id=oldest
    )
    export = await ws_call(admin, next(ids), EVIDENCE_COMMAND, evidence_id=retained[0])
    recorded = history["recent_rises"][0].copy()
    assert recorded.pop("evidence_id") == export["evidence_id"]
    recorded.pop("radio_context")
    assert recorded == export["rise"]
    assert export["spectrum"] == {
        "start_hz": 2_400_000_000,
        "step_hz": 10_000,
        "unit": "dB relative",
        "values_db": [-51, -53],
        "reference_db": [-83, -81],
        "peak_hold_db": None,
        "acquisition": None,
    }, export
    print(
        "PASS: exactly 24 rises retained; evicted ID rejected and unreported capture metadata stays null"
    )


async def assert_superseded_form(hass, entry, flow, submitted):
    """A form opened against an earlier mapping must not commit or reload."""
    before = entry.options
    runtime = entry.runtime_data
    result = await hass.config_entries.options.async_configure(
        flow["flow_id"], submitted
    )
    assert result["type"] == "abort" and result["reason"] == "options_changed"
    assert result.get("description_placeholders") is None
    assert "data" not in result and "data_schema" not in result
    assert entry.options is before and entry.runtime_data is runtime


@asynccontextmanager
async def pending_reports(client, runtime, key, reports):
    """Pause both local uploads after admission, before the final body byte."""
    admitted = set()
    waiting = asyncio.Event()
    release = asyncio.Event()
    admit = runtime.admit

    def observe_admission(*, telemetry):
        accepted = admit(telemetry=telemetry)
        if accepted:
            admitted.add(telemetry)
            if admitted == {False, True}:
                waiting.set()
        return accepted

    async def upload(route, payload):
        async def chunks():
            body = json.dumps(payload).encode()
            yield body[:-1]
            await release.wait()
            yield body[-1:]

        async with client.post(
            f"{ORIGIN}/api/{DOMAIN}/{route}",
            data=chunks(),
            headers={"X-Spectrum-Key": key, "Content-Type": "application/json"},
        ) as response:
            assert response.status == 404, (route, response.status)

    with patch.object(runtime, "admit", new=observe_admission):
        async with asyncio.TaskGroup() as uploads:
            for route, payload in reports:
                uploads.create_task(upload(route, payload))
            await asyncio.wait_for(waiting.wait(), 2)
            try:
                yield
            finally:
                release.set()


async def check_collector_rotation(hass, client, entry, old_key, admin, ids):
    new_key = secrets.token_urlsafe(32)
    new_digest = sha256(new_key.encode("ascii")).hexdigest()
    runtime = entry.runtime_data
    options = {**(entry.options or entry.data), "key_digest": new_digest}
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    shown = form_values(flow)
    sender = shown["external_receivers"]
    assert sender["collector_enabled"] and "collector_key" not in sender
    assert sender["clear_receiver_watch"] is False
    invalid = await hass.config_entries.options.async_configure(
        flow["flow_id"],
        {
            **shown,
            "external_receivers": {
                **sender,
                "expected_receivers": "bad id",
                "collector_key": new_key,
            },
        },
    )
    assert invalid["type"] == "form"
    assert invalid["errors"]["expected_receivers"] == "invalid_receiver_id"
    assert "collector_key" not in form_values(invalid)["external_receivers"]
    assert (
        entry.runtime_data is runtime
        and runtime.digest == sha256(old_key.encode("ascii")).hexdigest()
    )
    # Another open copy has an invalid submission in progress when the
    # first form commits. Correcting it later must not replace the new key.
    retry_flow = await hass.config_entries.options.async_init(entry.entry_id)
    retry_input = form_values(retry_flow)
    retry_input["external_receivers"]["expected_receivers"] = "bad id"
    retry = await hass.config_entries.options.async_configure(
        retry_flow["flow_id"], retry_input
    )
    assert retry["type"] == "form" and retry["errors"]["base"] == "invalid_receiver_id"
    retry_input["external_receivers"].update(
        expected_receivers="other", collector_key=old_key
    )
    sender["collector_key"] = new_key
    power = {
        "source": "rotated-fixture",
        "measured_at": time.time(),
        "start_hz": 100_000_000,
        "step_hz": 1_000,
        "unit": "dBFS",
        "values_db": [-80.0, -78.0],
    }
    telemetry = {
        "kind": "radio_telemetry",
        "version": 1,
        "source": "rotated-fixture",
        "medium": "example-fsk",
        "measured_at": time.time(),
        "window_s": 1,
        "metrics": {"snr_db": 15},
    }
    reports = (("power", power), ("telemetry", telemetry))
    async with pending_reports(client, runtime, old_key, reports):
        saved = await hass.config_entries.options.async_configure(
            flow["flow_id"], shown
        )
        assert saved["type"] == "create_entry" and dict(entry.options) == options
        assert not runtime.digest, "A committed key change left the prior feed active"
    await asyncio.wait_for(hass.async_block_till_done(), 5)
    assert entry.runtime_data is not runtime and entry.runtime_data.digest == new_digest
    assert new_key not in json.dumps(dict(entry.options))
    await assert_superseded_form(hass, entry, retry_flow, retry_input)
    assert entry.runtime_data.digest == new_digest
    fresh = await ws_call(admin, next(ids), DOMAIN + "/snapshot", view="summary")
    assert not fresh["power_sources"] and not fresh["radio_sources"]
    assert not fresh["recent_rises"]
    for route, payload in reports:
        payload["measured_at"] = time.time()
        endpoint = f"{ORIGIN}/api/{DOMAIN}/{route}"
        for key, expected in ((old_key, 403), (new_key, 202)):
            async with client.post(
                endpoint, json=payload, headers={"X-Spectrum-Key": key}
            ) as reply:
                assert reply.status == expected, (
                    route,
                    reply.status,
                    await reply.text(),
                )
    runtime = entry.runtime_data
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    shown = form_values(flow)
    stale_enabled = await hass.config_entries.options.async_init(entry.entry_id)
    restored_copy = await hass.config_entries.options.async_init(entry.entry_id)
    restored_input = form_values(restored_copy)
    restored_input["external_receivers"]["clear_receiver_watch"] = True
    stale_input = form_values(stale_enabled)
    stale_input["external_receivers"]["collector_key"] = new_key
    # Neither a browser-autofilled key nor an invalid watch edit can veto revocation.
    shown["external_receivers"].update(
        collector_enabled=False, collector_key=new_key, expected_receivers="bad id"
    )
    for _, payload in reports:
        payload["measured_at"] = time.time()
    async with pending_reports(client, runtime, new_key, reports):
        saved = await hass.config_entries.options.async_configure(
            flow["flow_id"], shown
        )
        assert saved["type"] == "create_entry"
        assert dict(entry.options) == {**options, "key_digest": ""}
        assert not runtime.digest, (
            "Disabling the feed left the prior credential effective"
        )
    await asyncio.wait_for(hass.async_block_till_done(), 5)
    assert entry.runtime_data is not runtime and not entry.runtime_data.digest
    await assert_superseded_form(hass, entry, stale_enabled, stale_input)
    disabled = await ws_call(
        admin, next(ids), DOMAIN + "/snapshot", view="power", source="rotated-fixture"
    )
    assert disabled["power"] is None and not disabled["power_sources"]
    assert disabled["receiver_health"]["state"] == "disabled"
    assert all(
        row["state"] == "disabled" for row in disabled["receiver_health"]["receivers"]
    )
    for route in ("power", "telemetry"):
        async with client.post(
            f"{ORIGIN}/api/{DOMAIN}/{route}", headers={"X-Spectrum-Key": new_key}
        ) as reply:
            assert reply.status == 404, (route, reply.status)
    # Once disabled, normal validation applies. No implicit reuse of the revoked key.
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    shown = form_values(flow)
    sender = shown["external_receivers"]
    assert sender["expected_receivers"] == "isolated"
    assert not sender["collector_enabled"] and "collector_key" not in sender
    sender["expected_receivers"] = "bad id"
    rejected = await hass.config_entries.options.async_configure(flow["flow_id"], shown)
    assert (
        rejected["type"] == "form"
        and rejected["errors"]["base"] == "invalid_receiver_id"
    )
    sender.update(collector_enabled=True, expected_receivers="isolated")
    rejected = await hass.config_entries.options.async_configure(flow["flow_id"], shown)
    assert rejected["type"] == "form"
    assert (
        rejected["errors"]["collector_key"]
        == rejected["errors"]["base"]
        == "missing_key"
    )
    assert not entry.runtime_data.digest
    sender["collector_key"] = new_key
    saved = await hass.config_entries.options.async_configure(flow["flow_id"], shown)
    assert saved["type"] == "create_entry" and dict(entry.options) == options
    await asyncio.wait_for(hass.async_block_till_done(), 5)
    runtime = entry.runtime_data
    assert runtime.digest == new_digest
    # Values are back to the original set, but the form predates disablement.
    await assert_superseded_form(hass, entry, restored_copy, restored_input)
    print(
        "PASS: malformed watch edits cannot block revocation or silently restore input"
    )

    # A pending clear must not apply to a later replacement list.
    stale_watch = await hass.config_entries.options.async_init(entry.entry_id)
    clear_input = form_values(stale_watch)
    clear_input["external_receivers"]["clear_receiver_watch"] = True

    # Clearing the watch is independent of disabling input and is never persisted as a flag.
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    shown = form_values(flow)
    unchanged = await hass.config_entries.options.async_init(entry.entry_id)
    before = entry.options
    noop = await hass.config_entries.options.async_configure(
        unchanged["flow_id"], form_values(unchanged)
    )
    assert noop["type"] == "create_entry" and entry.options is before
    shown["external_receivers"].update(
        clear_receiver_watch=True, expected_receivers="bad id"
    )
    shown["external_receivers"]["collector_key"] = "too-short"
    retry = await hass.config_entries.options.async_configure(flow["flow_id"], shown)
    assert retry["type"] == "form" and retry["errors"]["base"] == "invalid_key"
    assert entry.options is before and entry.runtime_data is runtime
    fields = probatio.to_field_list(
        retry["data_schema"], custom_serializer=cv.custom_serializer
    )
    section = next(field for field in fields if field["name"] == "external_receivers")
    assert section["expanded"] and "too-short" not in json.dumps(fields)
    controls = {field["name"]: field for field in section["schema"]}
    assert controls["clear_receiver_watch"].get("description") == {
        "suggested_value": True
    }
    assert controls["expected_receivers"]["default"] == "bad id"
    # An omitted checkbox must not clear a watch, even after a retry.
    shown = form_values(retry)
    sender = shown["external_receivers"]
    assert sender.pop("clear_receiver_watch") is True
    assert not sender.get("clear_receiver_watch") and "collector_key" not in sender
    unchecked = await hass.config_entries.options.async_configure(
        flow["flow_id"], shown
    )
    assert unchecked["errors"]["base"] == "invalid_receiver_id"
    assert entry.options is before and entry.runtime_data is runtime
    shown["external_receivers"]["clear_receiver_watch"] = True
    saved = await hass.config_entries.options.async_configure(flow["flow_id"], shown)
    assert saved["type"] == "create_entry"
    assert dict(entry.options) == {**options, "expected_receivers": []}
    await asyncio.wait_for(hass.async_block_till_done(), 5)
    runtime = entry.runtime_data
    assert runtime.digest == new_digest
    cleared = await ws_call(admin, next(ids), DOMAIN + "/snapshot", view="summary")
    assert (
        cleared["feed_enabled"]
        and cleared["receiver_health"]["state"] == "not_configured"
    )
    assert cleared["receiver_health"]["receivers"] == []
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    shown = form_values(flow)
    assert "clear_receiver_watch" not in shown["external_receivers"]
    shown["external_receivers"]["expected_receivers"] = "rotated-fixture"
    print(
        "PASS: clearing a receiver watch preserves input and removes the one-time control"
    )
    saved = await hass.config_entries.options.async_configure(flow["flow_id"], shown)
    assert saved["type"] == "create_entry"
    assert dict(entry.options) == {**options, "expected_receivers": ["rotated-fixture"]}
    assert not runtime.digest, (
        "A previous configuration stayed active with the same key"
    )
    await asyncio.wait_for(hass.async_block_till_done(), 5)
    assert entry.runtime_data is not runtime and entry.runtime_data.digest == new_digest
    await assert_superseded_form(hass, entry, stale_watch, clear_input)
    assert entry.runtime_data.watch.expected == ("rotated-fixture",)
    print(
        "PASS: superseded options and validation retries preserve rotation, disablement and watch changes"
    )
    print("PASS: collector rotation and disablement revoke prior authorization")
    print("PASS: pending power and telemetry uploads retired on both changes")


def seed_automation_readings(hass, entry, integration):
    """Make every automation entity available, with both count timers running."""
    runtime = entry.runtime_data
    steady, now = time.monotonic(), time.time()
    runtime.wifi = {**runtime.wifi, "state": "fresh", "count": 3}
    runtime.wifi_checked = steady
    runtime.wifi_epoch = integration.observation_clock.suspend_epoch()
    runtime.ble.clear()
    runtime.ble.record(
        [SimpleNamespace(time=steady, rssi=-56)], scanners=1, at=now, steady=steady
    )
    frame_type = sys.modules[f"custom_components.{DOMAIN}.power"].SpectrumFrame
    for index in range(11):
        frame = frame_type.from_json(
            {
                "source": runtime.watch.expected[0],
                "measured_at": now - (10 - index) / 8,
                "start_hz": 2_400_000_000,
                "step_hz": 10_000,
                "unit": "dB relative",
                "values_db": [-83, -81] if index < 8 else [-51, -53],
            },
            now,
        )
        runtime.power.accept(frame, now, steady_now=steady)
    runtime.async_publish()
    runtime.async_schedule_receiver_timer()
    expected = {
        "wifi_observations": "3",
        "ble_advertisers": "1",
        "power_receivers": "1",
        "sustained_power_rise": "on",
        "expected_receiver_not_reporting": "off",
    }
    registry = entity_registry.async_get(hass)
    entities = {}
    for suffix, value in expected.items():
        platform = "binary_sensor" if value in ("on", "off") else "sensor"
        entity_id = registry.async_get_entity_id(
            platform, DOMAIN, f"{entry.entry_id}_{suffix}"
        )
        assert entity_id and hass.states.get(entity_id).state == value, suffix
        entities[suffix] = entity_id
    return entities


def count_entity(entry, suffix):
    """Locate a registered count listener without assuming listener order."""
    [entity] = [
        owner
        for listener in entry.runtime_data.listeners
        if (owner := getattr(listener, "__self__", None)) is not None
        and getattr(owner, "unique_id", None) == f"{entry.entry_id}_{suffix}"
    ]
    return entity


def reading_timers(entry):
    return (
        entry.runtime_data.receiver_timer,
        count_entity(entry, "wifi_observations")._timer,
        count_entity(entry, "ble_advertisers")._timer,
    )


async def check_refused_unload(hass, entry, integration, entities):
    """Keep the original runtime usable if platforms decline a manual unload."""
    runtime = entry.runtime_data
    source = runtime.managed_signals
    revision = source.revision
    assert source.active and revision
    before = {eid: hass.states.get(eid).state for eid in entities.values()}
    timers = reading_timers(entry)
    assert all(timer and not timer.cancelled() for timer in timers)

    async def refuse(manager, target, platforms):
        assert target is entry and platforms == integration.PLATFORMS
        assert not runtime.active and source.active
        assert all(hass.states.get(eid).state == "unavailable" for eid in before)
        assert all(timer.cancelled() for timer in timers)
        return False

    with patch.object(type(hass.config_entries), "async_unload_platforms", refuse):
        assert not await integration.async_remove_entry(hass, entry)
    assert entry.runtime_data is runtime and runtime.active
    assert source.active and source.revision == revision
    assert {eid: hass.states.get(eid).state for eid in before} == before
    assert all(timer and not timer.cancelled() for timer in reading_timers(entry))
    print("PASS: declined unload restored five readings and three expiry timers")


def pending_reads(runtime):
    return runtime.refresh_task, runtime.wifi_hardware_task, runtime.wifi_link_task


@asynccontextmanager
async def hold_observations(runtime, integration):
    """Wait for all three real background tasks to reach their fixture reads."""
    await asyncio.wait_for(asyncio.gather(*pending_reads(runtime)), 9)
    waiting = asyncio.Event()
    started = set()

    async def hold_read(*args, **kwargs):
        started.add(asyncio.current_task())
        if len(started) == 3:
            waiting.set()
        await asyncio.Event().wait()

    with (
        patch.object(integration, "read_wifi_cache", hold_read),
        patch.object(runtime.wifi_hardware, "async_refresh", hold_read),
        patch.object(runtime.wifi_link, "async_refresh", hold_read),
    ):
        runtime.async_tick()
        await asyncio.wait_for(waiting.wait(), 2)
        assert started == set(pending_reads(runtime)) and runtime._wifi_pending
        yield started


async def check_failed_stop(hass, *, disable):
    """Run last in a disposable Core. A failed platform needs a restart."""
    manager = hass.config_entries
    flow = await manager.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    fields = form_values(flow)
    fields["external_receivers"].update(
        collector_enabled=True,
        collector_key=secrets.token_hex(32),
        expected_receivers="fixture",
    )
    result = await manager.flow.async_configure(flow["flow_id"], fields)
    entry = result["result"]
    assert entry.state is config_entries.ConfigEntryState.LOADED
    runtime = entry.runtime_data
    integration = sys.modules[f"custom_components.{DOMAIN}.integration"]
    original = manager.async_unload_platforms
    observed = []

    async def decline(_manager, target, platforms):
        assert target is entry and platforms == integration.PLATFORMS
        # Core converts exceptions here into FAILED_UNLOAD too. Check the
        # observations outside the callback so a failed assertion can't pass.
        if not disable:
            assert await original(entry, [Platform.BINARY_SENSOR])
        observed.append(
            (runtime.managed_signals.active, runtime.active, len(runtime.listeners))
        )
        return False

    async with hold_observations(runtime, integration) as reads:
        entities = seed_automation_readings(hass, entry, integration)
        timers = reading_timers(entry)
        assert all(timer and not timer.cancelled() for timer in timers)
        assert runtime.managed_signals.active and runtime.digest
        assert frontend.async_panel_exists(hass, integration.PANEL)
        with patch.object(type(manager), "async_unload_platforms", decline):
            if disable:
                assert not await manager.async_set_disabled_by(
                    entry.entry_id, config_entries.ConfigEntryDisabler.USER
                )
                assert (
                    manager.async_get_entry(entry.entry_id) is entry
                    and entry.disabled_by
                )
            else:
                outcome = await manager.async_remove(entry.entry_id)
                assert outcome["require_restart"]
                assert manager.async_get_entry(entry.entry_id) is None
    assert observed == [(False, False, 5 if disable else 3)], observed
    assert entry.state is config_entries.ConfigEntryState.FAILED_UNLOAD
    assert not runtime.active and not runtime.digest, "Terminal entry still running"
    await asyncio.wait_for(hass.async_block_till_done(), 5)
    assert all(task.cancelled() for task in reads)
    assert not runtime._wifi_pending and reads == set(pending_reads(runtime))
    assert not frontend.async_panel_exists(hass, integration.PANEL)
    assert DOMAIN not in hass.data
    assert not runtime.managed_signals.active and not runtime.managed_signals.revision
    assert not runtime.ble.signal_history(time.monotonic())
    assert runtime.receiver_timer is None and all(timer.cancelled() for timer in timers)
    for entity_id in entities.values():
        state = hass.states.get(entity_id)
        assert state is None or state.state == "unavailable"
    tick = runtime._tick
    runtime.async_tick()
    assert runtime._tick == tick
    if disable:
        assert (await manager.async_remove(entry.entry_id))["require_restart"]
    action = "disable" if disable else "removal"
    print(f"PASS: {action} retired observations despite a failed platform unload")


@asynccontextmanager
async def hold_reload(hass, entry):
    """Stop one options reload before Core has begun unloading platforms."""
    reload_started = asyncio.Event()
    allow_reload = asyncio.Event()
    reloads = 0
    reload_entry = type(hass.config_entries).async_reload

    async def delayed_reload(manager, entry_id, *args, **kwargs):
        nonlocal reloads
        if entry_id == entry.entry_id:
            reloads += 1
            reload_started.set()
            await allow_reload.wait()
        return await reload_entry(manager, entry_id, *args, **kwargs)

    with patch.object(type(hass.config_entries), "async_reload", delayed_reload):
        try:
            yield reload_started
        finally:
            allow_reload.set()
            await asyncio.wait_for(hass.async_block_till_done(), 12)
    assert reloads == 1, reloads


async def check_bluetooth_startup(hass, entry, integration, bluetooth):
    """Keep the first Wi-Fi sample independent of the optional Bluetooth API."""
    runtime = entry.runtime_data
    await asyncio.wait_for(asyncio.shield(runtime.refresh_task), 9)
    executor = type(hass).async_add_executor_job
    blocked = hass.loop.create_future()
    reached = asyncio.Event()
    reads = 0

    def delay_import(home, target, *args):
        if args == ("homeassistant.components.bluetooth",):
            reached.set()
            return blocked
        return executor(home, target, *args)

    async def cache(*args, **kwargs):
        nonlocal reads
        reads += 1
        reached.set()
        return {
            "state": "fresh",
            "backend": "nl80211",
            "count": reads,
            "interfaces": [
                {
                    "name": "wifi0",
                    "state": "fresh",
                    "channels": [
                        {
                            "frequency_mhz": 2412,
                            "channel": 1,
                            "band": "2.4 GHz",
                            "count": reads,
                            "median_dbm": -63,
                            "strongest_dbm": -63,
                        }
                    ],
                    "survey": [],
                }
            ],
        }

    components = hass.config.components | {"bluetooth"}
    sensor = count_entity(entry, "ble_advertisers").entity_id
    with (
        patch.object(hass.config, "components", components),
        patch.object(type(hass), "async_add_executor_job", delay_import),
        patch.object(integration, "read_wifi_cache", cache),
        patch.object(
            bluetooth, "async_discovered_service_info", return_value=[]
        ) as discovery,
        patch.object(bluetooth, "async_scanner_count", return_value=1),
        patch.object(bluetooth, "async_current_scanners", return_value=[]),
    ):
        refresh = asyncio.create_task(runtime.async_refresh())
        try:
            await asyncio.wait_for(reached.wait(), 3)
            assert reads == 1, "A queued Bluetooth import held up the Wi-Fi cache"
        finally:
            if not blocked.done():
                blocked.set_result(bluetooth)
            await asyncio.wait_for(refresh, 3)
        assert runtime.trends[-1]["wifi"] == 1
        assert hass.states.get(sensor).state == "0"
        discovery.assert_called_once_with(hass, connectable=False)

        with patch.object(integration, "_loaded_bluetooth", return_value=None):
            await runtime.async_refresh()
        assert runtime.trends[-1]["wifi"] == 2 and runtime.trends[-1]["ble"] is None
        assert runtime.ble.snapshot(time.monotonic())["state"] == "unavailable"
        assert hass.states.get(sensor).state == "unavailable"
        assert discovery.call_count == 1

        await runtime.async_refresh()
        assert runtime.trends[-1]["wifi"] == 3 and discovery.call_count == 2
        assert hass.states.get(sensor).state == "0"
        components.remove("bluetooth")
        await runtime.async_refresh()
        assert runtime.trends[-1]["wifi"] == 4 and discovery.call_count == 2
        assert runtime.ble.snapshot(time.monotonic())["state"] == "not_setup"
        assert hass.states.get(sensor).state == "unavailable"
    print(
        "PASS: Bluetooth startup, loss and recovery left four Wi-Fi observations independent"
    )


async def check_observation_opt_out(hass, entry, integration, signal_fixture):
    """Neither queued events nor pending reads can outlive an opt-out."""
    old = entry.runtime_data
    source = old.managed_signals
    revision = source.revision
    initial = dict(entry.options)
    disabled = dict(
        initial, use_ha_signal_strength=False, use_local_wifi=False, use_bluetooth=False
    )

    async with hold_observations(old, integration) as started:
        reports = source._reports
        reports.clear()
        source._watch_tracked()
        tracked = signal_fixture(hass, "tracked_at_opt_out")
        await asyncio.sleep(0)
        assert tracked in reports.ids()
        async with hold_reload(hass, entry) as reload_started:
            with (
                patch.object(source, "_registry", wraps=source._registry) as registry,
                patch.object(
                    reports, "observe_change", wraps=reports.observe_change
                ) as changed,
                patch.object(reports, "forget", wraps=reports.forget) as removed,
            ):
                queued = signal_fixture(hass, "queued_at_opt_out")
                assert queued in source._pending and source._drain is not None
                assert hass.config_entries.async_update_entry(entry, options=disabled)
                # Same turn as Save, before Core dispatches the update listener.
                assert not source.summary(time.monotonic())
                hass.states.async_set(tracked, "unavailable")
                hass.states.async_remove(tracked)
                await asyncio.wait_for(reload_started.wait(), 2)
                late = signal_fixture(hass, "after_opt_out")
                old.async_tick()
                await asyncio.sleep(0)
                counts = (
                    changed.call_count,
                    removed.call_count,
                    registry.async_get.call_count,
                )
                assert counts == (0, 0, 0), counts
                assert all(task.cancelled() for task in started)
                assert not old._wifi_pending and started == set(pending_reads(old))
                assert (
                    not source.active and source.revision is source._is_current is None
                )
                assert source._drain is source._changes is source._listeners is None
                assert not source._pending and not reports.ids()
            for key in (tracked, queued, late):
                hass.states.async_remove(key)
                entity_registry.async_get(hass).async_remove(key)
    assert entry.runtime_data.managed_signals is None
    with (
        patch.object(hass.config, "components", hass.config.components | {"bluetooth"}),
        patch.object(integration, "_loaded_bluetooth") as lookup,
    ):
        entry.runtime_data._observe_bluetooth()
        lookup.assert_not_called()
        assert entry.runtime_data.ble.snapshot(time.monotonic())["state"] == "disabled"
    assert hass.config_entries.async_update_entry(entry, options=initial)
    await asyncio.wait_for(hass.async_block_till_done(), 12)
    fresh = entry.runtime_data.managed_signals
    assert fresh.active and fresh.revision and fresh.revision != revision
    assert not source.active and not reports.ids()
    print("PASS: opt-out stopped sensor events and three pending reads before unload")


async def check_rapid_options(hass, entry, integration, admin, ids):
    """Complete an old cache read between an options commit and the reload."""
    old = entry.runtime_data
    await asyncio.wait_for(asyncio.shield(old.refresh_task), 9)
    entities = seed_automation_readings(hass, entry, integration)
    await check_refused_unload(hass, entry, integration, entities)
    timers = reading_timers(entry)
    assert all(timer and not timer.cancelled() for timer in timers)
    before = old.wifi
    history = list(old.trends)
    publications = []
    unsubscribe = old.async_listen(lambda: publications.append(old.wifi))
    initial = dict(entry.options)
    stale = await hass.config_entries.options.async_init(entry.entry_id)
    stale_input = form_values(stale)
    assert stale_input["use_local_wifi"] and stale_input["use_bluetooth"]
    final = {**initial, "use_local_wifi": False, "use_bluetooth": False}

    async def finish_during_update(
        _run, _counters, *, deadline, rotation, local_ids, local_members, include_phy
    ):
        assert include_phy
        assert hass.config_entries.async_update_entry(
            entry, options={**initial, "use_local_wifi": False}
        )
        assert hass.config_entries.async_update_entry(entry, options=final)
        return {
            "state": "waiting",
            "interfaces": [],
            "count": None,
            "backend": "nl80211",
        }

    async with hold_reload(hass, entry) as reload_started:
        try:
            assert old.wifi_hardware is not None
            with (
                patch.object(integration, "read_wifi_cache", new=finish_during_update),
                patch.object(old, "_observe_bluetooth"),
            ):
                await old.async_refresh()
            await asyncio.wait_for(reload_started.wait(), 2)
            assert old.ready and not old.current_options
            await assert_superseded_form(hass, entry, stale, stale_input)
            assert dict(entry.options) == final
            print("PASS: old form cannot reverse opt-outs while reload is pending")
            assert old.wifi is before and list(old.trends) == history, (
                "Old options accepted a late cache result"
            )
            old.async_publish()
            assert not publications, "A superseded runtime published observations"
            states = {
                name: hass.states.get(eid).state for name, eid in entities.items()
            }
            assert set(states.values()) == {"unavailable"}, states
            assert all(timer.cancelled() for timer in timers)
            watch = hass.states.get(entities["expected_receiver_not_reporting"])
            assert "not_reporting" not in watch.attributes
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
                EVIDENCE_COMMAND,
                evidence_id=ABSENT_EVIDENCE,
                error="not_loaded",
            )
        finally:
            unsubscribe()
    current = entry.runtime_data
    assert current is not old and current is hass.data[DOMAIN]
    assert current.ready and current.current_options and dict(current.options) == final
    assert current.wifi_hardware is None and current.wifi_link is None
    assert not old.ready and not old.listeners and old.receiver_timer is None
    assert not old.managed_signals.active
    await old.async_options_updated(hass, entry)
    assert entry.runtime_data is current and current.active
    assert hass.states.get(entities["power_receivers"]).state == "0"
    assert hass.states.get(entities["sustained_power_rise"]).state == "unavailable"
    for _ in range(2):
        prior = entry.runtime_data
        assert await hass.config_entries.async_reload(entry.entry_id)
        assert not prior.ready and not prior.listeners and prior.receiver_timer is None
        assert not prior.managed_signals.active
        assert entry.runtime_data is hass.data[DOMAIN] and entry.runtime_data.ready
        panels = await ws_call(admin, next(ids), "get_panels")
        assert "spectrum-observatory" in panels
        snapshot = await ws_call(admin, next(ids), DOMAIN + "/snapshot", view="summary")
        assert not snapshot["wifi_sources"] and not snapshot["ble_signal_history"]
    print(
        "PASS: rapid options changes retire late reads and repeated reloads release the old runtime"
    )
    print("PASS: two edits retired five entity states and shared one reload")


async def check_entry_rename(hass, entry):
    """A title change must not erase the receiver history."""
    runtime = entry.runtime_data
    retained = tuple(runtime.recent_rises)
    assert len(retained) == 24
    assert hass.config_entries.async_update_entry(entry, title="Renamed observatory")
    await asyncio.wait_for(hass.async_block_till_done(), 8)
    assert tuple(entry.runtime_data.recent_rises) == retained
    assert entry.runtime_data is runtime
    print("PASS: renaming the entry preserved all 24 events")
