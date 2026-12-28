"""End-to-end smoke check to run inside a network-isolated HA Core container."""

import asyncio
import json
import math
import os
import secrets
import shutil
import struct
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from itertools import count
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import probatio
from aiohttp import ClientSession, ClientWSTimeout
from core_target import require_core
from habluetooth import (
    BaseHaRemoteScanner,
    BluetoothManager,
    BluetoothScanningMode,
    set_manager,
)
from homeassistant import config_entries
from homeassistant.auth.const import GROUP_ID_ADMIN, GROUP_ID_USER
from homeassistant.bootstrap import async_setup_hass
from homeassistant.components import bluetooth
from homeassistant.components.bluetooth.const import DATA_MANAGER
from homeassistant.const import EVENT_CALL_SERVICE, EVENT_STATE_CHANGED
from homeassistant.core import CoreState, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry
from homeassistant.helpers.translation import async_get_translations
from homeassistant.runner import RuntimeConfig

DOMAIN = "spectrum_observatory"
RF_EVENT = f"{DOMAIN}_power_rise"
EVIDENCE_COMMAND = f"{DOMAIN}/export_rise"
ABSENT_EVIDENCE = "0" * 32
ORIGIN = "http://127.0.0.1:8123"
SRC = Path(__file__).resolve().parents[1]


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


def write_sigmf_fixture(root, captured):
    meta = root / "synthetic.sigmf-meta"
    data = bytearray()
    earlier = captured - timedelta(seconds=2)
    for i in range(128):
        phase = -2 * math.pi * 9 * i / 128
        data.extend(struct.pack("<ff", 0.25 * math.cos(phase), 0.25 * math.sin(phase)))
    for i in range(3 * 128):
        phase = 2 * math.pi * 11 * i / 128
        data.extend(struct.pack("<ff", 0.5 * math.cos(phase), 0.5 * math.sin(phase)))
    meta.with_suffix(".sigmf-data").write_bytes(data)
    meta.write_text(
        json.dumps(
            {
                "global": {
                    "core:datatype": "cf32_le",
                    "core:version": "1.2.0",
                    "core:sample_rate": 128_000,
                },
                "captures": [
                    {
                        "core:sample_start": 0,
                        "core:frequency": 102_000_000,
                        "core:datetime": earlier.isoformat().replace("+00:00", "Z"),
                    },
                    {
                        "core:sample_start": 128,
                        "core:frequency": 100_000_000,
                        "core:datetime": captured.isoformat().replace("+00:00", "Z"),
                    },
                ],
                "annotations": [],
            }
        ),
        encoding="utf-8",
    )
    return meta


HA_SIGNAL_ATTRS = {"device_class": "signal_strength", "unit_of_measurement": "dBm"}


def signal_fixture(
    hass, name, value="-64", *, extras=None, disabled=False, before_registration=False
):
    earlier = time.time() - 1
    registry = entity_registry.async_get(hass)
    item = registry.async_get_or_create(
        "sensor",
        "fixture_radio",
        name,
        suggested_object_id=name,
        disabled_by=entity_registry.RegistryEntryDisabler.USER if disabled else None,
    )
    hass.states.async_set(
        item.entity_id,
        value,
        {**HA_SIGNAL_ATTRS, **(extras or {})},
        timestamp=earlier if before_registration else None,
    )
    return item.entity_id


def managed_paths(snapshot):
    return [r for r in snapshot["receiver_paths"]["rows"] if r["kind"] == "ha_signal"]


async def check_managed_budgets(hass, observer):
    source = sys.modules[f"custom_components.{DOMAIN}.ha_signal_source"]
    batch = source.DISCOVERY_BATCH
    budget = source.ADDED_PER_TICK
    inspected = 0

    def larger_registry():
        nonlocal inspected
        for _ in range(3 * batch):
            inspected += 1
            yield SimpleNamespace(domain="light")

    registry_type = type(entity_registry.async_get(hass).entities)
    with (
        patch.object(registry_type, "values", side_effect=larger_registry) as values,
        patch.object(observer, "_entries", None),
        patch.object(observer, "_examined", 0),
        patch.object(observer, "_next_discovery", None),
    ):
        observer.async_tick()
        assert inspected == batch
        observer.async_tick()
        assert inspected == 2 * batch
        values.assert_called_once_with()

    walked = []

    class CountingEntry:
        def __init__(self, index):
            self.index = index

        @property
        def domain(self):
            walked.append(self.index)
            return "light"

    changing = {i: CountingEntry(i) for i in range(4 * batch)}
    with (
        patch.object(registry_type, "values", side_effect=changing.values),
        patch.object(observer, "_entries", None),
        patch.object(observer, "_examined", 0),
        patch.object(observer, "_next_discovery", None),
    ):
        observer.async_tick()
        for index in range(4 * batch, 4 * batch + 2):
            changing[index] = CountingEntry(index)
            observer.async_tick()
            observer.async_tick()
        assert walked == list(range(3 * batch)), (
            "Repeated registry changes blocked discovery progress"
        )

    # A separate observer has no periodic tick to replenish its budget.
    probe = type(observer)(hass)
    assert budget == 32
    events = [
        SimpleNamespace(data={"entity_id": f"sensor.fixture_not_registered_{index}"})
        for index in range(2 * budget)
    ]
    registry = entity_registry.async_get(hass)
    with patch.object(probe, "_registry", wraps=registry) as watched:
        lookup = watched.async_get
        probe.async_start()
        try:
            for event in events:
                probe._async_added(event)
            lookup.assert_not_called()
            await hass.async_block_till_done()
            assert lookup.call_count == budget
            assert len({call.args[0] for call in lookup.call_args_list}) == budget
            probe._async_added(events[-1])
            await hass.async_block_till_done()
            assert lookup.call_count == budget

            # A tick can run before the queued reads. Carry two keys into
            # the next interval and leave room for only 30 more.
            lookup.reset_mock()
            with patch.object(probe, "_next_discovery", float("inf")):
                probe.async_tick()
                for event in events[:2]:
                    probe._async_added(event)
                probe.async_tick()
            for event in events[2:]:
                probe._async_added(event)
            lookup.assert_not_called()
            await hass.async_block_till_done()
            assert [call.args[0] for call in lookup.call_args_list] == [
                event.data["entity_id"] for event in events[:budget]
            ]
        finally:
            probe.async_stop()

        lookup.reset_mock()
        probe.async_start()
        try:
            probe._async_added(events[0])
            probe._async_added(SimpleNamespace(data=dict(events[0].data)))
            probe._async_added(events[1])
            # Unrelated removals must not inspect the old state or do lookups.
            # These synthetic events deliberately contain only an ID.
            for event in events[1:]:
                probe._async_removed(event)
            await hass.async_block_till_done()
            lookup.assert_called_once_with(events[0].data["entity_id"])
            lookup.reset_mock()
            probe._async_added(events[2])
        finally:
            probe.async_stop()
        await hass.async_block_till_done()
        lookup.assert_not_called()


async def check_managed_change_scope(hass, observer_type):
    """Use a separate observer with no timer so only Core events can reach it."""
    registry = entity_registry.async_get(hass)
    probe = observer_type(hass)
    fixtures = []
    probe.async_start()
    try:
        for i in range(9):
            fixtures.append(signal_fixture(hass, f"fixture_change_scope_{i}"))
        await hass.async_block_till_done()
        book = probe._reports
        assert book.ids() == tuple(fixtures[:8])
        first, *others = book.summary(time.monotonic())
        with patch.object(book, "observe_change", wraps=book.observe_change) as changed:
            # Neither a busy ninth sensor nor an unchanged report should
            # invoke this observer. Valid changes must not renew its sample.
            for i in range(64):
                hass.states.async_set(fixtures[-1], str(-i), HA_SIGNAL_ATTRS)
            hass.states.async_set(fixtures[0], "-64", HA_SIGNAL_ATTRS)
            await hass.async_block_till_done()
            changed.assert_not_called()
            hass.states.async_set(fixtures[0], "-61", HA_SIGNAL_ATTRS)
            await hass.async_block_till_done()
            changed.assert_called_once()
            assert book.summary(time.monotonic()) == [first, *others]
            hass.states.async_set(fixtures[0], "unknown", HA_SIGNAL_ATTRS)
            await hass.async_block_till_done()
            gap, *rest = book.summary(time.monotonic())
            assert rest == others and gap == {
                "state": "unavailable",
                "source": first["source"],
                "reported_at": first["reported_at"],
                "reading_issue": "unknown",
            }
            # Admit a replacement into the interrupted slot, then prove that
            # only the replacement receives further changes.
            replacement = signal_fixture(hass, "fixture_change_replacement")
            fixtures.append(replacement)
            await hass.async_block_till_done()
            assert book.ids() == (*fixtures[1:8], replacement)
            changed.reset_mock()
            hass.states.async_set(fixtures[0], "-44", HA_SIGNAL_ATTRS)
            hass.states.async_set(replacement, "unavailable", HA_SIGNAL_ATTRS)
            await hass.async_block_till_done()
            changed.assert_called_once()
            assert changed.call_args.args == (replacement,)
            probe.async_stop()
            probe.async_start()
            changed.reset_mock()
            hass.states.async_set(replacement, "-51", HA_SIGNAL_ATTRS)
            await hass.async_block_till_done()
            changed.assert_not_called()
            assert not book.ids()
    finally:
        probe.async_stop()
        for key in fixtures:
            hass.states.async_remove(key)
            registry.async_remove(key)
        await hass.async_block_till_done()
    print(
        "PASS: sensor change tracking stayed within eight slots and detached on reuse and stop"
    )


async def check_managed_state_readdition(hass, admin, ids, observer):
    registry = entity_registry.async_get(hass)
    fixtures = []

    async def read_rows():
        snapshot = await ws_call(admin, next(ids), DOMAIN + "/snapshot", view="summary")
        assert "fixture_returning" not in json.dumps(snapshot)
        return managed_paths(snapshot)

    try:
        for size in (1, 8):
            for index in range(len(fixtures), size):
                fixtures.append(signal_fixture(hass, f"fixture_returning_{index}"))
            await hass.async_block_till_done()
            entity_id = fixtures[0]
            owner = registry.async_get(entity_id).id
            first, *others = await read_rows()
            assert len(others) == size - 1 and first["signal_dbm"] == -64

            # Only the state disappears. The registry entry survives, and
            # there is no observer tick before the new state arrives.
            assert hass.states.async_remove(entity_id)
            hass.states.async_set(entity_id, "-57", HA_SIGNAL_ATTRS)
            await hass.async_block_till_done()
            assert registry.async_get(entity_id).id == owner
            *unchanged, fresh = await read_rows()
            assert unchanged == others
            assert fresh["source"] != first["source"] and fresh["signal_dbm"] == -57
            assert "previous_report" not in fresh

            hass.states.async_set(entity_id, "-64", HA_SIGNAL_ATTRS)
            observer.async_tick()
            assert await read_rows() == [
                *others,
                {
                    **fresh,
                    "at": hass.states.get(entity_id).last_reported.timestamp(),
                    "signal_dbm": -64,
                    "previous_report": {"at": fresh["at"], "signal_dbm": -57},
                },
            ]

        # Core queues these changes until the outer callback returns. The
        # first addition must not consume the final write before its removal.
        @callback
        def replace_twice(_event):
            for value in ("-63", "-52"):
                hass.states.async_remove(fixtures[0])
                hass.states.async_set(fixtures[0], value, HA_SIGNAL_ATTRS)

        trigger = f"{DOMAIN}_fixture_replace_twice"
        hass.bus.async_listen_once(trigger, replace_twice)
        hass.bus.async_fire(trigger)
        await hass.async_block_till_done()
        *unchanged, latest = await read_rows()
        assert unchanged == others and latest["signal_dbm"] == -52
        assert latest["source"] != fresh["source"] and "previous_report" not in latest

        # The final write is an update, so Core sends no second addition.
        @callback
        def add_then_update(_event):
            hass.states.async_remove(fixtures[0])
            hass.states.async_set(fixtures[0], "unavailable", HA_SIGNAL_ATTRS)
            hass.states.async_set(fixtures[0], "-48", HA_SIGNAL_ATTRS)

        trigger = f"{DOMAIN}_fixture_add_then_update"
        hass.bus.async_listen_once(trigger, add_then_update)
        hass.bus.async_fire(trigger)
        await hass.async_block_till_done()
        *unchanged, updated = await read_rows()
        assert unchanged == others
        assert updated["state"] == "reported" and updated["signal_dbm"] == -48
        assert updated["at"] == hass.states.get(fixtures[0]).last_reported.timestamp()
        assert (
            updated["source"] != latest["source"] and "previous_report" not in updated
        )
        # A tracked sensor can disappear briefly without any removal event.
        # Both writes precede the next observer tick. The second is already
        # current when Core dispatches the first event from this callback.
        key = fixtures[0]
        for value, attrs in (
            ("unknown", HA_SIGNAL_ATTRS),
            ("unavailable", HA_SIGNAL_ATTRS),
            ("invalid-fixture", HA_SIGNAL_ATTRS),
            ("-35", {**HA_SIGNAL_ATTRS, "unit_of_measurement": "dB"}),
        ):

            @callback
            def brief_gap(_event, value=value, attrs=attrs):
                hass.states.async_set(key, value, attrs)
                hass.states.async_set(key, "-48", HA_SIGNAL_ATTRS)

            trigger = f"{DOMAIN}_fixture_brief_gap"
            hass.bus.async_listen_once(trigger, brief_gap)
            hass.bus.async_fire(trigger)
            await hass.async_block_till_done()
            observer.async_tick()
            at = hass.states.get(key).last_reported.timestamp()
            assert await read_rows() == [
                *others,
                {**updated, "at": at, "resumed_after_gap": True},
            ]
            hass.states.async_set(key, "-48", HA_SIGNAL_ATTRS)
            observer.async_tick()
            assert await read_rows() == [
                *others,
                {
                    **updated,
                    "at": hass.states.get(key).last_reported.timestamp(),
                    "previous_report": {"at": at, "signal_dbm": -48},
                },
            ]
        print(
            "PASS: brief sensor gaps broke comparisons until two checked writes arrived"
        )
    finally:
        for entity_id in fixtures:
            hass.states.async_remove(entity_id)
            registry.async_remove(entity_id)
        await hass.async_block_till_done()


async def check_managed_registry_reassignment(hass, observer_type):
    registry = entity_registry.async_get(hass)
    other = registry.async_get_or_create("sensor", "fixture_radio", "fixture_new_owner")
    entity_id = signal_fixture(hass, "fixture_reused_name")
    cached = hass.states.get(entity_id)
    old = registry.async_get(entity_id)
    observer = observer_type(hass)
    observer.async_start()
    try:
        observer.async_tick()
        [initial] = observer.summary(time.monotonic())
        registry.async_update_entity(entity_id, name="Fixture display name")
        observer.async_tick()
        assert observer.summary(time.monotonic()) == [initial]

        # HA receives another write before our next tick. Only the removal
        # event tells this observer the last timestamp under the old owner.
        hass.states.async_set(entity_id, "-60", HA_SIGNAL_ATTRS)
        final = hass.states.get(entity_id)
        assert final.last_reported > cached.last_reported
        registry.async_remove(entity_id)
        hass.states.async_remove(entity_id)
        replacement = registry.async_update_entity(
            other.entity_id, new_entity_id=entity_id
        )
        assert replacement.id != old.id
        assert replacement.created_at <= cached.last_reported
        assert final.last_reported < replacement.modified_at
        # Core requires the ID to be unoccupied at rename time. Model a
        # delayed replay of both the observed write and the unseen final one.
        for replay in (cached, final):
            hass.states.async_set(
                entity_id,
                replay.state,
                replay.attributes,
                timestamp=replay.last_reported.timestamp(),
            )
            assert hass.states.get(entity_id).last_reported == replay.last_reported
            await hass.async_block_till_done()
            with patch.object(observer, "_next_discovery", None):
                observer.async_tick()
            assert not observer.summary(time.monotonic()), (
                "Reassigned registry ID accepted a delayed old write"
            )
        hass.states.async_set(entity_id, "-47", HA_SIGNAL_ATTRS)
        with patch.object(observer, "_next_discovery", None):
            observer.async_tick()
        [fresh] = observer.summary(time.monotonic())
        assert fresh["signal_dbm"] == -47 and fresh["source"] != initial["source"]
        assert "previous_report" not in fresh
    finally:
        observer.async_stop()
        hass.states.async_remove(entity_id)
        registry.async_remove(entity_id)


async def check_relative_signals(hass, admin, ids, observer, absolute):
    """Verify both units through real Core events and both admin views."""
    relative = {**HA_SIGNAL_ATTRS, "unit_of_measurement": "dB"}
    key = signal_fixture(hass, "fixture_relative", "0", extras=relative)

    async def read(view=None):
        options = {"view": view} if view else {}
        snapshot = await ws_call(admin, next(ids), DOMAIN + "/snapshot", **options)
        assert key not in json.dumps(snapshot) and snapshot["alarm"] is None
        assert not snapshot["radio_sources"] and not snapshot["power_sources"]
        rows = [
            r for r in snapshot["receiver_paths"]["rows"] if r["scope"] == "ha_entity"
        ]
        assert len(rows) == 2 and rows[0] == absolute, rows
        return rows[1]

    try:
        await hass.async_block_till_done()
        first = await read()
        assert first == {
            "kind": "ha_signal_db",
            "scope": "ha_entity",
            "source": first["source"],
            "state": "reported",
            "basis": "ha_report",
            "at": hass.states.get(key).last_reported.timestamp(),
            "signal_db": 0,
        }
        assert first["source"] != absolute["source"]
        hass.states.async_set(key, "12.5", relative)
        await hass.async_block_till_done()
        observer.async_tick()
        second = await read("summary")
        assert second == {
            **first,
            "at": hass.states.get(key).last_reported.timestamp(),
            "signal_db": 12.5,
            "previous_report": {"at": first["at"], "signal_db": 0},
        }
        hass.states.async_set(key, "unknown", relative)
        await hass.async_block_till_done()
        gap = await read()
        assert gap["kind"] == "ha_signal_db" and gap["reading_issue"] == "unknown"
        assert (
            gap["at"] == second["at"]
            and "signal_db" not in gap
            and "previous_report" not in gap
        )
        aliases = {first["source"], absolute["source"]}
        for attrs, kind, field in (
            (HA_SIGNAL_ATTRS, "ha_signal", "signal_dbm"),
            (relative, "ha_signal_db", "signal_db"),
        ):
            hass.states.async_set(key, "-40", attrs)
            await hass.async_block_till_done()
            observer.async_tick()
            switched = await read("summary")
            assert switched["source"] not in aliases
            aliases.add(switched["source"])
            assert switched == {
                "kind": kind,
                "scope": "ha_entity",
                "source": switched["source"],
                "state": "reported",
                "basis": "ha_report",
                field: -40,
                "at": hass.states.get(key).last_reported.timestamp(),
            }
    finally:
        hass.states.async_remove(key)
        entity_registry.async_get(hass).async_remove(key)
        await hass.async_block_till_done()
    print(
        "PASS: mixed dB and dBm sources and unit changes retained distinct values and aliases"
    )


async def check_managed_signals(hass, admin, ids, runtime, initial, entity_id):
    with (
        patch.object(
            type(hass.states),
            "async_all",
            side_effect=AssertionError("Discovery materialized all entity states"),
        ),
        patch.object(runtime.managed_signals, "_next_discovery", None),
    ):
        runtime.managed_signals.async_tick()
    [row] = managed_paths(initial)
    alias = row["source"]
    revision = initial["receiver_paths"]["signal_revision"]
    assert len(revision) == 16 and bytes.fromhex(revision).hex() == revision
    first = hass.states.get(entity_id)
    assert row == {
        "kind": "ha_signal",
        "scope": "ha_entity",
        "source": alias,
        "state": "reported",
        "at": first.last_reported.timestamp(),
        "basis": "ha_report",
        "signal_dbm": -64,
    }, row
    assert alias.startswith("HA signal ") and entity_id not in json.dumps(initial)
    assert "hidden-fixture-label" not in json.dumps(initial)
    assert not initial["radio_sources"] and initial["alarm"] is None

    old_change = first.last_changed
    hass.states.async_set(entity_id, "-64", first.attributes)
    updated = hass.states.get(entity_id)
    assert (
        updated.last_changed == old_change
        and updated.last_reported.timestamp() > row["at"]
    )
    runtime.managed_signals.async_tick()
    refreshed = await ws_call(admin, next(ids), DOMAIN + "/snapshot")
    assert refreshed["receiver_paths"]["signal_revision"] == revision
    latest = {**row, "at": updated.last_reported.timestamp()}
    pair = {**latest, "previous_report": {"at": row["at"], "signal_dbm": -64}}
    assert managed_paths(refreshed) == [pair]
    runtime.managed_signals.async_tick()
    repeated = await ws_call(admin, next(ids), DOMAIN + "/snapshot")
    assert managed_paths(repeated) == [pair]
    assert entity_id not in json.dumps(repeated)
    await check_relative_signals(hass, admin, ids, runtime.managed_signals, pair)

    added = signal_fixture(hass, "fixture_late_sensor", "0")
    await hass.async_block_till_done()
    late = await ws_call(admin, next(ids), DOMAIN + "/snapshot")
    assert sorted(r["signal_dbm"] for r in managed_paths(late)) == [-64, 0]
    assert (
        added not in json.dumps(late)
        and late["alarm"] is None
        and not late["radio_sources"]
    )

    [other] = [r for r in managed_paths(late) if r["source"] != alias]
    assert "previous_report" not in other
    hass.states.async_set(added, "-55.25", HA_SIGNAL_ATTRS)
    runtime.managed_signals.async_tick()
    comparison = await ws_call(admin, next(ids), DOMAIN + "/snapshot", view="summary")
    assert managed_paths(comparison) == [
        pair,
        {
            **other,
            "at": hass.states.get(added).last_reported.timestamp(),
            "signal_dbm": -55.25,
            "previous_report": {"at": other["at"], "signal_dbm": 0},
        },
    ]
    assert added not in json.dumps(comparison) and comparison["alarm"] is None
    print("PASS: sensor comparisons kept repeated and changed writes separate by owner")
    last_good = managed_paths(comparison)[1]["at"]
    for value, code in (
        ("unknown", "unknown"),
        ("private-fixture-bad", "invalid"),
        ("unavailable", "unavailable"),
    ):
        hass.states.async_set(added, value, HA_SIGNAL_ATTRS)
        runtime.managed_signals.async_tick()
        unavailable_path = {
            **other,
            "state": "unavailable",
            "at": last_good,
            "reading_issue": code,
        }
        del unavailable_path["signal_dbm"]
        for options in ({}, {"view": "summary"}):
            result = await ws_call(admin, next(ids), DOMAIN + "/snapshot", **options)
            assert managed_paths(result) == [pair, unavailable_path]
            assert result["alarm"] is None
            payload = json.dumps(result)
            assert added not in payload and "private-fixture-bad" not in payload
    print(
        "PASS: sensor gaps kept the last valid time and exposed only fixed issue codes"
    )
    # Move only the observer's prior epoch behind Core's current clock.
    # Exercise each possible first contact after wake without sleeping the host.
    observer = runtime.managed_signals
    for first_contact in ("snapshot", "tick", "added"):
        # A newer write may already be in HA memory but still unseen by
        # the observer. It must not be attributed to the next awake period.
        hass.states.async_set(entity_id, "-64", first.attributes)
        assert hass.states.get(entity_id).last_reported.timestamp() > latest["at"]
        prior_epoch = observer._epoch
        observer._epoch -= 1
        if first_contact == "tick":
            observer.async_tick()
        elif first_contact == "added":
            observer._async_added(SimpleNamespace(data={"entity_id": entity_id}))
        if first_contact != "snapshot":
            assert observer._epoch >= prior_epoch, first_contact
        resumed = await ws_call(admin, next(ids), DOMAIN + "/snapshot")
        stale = {**latest, "state": "stale"}
        del stale["signal_dbm"]
        assert managed_paths(resumed) == [stale, unavailable_path], first_contact
        observer.async_tick()
        cached = await ws_call(admin, next(ids), DOMAIN + "/snapshot")
        assert managed_paths(cached) == [stale, unavailable_path], first_contact
        assert entity_id not in json.dumps(cached) and cached["alarm"] is None
        hass.states.async_set(entity_id, "-64", first.attributes)
        observer.async_tick()
        renewed = await ws_call(admin, next(ids), DOMAIN + "/snapshot")
        current = hass.states.get(entity_id)
        assert current.last_changed == old_change
        assert current.last_reported.timestamp() > latest["at"]
        latest = {**latest, "at": current.last_reported.timestamp()}
        assert managed_paths(renewed) == [latest, unavailable_path], first_contact
    print(
        "PASS: managed signals expired on simulated resume before snapshot, tick or addition and recovered only on a later HA write"
    )
    entity_registry.async_get(hass).async_update_entity(
        entity_id, disabled_by=entity_registry.RegistryEntryDisabler.USER
    )
    hass.states.async_remove(added)
    runtime.managed_signals.async_tick()
    cleared = await ws_call(admin, next(ids), DOMAIN + "/snapshot")
    [waiting] = managed_paths(cleared)
    assert waiting["state"] == "waiting" and waiting["source"] is None, waiting
    await check_managed_state_readdition(hass, admin, ids, observer)
    await check_managed_change_scope(hass, type(observer))
    await check_managed_budgets(hass, runtime.managed_signals)
    await check_managed_registry_reassignment(hass, type(runtime.managed_signals))
    print(
        "PASS: managed signal states are private, passive and separate from RF alerts"
    )


async def check_bluetooth_paths(hass, admin, ids, entry):
    """Use a fake HA cache, but exercise the actual refresh, entity and snapshot."""
    runtime = entry.runtime_data
    refresh = runtime.async_refresh
    origin = "fixture-address-not-exported"
    fixture = SimpleNamespace(time=time.monotonic(), rssi=-63, address=origin)
    cache_reads = []

    def discovered(home, *, connectable):
        assert home is hass and connectable is False
        cache_reads.append("discovery")
        return [fixture]

    def scanner_count(home, *, connectable):
        assert home is hass and connectable is False
        cache_reads.append("count")
        return 1

    async def idle():
        pass

    sensor = entity_registry.async_get(hass).async_get_entity_id(
        "sensor", DOMAIN, f"{entry.entry_id}_ble_advertisers"
    )
    assert sensor is not None
    components = hass.config.components | {"bluetooth"}
    fake = SimpleNamespace(
        async_discovered_service_info=discovered, async_scanner_count=scanner_count
    )
    with (
        patch.object(runtime, "async_refresh", new=idle),
        patch.object(runtime, "bluetooth", fake),
        patch.object(hass.config, "components", components),
    ):
        await refresh()
        fresh = await ws_call(admin, next(ids), DOMAIN + "/snapshot")
        assert fresh["ble"]["count"] == 1, fresh["ble"]
        assert fresh["ble_signal_history"] == []
        fixture.time = time.monotonic()
        await refresh()
        updated = await ws_call(admin, next(ids), DOMAIN + "/snapshot")
        [sample] = updated["ble_signal_history"]
        assert sample == {
            "at": updated["ble"]["measured_at"],
            "count": 1,
            "median_dbm": -63,
            "strongest_dbm": -63,
        }
        await refresh()
        fresh = await ws_call(admin, next(ids), DOMAIN + "/snapshot")
        assert fresh["ble_signal_history"] == [
            sample,
            {"at": fresh["ble"]["measured_at"]},
        ]
        assert fresh["trends"][-1]["ble"] == fresh["trends"][-1]["ble_signals"] == 1
        assert fresh["alarm"] is None and origin not in json.dumps(fresh)
        assert hass.states.get(sensor).state == "1"
        measured = fresh["ble"]["measured_at"]
        [path] = [
            r for r in fresh["receiver_paths"]["rows"] if r["kind"] == "ble_cache"
        ]
        assert (path["state"], path["at"], path["basis"]) == (
            "reported",
            measured,
            "check",
        )
        with patch.object(runtime.ble, "_checked", time.monotonic() - 41):
            runtime.async_publish()
            stale = await ws_call(admin, next(ids), DOMAIN + "/snapshot")
            [path] = [
                r for r in stale["receiver_paths"]["rows"] if r["kind"] == "ble_cache"
            ]
            assert (path["state"], path["at"], path["basis"]) == (
                "stale",
                measured,
                "check",
            )
            assert stale["ble"]["count"] is None and stale["ble"]["scanners"] is None
            assert hass.states.get(sensor).state == "unavailable"
            assert stale["ble_signal_history"] == []
            assert stale["alarm"] is None and origin not in json.dumps(stale)
        assert cache_reads == ["discovery", "count"] * 3, cache_reads
        # Simulate the gap between scheduled reads. Publishing and viewing
        # must drop an aged-out advertiser without asking HA for another pass.
        runtime.ble.clear()
        checked = time.monotonic() - 10
        runtime.ble.record(
            [SimpleNamespace(time=checked - 55, rssi=-48, source=origin)],
            scanners=1,
            at=measured,
            steady=checked,
            scanner_inventory=[SimpleNamespace(source=origin)],
        )
        assert runtime.ble.snapshot(checked)["count"] == 1
        runtime.async_publish()
        expired = await ws_call(admin, next(ids), DOMAIN + "/snapshot")
        assert expired["ble"]["state"] == "waiting" and expired["ble"]["count"] == 0
        assert expired["ble"]["measured_at"] == measured
        assert expired["ble"]["median_dbm"] is expired["ble"]["strongest_dbm"] is None
        paths = {r["kind"]: r for r in expired["receiver_paths"]["rows"]}
        assert paths["ble_scanner"]["state"] == "no_selected"
        assert paths["ble_cache"]["state"] == "no_recent"
        assert hass.states.get(sensor).state == "0"
        assert cache_reads == ["discovery", "count"] * 3 and origin not in json.dumps(
            expired
        )
        print(
            "PASS: Bluetooth entity, paths and snapshot expired together without another cache read"
        )

        async def expect_expiry(records, checked, initial, target):
            changed = asyncio.Event()

            @callback
            def on_change(event):
                state = event.data.get("new_state")
                if (
                    event.data["entity_id"] == sensor
                    and state
                    and state.state == target
                ):
                    changed.set()

            runtime.ble.clear()
            runtime.ble.record(records, scanners=1, at=time.time(), steady=checked)
            runtime.async_publish()
            assert hass.states.get(sensor).state == initial
            unsubscribe = hass.bus.async_listen(EVENT_STATE_CHANGED, on_change)
            try:
                await asyncio.wait_for(changed.wait(), 3)
                assert hass.states.get(sensor).state == target
            finally:
                unsubscribe()

        now = time.monotonic()
        await expect_expiry(
            [SimpleNamespace(time=now - 59.6, rssi=-55, source=origin)], now, "1", "0"
        )
        await expect_expiry([], time.monotonic() - 39.6, "0", "unavailable")
        assert cache_reads == ["discovery", "count"] * 3
        print("PASS: Bluetooth entity reached zero then unavailable without polling")

        # A cache-only backend can identify its selected source without a roster.
        runtime.ble.clear()
        cache_reads.clear()
        for source in (
            "private-left",
            "private-left",
            "private-right",
            "private-right",
        ):
            fixture.source = source
            fixture.time = time.monotonic()
            runtime._read_bluetooth_cache()
        cached = await ws_call(admin, next(ids), DOMAIN + "/snapshot")
        assert cache_reads == ["discovery", "count"] * 4
        assert [
            row.get("scanner_changed", False) for row in cached["ble_signal_history"]
        ] == [False, True, False]
        assert cached["ble"]["count"] == cached["ble"]["signal_count"] == 1
        assert all(
            value not in json.dumps(cached)
            for value in (origin, "private-left", "private-right")
        )
        [missing] = [
            row
            for row in cached["receiver_paths"]["rows"]
            if row["kind"] == "ble_scanner"
        ]
        assert missing["state"] == "unsupported" and missing["source"] is None
        print(
            "PASS: cache-only Bluetooth handoff retained signal and kept the scanner list unavailable"
        )
        del fixture.rssi
        fixture.time = time.monotonic()
        await refresh()
        missing_signal = await ws_call(admin, next(ids), DOMAIN + "/snapshot")
        assert (
            missing_signal["ble"]["count"] == 1 and hass.states.get(sensor).state == "1"
        )
        assert missing_signal["ble"]["signal_count"] == 0
        assert missing_signal["trends"][-1]["ble_signals"] == 0
        assert missing_signal["ble"]["median_dbm"] is None
        assert missing_signal["ble"]["strongest_dbm"] is None
        assert set(missing_signal["ble_signal_history"][-1]) == {"at"}
        assert cache_reads == ["discovery", "count"] * 5
        assert origin not in json.dumps(missing_signal)
        print(
            "PASS: missing Bluetooth RSSI preserved the address sensor without drawing a signal"
        )
        fixture.rssi = -63

        class AdapterOffline(Exception):
            pass

        class UnloadingScanner:
            source = origin
            connectable = False

            @property
            def scanning(self):
                raise AdapterOffline(origin)

        fixture.source = origin
        fake.async_current_scanners = lambda home: [UnloadingScanner()]
        await refresh()
        degraded = await ws_call(admin, next(ids), DOMAIN + "/snapshot")
        [scanner] = [
            row
            for row in degraded["receiver_paths"]["rows"]
            if row["kind"] == "ble_scanner"
        ]
        assert scanner["selected_dbm"] == -63 and scanner["connectable"] is False
        assert "scan_state" not in scanner and origin not in json.dumps(degraded)
        assert hass.states.get(sensor).state == "1"
        fixture.time = time.monotonic()
        fixture.rssi = 0x7F
        fixture.tx_power = -8
        await refresh()
        unmeasured = await ws_call(admin, next(ids), DOMAIN + "/snapshot")
        assert hass.states.get(sensor).state == "1"
        assert unmeasured["ble"]["count"] == 1
        assert unmeasured["ble"]["signal_count"] == 0
        for view in (None, "summary", "power", "survey"):
            current = (
                unmeasured
                if view is None
                else await ws_call(admin, next(ids), DOMAIN + "/snapshot", view=view)
            )
            point = current["trends"][-1]
            assert point["ble"] == 1 and point["ble_signals"] == 0
            assert set(point) <= {"at", "wifi", "wifi_changed", "ble", "ble_signals"}
            assert origin not in json.dumps(current["trends"])
        assert cache_reads == ["discovery", "count"] * 7
        print(
            "PASS: Bluetooth window counts across all views without another discovery read"
        )
        assert set(unmeasured["ble_signal_history"][-1]) == {"at"}
        [scanner] = [
            row
            for row in unmeasured["receiver_paths"]["rows"]
            if row["kind"] == "ble_scanner"
        ]
        assert scanner["cached_tx_dbm"] == -8 and "selected_dbm" not in scanner
        assert scanner["selected_count"] == 1 and scanner["selected_signal_count"] == 0
        assert unmeasured["ble"]["advertiser_tx"] == {
            "count": 1,
            "min_dbm": -8,
            "max_dbm": -8,
        }
        assert origin not in json.dumps(unmeasured)
        print(
            "PASS: LE unavailable RSSI kept the address sensor and advertiser TX power"
        )
        earlier = SimpleNamespace(
            time=fixture.time - 2, source=origin, address="private-older", rssi=-61
        )
        with patch.object(
            fake, "async_discovered_service_info", return_value=[fixture, earlier]
        ) as read:
            await refresh()
            for view in ("summary", "power", "survey"):
                mixed = await ws_call(admin, next(ids), DOMAIN + "/snapshot", view=view)
                [row] = [
                    item
                    for item in mixed["receiver_paths"]["rows"]
                    if item["kind"] == "ble_scanner"
                ]
                assert row["selected_count"] == mixed["ble"]["count"] == 2
                assert row["selected_signal_count"] == mixed["ble"]["signal_count"] == 1
                assert "selected_dbm" not in row and row["cached_tx_dbm"] == -8
                assert row["earlier_signal_dbm"] == -61
                assert (
                    abs(row["earlier_signal_age_s"] - row["selected_age_s"] - 2) < 0.001
                )
                assert "earlier_signal_dbm" not in mixed["ble"]
                assert "selected_signal_count" not in mixed["ble"]
                assert origin not in json.dumps(
                    mixed
                ) and earlier.address not in json.dumps(mixed)
            read.assert_called_once()
        print(
            "PASS: scanner signal counts kept older readings separate from the newest report"
        )
        fixture.rssi = -63
        del fixture.tx_power
        for method in (
            "async_current_scanners",
            "async_discovered_service_info",
            "async_scanner_count",
        ):
            prior_wifi = runtime.wifi
            with patch.object(fake, method, side_effect=AdapterOffline(origin)) as read:
                await refresh()
                failed = await ws_call(admin, next(ids), DOMAIN + "/snapshot")
                read.assert_called_once()
            assert runtime.wifi is not prior_wifi and origin not in json.dumps(failed)
            if method == "async_current_scanners":
                assert failed["ble"]["count"] == 1
                assert hass.states.get(sensor).state == "1"
                [status] = [
                    row
                    for row in failed["receiver_paths"]["rows"]
                    if row["kind"] == "ble_scanner"
                ]
                assert status["state"] == "unavailable"
            else:
                assert failed["ble"]["state"] == "unavailable"
                assert failed["trends"][-1]["ble"] is None
                assert "ble_signals" not in failed["trends"][-1]
                assert (
                    failed["ble"]["count"] is None and not failed["ble_signal_history"]
                )
                assert hass.states.get(sensor).state == "unavailable"
            fixture.time = time.monotonic()
            await refresh()
            assert hass.states.get(sensor).state == "1"
        print(
            "PASS: Bluetooth provider failures preserved Wi-Fi refresh and recovered the advertiser sensor"
        )
    runtime.ble.clear()
    integration = sys.modules[f"custom_components.{DOMAIN}.integration"]
    started, release = asyncio.Event(), asyncio.Event()
    reads = []

    async def stalled(
        _run, _counters, *, deadline, rotation, local_ids, local_members, include_phy
    ):
        assert include_phy
        reads.append("wifi")
        started.set()
        await release.wait()
        return {
            "state": "unavailable",
            "interfaces": [],
            "count": None,
            "backend": "iw",
        }

    if runtime.refresh_task:
        await asyncio.wait_for(runtime.refresh_task, 9)
    cache_reads.clear()
    with (
        patch.object(integration, "read_wifi_cache", new=stalled),
        patch.object(runtime, "bluetooth", fake),
        patch.object(hass.config, "components", components),
    ):
        runtime.async_tick()
        pending = runtime.refresh_task
        try:
            await asyncio.wait_for(started.wait(), 3)
            assert hass.states.get(sensor).state == "1"
            fixture.time = time.monotonic()
            fixture.rssi = -53
            fixture.source = origin
            fake.async_current_scanners = lambda home: []
            runtime.async_tick()
            assert reads == ["wifi"]
            assert cache_reads == ["discovery", "count"] * 2, cache_reads
            snapshot = await ws_call(admin, next(ids), DOMAIN + "/snapshot")
            assert snapshot["ble_signal_history"][-1]["median_dbm"] == -53
            assert any(
                row["kind"] == "ble_scanner" and row["state"] == "partial"
                for row in snapshot["receiver_paths"]["rows"]
            )
            assert origin not in json.dumps(snapshot)
            fixture.rssi = None
            runtime.async_tick()
            assert runtime.ble.signal_history(time.monotonic())[-1].keys() == {"at"}
            fake.async_scanner_count = lambda home, *, connectable: 0
            runtime.async_tick()
            assert runtime.ble.snapshot(time.monotonic())["state"] == "no_scanner"
            assert not runtime.ble.signal_history(time.monotonic())
            assert reads == ["wifi"] and cache_reads.count("discovery") == 4
        finally:
            release.set()
            await asyncio.wait_for(pending, 3)
    print("PASS: pending Wi-Fi allows one Bluetooth cache pass per tick")
    runtime.ble.clear()
    runtime.async_publish()
    print("PASS: BLE cache check expires without new radio queries or an RF alarm")


async def check_scanner_selection(hass, admin, ids, entry):
    """Let the actual HA Bluetooth API arbitrate between two synthetic scanners."""

    class FixtureManager(BluetoothManager):
        def _discover_service_info(self, _info):
            # No config flows, devices or listeners outside this fixture.
            pass

    runtime = entry.runtime_data
    if pending := runtime.refresh_task:
        await asyncio.wait_for(asyncio.shield(pending), 9)
    manager = FixtureManager()
    set_manager(manager)
    assert DATA_MANAGER not in hass.data
    hass.data[DATA_MANAGER] = manager
    address = "02:00:00:00:02:01"
    identifiers = ("02:00:00:00:01:01", "02:00:00:00:01:02")
    registrations = []

    def advertise(scanner, strength, *, beacon_address=address, age=0.0):
        scanner._async_on_advertisement(
            beacon_address,
            strength,
            "Synthetic beacon",
            [],
            {},
            {42: b"fixture"},
            0 if strength == -42 else 8,
            {},
            time.monotonic() - age,
        )

    def scanner_rows(snapshot):
        return [
            row
            for row in snapshot["receiver_paths"]["rows"]
            if row["kind"] == "ble_scanner"
        ]

    try:
        for ident, strength, mode in zip(
            identifiers,
            (-42, -85),
            (BluetoothScanningMode.ACTIVE, BluetoothScanningMode.PASSIVE),
            strict=True,
        ):
            scanner = BaseHaRemoteScanner(
                ident,
                ident,
                current_mode=mode,
                requested_mode=BluetoothScanningMode.AUTO,
            )
            registrations.append(manager.async_register_scanner(scanner))
            advertise(scanner, strength, age=0.05)
            assert address in scanner.discovered_device_timestamps

        assert [
            item.source
            for item in bluetooth.async_discovered_service_info(hass, connectable=False)
        ] == [identifiers[0]]
        forbid_radio = AssertionError(
            "Spectrum Sentinel must not start or subscribe a scanner"
        )
        with (
            patch.object(runtime, "bluetooth", bluetooth),
            patch.object(
                hass.config, "components", hass.config.components | {"bluetooth"}
            ),
            patch.object(bluetooth, "async_get_scanner", side_effect=forbid_radio),
            patch.object(
                bluetooth, "async_register_callback", side_effect=forbid_radio
            ),
            patch.object(
                bluetooth, "async_scanner_devices_by_address", side_effect=forbid_radio
            ),
        ):
            await runtime.async_refresh()
            measured = await ws_call(admin, next(ids), DOMAIN + "/snapshot")
            rows = scanner_rows(measured)
            assert len(rows) == 2, (
                "Expected two bounded scanner diagnostics from actual HA APIs"
            )
            seen, not_selected = rows
            assert (
                seen["source"],
                seen["state"],
                seen["mode"],
                seen["scanner_type"],
            ) == (
                "BLE scanner 1",
                "reported",
                "active",
                "remote",
            )
            assert 0 <= seen["selected_age_s"] <= 10
            assert seen["selected_count"] == 1 and not_selected["selected_count"] == 0
            assert seen["selected_signal_count"] == 1
            assert not_selected["selected_signal_count"] == 0
            assert "selected_count" not in measured["ble"]
            assert seen["selected_dbm"] == -42 and "selected_dbm" not in not_selected
            assert seen["cached_tx_dbm"] == 0 and "cached_tx_dbm" not in not_selected
            assert "cached_tx_dbm" not in measured["ble"]
            assert measured["ble"]["advertiser_tx"] == {
                "count": 1,
                "min_dbm": 0,
                "max_dbm": 0,
            }
            assert (
                not_selected["state"] == "no_selected"
                and not_selected["mode"] == "passive"
            )
            assert "selected_age_s" not in not_selected
            assert seen["requested_mode"] == not_selected["requested_mode"] == "auto"
            assert "requested_mode" not in measured["ble"]
            assert measured["ble"]["count"] == 1 and measured["alarm"] is None
            assert measured["ble_signal_history"] == []
            # Inject a new selected advertisement in the real Core manager. No
            # radio, connection, scanner callback or second cache pass is needed.
            scanner = next(
                s
                for s in bluetooth.async_current_scanners(hass)
                if s.source == identifiers[0]
            )
            scanner._async_on_advertisement(
                address,
                -47,
                "Synthetic beacon",
                [],
                {},
                {42: b"next"},
                None,
                {},
                time.monotonic(),
            )
            runtime._read_bluetooth_cache()
            updated = await ws_call(admin, next(ids), DOMAIN + "/snapshot")
            assert scanner_rows(updated)[0]["selected_dbm"] == -47
            assert "cached_tx_dbm" not in scanner_rows(updated)[0]
            assert "advertiser_tx" not in updated["ble"]
            print("PASS: advertiser power summary followed the Home Assistant cache")
            print("PASS: cached advertiser TX metadata cleared independently of RSSI")
            [point] = updated["ble_signal_history"]
            assert point == {
                "count": 1,
                "contributing_scanners": 1,
                "median_dbm": -47,
                "strongest_dbm": -47,
                "at": updated["ble"]["measured_at"],
            }
            assert updated["alarm"] is None
            assert all(
                value not in json.dumps(updated)
                for value in (*identifiers, address, "Synthetic beacon")
            )
            runtime._read_bluetooth_cache()
            repeated = await ws_call(admin, next(ids), DOMAIN + "/snapshot")
            assert repeated["ble_signal_history"] == [
                point,
                {"at": repeated["ble"]["measured_at"]},
            ]
            print(
                "PASS: new Bluetooth RSSI counted once, retained advertisements leave gaps"
            )
            assert all(
                ident not in json.dumps(measured)
                for ident in (*identifiers, address, "Synthetic beacon")
            )

            # Exercise a count/list mismatch against real registered proxies.
            # Only the list is shortened. The selected advertisement and
            # scanner count still come from the isolated manager.
            newcomer_id = "02:00:00:00:01:03"

            class SlotScanner(BaseHaRemoteScanner):
                def get_allocations(self):
                    return SimpleNamespace(
                        slots=3, free=0, allocated=["private-slot-address"]
                    )

            newcomer = SlotScanner(
                newcomer_id,
                newcomer_id,
                connectable=True,
                current_mode=BluetoothScanningMode.AUTO,
            )
            registrations.append(manager.async_register_scanner(newcomer))
            survivor = next(
                item
                for item in bluetooth.async_current_scanners(hass)
                if item.source == identifiers[1]
            )
            with patch.object(
                bluetooth, "async_current_scanners", return_value=[newcomer, survivor]
            ):
                runtime._read_bluetooth_cache()
                partial = await ws_call(admin, next(ids), DOMAIN + "/snapshot")
                assert [
                    (row["source"], row["state"]) for row in scanner_rows(partial)
                ] == [
                    ("BLE scanner 2", "no_selected"),
                    ("BLE scanner 3", "no_selected"),
                    (None, "partial"),
                ]
                assert partial["ble"]["count"] == 1 and partial["ble"]["scanners"] == 3
                assert "unmatched_count" not in partial["ble"]
                assert newcomer_id not in json.dumps(partial)
            runtime._read_bluetooth_cache()
            restored = await ws_call(admin, next(ids), DOMAIN + "/snapshot")
            first, second, third = scanner_rows(restored)
            assert first["source"] == seen["source"] and first["state"] == "reported"
            assert second["source"] == not_selected["source"]
            assert third["source"] == "BLE scanner 3" and third["mode"] == "auto"
            assert newcomer_id not in json.dumps(restored)
            assert first["connectable"] is False and second["connectable"] is False
            assert third["connectable"] is True
            assert (third["connection_slots"], third["free_slots"]) == (3, 0)
            assert "private-slot-address" not in json.dumps(restored)
            assert "free_slots" not in restored["ble"]
            print("PASS: scanner slot counts excluded connected addresses")
            assert third["connection_attempts"] == 0
            assert "connection_attempts" not in first
            # Exercise the real aggregate with two synthetic attempts for
            # one address. No adapter, connection or pause is requested.
            target = "02:00:00:00:09:FE"
            newcomer._add_connecting(target)
            newcomer._add_connecting(target)
            try:
                runtime._read_bluetooth_cache()
                busy = await ws_call(admin, next(ids), DOMAIN + "/snapshot")
                assert scanner_rows(busy)[2]["connection_attempts"] == 2
                assert scanner_rows(busy)[2]["scan_state"] == "scanning"
                assert "connection_attempts" not in busy["ble"]
                assert target not in json.dumps(busy)
                with patch.object(runtime.ble, "_checked", time.monotonic() - 41):
                    expired = await ws_call(admin, next(ids), DOMAIN + "/snapshot")
                    assert scanner_rows(expired)[2]["state"] == "stale"
                    assert "connection_attempts" not in scanner_rows(expired)[2]
            finally:
                newcomer._finished_connecting(target, True)
                newcomer._finished_connecting(target, True)
            print("PASS: Bluetooth attempts counted without target addresses")
            assert "connectable" not in restored["ble"]
            print(
                "PASS: scanner connection support stayed separate from scanning mode and selected advertisements"
            )
            assert "requested_mode" not in third
            survivor.set_current_mode(BluetoothScanningMode.ACTIVE)
            runtime._read_bluetooth_cache()
            switched = await ws_call(admin, next(ids), DOMAIN + "/snapshot")
            changed = scanner_rows(switched)[1]
            assert changed["source"] == second["source"]
            assert changed["requested_mode"] == "auto" and changed["mode"] == "active"
            assert changed["state"] == "no_selected" and switched["ble"]["count"] == 1
            survivor.set_current_mode(BluetoothScanningMode.PASSIVE)
            print(
                "PASS: synthetic proxy mode change preserved requested mode and selection"
            )
            # The synthetic manager context changes bookkeeping only.
            with newcomer.connecting():
                runtime._read_bluetooth_cache()
                paused = await ws_call(admin, next(ids), DOMAIN + "/snapshot")
                assert scanner_rows(paused)[2]["scan_state"] == "connecting"
                assert scanner_rows(paused)[2]["connection_attempts"] == 0
                assert scanner_rows(paused)[1]["mode"] == "passive"
                assert paused["ble"]["count"] == 1
                assert newcomer_id not in json.dumps(paused)
            runtime._read_bluetooth_cache()
            resumed = await ws_call(admin, next(ids), DOMAIN + "/snapshot")
            assert scanner_rows(resumed)[2]["scan_state"] == "scanning"
            assert "scan_state" not in resumed["ble"]
            print(
                "PASS: synthetic scanner pause and recovery preserved independent cache counts"
            )
            registrations.pop()()
            print(
                "PASS: incomplete proxy list kept aliases reserved and recovered without a second discovery pass"
            )

            with patch.object(
                bluetooth, "async_current_scanners", side_effect=RuntimeError
            ):
                prior_wifi = runtime.wifi
                await runtime.async_refresh()
                unavailable = await ws_call(admin, next(ids), DOMAIN + "/snapshot")
                [status] = scanner_rows(unavailable)
                assert status["state"] == "unavailable" and status["source"] is None
                assert unavailable["ble"]["count"] == 1
                assert runtime.wifi is not prior_wifi

            registrations.pop(0)()
            await runtime.async_refresh()
            removed = await ws_call(admin, next(ids), DOMAIN + "/snapshot")
            [survivor] = scanner_rows(removed)
            assert survivor["source"] == not_selected["source"]
            assert survivor["state"] == "no_selected" and removed["alarm"] is None
            [other] = bluetooth.async_current_scanners(hass)
            other._async_on_advertisement(
                address,
                -37,
                "Synthetic beacon",
                [],
                {},
                {42: b"replacement"},
                None,
                {},
                time.monotonic(),
            )
            runtime._read_bluetooth_cache()
            switched = await ws_call(admin, next(ids), DOMAIN + "/snapshot")
            [selected] = scanner_rows(switched)
            assert (
                selected["source"] == survivor["source"]
                and selected["state"] == "reported"
            )
            assert switched["ble"]["count"] == 1
            assert "unmatched_count" not in switched["ble"]
            assert selected["selected_dbm"] == -37
            print("PASS: newest Bluetooth signal followed selected scanner replacement")
            assert switched["ble_signal_history"][-1] == {
                "count": 1,
                "contributing_scanners": 1,
                "median_dbm": -37,
                "strongest_dbm": -37,
                "at": switched["ble"]["measured_at"],
            }
            assert all(
                value not in json.dumps(switched)
                for value in (*identifiers, address, "Synthetic beacon")
            )
            print(
                "PASS: replacement Bluetooth proxy contributes one new selected reading"
            )

            # Keep the actual manager and its selected record through a
            # simulated Core suspend. Only the clock boundary changes.
            integration = sys.modules[f"custom_components.{DOMAIN}.integration"]
            sensor = entity_registry.async_get(hass).async_get_entity_id(
                "sensor", DOMAIN, f"{entry.entry_id}_ble_advertisers"
            )
            runtime._record_trend()
            assert runtime.trends[-1]["ble"] == 1
            with patch.object(
                integration.observation_clock,
                "suspend_epoch",
                return_value=runtime.ble._epoch + 1,
            ) as epoch:
                epoch.boundary = time.monotonic()
                runtime.async_publish()
                stale = await ws_call(admin, next(ids), DOMAIN + "/snapshot")
                assert not stale["trends"] and not stale["ble_signal_history"]
                assert stale["ble"]["state"] == "stale"
                assert scanner_rows(stale)[0]["state"] == "stale"
                assert all("free_slots" not in row for row in scanner_rows(stale))
                assert "connectable" not in scanner_rows(stale)[0]
                assert "selected_signal_count" not in scanner_rows(stale)[0]
                assert "scan_state" not in scanner_rows(stale)[0]
                assert "requested_mode" not in scanner_rows(stale)[0]
                assert hass.states.get(sensor).state == "unavailable"
                assert list(
                    bluetooth.async_discovered_service_info(hass, connectable=False)
                )
                runtime._read_bluetooth_cache()
                runtime._record_trend()
                runtime.async_publish()
                waiting = await ws_call(admin, next(ids), DOMAIN + "/snapshot")
                assert (
                    waiting["ble"]["count"] is None and waiting["ble"]["window_reset"]
                )
                assert scanner_rows(waiting)[0]["state"] == "no_selected"
                assert (
                    len(waiting["trends"]) == 1 and waiting["trends"][0]["ble"] is None
                )
                assert waiting["trends"][0]["ble_reset"] is True
                assert "ble_signals" not in waiting["trends"][0]
                assert hass.states.get(sensor).state == "unavailable"
                other._async_on_advertisement(
                    address,
                    -49,
                    "Synthetic beacon",
                    [],
                    {},
                    {42: b"after resume"},
                    None,
                    {},
                    time.monotonic(),
                )
                runtime._read_bluetooth_cache()
                runtime._record_trend()
                runtime.async_publish()
                awake = await ws_call(admin, next(ids), DOMAIN + "/snapshot")
                assert awake["ble"]["count"] == 1 and awake["ble"]["window_reset"]
                restored = awake["trends"][-1]
                assert restored["ble"] == restored["ble_signals"] == 1
                assert restored["ble_reset"] is True
                print("PASS: Bluetooth activity kept the shorter window after resume")
                assert scanner_rows(awake)[0]["state"] == "reported"
                assert "selected_signal_count" not in scanner_rows(awake)[0]
                assert hass.states.get(sensor).state == "1"
                [point] = awake["ble_signal_history"]
                assert point["count"] == 1 and point["median_dbm"] == -49
                assert awake["alarm"] is None
                assert all(
                    value not in json.dumps(awake)
                    for value in (
                        *identifiers,
                        address,
                        "Synthetic beacon",
                        "after resume",
                    )
                )
                print(
                    "PASS: suspended Bluetooth cache rejected retained proxy data and recovered on a new advertisement"
                )

                # The same name and payload can appear under a new address.
                # The manager merges repeat reports only for the same address.
                rotated = "02:00:00:00:02:02"
                advertise(other, -52)
                advertise(other, -52, beacon_address=rotated)
                advertise(other, -51, beacon_address=rotated)
                runtime._read_bluetooth_cache()
                runtime.async_publish()
                counted = await ws_call(admin, next(ids), DOMAIN + "/snapshot")
                assert counted["ble"]["count"] == 2, counted["ble"]
                assert hass.states.get(sensor).state == "2"
                assert all(
                    value not in json.dumps(counted)
                    for value in (*identifiers, address, rotated, "Synthetic beacon")
                )
                print("PASS: Bluetooth counts addresses once without exposing them")

                # Replace the registered proxy between adjacent signal checks.
                registrations.pop()()
                replacement = BaseHaRemoteScanner(
                    newcomer_id, newcomer_id, current_mode=BluetoothScanningMode.ACTIVE
                )
                registrations.append(manager.async_register_scanner(replacement))
                advertise(replacement, -32)
                advertise(replacement, -38, beacon_address=rotated)
                runtime._read_bluetooth_cache()
                handoff = await ws_call(admin, next(ids), DOMAIN + "/snapshot")
                point = handoff["ble_signal_history"][-1]
                assert point["median_dbm"] == -35 and point["scanner_changed"], point
                assert handoff["ble"]["count"] == 2
                assert counted["ble"]["scanners"] == handoff["ble"]["scanners"]
                assert (
                    counted["ble"]["scanner_revision"]
                    != handoff["ble"]["scanner_revision"]
                )
                assert all(
                    value not in json.dumps(handoff)
                    for value in (*identifiers, newcomer_id, address, rotated)
                )
                print(
                    "PASS: Bluetooth scanner handoff split signal history and preserved the address count"
                )
            extra_ids = []
            for i in range(17 - len(bluetooth.async_current_scanners(hass))):
                ident = f"02:00:00:00:03:{i:02X}"
                extra_ids.append(ident)
                proxy = BaseHaRemoteScanner(
                    ident, ident, current_mode=BluetoothScanningMode.PASSIVE
                )
                registrations.append(manager.async_register_scanner(proxy))
            grouped_address = "02:00:00:00:02:03"
            advertise(proxy, -42, beacon_address=grouped_address)
            grouped_tx = []
            revisions = set()
            seen = set()
            for group, size in [(1, 16), (2, 1)]:
                runtime._read_bluetooth_cache()
                snap = await ws_call(admin, next(ids), DOMAIN + "/snapshot")
                assert (
                    snap["ble"]["scanner_group"],
                    snap["ble"]["scanner_groups"],
                ) == (group, 2)
                labels = {row["source"] for row in scanner_rows(snap) if row["source"]}
                revisions.add(snap["ble"]["scanner_revision"])
                assert len(labels) == size and seen.isdisjoint(labels)
                seen.update(labels)
                assert all(ident not in json.dumps(snap) for ident in extra_ids)
                assert grouped_address not in json.dumps(snap)
                grouped_tx.extend(
                    (row["selected_dbm"], row["cached_tx_dbm"])
                    for row in scanner_rows(snap)
                    if row.get("selected_dbm") == -42 and "cached_tx_dbm" in row
                )
            assert len(revisions) == 1
            assert grouped_tx == [(-42, 0)], grouped_tx
            assert len(seen) == 17
            print("PASS: Bluetooth scanner groups covered 17 registrations")

            # Change one contributor without changing the report or scanner count.
            ident = "02:00:00:00:04:00"
            extra = BaseHaRemoteScanner(
                ident, ident, current_mode=BluetoothScanningMode.PASSIVE
            )
            registrations.append(manager.async_register_scanner(extra))
            sources = bluetooth.async_current_scanners(hass)
            assert len(sources) == 18
            for batch, selected_sources in enumerate(
                (sources[:-1], sources[1:], sources[1:])
            ):
                for index, scanner in enumerate(selected_sources):
                    advertise(
                        scanner,
                        -61,
                        beacon_address=f"02:00:00:00:{batch + 5:02X}:{index:02X}",
                    )
                runtime._read_bluetooth_cache()
                snap = await ws_call(admin, next(ids), DOMAIN + "/snapshot")
                point = snap["ble_signal_history"][-1]
                assert point["count"] == point["contributing_scanners"] == 17, point
                assert "unmatched_count" not in snap["ble"]
                assert point.get("scanner_changed", False) == (batch == 1), point
                assert "02:00:00:00:" not in json.dumps(snap)
            print(
                "PASS: 17 contributing Bluetooth scanners separated a handoff from a group rotation"
            )
            revision = snap["ble"]["scanner_revision"]
            # Simulate one unavailable registration in the manager's list.
            # The other 17 proxies and discovery cache still belong to Core.
            partial_labels = set()
            with patch.object(
                bluetooth, "async_current_scanners", return_value=[*sources[:-1], None]
            ):
                for _ in range(2):
                    runtime._read_bluetooth_cache()
                    snap = await ws_call(admin, next(ids), DOMAIN + "/snapshot")
                    assert snap["ble"]["scanner_identified"] == 17
                    assert "scanner_revision" not in snap["ble"]
                    assert "scanner_group" not in snap["ble"]
                    rows = scanner_rows(snap)
                    assert rows[-1]["source"] is None and rows[-1]["state"] == "partial"
                    assert all("cached_tx_dbm" not in row for row in rows)
                    assert all("selected_signal_count" not in row for row in rows)
                    partial_labels.update(row["source"] for row in rows[:-1])
            assert len(partial_labels) == 17
            runtime._read_bluetooth_cache()
            restored = await ws_call(admin, next(ids), DOMAIN + "/snapshot")
            assert "scanner_identified" not in restored["ble"]
            assert restored["ble"]["scanner_groups"] == 2
            assert restored["ble"]["scanner_revision"] == revision
            print(
                "PASS: one missing registration kept all 17 remaining scanners in rotation"
            )

            # Capture real Core discoveries, then remove the proxy before
            # the integration can read the registration count and list.
            advertise(extra, -53, beacon_address="02:00:00:00:08:01")
            advertise(extra, -63, beacon_address="02:00:00:00:08:02")
            advertise(proxy, -73, beacon_address="02:00:00:00:08:03")
            discoveries = tuple(
                bluetooth.async_discovered_service_info(hass, connectable=False)
            )
            registrations.pop()()
            assert len(bluetooth.async_current_scanners(hass)) == 17
            with patch.object(
                bluetooth, "async_discovered_service_info", return_value=discoveries
            ):
                runtime._read_bluetooth_cache()
            removed = await ws_call(admin, next(ids), DOMAIN + "/snapshot")
            assert removed["ble"]["scanner_revision"] != revision
            point = removed["ble_signal_history"][-1]
            assert point["count"] == 3 and point["unmatched_reports"] == 2, point
            # The minute also includes earlier discoveries from the removed proxy.
            expected = sum(record.source == extra.source for record in discoveries)
            assert expected > point["unmatched_reports"]
            assert removed["ble"]["unmatched_count"] == expected
            assert removed["ble"]["unmatched_signal_count"] == expected
            assert "unmatched_count" not in point
            print(
                "PASS: the Bluetooth minute distinguished earlier unmatched reports from new signals"
            )
            assert point["median_dbm"] == -63 and point["strongest_dbm"] == -53, point
            assert "contributing_scanners" not in point
            assert "02:00:00:00:" not in json.dumps(removed)
            print(
                "PASS: proxy removal preserved three signals and identified two unmatched reports"
            )
    finally:
        while registrations:
            registrations.pop()()
        manager.async_stop()
        del hass.data[DATA_MANAGER]
        set_manager(None)
        runtime.ble.clear()
        runtime.async_publish()
    print(
        "PASS: actual HA Bluetooth selection and scanner removal remained anonymous and outside RF alerts"
    )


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
        fields = flow["data_schema"]({})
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


async def check_collector_rotation(hass, client, entry, old_key, admin, ids):
    new_key = secrets.token_urlsafe(32)
    new_digest = sha256(new_key.encode("ascii")).hexdigest()
    runtime = entry.runtime_data
    options = {**(entry.options or entry.data), "key_digest": new_digest}
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    shown = flow["data_schema"]({})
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
    assert "collector_key" not in invalid["data_schema"]({})["external_receivers"]
    assert (
        entry.runtime_data is runtime
        and runtime.digest == sha256(old_key.encode("ascii")).hexdigest()
    )
    # Another open copy has an invalid submission in progress when the
    # first form commits. Correcting it later must not replace the new key.
    retry_flow = await hass.config_entries.options.async_init(entry.entry_id)
    retry_input = retry_flow["data_schema"]({})
    retry_input["external_receivers"]["expected_receivers"] = "bad id"
    retry = await hass.config_entries.options.async_configure(
        retry_flow["flow_id"], retry_input
    )
    assert retry["type"] == "form" and retry["errors"]["base"] == "invalid_receiver_id"
    retry_input["external_receivers"].update(
        expected_receivers="other", collector_key=old_key
    )
    sender["collector_key"] = new_key
    saved = await hass.config_entries.options.async_configure(flow["flow_id"], shown)
    assert saved["type"] == "create_entry" and dict(entry.options) == options
    assert not runtime.digest, "A committed key change left the prior feed active"
    await asyncio.wait_for(hass.async_block_till_done(), 5)
    assert entry.runtime_data is not runtime and entry.runtime_data.digest == new_digest
    assert new_key not in json.dumps(dict(entry.options))
    await assert_superseded_form(hass, entry, retry_flow, retry_input)
    assert entry.runtime_data.digest == new_digest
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
    for route, payload in (("power", power), ("telemetry", telemetry)):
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
    shown = flow["data_schema"]({})
    stale_enabled = await hass.config_entries.options.async_init(entry.entry_id)
    restored_copy = await hass.config_entries.options.async_init(entry.entry_id)
    restored_input = restored_copy["data_schema"]({})
    restored_input["external_receivers"]["clear_receiver_watch"] = True
    stale_input = stale_enabled["data_schema"]({})
    stale_input["external_receivers"]["collector_key"] = new_key
    # Neither a browser-autofilled key nor an invalid watch edit can veto revocation.
    shown["external_receivers"].update(
        collector_enabled=False, collector_key=new_key, expected_receivers="bad id"
    )
    saved = await hass.config_entries.options.async_configure(flow["flow_id"], shown)
    assert saved["type"] == "create_entry"
    assert dict(entry.options) == {**options, "key_digest": ""}
    assert not runtime.digest, "Disabling the feed left the prior credential effective"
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
    shown = flow["data_schema"]({})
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
    clear_input = stale_watch["data_schema"]({})
    clear_input["external_receivers"]["clear_receiver_watch"] = True

    # Clearing the watch is independent of disabling input and is never persisted as a flag.
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    shown = flow["data_schema"]({})
    unchanged = await hass.config_entries.options.async_init(entry.entry_id)
    before = entry.options
    noop = await hass.config_entries.options.async_configure(
        unchanged["flow_id"], unchanged["data_schema"]({})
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
    shown = retry["data_schema"]({})
    sender = shown["external_receivers"]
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
    shown = flow["data_schema"]({})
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


async def check_rapid_options(hass, entry, integration, admin, ids):
    """Complete an old cache read between an options commit and the reload."""
    old = entry.runtime_data
    await asyncio.wait_for(asyncio.shield(old.refresh_task), 9)
    before = old.wifi
    history = list(old.trends)
    publications = []
    unsubscribe = old.async_listen(lambda: publications.append(old.wifi))
    initial = dict(entry.options)
    stale = await hass.config_entries.options.async_init(entry.entry_id)
    stale_input = stale["data_schema"]({})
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

    allow_reload = asyncio.Event()
    reload_entry = type(hass.config_entries).async_reload

    async def delayed_reload(manager, entry_id, *args, **kwargs):
        if entry_id == entry.entry_id:
            await allow_reload.wait()
        return await reload_entry(manager, entry_id, *args, **kwargs)

    with patch.object(type(hass.config_entries), "async_reload", delayed_reload):
        try:
            assert old.wifi_hardware is not None
            with patch.object(integration, "read_wifi_cache", new=finish_during_update):
                await old.async_refresh()
            assert old.ready and not old.current_options
            await assert_superseded_form(hass, entry, stale, stale_input)
            assert dict(entry.options) == final
            print("PASS: old form cannot reverse opt-outs while reload is pending")
            assert old.wifi is before and list(old.trends) == history, (
                "Old options accepted a late cache result"
            )
            old.async_publish()
            assert not publications, "A superseded runtime published observations"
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
            allow_reload.set()
            unsubscribe()
            await asyncio.wait_for(hass.async_block_till_done(), 12)
    current = entry.runtime_data
    assert current is not old and current is hass.data[DOMAIN]
    assert current.ready and current.current_options and dict(current.options) == final
    assert current.wifi_hardware is None and current.wifi_link is None
    assert not old.ready and not old.listeners and old.receiver_timer is None
    assert not old.managed_signals.active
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


async def check_disabled_signal_hint(hass, runtime, admin, ids):
    """Discover disabled registry metadata without opening states or enabling entities."""
    registry = entity_registry.async_get(hass)
    disabled = entity_registry.RegistryEntryDisabler.USER
    items = [
        registry.async_get_or_create(
            "sensor",
            "fixture_radio",
            f"hidden_fixture_{i}",
            suggested_object_id=f"hidden_fixture_{i}",
            original_device_class=device_class,
            disabled_by=disabled,
        )
        for i, device_class in enumerate(("power", None, "signal_strength"))
    ]
    sensor = items[-1]
    hint = [{"state": "waiting", "disabled_signal": True}]
    probe = type(runtime.managed_signals)(hass)
    probe.async_start()
    try:
        # Isolate a registry page from the other fixtures. All entries and
        # subsequent registry lookups still use Core's real entity registry.
        with patch.object(probe, "_registry", wraps=registry) as watched:
            with patch.object(
                type(hass.states),
                "get",
                side_effect=AssertionError("Disabled state read"),
            ):
                probe._entries = iter(items[:2])
                probe.async_tick()
                assert probe.summary(time.monotonic()) == []
                probe._entries = iter(items)
                probe._next_discovery = None
                probe.async_tick()
                assert probe.summary(time.monotonic()) == hint
                watched.async_get.assert_not_called()
                probe.async_tick()
                assert probe.summary(time.monotonic()) == hint
                watched.async_get.assert_called_once_with(sensor.id)
        with patch.object(runtime, "managed_signals", probe):
            snapshot = await ws_call(
                admin, next(ids), DOMAIN + "/snapshot", view="summary"
            )
        assert managed_paths(snapshot) == [
            {
                "scope": "ha_entity",
                "kind": "ha_signal",
                "state": "waiting",
                "disabled_signal": True,
                "at": None,
                "basis": None,
                "source": None,
            }
        ]
        assert "signal_revision" not in snapshot["receiver_paths"]
        wire = json.dumps(snapshot)
        assert "hidden_fixture" not in wire and sensor.id not in wire
        assert (
            registry.async_get(sensor.id).disabled_by == disabled
            and hass.states.get(sensor.entity_id) is None
        )
        registry.async_update_entity(sensor.entity_id, disabled_by=None)
        probe.async_tick()
        assert probe.summary(time.monotonic()) == []
        again = registry.async_update_entity(sensor.entity_id, disabled_by=disabled)
        probe._entries = iter([again])
        probe._next_discovery = None
        probe.async_tick()
        assert probe.summary(time.monotonic()) == hint
        registry.async_remove(sensor.entity_id)
        probe.async_tick()
        assert probe.summary(time.monotonic()) == []
    finally:
        probe.async_stop()
        for item in items:
            if registry.async_get(item.id) is not None:
                registry.async_remove(item.entity_id)
    print(
        "PASS: automatic discovery reports disabled signal sensors without state reads or changes"
    )


async def check_signal_selection(hass, entry, admin, ids):
    """Pick a sensor beyond the automatic cap and exercise real registry changes."""
    registry = entity_registry.async_get(hass)
    keys = [signal_fixture(hass, f"chosen_fixture_{i}") for i in range(8)]
    ratio = signal_fixture(
        hass, "chosen_fixture_8", "17", extras={"unit_of_measurement": "dB"}
    )
    keys.append(ratio)
    owners = [registry.async_get(key).id for key in (ratio, keys[0])]
    initial = dict(entry.options)
    assert initial["key_digest"] and initial["use_ha_signal_strength"]

    async def open_options():
        flow = await hass.config_entries.options.async_init(entry.entry_id)
        return flow, flow["data_schema"]({})

    async def save(flow, fields):
        result = await hass.config_entries.options.async_configure(
            flow["flow_id"], fields
        )
        assert result["type"] == "create_entry", result.get("errors")
        await asyncio.wait_for(hass.async_block_till_done(), 5)

    async def rows():
        snapshot = await ws_call(admin, next(ids), DOMAIN + "/snapshot", view="summary")
        report = snapshot["receiver_paths"]
        paths = report["rows"]
        if any(r["scope"] == "ha_entity" and r["source"] for r in paths):
            assert (
                report["signal_revision"] == entry.runtime_data.managed_signals.revision
            )
        else:
            assert "signal_revision" not in report
        wire = json.dumps(report)
        assert "chosen_fixture" not in wire and all(
            owner not in wire for owner in owners
        )
        return [r for r in paths if r["kind"] in {"ha_signal", "ha_signal_db"}]

    flow, fields = await open_options()
    assert fields["signal_selection"] == {"signal_entities": []}
    for bad, code in [
        (keys, "too_many_signals"),
        ([keys[0], keys[0]], "duplicate_signal"),
        ([keys[0], registry.async_get(keys[0]).id], "duplicate_signal"),
        *[
            ([f"sensor.fixture_{name}"], "invalid_signal")
            for name in (
                "wrong_unit",
                "disabled",
                "restored",
                "before_registry_owner",
                "unregistered",
            )
        ],
    ]:
        fields["signal_selection"]["signal_entities"] = bad
        flow = await hass.config_entries.options.async_configure(
            flow["flow_id"], fields
        )
        assert flow["type"] == "form" and flow["errors"]["base"] == code
        sections = probatio.to_field_list(
            flow["data_schema"], custom_serializer=cv.custom_serializer
        )
        picker = next(
            field for field in sections if field["name"] == "signal_selection"
        )
        assert (
            picker["expanded"]
            and flow["data_schema"]({})["signal_selection"]["signal_entities"] == bad
        )
        assert dict(entry.options) == initial

    fields["signal_selection"]["signal_entities"] = [ratio, keys[0]]
    await save(flow, fields)
    assert dict(entry.options) == {**initial, "signal_registry_ids": owners}
    observer = entry.runtime_data.managed_signals
    with patch.object(
        observer, "_discover", side_effect=AssertionError("Unexpected discovery")
    ):
        observer.async_tick()
    first, second = await rows()
    initial_revision = observer.revision
    assert initial_revision is not None
    assert (
        first["selected"]
        and first["source"] == "HA signal 1"
        and first["signal_db"] == 17
    )
    assert (
        second["selected"]
        and second["source"] == "HA signal 2"
        and second["signal_dbm"] == -64
    )

    flow, fields = await open_options()
    assert fields["signal_selection"]["signal_entities"] == [ratio, keys[0]]
    assert hass.states.async_remove(keys[0])
    await hass.async_block_till_done()
    empty = (await rows())[1]
    assert empty["state"] == "waiting" and "waiting_reason" not in empty
    registry.async_update_entity(
        keys[0], disabled_by=entity_registry.RegistryEntryDisabler.USER
    )
    observer.async_tick()
    assert (await rows())[1] == {**empty, "waiting_reason": "disabled"}

    # A disabled choice can move, but adding another disabled sensor still fails.
    fields["signal_selection"]["signal_entities"] = [
        keys[0],
        ratio,
        "sensor.fixture_disabled",
    ]
    flow = await hass.config_entries.options.async_configure(flow["flow_id"], fields)
    assert flow["errors"]["base"] == "invalid_signal"
    fields["signal_selection"]["signal_entities"] = [keys[0], owners[1]]
    flow = await hass.config_entries.options.async_configure(flow["flow_id"], fields)
    assert flow["errors"]["base"] == "duplicate_signal"
    fields["signal_selection"]["signal_entities"] = [keys[0], ratio, keys[1]]
    await save(flow, fields)
    assert entry.options["signal_registry_ids"] == [
        owners[1],
        owners[0],
        registry.async_get(keys[1]).id,
    ]
    moved, relative, added = await rows()
    moved_revision = entry.runtime_data.managed_signals.revision
    assert observer.revision is None and moved_revision != initial_revision
    assert moved == {**empty, "source": "HA signal 1", "waiting_reason": "disabled"}
    assert relative["signal_db"] == 17 and added["signal_dbm"] == -64
    flow, fields = await open_options()
    assert fields["signal_selection"]["signal_entities"] == [keys[0], ratio, keys[1]]
    registry.async_update_entity(keys[0], disabled_by=None)
    hass.states.async_set(keys[0], "unavailable", {**HA_SIGNAL_ATTRS, "restored": True})
    fields["signal_selection"]["signal_entities"] = [ratio, owners[1]]
    await save(flow, fields)
    assert entry.options["signal_registry_ids"] == owners
    assert (await rows())[1] == {**empty, "waiting_reason": "restored"}
    observer = entry.runtime_data.managed_signals
    assert observer.revision not in (initial_revision, moved_revision, None)
    flow, fields = await open_options()
    for value, attrs, reason in (
        ("unavailable", {"restored": True}, "restored"),
        ("unknown", {}, "unknown"),
        ("unavailable", {}, "unavailable"),
        ("private-first-value", {}, "invalid"),
        ("11", {"unit_of_measurement": "private-unit"}, "incompatible"),
    ):
        hass.states.async_set(keys[0], value, {**HA_SIGNAL_ATTRS, **attrs})
        with patch.object(observer, "_registry", wraps=registry) as watched:
            observer.async_tick()
            assert watched.async_get.call_count == len(owners)
            assert observer.summary(time.monotonic())[1]["waiting_reason"] == reason
            assert watched.async_get.call_count == len(owners)
        assert (await rows())[1] == {**empty, "waiting_reason": reason}
    hass.states.async_set(keys[0], "-54", HA_SIGNAL_ATTRS)
    observer.async_tick()
    recovered = (await rows())[1]
    assert recovered["signal_dbm"] == -54
    assert "waiting_reason" not in recovered and "previous_report" not in recovered
    assert hass.states.async_remove(keys[0])
    await hass.async_block_till_done()
    registry.async_remove(keys[0])
    replacement = registry.async_get_or_create(
        "sensor",
        "fixture_radio",
        "replacement",
        suggested_object_id=keys[0].split(".", 1)[1],
    )
    assert replacement.entity_id == keys[0] and replacement.id != owners[1]
    hass.states.async_set(keys[0], "-44", HA_SIGNAL_ATTRS)
    renamed = registry.async_update_entity(
        ratio, new_entity_id="sensor.chosen_fixture_renamed"
    )
    hass.states.async_set(
        renamed.entity_id, "19", {**HA_SIGNAL_ATTRS, "unit_of_measurement": "dB"}
    )
    await hass.async_block_till_done()
    observer.async_tick()
    first, second = await rows()
    assert first["signal_db"] == 19 and "previous_report" not in first
    assert (
        second["state"] == "waiting"
        and second["waiting_reason"] == "missing"
        and second["basis"] is None
        and second["at"] is None
    )
    fields["signal_selection"]["signal_entities"] = [keys[0], renamed.entity_id]
    flow = await hass.config_entries.options.async_configure(flow["flow_id"], fields)
    assert flow["errors"]["base"] == "invalid_signal"
    fields["signal_selection"]["signal_entities"] = [ratio, keys[0]]
    await save(flow, fields)
    assert entry.options["signal_registry_ids"] == owners

    flow, fields = await open_options()
    assert fields["signal_selection"]["signal_entities"] == [renamed.entity_id]
    assert flow["description_placeholders"] == {"missing_positions": "HA signal 2"}
    print(
        "PASS: missing, disabled and restored sensors are distinct without extra registry reads on snapshot"
    )
    fields["use_ha_signal_strength"] = False
    await save(flow, fields)
    assert entry.options["signal_registry_ids"] == owners and not observer.active
    assert entry.runtime_data.managed_signals is None
    assert observer.revision is None and (await rows())[0]["state"] == "disabled"
    print(
        "PASS: sensor numbering revisions change across reloads and disappear on opt-out"
    )
    flow, fields = await open_options()
    fields["use_ha_signal_strength"] = True
    fields.pop("signal_selection")
    await save(flow, fields)
    assert entry.options["signal_registry_ids"] == owners
    assert (await rows())[1]["state"] == "waiting"

    flow, fields = await open_options()
    fields["signal_selection"]["signal_entities"] = []
    flow = await hass.config_entries.options.async_configure(flow["flow_id"], fields)
    assert flow["errors"]["base"] == "choose_automatic"
    fields["external_receivers"]["collector_enabled"] = False
    await save(flow, fields)
    assert (
        not entry.runtime_data.digest and entry.options["signal_registry_ids"] == owners
    )
    flow, fields = await open_options()
    assert fields["signal_selection"]["remove_missing_signals"] is False
    assert flow["description_placeholders"]["missing_positions"] == "HA signal 2"
    fields["signal_selection"]["remove_missing_signals"] = True
    await save(flow, fields)
    assert entry.options["signal_registry_ids"] == owners[:1]
    assert len(await rows()) == 1
    flow, fields = await open_options()
    assert "remove_missing_signals" not in fields["signal_selection"]
    assert not flow["description_placeholders"]["missing_positions"]
    fields["signal_selection"]["automatic_signals"] = True
    await save(flow, fields)
    assert dict(entry.options) == {**initial, "key_digest": ""}
    assert not any(row.get("selected") for row in await rows())
    print(
        "PASS: selected signal sensors keep private positions across rename, replacement, opt-out and reset"
    )


async def check_rf_suspend(
    hass,
    runtime,
    client,
    endpoint,
    payload,
    auth,
    admin,
    ids,
    watch_id,
    alarm_id,
    first_export,
    rises,
):
    """Simulate a clock break between the two intake checks of one HTTP upload."""
    clock = sys.modules[f"custom_components.{DOMAIN}.observation_clock"]
    transport = sys.modules[f"custom_components.{DOMAIN}.transport"]
    epoch = clock.suspend_epoch()
    samples = iter((epoch, epoch + 1))
    # Keep the normal watchdog test on its original clock after this scenario.
    try:
        with (
            patch.object(clock, "suspend_epoch", return_value=epoch + 1) as resumed,
            patch.object(
                transport,
                "observation_clock",
                SimpleNamespace(suspend_epoch=lambda: next(samples)),
            ),
        ):
            resumed.boundary = time.monotonic()
            interrupted = {
                **payload,
                "measured_at": time.time(),
                "acquisition": {**payload["acquisition"], "sequence": 16},
            }
            async with client.post(
                endpoint, json=interrupted, headers=auth
            ) as response:
                assert response.status == 408, response.status
            assert hass.states.get(alarm_id).state == "unavailable"
            assert hass.states.get(watch_id).state == "on"
            assert runtime.receiver_timer is None
            snapshot = await ws_call(
                admin, next(ids), DOMAIN + "/snapshot", source="isolated"
            )
            assert snapshot["alarm"] is None and snapshot["power"] is None
            assert snapshot["receiver_health"]["fault"] is True
            [source] = snapshot["power_sources"]
            assert source["state"] == "stale" and source["peak_db"] is None
            assert source["measured_at"] == payload["measured_at"]
            assert snapshot["sweep"] is None and snapshot["sweep_sources"]
            assert all(row["state"] == "stale" for row in snapshot["sweep_sources"])
            assert snapshot["radio_sources"] and all(
                row["state"] == "stale" and not row["metrics"]
                for row in snapshot["radio_sources"]
            )
            saved = await ws_call(
                admin,
                next(ids),
                EVIDENCE_COMMAND,
                evidence_id=first_export["evidence_id"],
            )
            assert (
                saved["rise"] == first_export["rise"]
                and saved["spectrum"] == first_export["spectrum"]
            )
            assert (
                saved["context_review"]["at_detection"]
                == first_export["context_review"]["at_detection"]
            )
            assert (
                saved["context_review"]["at_export"]
                == [{"reason": "expired", "received_later": False}] * 2
            )
            assert not saved["radio_context"] and rises == [saved["rise"]]
    finally:
        runtime.async_publish()
        runtime.async_schedule_receiver_timer()
    print(
        "PASS: simulated RF suspend rejected the interrupted upload, expired live coverage and preserved incident evidence"
    )


def wifi_count_entity(entry):
    """Locate the registered Wi-Fi listener without assuming listener order."""
    [entity] = [
        owner
        for listener in entry.runtime_data.listeners
        if (owner := getattr(listener, "__self__", None)) is not None
        and getattr(owner, "unique_id", None) == f"{entry.entry_id}_wifi_observations"
    ]
    return entity


async def check_wifi_entity_expiry(hass, entry, integration):
    """Expire a local contribution, then the last relay, between Core ticks."""
    runtime = entry.runtime_data
    sensor = entity_registry.async_get(hass).async_get_entity_id(
        "sensor", DOMAIN, f"{entry.entry_id}_wifi_observations"
    )
    assert sensor is not None
    relay = integration.RemoteWifiFeed()
    changes = asyncio.Queue()

    @callback
    def changed(event):
        state = event.data.get("new_state")
        if event.data["entity_id"] == sensor and state:
            changes.put_nowait(state.state)

    now = time.monotonic()
    relay.accept(
        {
            "source": "fixture",
            "measured_at": 56,
            "state": "fresh",
            "interfaces": [
                {
                    "name": "radio-1",
                    "state": "fresh",
                    "channels": [
                        {
                            "frequency_mhz": 2412,
                            "count": 2,
                            "strongest_dbm": -42,
                            "median_dbm": -60,
                        }
                    ],
                }
            ],
        },
        100,
        steady_now=now,
    )
    with (
        patch.object(runtime, "remote_wifi", relay),
        patch.object(runtime, "wifi_checked", now - 39.8),
        patch.object(
            runtime, "wifi_epoch", integration.observation_clock.suspend_epoch()
        ),
        patch.object(runtime, "wifi", {**runtime.wifi, "count": 3, "state": "fresh"}),
        patch.object(runtime, "async_refresh"),
        patch.object(integration, "read_wifi_cache") as read,
    ):
        runtime.async_publish()
        assert hass.states.get(sensor).state == "5"
        entity = wifi_count_entity(entry)
        first = entity._timer
        assert first is not None
        # A refreshed observation with the same count moves the expiry only.
        runtime.wifi_checked = now - 39.6
        runtime.async_publish()
        assert first.cancelled() and entity._timer is not None
        assert entity._deadline == runtime.wifi_checked + 40
        timer = entity._timer
        runtime.async_publish()
        assert entity._timer is timer
        unsubscribe = hass.bus.async_listen(EVENT_STATE_CHANGED, changed)
        try:
            with patch.object(runtime, "async_publish"):
                for expected in ("2", "unavailable"):
                    assert await asyncio.wait_for(changes.get(), 3) == expected
                    assert hass.states.get(sensor).state == expected
                    assert runtime.wifi_count_update(time.monotonic())[0] == (
                        2 if expected == "2" else None
                    )
        finally:
            unsubscribe()
        read.assert_not_awaited()
        assert entity._timer is None
    runtime.async_publish()
    print("PASS: Wi-Fi entity expired local and relay counts without polling")


async def refresh_fixture_inventory(runtime, kernel, phys, checked, *, extra=()):
    """Complete an independent, synthetic adapter check between interface reads."""
    module = sys.modules[f"custom_components.{DOMAIN}.wifi_hardware"]
    channels = (
        tuple(
            kernel.PhyChannel(phy, 1, 5180000, False, tx_limit_mbm=1750) for phy in phys
        )
        + extra
    )
    runtime.wifi_hardware._next_due = None
    with (
        patch.object(module, "monotonic", return_value=checked),
        patch.object(
            kernel, "read_phy_inventory", return_value=kernel.PhyInventory(channels)
        ),
        patch.object(module.wifi_interface_flags, "read_flags", return_value=None),
    ):
        await runtime.wifi_hardware.async_refresh()


async def check_iw_identity(runtime, admin, ids, integration, kernel):
    """Drive fallback identity loss and shared PHYs through the Core summary."""
    observations = sys.modules[f"custom_components.{DOMAIN}.observations"]
    calls = []

    async def listing(*args):
        if args == ("dev",):
            if step >= 6:
                return "".join(
                    f"phy#{phy}\nInterface test{i}\n ifindex {i}\n wdev 0x{99 if i == 4 and step == 9 else i}\n"
                    " channel 36 (5180 MHz), width: 80 MHz, center1: 5210 MHz, punctured: 0x4\n"
                    f" txpower {i}.25 dBm\n"
                    for i, phy in enumerate((0, 0, 0, 0, 7 if step == 9 else 1, 2), 1)
                )
            return (
                "Interface test0\n ifindex 1\n wdev 0x7\n"
                "Interface test1\n ifindex 2\n wdev 0x100000007\n"
                + ("Unnamed/non-netdev interface\n wdev 0x07\n" if conflict else "")
                + "phy#0\n Interface partial\n ifindex 9\n"
            )
        _, name, kind, action = args
        assert action == "dump" and kind in ("scan", "survey")
        calls.append(name)
        if kind == "scan":
            if step >= 6:
                return f"BSS fixture(on {name})\nfreq: 5180\nsignal: -64 dBm\nlast seen: 1 ms ago\n"
            return ""
        return (
            f"Survey data from {name}\nfrequency: 5180 MHz [in use]\n"
            f"channel active time: {step * 100} ms\nchannel busy time: {step * 25} ms\n"
        )

    with patch.object(integration, "run_iw", new=listing):
        for step in range(1, 10):
            conflict = step == 3
            calls.clear()
            await runtime.async_refresh()
            view = await ws_call(admin, next(ids), DOMAIN + "/snapshot", view="summary")
            [observer] = view["wifi_sources"]
            assert observer["backend"] == "iw" and "0x100000007" not in json.dumps(view)
            rows = {row["name"]: row for row in observer["interfaces"]}
            if step >= 6:
                assert observer["interface_total"] == 6
                expected = (
                    ["test1", "test2", "test5", "test6"]
                    if step < 8
                    else ["test1", "test3", "test4", "test5"]
                )
                assert list(rows) == expected
                assert [row["local_phy"] for row in rows.values()] == (
                    [0, 0, 1, 2] if step < 8 else [0, 0, 0, 7 if step == 9 else 1]
                )
                if step == 6:
                    await refresh_fixture_inventory(
                        runtime, kernel, (0, 1, 2), time.monotonic()
                    )
                for name, row in rows.items():
                    changed = step == 9 and name in {"test4", "test5"}
                    assert row["inventory_matched"] is (step > 6 and not changed), row
                if step == 9:
                    print(
                        "PASS: iw retained off-page interfaces and retired replaced adapter matches"
                    )
                    print(
                        "PASS: local Wi-Fi interfaces kept their physical radio numbers across rotation"
                    )
                assert rows["test1"]["tx_levels"] == [{"mbm": 125}]
                assert rows["test1"]["puncturing"] == [
                    {"center_mhz": 5210, "bitmap": 4}
                ]
                assert rows["test1"]["operating_channels"] == [
                    {"frequency_mhz": 5180, "width_mhz": 80}
                ]
                point = view["trends"][-1]
                assert point["wifi"] == 4 and observer["count"] == 4
                assert point["wifi_omitted"] == 2
                assert point.get("wifi_changed", False) is (step in (8, 9)), step
                assert "test" not in json.dumps(point)
                if step == 8:
                    prior_interfaces = {
                        name: row["interface_revision"] for name, row in rows.items()
                    }
                    prior = {
                        name: row["channel_revision"] for name, row in rows.items()
                    }
                    assert rows["test3"]["survey"][0]["busy_issue"] == "baseline"
                    assert rows["test1"]["survey"][0]["busy_pct"] == 25
                if step == 9:
                    # Same name, interface index and count, new wireless device.
                    assert rows["test3"]["survey"][0]["busy_pct"] == 25
                    assert rows["test4"]["survey"][0]["busy_issue"] == "baseline"
                    # test5 kept its interface IDs but now belongs to another radio.
                    assert rows["test5"]["survey"][0]["busy_issue"] == "baseline"
                    assert rows["test5"]["survey"][0]["busy_pct"] is None
                    print("PASS: new physical radio started fresh survey counters")
                    assert "0x99" not in json.dumps(view)
                    for name, row in rows.items():
                        assert (
                            row["interface_revision"] != prior_interfaces[name]
                        ) is (name in {"test4", "test5"})
                        assert (row["channel_revision"] != prior[name]) is (
                            name in {"test4", "test5"}
                        )
                    assert set(point) == {
                        "wifi",
                        "ble",
                        "at",
                        "wifi_changed",
                        "wifi_omitted",
                    }
                    print(
                        "PASS: Wi-Fi history kept omissions across interface rotation"
                    )
                assert sorted(calls) == sorted(list(rows) * 2)
                assert "interface_total" not in runtime._local_wifi(
                    runtime.wifi_checked + observations.WIFI_STALE_S
                )
                continue
            assert "interface_total" not in observer
            assert "wifi_omitted" not in view["trends"][-1]
            assert calls.count("test1") == 2
            assert rows["test1"]["inventory_issue"] == "unknown_phy"
            assert rows["partial"]["local_phy"] == 0
            assert rows["partial"]["inventory_issue"] == "incomplete_identity"
            assert rows["partial"]["inventory_matched"] is False
            assert rows["partial"]["survey"][0]["busy_issue"] == "unknown_identity"
            assert rows["test1"]["survey"][0]["busy_pct"] == (None if step == 1 else 25)
            if conflict:
                assert "test0" not in calls
                assert rows["test0"]["state"] == "unavailable"
                assert not rows["test0"]["survey"]
            else:
                assert calls.count("test0") == 2
                [survey] = rows["test0"]["survey"]
                if step in (1, 4):
                    assert survey["busy_issue"] == "baseline"
                else:
                    assert survey["busy_pct"] == 25
    print(
        "PASS: iw isolated a conflict, rotated six interfaces and detected same-name device replacement"
    )
    # Keep the six-interface local cache and add a separate five-interface relay.
    steady = 100
    clock = SimpleNamespace(
        monotonic=lambda: steady, time=lambda: steady + 1_800_000_000
    )
    with patch.object(integration, "time", clock):
        isolated = integration.Runtime(runtime.hass, runtime.entry)
        isolated.wifi = runtime.wifi
        isolated.wifi_checked = steady
        isolated.remote_wifi.accept(
            {
                "source": "fixture",
                "measured_at": clock.time(),
                "state": "fresh",
                "interface_total": 5,
                "interfaces": [
                    {"name": name, "state": "fresh", "channels": row["channels"]}
                    for name, row in rows.items()
                ],
            },
            clock.time(),
            steady_now=steady,
        )
        for steady in (100, 140, 145):
            isolated._record_trend()
            assert isolated.trends[-1]["wifi"] == isolated.wifi_count_update(steady)[0]
        assert [(p["wifi"], p.get("wifi_omitted")) for p in isolated.trends] == [
            (8, 3),
            (4, 1),
            (None, None),
        ]
        # Advance steady time while stepping the wall clock back.
        for steady, offset, length in ((146, 145, 1), (147, 146, 2), (148, 95, 1)):
            clock.time = lambda offset=offset: 1_800_000_000 + offset
            isolated._record_trend()
            assert len(isolated.trends) == length
            assert isolated.trends[-1]["at"] == clock.time()
            assert isolated.trends[-1]["wifi"] is None
            assert isolated.wifi_count_update(steady)[0] is None
            assert "wifi_changed" not in isolated.trends[-1]
    print("PASS: repeated and reversed activity times reset only the chart window")
    print("PASS: Wi-Fi history dropped local and relay omissions at separate deadlines")


async def check_local_channel_times(runtime, admin, ids, integration, kernel):
    """Run Core's own observer without an uploader, host command or radio."""
    observations = sys.modules[f"custom_components.{DOMAIN}.observations"]

    async def unexpected_iw(*args):
        raise AssertionError(f"Core attempted an unnecessary iw command {args}")

    # Exercise the actual parser and selector choice with synthetic UAPI frames.
    read_snapshot = kernel.read_snapshot
    base = (17 << 32) | 42
    without_phy = {10, 11}
    samples = enumerate(
        [
            (base, 100, 30, 18),
            (base, 200, 45, 18),
            (base + 1, 300, 90, 35),
            (base + 1, None, None, None),
            (base + 2, 400, 95, 40),
            (base + 2, 500, 110, 40),
            (base + 2, 600, 125, 40),
            (base + 2, 700, 140, 40),
            (None, 800, 155, 40),
            (base + 2, 900, 170, 40),
            (base + 2, 1000, 185, 40),
            (base + 2, 1100, 200, 40),
            (base + 2, 1200, 215, 40),
            (base + 2, 1300, 230, 40),
            (base + 2, 1400, 245, 40),
            (base + 3, 1500, 260, 40),
            None,
        ]
    )

    def attr(key, data):
        size = len(data) + 4
        return struct.pack("=HH", size, key) + data + bytes(-size % 4)

    def message(command, *attrs):
        return struct.pack("=BBH", command, 1, 0) + b"".join(attrs)

    def snapshot(*, deadline, offset):
        sample_index, sample = next(samples)
        operations = []
        interface = attr(3, struct.pack("=I", 4))

        def dump(family, command, index, deadline, *, wdev=None):
            operations.append(command)
            if (family, command) == (16, 3):
                return [
                    message(1, attr(1, struct.pack("=H", 42)), attr(2, b"nl80211\0"))
                ]
            assert family == 42
            if command == 5:
                return (
                    []
                    if sample is None
                    else [
                        message(7, attr(3, struct.pack("=I", 1)), attr(153, b"bad")),
                        message(
                            7,
                            interface,
                            attr(153, struct.pack("=Q", sample[0]))
                            if sample[0] is not None
                            else b"",
                            b""
                            if sample_index in without_phy
                            else attr(1, struct.pack("=I", 17)),
                            attr(333, struct.pack("=I", 2)),
                            attr(38, struct.pack("=I", 5180))
                            if sample_index == 3
                            else b"",
                            attr(
                                265,
                                attr(2, struct.pack("=I", 0))
                                + (
                                    attr(4, struct.pack("=I", sample[1]))
                                    if sample[1] is not None
                                    else b""
                                ),
                            ),
                        ),
                    ]
                )
            identity, active, local, extension = sample
            assert index == 4 and wdev == identity
            if command == 32:
                return []
            assert command == 50
            if active is None:
                raise OSError("device removed during survey")
            info = attr(1, struct.pack("=I", 5180)) + attr(3, b"")
            for key, value in (
                (4, active),
                (11, local),
                (6, extension),
                (9, active // 10),
            ):
                info += attr(key, struct.pack("=Q", value))
            global_info = attr(7, struct.pack("=Q", active // 2)) + attr(
                9, struct.pack("=Q", 0)
            )
            records = [
                message(51, interface, attr(84, info)),
                message(51, interface, attr(84, global_info)),
            ]
            if sample_index >= 13:
                # The same whole MHz, a different center. Keep the two scopes
                # independent, even when the kernel changes their order.
                extra = (
                    info
                    + attr(12, struct.pack("=I", 5))
                    + attr(2, struct.pack("=b", -92))
                )
                records.insert(
                    sample_index % 2, message(51, interface, attr(84, extra))
                )
            return records

        result = read_snapshot(dump=dump, deadline=deadline, offset=offset)
        if sample and sample[1] == 500:
            # Complete exactly at the deadline, after the simulated driver read.
            clock.return_value += observations.WIFI_STALE_S
        assert operations == ([3, 5] if sample is None else [3, 5, 32, 50])
        return result

    with (
        patch.object(integration, "run_iw", new=unexpected_iw),
        patch.object(observations, "run_iw", new=unexpected_iw),
        patch.object(
            kernel,
            "read_snapshot",
            side_effect=snapshot,
        ) as read,
    ):
        initial = time.monotonic()
        for index, offset in enumerate(
            (0, 1, 2, 3, 4, 5, 46, 47, 48, 49, 50, 51, 52, 53, 54, 55, 56)
        ):
            with (
                patch.object(
                    observations, "monotonic", return_value=initial + offset
                ) as clock,
                patch.object(
                    integration,
                    "time",
                    SimpleNamespace(time=time.time, monotonic=clock),
                ),
            ):
                await runtime.async_refresh()
                view = await ws_call(admin, next(ids), DOMAIN + "/snapshot")
            assert read.call_count == index + 1, "Opening the panel caused another read"
            [observer] = view["wifi_sources"]
            assert (
                observer["id"] == "Home Assistant" and observer["backend"] == "nl80211"
            )
            assert not view["power_sources"] and view["alarm"] is None
            paths = [
                r
                for r in view["receiver_paths"]["rows"]
                if r["kind"] == "wifi_survey" and r["scope"] == "core"
            ]
            if index in (5, 16):
                if index == 5:
                    assert observer["state"] == "stale"
                    assert not runtime.survey_counters
                assert not observer["interfaces"] and not paths
                continue
            broken, interface = observer["interfaces"]
            assert broken["name"] == "radio-1" and broken["state"] == "unavailable"
            assert not broken["survey"] and not broken["channels"]
            assert interface["name"] == "radio-4" and observer["state"] == "waiting"
            assert broken["inventory_issue"] == "unknown_phy"
            assert "local_radio_mask" not in broken
            assert "inventory_matched" not in broken
            assert str(base) not in json.dumps(observer)
            if index in without_phy:
                assert interface["inventory_issue"] == "unknown_phy"
                assert (
                    "local_phy" not in interface and "local_radio_mask" not in interface
                )
                assert "inventory_matched" not in interface
                assert interface["survey"]
                if index == 11:
                    print(
                        "PASS: missing adapter number preserved independent Wi-Fi readings"
                    )
            else:
                assert (
                    interface["local_phy"] == 17 and interface["local_radio_mask"] == 2
                )
                assert interface["inventory_matched"] is (index in (1, 3, 13, 14)), (
                    interface
                )
            if index == 8:
                assert interface["inventory_issue"] == "missing_wdev"
                assert interface["survey"] and not paths
                print(
                    "PASS: missing Wi-Fi device ID kept the survey without linking it"
                )
            elif index not in without_phy:
                assert "inventory_issue" not in interface
            if index in (0, 2):
                await refresh_fixture_inventory(
                    runtime, kernel, (17,), initial + offset + 0.5
                )
                assert (
                    runtime._local_wifi(initial + offset + 0.5)["interfaces"][1][
                        "inventory_matched"
                    ]
                    is False
                )
            if index == 2:
                print(
                    "PASS: replacement on the same PHY lost the prior survey power match"
                )
            if index == 0:
                print(
                    "PASS: physical radio permissions reached only the matching local interface"
                )
            if index == 12:
                await refresh_fixture_inventory(
                    runtime,
                    kernel,
                    (17,),
                    initial + offset + 0.5,
                    extra=(
                        kernel.PhyChannel(
                            17, 1, 5180005, False, tx_limit_mbm=0, psd_limit_dbm=-6
                        ),
                    ),
                )
            comparable = index in (1, 7, 11, 13, 14)
            expected_queue = {"backlog_packets": 0}
            if comparable:
                expected_queue.update(elapsed_ms=1000, drops=100)
            assert interface["tx_queue"] == expected_queue, interface
            assert "tx_queue" not in broken
            if index == 7:
                print(
                    "PASS: interface queue separated backlog and fresh counter intervals"
                )
            assert interface.get("radio_times_ms") == (
                {"elapsed": 1000, "rx": 50, "scan": 0} if comparable else None
            )
            assert (
                any(r.get("has_radio_times") for r in view["receiver_paths"]["rows"])
                == comparable
            )
            if index == 3:
                assert interface["survey_issue"] == "unavailable"
                assert not interface["survey"] and not paths
                assert interface["operating_channels"] == [{"frequency_mhz": 5180}]
                [band] = view["wifi_hardware"]["bands"]
                assert band["phy"] == 17 and band["low_khz"] == 5180000
                assert (
                    band["tx_limits"]["low_mbm"]
                    == band["tx_limits"]["high_mbm"]
                    == 1750
                )
                print(
                    "PASS: confirmed adapter match and control frequency survived a missing survey"
                )
                continue
            if index >= 13:
                assert not interface["survey"] and len(paths) == 1
                assert interface["noise_by_channel"] == [
                    {"frequency_mhz": 5180, "noise_dbm": None},
                    {"frequency_mhz": 5180.005, "noise_dbm": -92},
                ]
                [band] = view["wifi_hardware"]["bands"]
                assert band["phy"] == 17 and band["power_centers"] == [
                    [5180000, 1750, None],
                    [5180005, 0, -6],
                ]
                if index == 14:
                    assert interface["airtime_by_channel"] == [
                        {
                            "frequency_mhz": f,
                            "channel_times_ms": {
                                "active": 100,
                                "bss_rx": 15,
                                "ext_busy": 0,
                            },
                            "channel_scan_ms": {"active": 100, "scan": 10},
                        }
                        for f in (5180, 5180.005)
                    ]
                else:
                    assert "airtime_by_channel" not in interface
                if index == 15:
                    print(
                        "PASS: exact multi-channel centers survived while replacement retired the inventory match"
                    )
                continue
            [survey] = interface["survey"]
            assert survey["busy_pct"] is None and survey["noise_dbm"] is None
            if comparable:
                assert survey["channel_scan_ms"] == {"active": 100, "scan": 10}
                assert survey["channel_times_ms"] == {
                    "active": 100,
                    "bss_rx": 15,
                    "ext_busy": 0,
                }
                assert len(paths) == 1 and paths[0]["state"] == "reported"
            else:
                assert "channel_scan_ms" not in survey
                assert "channel_times_ms" not in survey and not paths
    print(
        "PASS: built-in Core Wi-Fi survey isolated a malformed neighbor and reset after adapter replacement and a late read"
    )


async def check_halow_inventory(runtime, admin, ids, hardware, kernel):
    """Keep the original inventory intact for the rest of the lifecycle checks."""
    inventory = hardware.WifiHardware()
    report = kernel.PhyInventory(
        channels=(kernel.PhyChannel(7, 4, 915500, False),),
        s1g=(kernel.S1gCapability(7, 2, (1, 2, 4), 1, None, True, False),),
    )
    with (
        patch.object(kernel, "read_phy_inventory", return_value=report) as query,
        patch.object(hardware.wifi_interface_flags, "read_flags", return_value=None),
    ):
        await inventory.async_refresh()
        await inventory.async_refresh()
        query.assert_called_once()
    with patch.object(runtime, "wifi_hardware", inventory):
        snapshot = await ws_call(admin, next(ids), DOMAIN + "/snapshot")
    (band,) = snapshot["wifi_hardware"]["bands"]
    assert band["band"] == "Sub-1 GHz" and band["low_khz"] == 915500
    assert band["s1g"] == {
        "max_width_mhz": None,
        "short_gi_mhz": [1, 2, 4],
        "rx": 1,
        "tx": None,
        "twt_request": True,
        "twt_respond": False,
    }
    assert snapshot["alarm"] is None and not snapshot["power_sources"]
    print("PASS: HaLow width conflict preserved independent capabilities in Core")


def check_rollback_does_not_revive_observations(hass, entry, integration):
    now = 1_800_000_000.0
    clock = SimpleNamespace(time=lambda: now, monotonic=lambda: steady)
    steady = 100.0
    with patch.object(integration, "time", clock):
        isolated = integration.Runtime(hass, entry)
        isolated.wifi = {
            "id": "Home Assistant",
            "state": "waiting",
            "backend": "nl80211",
            "count": None,
            "interfaces": [],
            "measured_at": now,
        }
        isolated.wifi_checked = steady
        isolated.remote_wifi.accept(
            {
                "kind": "wifi_cache",
                "source": "fixture-wifi",
                "state": "no_interface",
                "interfaces": [],
                "measured_at": now,
            },
            now,
            steady_now=steady,
        )
        isolated.sweeps.accept(
            {
                "kind": "sweep",
                "source": "fixture-survey",
                "unit": "dBFS",
                "segments": [[1000000, 1001000, now, [-85]]],
            },
            now,
            steady_now=steady,
        )
        assert isolated.snapshot()["sweep"] is not None
        assert all(
            row["state"] != "stale" for row in isolated.snapshot()["wifi_sources"]
        )
        with patch.object(
            integration.observation_clock,
            "suspend_epoch",
            return_value=isolated.wifi_epoch + 1,
        ):
            resumed = isolated.snapshot()
            assert all(
                row["state"] == "stale" and not row["interfaces"]
                for row in resumed["wifi_sources"]
            )
            assert isolated.wifi_count_update(steady)[0] is None
            print(
                "PASS: simulated suspend invalidated local and relayed Wi-Fi before monotonic expiry"
            )
        steady += 45
        now -= 60
        boundary = isolated.snapshot()
        assert all(row["state"] == "stale" for row in boundary["wifi_sources"])
        assert boundary["sweep"] is not None
        steady += 75
        expired = isolated.snapshot()
        assert expired["sweep"] is None
        assert expired["sweep_sources"][0]["state"] == "stale"
        print("PASS: relayed Wi-Fi and sweep expired at 45 and 120 elapsed seconds")
        steady += 1
        after = isolated.snapshot()
        assert after["sweep"] is None and after["sweep_sources"][0]["state"] == "stale"
        assert all(row["state"] == "stale" for row in after["wifi_sources"])
        assert after["alarm"] is None
    print(
        "PASS: wall clock rollback did not revive expired Wi-Fi observations or surveys"
    )


async def run(config_dir):
    if sys.platform != "linux":
        raise RuntimeError("Use the network-isolated Linux Home Assistant image")
    root = Path(config_dir)
    shutil.copytree(
        SRC / "custom_components",
        root / "custom_components",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    shutil.copyfile(
        SRC / "examples/corroborated_rf_advisory.yaml", root / "test_automation.yaml"
    )
    (root / "configuration.yaml").write_text(
        "homeassistant:\n  name: Spectrum smoke\nhttp:\n  server_host: 127.0.0.1\nfrontend:\n"
        "automation: !include test_automation.yaml\npersistent_notification:\n",
        encoding="utf-8",
    )
    runtime = RuntimeConfig(config_dir=str(root), skip_pip=True)
    hass = await async_setup_hass(runtime)
    assert hass is not None
    await hass.async_start()
    try:
        assert hass.state is CoreState.running
        existing_signal = signal_fixture(
            hass,
            "fixture_preexisting_sensor",
            extras={"friendly_name": "hidden-fixture-label"},
        )
        signal_fixture(
            hass, "fixture_wrong_unit", extras={"unit_of_measurement": "dBFS"}
        )
        signal_fixture(hass, "fixture_disabled", disabled=True)
        signal_fixture(hass, "fixture_restored", extras={"restored": True})
        signal_fixture(hass, "fixture_before_registry_owner", before_registration=True)
        hass.states.async_set("sensor.fixture_unregistered", "-50", HA_SIGNAL_ATTRS)
        key = secrets.token_urlsafe(32)
        flow = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        assert flow["type"] == "form", flow
        for category, step in (("config", "user"), ("options", "init")):
            messages = await async_get_translations(hass, "en", category, [DOMAIN])
            prefix = f"component.{DOMAIN}.{category}"
            errors = {
                code: messages[f"{prefix}.error.{code}"]
                for code in ("input_disabled", "missing_key", "invalid_key")
            }
            assert len(set(errors.values())) == 3 and all(errors.values())
            assert "32" in errors["invalid_key"] and "128" in errors["invalid_key"]
            receiver_prefix = f"{prefix}.step.{step}.sections.external_receivers"
            assert (
                messages[f"{receiver_prefix}.data.collector_enabled"]
                == "Allow external receiver reports"
            )
            assert messages[f"{receiver_prefix}.data_description.collector_key"]
            hints = f"{prefix}.step.{step}.data_description"
            assert (
                "addresses seen in the last minute"
                in messages[f"{hints}.use_bluetooth"]
            )
            assert "start a scan" in messages[f"{hints}.use_local_wifi"]
            if category == "options":
                warning = messages[f"{prefix}.step.{step}.description"]
                assert "Save any events" in warning and "history" in warning
                signal_prefix = f"{prefix}.step.{step}.sections.signal_selection"
                hint = messages[
                    f"{signal_prefix}.data_description.remove_missing_signals"
                ]
                assert "{missing_positions}" in hint
        print("PASS: Core loads setup and options guidance for all three key errors")
        settings = {
            "use_bluetooth": True,
            "use_local_wifi": True,
        }
        receiver = {
            "collector_enabled": True,
            "collector_key": key,
        }
        mismatch = await hass.config_entries.flow.async_configure(
            flow["flow_id"],
            {
                **settings,
                "use_ha_signal_strength": False,
                "use_mesh_diagnostics": False,
                "external_receivers": {
                    "collector_key": key,
                    "collector_enabled": False,
                },
            },
        )
        assert (
            mismatch["type"] == "form"
            and mismatch["errors"]["base"] == "input_disabled"
        )
        retry = mismatch["data_schema"]({})
        assert not retry["use_ha_signal_strength"] and not retry["use_mesh_diagnostics"]
        assert not retry["external_receivers"]["collector_enabled"]
        assert "collector_key" not in retry["external_receivers"]
        print(
            "PASS: disabled sender input rejects an unused key and preserves opt-outs",
            flush=True,
        )
        retry["external_receivers"]["collector_enabled"] = True
        missing = await hass.config_entries.flow.async_configure(flow["flow_id"], retry)
        assert missing["type"] == "form"
        assert (
            missing["errors"]["collector_key"]
            == missing["errors"]["base"]
            == "missing_key"
        )
        retry = missing["data_schema"]({})
        assert retry["external_receivers"]["collector_enabled"]
        retry["external_receivers"]["collector_key"] = "too-short"
        malformed = await hass.config_entries.flow.async_configure(
            flow["flow_id"], retry
        )
        assert malformed["errors"]["base"] == "invalid_key"
        assert "collector_key" not in malformed["data_schema"]({})["external_receivers"]
        print("PASS: missing and malformed receiver keys have distinct setup errors")
        # Explicitly opt back in for the subsequent signal and mesh fixtures.
        settings.update(use_ha_signal_strength=True, use_mesh_diagnostics=True)
        for text, error in (
            ("isolated,isolated", "duplicate_receiver_id"),
            ("isolated,,second", "empty_receiver_id"),
            ("first,second room", "invalid_receiver_id"),
            ("a,b,c,d,e,f,g,h,i", "too_many_receivers"),
            ("x" * 321, "invalid_receivers"),
        ):
            invalid = await hass.config_entries.flow.async_configure(
                flow["flow_id"],
                {
                    **settings,
                    "external_receivers": {**receiver, "expected_receivers": text},
                },
            )
            assert invalid["type"] == "form"
            assert (
                invalid["errors"]["expected_receivers"]
                == invalid["errors"]["base"]
                == error
            )
            retry = invalid["data_schema"]({})["external_receivers"]
            assert retry["expected_receivers"] == text and "collector_key" not in retry
        print("PASS: receiver ID errors preserve input without echoing the access key")
        result = await hass.config_entries.flow.async_configure(
            flow["flow_id"],
            {
                **settings,
                "external_receivers": {**receiver, "expected_receivers": "isolated"},
            },
        )
        assert result["type"] == "create_entry", result["type"]
        entry = result["result"]
        assert entry.state is config_entries.ConfigEntryState.LOADED, entry.state
        assert key not in json.dumps(dict(entry.data))
        runtime = entry.runtime_data
        for task in (
            runtime.refresh_task,
            runtime.wifi_hardware_task,
            runtime.wifi_link_task,
        ):
            assert task is not None
            await asyncio.wait_for(asyncio.shield(task), timeout=9)
        print("PASS: installable config flow; collector credential stored as digest")
        async with ClientSession() as client:
            async with await login_ws(client, hass, GROUP_ID_ADMIN) as admin:
                async with await login_ws(client, hass, GROUP_ID_USER) as ordinary:
                    admin_ids = count(1)
                    panels = await ws_call(admin, next(admin_ids), "get_panels")
                    assert panels["spectrum-observatory"]["require_admin"] is True, (
                        panels
                    )
                    panel = panels["spectrum-observatory"]["config"]["_panel_custom"]
                    expected_asset = (
                        SRC / "custom_components" / DOMAIN / "panel.js"
                    ).read_bytes()
                    module_url = panel["module_url"]
                    assert module_url == (
                        f"/{DOMAIN}/panel.js?sha256={sha256(expected_asset).hexdigest()}"
                    ), "The panel module URL is not bound to its shipped bytes"
                    async with client.get(ORIGIN + module_url) as asset:
                        assert (
                            asset.status == 200 and await asset.read() == expected_asset
                        )
                    await ws_call(
                        ordinary, 1, DOMAIN + "/snapshot", error="unauthorized"
                    )
                    await ws_call(
                        ordinary,
                        2,
                        EVIDENCE_COMMAND,
                        error="unauthorized",
                        evidence_id=ABSENT_EVIDENCE,
                    )
                    await ws_call(
                        admin,
                        next(admin_ids),
                        EVIDENCE_COMMAND,
                        error="not_found",
                        evidence_id=ABSENT_EVIDENCE,
                    )
                    await ws_call(
                        admin,
                        next(admin_ids),
                        EVIDENCE_COMMAND,
                        error="invalid_format",
                        evidence_id=ABSENT_EVIDENCE + "\n",
                    )
                    for index, view in enumerate(
                        ("summary", "power", "survey"), start=10
                    ):
                        await ws_call(
                            ordinary,
                            index,
                            DOMAIN + "/snapshot",
                            view=view,
                            error="unauthorized",
                        )
                    for fields in (
                        {"view": "all"},
                        {"view": None},
                        {"view": "summary", "source": "a"},
                        {"view": "power", "sweep_source": "a"},
                        {"view": "survey", "source": "a"},
                        {"view": "power", "source": "bad id"},
                        {"view": "summary", "evidence_id": ABSENT_EVIDENCE},
                    ):
                        await ws_call(
                            admin,
                            next(admin_ids),
                            DOMAIN + "/snapshot",
                            error="invalid_format",
                            **fields,
                        )
                    empty = await ws_call(admin, next(admin_ids), DOMAIN + "/snapshot")
                    assert empty["alarm"] is None and not empty["power_sources"]
                    assert empty["receiver_health"]["state"] == "waiting"
                    assert empty["receiver_health"]["fault"] is None
                    [waiting] = empty["receiver_health"]["receivers"]
                    assert waiting["id"] == "isolated" and waiting["state"] == "waiting"
                    pending = await ws_call(
                        admin,
                        next(admin_ids),
                        DOMAIN + "/snapshot",
                        view="power",
                        source=waiting["id"],
                    )
                    assert pending["power"] is None and not pending["power_sources"]
                    assert pending["receiver_health"]["receivers"] == [waiting]
                    print(
                        "PASS: scoped selection of a waiting receiver exposes no trace"
                    )
                    paths = empty["receiver_paths"]
                    assert paths["version"] == 1, paths
                    assert managed_paths(empty), (
                        "Pre-existing HA signal sensor was not discovered"
                    )
                    assert {(row["scope"], row["kind"]) for row in paths["rows"]} == {
                        ("core", "wifi_inventory"),
                        ("core", "wifi_interface"),
                        ("core", "wifi_cache"),
                        ("core", "wifi_link"),
                        ("ha", "ble_cache"),
                        ("ha_mesh", "mesh_cache"),
                        ("ha_entity", "ha_signal"),
                        ("relay", "rf_power"),
                    }, paths
                    mesh = [row for row in paths["rows"] if row["kind"] == "mesh_cache"]
                    assert len(mesh) == 4 and {row["family"] for row in mesh} == {
                        "zigbee",
                        "zwave",
                        "matter",
                        "thread_router",
                    }, mesh
                    assert all(row["state"] == "not_configured" for row in mesh), mesh
                    assert all(
                        row["state"] != "reported"
                        for row in paths["rows"]
                        if row["kind"] != "ha_signal"
                    )
                    [local_wifi] = empty["wifi_sources"]
                    assert local_wifi["backend"] == "nl80211", local_wifi
                    assert (
                        local_wifi["state"] in {"no_interface", "unavailable"}
                        and local_wifi["count"] is None
                    ), local_wifi
                    print(
                        f"PASS: HA Wi-Fi used {local_wifi['backend']} and did not invent activity without a visible adapter"
                    )
                    hardware = empty["wifi_hardware"]
                    assert hardware["state"] in {"not_reported", "unavailable"}, (
                        hardware
                    )
                    assert hardware["bands"] == [] and hardware["checked_at"] > 0, (
                        hardware
                    )
                    local_links = empty["wifi_link"]
                    assert local_links["state"] in {
                        "no_interface",
                        "unavailable",
                        "checked",
                    }, local_links
                    assert local_links["checked_at"] > 0
                    assert all(
                        row["state"] != "reported" for row in local_links["links"]
                    ), local_links
                    await check_managed_signals(
                        hass, admin, admin_ids, runtime, empty, existing_signal
                    )
                    await check_bluetooth_paths(hass, admin, admin_ids, entry)
                    await check_scanner_selection(hass, admin, admin_ids, entry)
                    kernel = sys.modules[f"custom_components.{DOMAIN}.nl80211"]
                    link_reader = runtime.wifi_link
                    link_reader._next_due = None
                    with patch.object(
                        kernel,
                        "read_station_snapshot",
                        return_value=kernel.StationSnapshot(
                            (
                                kernel.StationLink(
                                    3,
                                    "reported",
                                    2_437_000,
                                    -63,
                                    -66,
                                    41,
                                    0,
                                    bytes(range(16)),
                                    (
                                        kernel.ChainSignal(0, -62, -65),
                                        kernel.ChainSignal(3, None, -71),
                                    ),
                                    inactive_ms=0,
                                    beacon_avg_dbm=-72,
                                    ack_dbm=-68,
                                    ack_avg_dbm=-69,
                                    rx_mpdus=400,
                                    expected_kbps=62500,
                                    connected_s=0,
                                    beacon_interval_tu=100,
                                    dtim_period=3,
                                    airtime_weight=256,
                                    tid_stats=(
                                        kernel.TidStats(0, rx_msdu=0, failed=4),
                                    ),
                                    cached_ap=kernel.CachedApSignal(
                                        825, -5850, None, ((2, -59),)
                                    ),
                                    bss_flags=("cts_protection", "short_preamble"),
                                    rx_bytes=2**40,
                                    tx_bytes32=500,
                                    rx_packets=4,
                                    tx_packets=0,
                                    rx_rate=kernel.StationRate(None, 40, "ht", 32),
                                    tx_rate=kernel.StationRate(
                                        12010,
                                        80,
                                        "he",
                                        11,
                                        2,
                                        kernel.StationModulation(800),
                                    ),
                                    rx_beacon=280,
                                    beacon_loss_count=0,
                                    fcs_errors=0,
                                    rx_dropped_misc=2**40,
                                    rx_duration_us=2**40,
                                    tx_duration_us=0,
                                ),
                            ),
                            1,
                            members=frozenset({(3, 2**60, 7)}),
                        ),
                    ) as read_links:
                        # Exercise the link reader without scheduling a cache refresh
                        # that could still be pending in the independent-task test.
                        earliest = time.monotonic() + 40
                        await link_reader.async_refresh()
                        assert earliest <= link_reader._expires <= time.monotonic() + 40
                        read_links.assert_called_once_with(
                            deadline=link_reader._expires, offset=0
                        )
                    own_link = await ws_call(
                        admin, next(admin_ids), DOMAIN + "/snapshot"
                    )
                    assert own_link["wifi_link"]["state"] == "checked", own_link
                    revision = own_link["wifi_link"]["links"][0]["link_revision"]
                    assert type(revision) is int and 1 <= revision < 2**53
                    assert own_link["wifi_link"]["links"] == [
                        {
                            "id": "radio-3",
                            "link_revision": revision,
                            "expected_kbps": 62500,
                            "connected_s": 0,
                            "beacon_interval_tu": 100,
                            "dtim_period": 3,
                            "airtime_weight": 256,
                            "cached_ap": {
                                "age_ms": 825,
                                "signal_mbm": -5850,
                                "chains": [{"index": 2, "signal_dbm": -59}],
                            },
                            "tid_stats": [{"tid": 0, "rx_msdu": 0, "failed": 4}],
                            "bss_flags": ["cts_protection", "short_preamble"],
                            "traffic": {
                                "rx_bytes": 2**40,
                                "tx_bytes32": 500,
                                "interval_reason": "baseline",
                            },
                            "packets": {
                                "rx_packets": 4,
                                "tx_packets": 0,
                                "interval_reason": "baseline",
                            },
                            "state": "reported",
                            "signal_dbm": -63,
                            "signal_avg_dbm": -66,
                            "inactive_ms": 0,
                            "beacon_avg_dbm": -72,
                            "ack_dbm": -68,
                            "ack_avg_dbm": -69,
                            "chains": [
                                {"index": 0, "signal_dbm": -62, "signal_avg_dbm": -65},
                                {"index": 3, "signal_dbm": None, "signal_avg_dbm": -71},
                            ],
                            "interval_reason": "baseline",
                            "airtime": {
                                "rx_us": 2**40,
                                "tx_us": 0,
                                "interval_reason": "baseline",
                            },
                            "modulation": {"tx": {"guard_ns": 800}},
                            "coding": {
                                "rx": {"width_mhz": 40, "mode": "ht", "mcs": 32}
                            },
                            "rates": {
                                "tx": {
                                    "rate_100kbps": 12010,
                                    "width_mhz": 80,
                                    "mode": "he",
                                    "mcs": 11,
                                    "streams": 2,
                                }
                            },
                            "beacons": {
                                "received": 280,
                                "loss_events": 0,
                                "interval_reason": "baseline",
                            },
                            "receive": {
                                "frames": 400,
                                "fcs_errors": 0,
                                "drops": 2**40,
                                "interval_reason": "baseline",
                            },
                            "tx_retries": 41,
                            "tx_failed": 0,
                            "retry_delta": None,
                            "failed_delta": None,
                            "window_s": None,
                        }
                    ], own_link
                    assert (
                        own_link["alarm"] is None and not own_link["radio_sources"]
                    ), own_link
                    print(
                        "PASS: bounded local link telemetry reached the admin snapshot without RF power or peer identifiers, including sparse chains 0 and 3, inactivity, beacon and ACK levels"
                    )
                    inventory = entry.runtime_data.wifi_hardware
                    if pending := entry.runtime_data.wifi_hardware_task:
                        await asyncio.wait_for(pending, 9)
                    inventory._next_due = None
                    flags_reader = sys.modules[
                        f"custom_components.{DOMAIN}.wifi_interface_flags"
                    ]
                    read_flags = flags_reader.read_flags
                    flags_root = root / "fixture-sysfs"
                    flags_root.mkdir()
                    net = flags_root / "net"
                    net.mkdir()
                    hidden_name = "fixture-hidden-wifi"
                    interface = flags_root / hidden_name
                    interface.mkdir()
                    (net / hidden_name).symlink_to(interface, target_is_directory=True)
                    (interface / "phy80211").symlink_to(flags_root)
                    (interface / "flags").write_bytes(b"0x10040\n")
                    with (
                        patch.object(
                            kernel,
                            "read_phy_inventory",
                            return_value=kernel.PhyInventory(
                                (
                                    kernel.PhyChannel(
                                        0, 0, 2412000, False, tx_limit_mbm=1750
                                    ),
                                    kernel.PhyChannel(
                                        0,
                                        1,
                                        5260000,
                                        False,
                                        radar_required=True,
                                        dfs_state=0,
                                        dfs_elapsed_ms=34567,
                                        cac_ms=60000,
                                    ),
                                    kernel.PhyChannel(
                                        7,
                                        0,
                                        2412000,
                                        False,
                                        psd_limit_dbm=-3,
                                        restrictions=frozenset({"no_ht40_minus"}),
                                        widths_mhz=frozenset({1, 4}),
                                    ),
                                    kernel.PhyChannel(
                                        0,
                                        3,
                                        5955000,
                                        True,
                                        no_ir=True,
                                        tx_limit_mbm=2000,
                                    ),
                                    kernel.PhyChannel(
                                        8, 2, 58320000, False, tx_limit_mbm=1700
                                    ),
                                    kernel.PhyChannel(
                                        8, 2, 60480000, False, tx_limit_mbm=1200
                                    ),
                                ),
                                (kernel.AntennaCounts(0, 3, 2, 2, None),),
                                (kernel.EdmgCapability(8, 3, 5),),
                                (
                                    kernel.RoleCapability(
                                        0,
                                        1,
                                        "client",
                                        ("he", "eht"),
                                        (
                                            kernel.SpatialStreams("80", 2, 1),
                                            kernel.SpatialStreams("160", 1, None),
                                        ),
                                        (kernel.SpatialStreams("80", 4, 2),),
                                    ),
                                    kernel.RoleCapability(0, 1, "ap", ("he",)),
                                ),
                                (
                                    kernel.BandModes(
                                        0,
                                        0,
                                        ("ht",),
                                        (kernel.BandStreams("ht", 2, None),),
                                    ),
                                    kernel.BandModes(
                                        0,
                                        1,
                                        ("ht", "vht"),
                                        (kernel.BandStreams("vht", 3, 2),),
                                    ),
                                ),
                                interface_roles=(
                                    kernel.InterfaceRoles(
                                        0, ("client", "monitor"), ("monitor",)
                                    ),
                                ),
                                tx_queues=(
                                    kernel.AdapterQueue(
                                        0,
                                        backlog_packets=0,
                                        packet_limit=128,
                                        quantum_bytes=300,
                                    ),
                                ),
                                physical_radios=(
                                    kernel.PhysicalRadio(
                                        0, 0, ((2400000, 2500000),), 2
                                    ),
                                    kernel.PhysicalRadio(
                                        0,
                                        1,
                                        ((5150000, 5895000), (5925000, 7125000)),
                                        None,
                                    ),
                                ),
                            ),
                        ) as query,
                        patch.object(
                            flags_reader,
                            "read_flags",
                            side_effect=lambda *, deadline: read_flags(
                                net, deadline=deadline
                            ),
                        ) as flag_check,
                    ):
                        await inventory.async_refresh()
                        await inventory.async_refresh()
                        query.assert_called_once()
                        deadline = query.call_args.kwargs["deadline"]
                        assert time.monotonic() < deadline <= time.monotonic() + 60
                        flag_check.assert_called_once_with(deadline=deadline)
                    snapshot = await ws_call(
                        admin, next(admin_ids), DOMAIN + "/snapshot"
                    )
                    assert snapshot["wifi_hardware"]["state"] == "reported", snapshot
                    assert snapshot["wifi_hardware"]["interface_roles"] == [
                        {
                            "phy": 0,
                            "roles": ["client", "monitor"],
                            "software": ["monitor"],
                        }
                    ]
                    print("PASS: Wi-Fi adapter roles reached the admin snapshot")
                    assert snapshot["wifi_hardware"]["tx_queues"] == [
                        {
                            "phy": 0,
                            "backlog_packets": 0,
                            "packet_limit": 128,
                            "quantum_bytes": 300,
                        }
                    ]
                    print("PASS: adapter queue limits reached the admin snapshot")
                    assert snapshot["wifi_hardware"]["physical_radios"] == [
                        {
                            "phy": 0,
                            "index": 0,
                            "ranges_khz": [[2400000, 2500000]],
                            "antennas": 2,
                        },
                        {
                            "phy": 0,
                            "index": 1,
                            "ranges_khz": [[5150000, 5895000], [5925000, 7125000]],
                            "antennas": None,
                        },
                    ]
                    print(
                        "PASS: physical radios and separate ranges reached the admin snapshot"
                    )
                    assert snapshot["wifi_hardware"]["antennas"] == [
                        {
                            "phy": 0,
                            "available_rx": 3,
                            "allowed_rx": 2,
                            "available_tx": 2,
                            "allowed_tx": None,
                        }
                    ]
                    print(
                        "PASS: PHY antenna counts stayed separate from station signal chains"
                    )
                    assert [
                        row["tx_limits"] for row in snapshot["wifi_hardware"]["bands"]
                    ] == [
                        {"count": 1, "low_mbm": 1750, "high_mbm": 1750},
                        None,
                        None,
                        None,
                        {
                            "count": 2,
                            "low_mbm": 1200,
                            "high_mbm": 1700,
                            "lowest": {"khz": 60480000},
                            "highest": {"khz": 58320000},
                        },
                    ], snapshot
                    assert [
                        (
                            row["band"],
                            row["reported"],
                            row["disabled"],
                            row["no_ir"],
                            row["radar_required"],
                        )
                        for row in snapshot["wifi_hardware"]["bands"]
                    ] == [
                        ("2.4 GHz", 1, 0, 0, 0),
                        ("5 GHz", 1, 0, 0, 1),
                        ("6 GHz", 1, 1, 1, 0),
                        ("2.4 GHz", 1, 0, 0, 0),
                        ("60 GHz", 2, 0, 0, 0),
                    ], snapshot
                    assert [
                        row["shared_centers"]
                        for row in snapshot["wifi_hardware"]["bands"]
                    ] == [1, 0, 0, 1, 0], snapshot
                    assert [
                        row["channel_map"] for row in snapshot["wifi_hardware"]["bands"]
                    ] == [
                        [[2412000, False, False, False]],
                        [[5260000, False, False, True]],
                        [[5955000, True, True, False]],
                        [[2412000, False, False, False]],
                        [
                            [58320000, False, False, False],
                            [60480000, False, False, False],
                        ],
                    ]
                    print(
                        "PASS: per-frequency channel flags reached the admin snapshot"
                    )
                    assert [
                        row.get("psd_limits")
                        for row in snapshot["wifi_hardware"]["bands"]
                    ] == [
                        None,
                        None,
                        None,
                        {"count": 1, "low_dbm": -3, "high_dbm": -3},
                        None,
                    ], snapshot
                    print(
                        "PASS: regulatory density stayed separate from transmit limits"
                    )
                    assert snapshot["wifi_hardware"]["bands"][-1]["power_centers"] == [
                        [58320000, 1700, None],
                        [60480000, 1200, None],
                    ]
                    print(
                        "PASS: per-frequency transmit limits reached the panel snapshot"
                    )
                    assert [
                        row.get("width_counts_mhz")
                        for row in snapshot["wifi_hardware"]["bands"]
                    ] == [None, None, None, {"1": 1, "4": 1}, None]
                    assert [
                        row.get("frequency_rules")
                        for row in snapshot["wifi_hardware"]["bands"]
                    ] == [
                        None,
                        None,
                        None,
                        [
                            {
                                "centers_khz": [2412000],
                                "widths_mhz": [1, 4],
                                "restrictions": ["no_ht40_minus"],
                            }
                        ],
                        None,
                    ]
                    print(
                        "PASS: per-frequency widths and restrictions reached the admin snapshot"
                    )
                    print("PASS: narrow width counts reached the admin snapshot")
                    assert [
                        row.get("restrictions")
                        for row in snapshot["wifi_hardware"]["bands"]
                    ] == [None, None, None, {"no_ht40_minus": 1}, None]
                    assert [
                        row.get("dfs") for row in snapshot["wifi_hardware"]["bands"]
                    ] == [
                        None,
                        {
                            "total": 1,
                            "needs_check": 1,
                            "centers": [[5260000, 0, 60000]],
                            "state_elapsed_ms": [[5260000, 0, 34567]],
                            "checked": 0,
                            "unavailable": 0,
                            "check_duration": {
                                "count": 1,
                                "low_ms": 60000,
                                "high_ms": 60000,
                            },
                        },
                        None,
                        None,
                        None,
                    ]
                    assert [
                        row.get("edmg") for row in snapshot["wifi_hardware"]["bands"]
                    ] == [None, None, None, None, {"channel_mask": 3, "bw_config": 5}]
                    print(
                        "PASS: EDMG capabilities stayed with the matching 60 GHz radio"
                    )
                    print(
                        "PASS: DFS status, elapsed time and check length reached the admin snapshot"
                    )
                    assert [
                        row.get("modes_by_role")
                        for row in snapshot["wifi_hardware"]["bands"]
                    ] == [
                        None,
                        {"client": ["he", "eht"], "ap": ["he"]},
                        None,
                        None,
                        None,
                    ]
                    assert [
                        row.get("band_modes")
                        for row in snapshot["wifi_hardware"]["bands"]
                    ] == [["ht"], ["ht", "vht"], None, None, None]
                    assert [
                        row.get("band_streams")
                        for row in snapshot["wifi_hardware"]["bands"]
                    ] == [
                        {"ht": {"rx": 2, "tx": None}},
                        {"vht": {"rx": 3, "tx": 2}},
                        None,
                        None,
                        None,
                    ]
                    print("PASS: Wi-Fi 4 and 5 stream counts stayed with their bands")
                    assert [
                        row.get("he_streams")
                        for row in snapshot["wifi_hardware"]["bands"]
                    ] == [
                        None,
                        {
                            "client": {
                                "80": {"rx": 2, "tx": 1},
                                "160": {"rx": 1, "tx": None},
                            }
                        },
                        None,
                        None,
                        None,
                    ]
                    print(
                        "PASS: Wi-Fi 6 stream limits stayed with the matching band, role and direction"
                    )
                    assert [
                        row.get("eht_streams")
                        for row in snapshot["wifi_hardware"]["bands"]
                    ] == [
                        None,
                        {"client": {"80": {"rx": 4, "tx": 2}}},
                        None,
                        None,
                        None,
                    ]
                    print("PASS: Wi-Fi 7 streams stayed separate from Wi-Fi 6")
                    print("PASS: Wi-Fi modes stayed with the matching band and role")
                    print("PASS: radio restrictions reached the admin snapshot")
                    print("PASS: exact shared Wi-Fi centers reached the admin snapshot")
                    assert snapshot["wifi_sources"][0]["count"] is None, snapshot
                    assert (
                        snapshot["alarm"] is None and not snapshot["power_sources"]
                    ), snapshot
                    by_kind = {r["kind"]: r for r in snapshot["receiver_paths"]["rows"]}
                    assert by_kind["wifi_inventory"]["state"] == "reported", by_kind
                    assert by_kind["wifi_cache"]["state"] in {
                        "no_interface",
                        "unavailable",
                    }, by_kind
                    assert by_kind["wifi_link"]["state"] == "reported", by_kind
                    assert by_kind["rf_power"]["source"] == "isolated", by_kind
                    assert by_kind["wifi_inventory"]["basis"] == "check", by_kind
                    assert "radio-3" not in json.dumps(snapshot["receiver_paths"])
                    wifi_interface = by_kind["wifi_interface"]
                    assert wifi_interface["state"] == "reported", wifi_interface
                    assert wifi_interface["counts"] == {
                        "up": 0,
                        "down": 1,
                        "unknown": 0,
                    }
                    assert wifi_interface["basis"] == "check"
                    assert (
                        wifi_interface["at"] == snapshot["wifi_hardware"]["checked_at"]
                    )
                    assert hidden_name not in json.dumps(snapshot)
                    print(
                        "PASS: local Wi-Fi flags reached the sidebar without names or RF claims"
                    )
                    print(
                        "PASS: driver bands and disabled frequencies live outside activity and alert state"
                    )
                    hardware_module = sys.modules[
                        f"custom_components.{DOMAIN}.wifi_hardware"
                    ]
                    with patch.object(
                        hardware_module,
                        "observation_clock",
                        SimpleNamespace(suspend_epoch=lambda: inventory._epoch + 1),
                    ):
                        resumed = await ws_call(
                            admin, next(admin_ids), DOMAIN + "/snapshot"
                        )
                        assert resumed["wifi_hardware"] == {
                            "state": "stale",
                            "bands": [],
                            "checked_at": snapshot["wifi_hardware"]["checked_at"],
                            "interfaces": {"state": "stale", "counts": None},
                        }
                        paths = {
                            r["kind"]: r for r in resumed["receiver_paths"]["rows"]
                        }
                        for kind in ("wifi_inventory", "wifi_interface"):
                            assert (
                                paths[kind]["state"] == "stale"
                                and "counts" not in paths[kind]
                            ), paths[kind]
                    print(
                        "PASS: simulated resume cleared driver limits and interface counts from the admin snapshot and paths"
                    )
                    runtime = entry.runtime_data
                    integration = sys.modules[f"custom_components.{DOMAIN}.integration"]
                    await check_halow_inventory(
                        runtime, admin, admin_ids, hardware_module, kernel
                    )
                    check_rollback_does_not_revive_observations(
                        hass, entry, integration
                    )
                    if previous_refresh := runtime.refresh_task:
                        await asyncio.wait_for(previous_refresh, 9)
                    await check_iw_identity(
                        runtime, admin, admin_ids, integration, kernel
                    )
                    await check_local_channel_times(
                        runtime, admin, admin_ids, integration, kernel
                    )
                    await check_wifi_entity_expiry(hass, entry, integration)
                    prior_wifi = runtime.wifi
                    started, release = asyncio.Event(), asyncio.Event()
                    link_started, link_release = asyncio.Event(), asyncio.Event()

                    async def delayed_inventory():
                        started.set()
                        await release.wait()

                    async def delayed_links():
                        link_started.set()
                        await link_release.wait()

                    async def quick_cache(
                        _run,
                        _counters,
                        *,
                        deadline,
                        rotation,
                        local_ids,
                        local_members,
                        include_phy,
                    ):
                        assert include_phy
                        return {
                            key: prior_wifi[key]
                            for key in ("state", "backend", "interfaces", "count")
                        }

                    with (
                        patch.object(integration, "read_wifi_cache", new=quick_cache),
                        patch.object(inventory, "async_refresh", new=delayed_inventory),
                        patch.object(link_reader, "async_refresh", new=delayed_links),
                    ):
                        runtime.async_tick()
                        first_refresh = runtime.refresh_task
                        try:
                            await asyncio.wait_for(started.wait(), 3)
                            await asyncio.wait_for(link_started.wait(), 3)
                            await asyncio.wait_for(first_refresh, 3)
                            first_inventory = runtime.wifi_hardware_task
                            first_links = runtime.wifi_link_task
                            assert (
                                first_inventory is not None
                                and not first_inventory.done()
                            )
                            assert runtime.wifi is not prior_wifi, (
                                "Wi-Fi cache did not finish while metadata tasks were pending"
                            )
                            first_reading = runtime.wifi
                            runtime.async_tick()
                            assert runtime.refresh_task is not first_refresh, (
                                "The pending PHY query suppressed the next cache poll"
                            )
                            assert runtime.wifi_hardware_task is first_inventory
                            assert (
                                runtime.wifi_link_task is first_links
                                and not first_links.done()
                            )
                            await asyncio.wait_for(runtime.refresh_task, 3)
                            assert runtime.wifi is not first_reading
                            # Let inventory finish first. Link occupancy must not
                            # block a new inventory or the next cache update.
                            release.set()
                            await asyncio.wait_for(first_inventory, 3)
                            runtime.async_tick()
                            assert runtime.wifi_hardware_task is not first_inventory
                            assert runtime.wifi_link_task is first_links
                            await asyncio.wait_for(runtime.refresh_task, 3)
                            await asyncio.wait_for(runtime.wifi_hardware_task, 3)
                            assert not first_links.done()
                            latest_reading = runtime.wifi
                        finally:
                            release.set()
                            link_release.set()
                            await asyncio.wait_for(first_refresh, 3)
                            if pending := runtime.wifi_hardware_task:
                                await asyncio.wait_for(pending, 3)
                            if pending := runtime.wifi_link_task:
                                await asyncio.wait_for(pending, 3)
                    assert runtime.wifi is latest_reading, runtime.wifi
                    print(
                        "PASS: a pending driver inventory did not suppress cache polls or re-date their observations"
                    )
                    print(
                        "PASS: admin-only panel and WebSocket; first-run states are not all-clear"
                    )

                    endpoint = ORIGIN + "/api/spectrum_observatory/power"
                    auth = {"X-Spectrum-Key": key}
                    seen_rise = asyncio.Event()
                    rises = []

                    @callback
                    def on_rise(event):
                        rises.append(dict(event.data))
                        seen_rise.set()

                    hass.bus.async_listen(RF_EVENT, on_rise)
                    async with client.post(endpoint, json={}) as denied:
                        assert denied.status == 403, denied.status
                    async with client.post(
                        endpoint, data="{}", headers=auth
                    ) as wrong_type:
                        assert wrong_type.status == 415, wrong_type.status
                    async with client.post(
                        endpoint,
                        data=b"x" * 131073,
                        headers={**auth, "Content-Type": "application/json"},
                    ) as too_big:
                        assert too_big.status == 413, too_big.status
                    telemetry = ORIGIN + "/api/spectrum_observatory/telemetry"
                    relay_metrics = {
                        "kind": "radio_telemetry",
                        "version": 1,
                        "source": "bridge-fixture",
                        "medium": "ieee802154",
                        "measured_at": time.time(),
                        "center_hz": 2_440_000_000,
                        "window_s": 5,
                        "metrics": {
                            "rssi_dbm": -72,
                            "loss_pct": 2,
                            "retry_pct": 0.02,
                            "busy_pct": 0,
                            "lqi": 185,
                        },
                    }
                    other_radio = {
                        **relay_metrics,
                        "source": "receiver-fixture",
                        "medium": "example-fsk",
                        "center_hz": None,
                        "metrics": {"snr_db": 13},
                    }
                    for item in (relay_metrics, other_radio):
                        async with client.post(
                            telemetry, json=item, headers=auth
                        ) as pushed:
                            assert pushed.status == 202, (
                                pushed.status,
                                await pushed.text(),
                            )
                    async with client.post(
                        telemetry, json=relay_metrics, headers=auth
                    ) as replay:
                        assert replay.status == 400, replay.status
                    async with client.post(
                        telemetry, json=relay_metrics
                    ) as denied_telemetry:
                        assert denied_telemetry.status == 403, denied_telemetry.status
                    async with client.post(
                        telemetry,
                        data=b"x" * 2049,
                        headers={**auth, "Content-Type": "application/json"},
                    ) as large_telemetry:
                        assert large_telemetry.status == 413, large_telemetry.status

                    async def oversized_chunks():
                        for _ in range(3):
                            yield b"x" * 1024

                    async with client.post(
                        telemetry,
                        data=oversized_chunks(),
                        headers={**auth, "Content-Type": "application/json"},
                    ) as large_stream:
                        assert large_stream.status == 413, large_stream.status
                    async with client.post(
                        telemetry, json={"kind": "power"}, headers=auth
                    ) as wrong_kind:
                        assert wrong_kind.status == 400, wrong_kind.status

                    async def duplicate_report():
                        async with client.post(
                            telemetry, json=relay_metrics, headers=auth
                        ) as response:
                            return response.status

                    codes = await asyncio.gather(
                        *(duplicate_report() for _ in range(9))
                    )
                    assert set(codes) <= {400, 429} and 429 in codes, codes
                    async with client.post(
                        endpoint, json=relay_metrics, headers=auth
                    ) as wrong_endpoint:
                        assert wrong_endpoint.status == 400, wrong_endpoint.status
                    radio_snapshot = await ws_call(
                        admin, next(admin_ids), DOMAIN + "/snapshot"
                    )
                    radio_rows = {
                        row["id"]: row for row in radio_snapshot["radio_sources"]
                    }
                    assert set(radio_rows) == {"bridge-fixture", "receiver-fixture"}, (
                        radio_rows
                    )
                    assert (
                        radio_rows["bridge-fixture"]["metrics"]
                        == relay_metrics["metrics"]
                    )
                    overview = await ws_call(
                        admin, next(admin_ids), DOMAIN + "/snapshot", view="summary"
                    )
                    assert overview["radio_sources"] == radio_snapshot["radio_sources"]
                    assert (
                        "power" not in overview
                        and "sweep" not in overview
                        and overview["alarm"] is None
                    )
                    assert radio_rows["bridge-fixture"]["metrics"]["retry_pct"] == 0.02
                    assert radio_rows["bridge-fixture"]["metrics"]["busy_pct"] == 0
                    print(
                        "PASS: external radio summary retained fractional and zero rates without live power"
                    )
                    assert radio_rows["receiver-fixture"]["medium"] == "example-fsk"
                    assert all(row["state"] == "fresh" for row in radio_rows.values())
                    radio_paths = [
                        row
                        for row in radio_snapshot["receiver_paths"]["rows"]
                        if row["kind"] == "radio_metrics"
                    ]
                    assert {row["source"] for row in radio_paths} == set(radio_rows)
                    assert all(row["basis"] == "sample" for row in radio_paths)
                    assert all("metrics" not in row for row in radio_paths)
                    assert (
                        radio_snapshot["alarm"] is None
                        and not radio_snapshot["power_sources"]
                    )
                    assert not seen_rise.is_set()
                    print(
                        "PASS: passive telemetry from two radio families used a separate request budget and stayed out of the RF alarm"
                    )
                    now = time.time()
                    survey = {
                        "kind": "sweep",
                        "backend": "external",
                        "source": "wideband",
                        "unit": "dB relative",
                        "segments": [
                            [90e6, 92e6, now - 1, [-72, -10]],
                            [110e6, 112e6, now, [-20, -5]],
                        ],
                    }
                    async with client.post(
                        endpoint, json=survey, headers=auth
                    ) as response:
                        assert response.status == 202, (
                            response.status,
                            await response.text(),
                        )
                    swept = await ws_call(
                        admin,
                        next(admin_ids),
                        DOMAIN + "/snapshot",
                        sweep_source="wideband",
                    )
                    assert (
                        swept["sweep"]["covered_hz"] == 4e6
                        and swept["sweep"]["span_hz"] == 22e6
                    ), swept
                    detail = await ws_call(
                        admin,
                        next(admin_ids),
                        DOMAIN + "/snapshot",
                        view="survey",
                        sweep_source="wideband",
                    )
                    assert detail["sweep"] == swept["sweep"] and "power" not in detail
                    absent = await ws_call(
                        admin,
                        next(admin_ids),
                        DOMAIN + "/snapshot",
                        view="survey",
                        sweep_source="missing_survey",
                    )
                    assert absent["sweep"] is None and "power" not in absent
                    assert any(
                        row["id"] == "wideband" and row["state"] == "fresh"
                        for row in absent["sweep_sources"]
                    ), absent
                    print(
                        "PASS: missing pinned survey stays empty beside a fresh source"
                    )
                    assert len(swept["sweep"]["bands_hz"]) == 2, swept
                    assert swept["alarm"] is None and not swept["power_sources"], swept
                    async with client.post(
                        endpoint, json=survey, headers=auth
                    ) as replay:
                        assert replay.status == 400
                    captured = datetime.fromtimestamp(now, timezone.utc)
                    hackrf = captured.strftime("%Y-%m-%d, %H:%M:%S.%f")
                    rtl = captured.strftime("%Y-%m-%d, %H:%M:%S")
                    fixtures = {
                        "hackrf_sweep": (
                            10,
                            f"{hackrf}, 88100000, 93100000, 1000000.00, 20, -70, -68, -63, -67, -72\n"
                            f"{hackrf}, 98100000, 103100000, 1000000.00, 20, -80, -78, -76, -82, -79\n",
                        ),
                        "rtl_power": (
                            4,
                            f"{rtl}, 88100000, 92100000, 1000000.00, 128, -70, -68, -63, -67, -67\n",
                        ),
                    }
                    for dialect, (bin_count, csv) in fixtures.items():
                        bridge = await asyncio.create_subprocess_exec(
                            sys.executable,
                            "-m",
                            "collectors.sweep_csv",
                            "--format",
                            dialect,
                            "--source",
                            dialect,
                            "--utc-offset",
                            "Z",
                            "--ha-url",
                            ORIGIN,
                            "--allow-insecure-loopback",
                            cwd=SRC,
                            env={**os.environ, "SPECTRUM_COLLECTOR_KEY": key},
                            stdin=asyncio.subprocess.PIPE,
                            stderr=asyncio.subprocess.PIPE,
                        )
                        try:
                            async with asyncio.timeout(8):
                                _, errors = await bridge.communicate(
                                    csv.encode("ascii")
                                )
                        except TimeoutError:
                            if bridge.returncode is None:
                                bridge.kill()
                                await bridge.communicate()
                            raise
                        assert bridge.returncode == 0, errors.decode(errors="replace")
                        imported = await ws_call(
                            admin,
                            next(admin_ids),
                            DOMAIN + "/snapshot",
                            sweep_source=dialect,
                        )
                        assert (
                            imported["sweep"]["backend"] == dialect
                            and imported["sweep"]["bin_count"] == bin_count
                        ), imported
                        assert imported["alarm"] is None, imported
                    print(
                        "PASS: wideband gaps and replay protection; survey cannot trip the live alert"
                    )
                    print(
                        "PASS: stock RTL-SDR and HackRF CSV inputs uploaded via the packaged CLI"
                    )
                    meta = await asyncio.to_thread(write_sigmf_fixture, root, captured)
                    sigmf = await asyncio.create_subprocess_exec(
                        sys.executable,
                        "-B",
                        "-m",
                        "collectors.sigmf_survey",
                        "--meta",
                        str(meta),
                        "--source",
                        "portable_fixture",
                        "--all-captures",
                        "--fft-size",
                        "128",
                        "--ha-url",
                        ORIGIN,
                        "--allow-insecure-loopback",
                        cwd=SRC,
                        env={**os.environ, "SPECTRUM_COLLECTOR_KEY": key},
                        stderr=asyncio.subprocess.PIPE,
                    )
                    try:
                        async with asyncio.timeout(10):
                            _, errors = await sigmf.communicate()
                    except TimeoutError:
                        if sigmf.returncode is None:
                            sigmf.kill()
                            await sigmf.communicate()
                        raise
                    assert sigmf.returncode == 0, errors.decode(errors="replace")
                    recording = await ws_call(
                        admin,
                        next(admin_ids),
                        DOMAIN + "/snapshot",
                        sweep_source="portable_fixture",
                    )
                    imported_rf = recording["sweep"]
                    assert (
                        imported_rf["backend"] == "sigmf"
                        and imported_rf["unit"] == "dB relative"
                    ), recording
                    assert (
                        imported_rf["band_count"] == 2
                        and imported_rf["bin_count"] == 208
                    )
                    lower, upper = imported_rf["segments"]
                    assert lower[2] == captured.timestamp()
                    assert upper[2] == (captured - timedelta(seconds=2)).timestamp()
                    assert max(upper[3]) == -12.04
                    assert (
                        upper[0] + (upper[3].index(-12.04) + 0.5) * 1000 == 101_991_000
                    )
                    print(
                        "PASS: both SigMF retunes retained independent frequencies and timestamps"
                    )
                    assert imported_rf["measured_at"] == captured.timestamp(), (
                        imported_rf
                    )
                    assert (
                        imported_rf["peak_hz"] == 100_011_000
                        and imported_rf["peak_db"] == -6.02
                    ), imported_rf
                    assert (
                        recording["alarm"] is None and not recording["power_sources"]
                    ), recording
                    print(
                        "PASS: portable SigMF CLI uploaded measured FFT bins as a survey, not live alert input"
                    )
                    wifi_dump = root / "sample.ath-fft"
                    header = struct.pack(
                        ">BHHhHHHQbBBBB",
                        22,
                        5180,
                        0,
                        -93,
                        80,
                        12,
                        17,
                        29300,
                        6,
                        20,
                        9,
                        8,
                        3,
                    )
                    values = bytearray([8] * 128)
                    values[70] = 80
                    ht40_bins = bytearray([8] * 128)
                    ht40_bins[60] = 40
                    ht40_bins[63:66] = bytes([255] * 3)
                    ht40_bins[70] = 80
                    ht40 = struct.pack(">BHBH20xB", 2, 152, 3, 2442, 3) + ht40_bins
                    for backend, raw, half_args, bins, peak in (
                        (
                            "ath10k_fft",
                            struct.pack(">BH", 3, len(header) + len(values))
                            + header
                            + values,
                            (),
                            128,
                            5_181_031_250,
                        ),
                        (
                            "ath9k_ht40_lower",
                            ht40,
                            ("--half", "lower"),
                            63,
                            2_450_625_000,
                        ),
                        (
                            "ath9k_ht40_upper",
                            ht40,
                            ("--half", "upper"),
                            62,
                            2_454_062_500,
                        ),
                    ):
                        survey_id = backend + "_fixture"
                        await asyncio.to_thread(wifi_dump.write_bytes, raw)
                        wifi_fft = await asyncio.create_subprocess_exec(
                            sys.executable,
                            "-B",
                            "-m",
                            "collectors.ath_fft",
                            "survey",
                            *half_args,
                            "--capture",
                            str(wifi_dump),
                            "--index",
                            "0",
                            "--source",
                            survey_id,
                            "--recorded-at",
                            captured.isoformat().replace("+00:00", "Z"),
                            "--ha-url",
                            ORIGIN,
                            "--allow-insecure-loopback",
                            cwd=SRC,
                            env={**os.environ, "SPECTRUM_COLLECTOR_KEY": key},
                            stderr=asyncio.subprocess.PIPE,
                        )
                        try:
                            async with asyncio.timeout(10):
                                _, errors = await wifi_fft.communicate()
                        except TimeoutError:
                            if wifi_fft.returncode is None:
                                wifi_fft.kill()
                            await wifi_fft.communicate()
                            raise
                        assert wifi_fft.returncode == 0, errors.decode(errors="replace")
                        wifi_view = await ws_call(
                            admin,
                            next(admin_ids),
                            DOMAIN + "/snapshot",
                            sweep_source=survey_id,
                        )
                        fft = wifi_view["sweep"]
                        assert (
                            fft["backend"] == backend
                            and fft["unit"] == "dB relative"
                            and fft["bin_count"] == bins
                            and fft["peak_db"] == 0
                            and fft["peak_hz"] == peak
                            and fft["measured_at"] == captured.timestamp()
                        ), fft
                        assert (
                            wifi_view["alarm"] is None
                            and not wifi_view["power_sources"]
                        )
                    print(
                        "PASS: chipset FFT CLI including both HT40 halves imported nominal bin centers as a non-alerting survey"
                    )
                    payload = {
                        "source": "isolated",
                        "unit": "dBFS",
                        "start_hz": 2_400_000_000,
                        "step_hz": 10_000,
                        "peak_hold_db": [-72, -32, -32, -72],
                    }
                    # Same source, unit, duration and frequency grid. A scale
                    # change alone must not produce an event or retain old bins.
                    burst_start = time.time() - 26
                    for index in range(11):
                        reference = ("a" if index < 8 else "b") * 32
                        burst = {
                            **payload,
                            "measured_at": burst_start + index,
                            "values_db": [-80] * 4
                            if index < 8
                            else [-80, -50, -50, -80],
                            "acquisition": {
                                "mode": "burst",
                                "window_s": 0.002,
                                "reference_id": reference,
                            },
                        }
                        async with client.post(
                            endpoint, json=burst, headers=auth
                        ) as received:
                            assert received.status == 202, await received.text()
                        if index in (7, 10):
                            check = await ws_call(
                                admin,
                                next(admin_ids),
                                DOMAIN + "/snapshot",
                                view="power",
                                source="isolated",
                            )
                            assert check["alarm"] is (False if index == 7 else None)
                            overview = await ws_call(
                                admin,
                                next(admin_ids),
                                DOMAIN + "/snapshot",
                                view="summary",
                            )
                            assert "power" not in overview
                            reading = next(
                                row
                                for row in overview["power_sources"]
                                if row["id"] == "isolated"
                            )
                            assert (
                                "baseline_reason" not in reading
                                and reference not in json.dumps(overview)
                            )
                            assert reading["baseline_frames"] == (
                                8 if index == 7 else 3
                            )
                            if index == 7:
                                assert "baseline_target" not in reading
                            else:
                                assert (
                                    reading["baseline_target"]
                                    == check["power"]["baseline_target"]
                                )
                            if index == 7:
                                assert "baseline_reason" not in check["power"]
                                assert "baseline_target" not in check["power"]
                            else:
                                assert check["power"]["baseline_reason"] == "reference"
                                assert check["power"]["baseline_target"] == 8
                            assert len(check["power"]["waterfall"]) == (
                                8 if index == 7 else 3
                            )
                            assert not check[
                                "recent_rises"
                            ] and reference not in json.dumps(check)
                        await asyncio.sleep(0.1)
                    print(
                        "PASS: changed burst reference retired the baseline without an RF rise"
                    )
                    advisory_calls = []
                    notified = asyncio.Event()

                    @callback
                    def on_advisory(event):
                        if (event.data["domain"], event.data["service"]) == (
                            "persistent_notification",
                            "create",
                        ):
                            advisory_calls.append(dict(event.data["service_data"]))
                            notified.set()

                    hass.bus.async_listen(EVENT_CALL_SERVICE, on_advisory)
                    contact_id = "binary_sensor.example_entry_contact"
                    for previous in ("unavailable", "unknown"):
                        hass.states.async_set(
                            contact_id, previous, {"device_class": "opening"}
                        )
                        hass.states.async_set(
                            contact_id, "on", {"device_class": "opening"}
                        )
                        hass.bus.async_fire(
                            RF_EVENT,
                            {
                                "source": "fixture",
                                "measured_at": time.time(),
                                "rise_db": 30,
                                "frequency_hz": 2_400_010_000,
                            },
                        )
                        await hass.async_block_till_done()
                        assert not advisory_calls, advisory_calls
                    rises.clear()
                    seen_rise.clear()
                    hass.states.async_set(
                        contact_id, "off", {"device_class": "opening"}
                    )
                    hass.states.async_set(contact_id, "on", {"device_class": "opening"})
                    await asyncio.sleep(0)  # Let the state-triggered automation arm.
                    final_measurement = time.time()
                    sequences = [*range(1, 11), 13, 14, 15]
                    for i, sequence in enumerate(sequences):
                        payload["measured_at"] = (
                            final_measurement - len(sequences) + 1 + i
                        )
                        acquisition = {
                            "mode": "continuous",
                            "window_s": 1,
                            "sequence": sequence,
                            "session": "smoke-test",
                        }
                        payload["acquisition"] = acquisition
                        payload["values_db"] = (
                            [-80, -80, -80, -80] if i < 8 else [-80, -50, -50, -80]
                        )
                        async with client.post(
                            endpoint, json=payload, headers=auth
                        ) as response:
                            assert response.status == 202, (
                                response.status,
                                await response.text(),
                            )
                        if sequence in {8, 13}:
                            partial = await ws_call(
                                admin,
                                next(admin_ids),
                                DOMAIN + "/snapshot",
                                source="isolated",
                            )
                            assert partial["alarm"] is False, partial
                            assert partial["power"]["missing_windows"] == (
                                2 if sequence == 13 else 0
                            ), partial
                    snap = await ws_call(
                        admin, next(admin_ids), DOMAIN + "/snapshot", source="isolated"
                    )
                    assert snap["alarm"] and len(snap["power"]["waterfall"]) == len(
                        sequences
                    ), snap
                    assert (
                        snap["power"]["peak_hold_db"][1] == -32
                        and snap["power"]["waterfall"][-3]["missing_before"] == 2
                    ), snap
                    summary = await ws_call(
                        admin, next(admin_ids), DOMAIN + "/snapshot", view="summary"
                    )
                    assert (
                        summary["view"] == "summary"
                        and "power" not in summary
                        and "sweep" not in summary
                    )
                    assert (
                        summary["alarm"]
                        and summary["recent_rises"] == snap["recent_rises"]
                    )
                    detail = await ws_call(
                        admin,
                        next(admin_ids),
                        DOMAIN + "/snapshot",
                        view="power",
                        source="isolated",
                    )
                    assert detail["power"] == snap["power"] and "sweep" not in detail
                    missing = await ws_call(
                        admin,
                        next(admin_ids),
                        DOMAIN + "/snapshot",
                        view="power",
                        source="missing",
                    )
                    assert missing["power"] is None and missing["alarm"] is True
                    assert any(
                        row["id"] == "isolated" and row["state"] == "elevated"
                        for row in missing["power_sources"]
                    )
                    print(
                        "PASS: missing power receiver preserves the independent rise alarm"
                    )
                    print(
                        "PASS: scoped snapshots preserve admin details and exclude unrequested arrays"
                    )
                    await asyncio.wait_for(seen_rise.wait(), timeout=3)
                    [evidence] = rises
                    assert evidence["source"] == "isolated", evidence
                    assert (
                        evidence["rise_db"] == 30
                        and evidence["frequency_hz"] == 2_400_010_000
                    ), evidence
                    assert (
                        evidence["hot_end_hz"] == 2_400_020_000
                        and evidence["measured_at"] == payload["measured_at"]
                    ), evidence
                    assert evidence["receiver_coverage"] == "reporting", evidence
                    assert (
                        not {
                            "evidence_id",
                            "spectrum",
                            "radio_context",
                            "context_review",
                        }
                        & evidence.keys()
                    )
                    [history_row] = snap["recent_rises"]
                    evidence_id = history_row["evidence_id"]
                    assert len(evidence_id) == 32 and evidence_id != ABSENT_EVIDENCE
                    assert snap["recent_rises"] == [
                        {**evidence, "evidence_id": evidence_id, "radio_context": []}
                    ], snap
                    first_export = await ws_call(
                        admin,
                        next(admin_ids),
                        EVIDENCE_COMMAND,
                        evidence_id=evidence_id,
                    )
                    initial_checks = [
                        {
                            "reason": "unknown_band",
                            "received_later": False,
                            "measured_at": report["measured_at"],
                            "window_s": 5,
                            "center_hz": report["center_hz"],
                            "bandwidth_hz": None,
                        }
                        for report in (relay_metrics, other_radio)
                    ]
                    assert first_export == {
                        "kind": "rf_rise_evidence",
                        "version": 1,
                        "evidence_id": evidence_id,
                        "exported_at": first_export["exported_at"],
                        "rise": evidence,
                        "spectrum": {
                            "start_hz": payload["start_hz"],
                            "step_hz": payload["step_hz"],
                            "unit": "dBFS",
                            "values_db": payload["values_db"],
                            "reference_db": [-80] * 4,
                            "peak_hold_db": payload["peak_hold_db"],
                            "acquisition": {**acquisition, "report_interval_s": None},
                        },
                        "context_basis": "reported_timestamp_and_bin_center",
                        "context_review": {
                            "at_detection": ["unknown_band"] * 2,
                            "at_export": initial_checks,
                        },
                        "radio_context": [],
                    }, first_export
                    assert (
                        evidence["received_at"]
                        <= first_export["exported_at"]
                        <= time.time()
                    )
                    await ws_call(
                        ordinary,
                        13,
                        EVIDENCE_COMMAND,
                        error="unauthorized",
                        evidence_id=evidence_id,
                    )
                    await asyncio.wait_for(notified.wait(), timeout=3)
                    [notice] = advisory_calls
                    assert notice["title"] == "RF change after a contact opened", notice
                    assert "2400.01 MHz" in notice["message"], notice
                    hass.states.async_set(
                        contact_id, "off", {"device_class": "opening"}
                    )
                    hass.bus.async_fire(
                        RF_EVENT, {**evidence, "measured_at": time.time()}
                    )
                    await hass.async_block_till_done()
                    assert advisory_calls == [notice], advisory_calls
                    assert rises[-1]["source"] == "isolated"
                    rises.pop()  # Discard only the test-injected no-contact fixture from the listener log.
                    print(
                        "PASS: shipped example notified after a contact opened and ignored RF alone"
                    )
                    async with client.post(
                        endpoint, json=payload, headers=auth
                    ) as replay:
                        assert replay.status == 400, replay.status
                    entity = next(
                        s
                        for s in hass.states.async_all("binary_sensor")
                        if "sustained_power_rise" in s.entity_id
                    )
                    assert entity.state == "on", entity
                    print(
                        "PASS: authenticated bounded ingestion, peak hold, gap-broken streak, replay rejection, automation entity"
                    )

                    watch_id = next(
                        s.entity_id
                        for s in hass.states.async_all("binary_sensor")
                        if "expected_rf_receiver_not_reporting" in s.entity_id
                    )
                    assert hass.states.get(watch_id).state == "off"
                    await check_rf_suspend(
                        hass,
                        runtime,
                        client,
                        endpoint,
                        payload,
                        auth,
                        admin,
                        admin_ids,
                        watch_id,
                        entity.entity_id,
                        first_export,
                        rises,
                    )
                    went_offline = asyncio.Event()

                    @callback
                    def on_state(event):
                        if (
                            event.data["entity_id"] == watch_id
                            and event.data["new_state"] is not None
                            and event.data["new_state"].state == "on"
                        ):
                            went_offline.set()

                    unsub = hass.bus.async_listen(EVENT_STATE_CHANGED, on_state)
                    try:
                        payload["acquisition"].update(sequence=16, report_interval_s=1)
                        start = time.monotonic()
                        payload["measured_at"] = time.time()
                        async with client.post(
                            endpoint, json=payload, headers=auth
                        ) as received:
                            assert received.status == 202, await received.text()
                        await asyncio.wait_for(went_offline.wait(), timeout=7)
                        elapsed = time.monotonic() - start
                        assert 3.8 <= elapsed < 7, elapsed
                        expired = await ws_call(
                            admin, next(admin_ids), DOMAIN + "/snapshot"
                        )
                        assert (
                            expired["receiver_health"]["fault"] is True
                            and expired["alarm"] is None
                        ), expired
                        assert hass.states.get(entity.entity_id).state == "unavailable"
                        assert len(rises) == 1, (
                            rises
                        )  # No duplicate, replay, or outage alert.
                        payload["acquisition"]["sequence"] = 17
                        payload["measured_at"] = time.time()
                        payload["start_hz"] = 2_401_000_000
                        payload["values_db"] = [-82, -63, -59, -84]
                        async with client.post(
                            endpoint, json=payload, headers=auth
                        ) as recovered:
                            assert recovered.status == 202, await recovered.text()
                        assert hass.states.get(watch_id).state == "off"
                        assert (
                            hass.states.get(entity.entity_id).state == "unavailable"
                        )  # baseline warming again
                    finally:
                        unsub()
                    print(
                        f"PASS: cadence watchdog reported lost coverage after {elapsed:.2f} s and cleared on recovery; RF alert stayed independent"
                    )
                    print(
                        "PASS: actual Home Assistant event carried one measured rise with receiver and frequency evidence"
                    )

                    late = {
                        "kind": "radio_telemetry",
                        "version": 1,
                        "source": "window-fixture",
                        "medium": "example-fsk",
                        "measured_at": time.time(),
                        "window_s": 15,
                        "center_hz": 2_400_010_000,
                        "bandwidth_hz": 1_000_000,
                        "metrics": {"loss_pct": 6},
                    }
                    conflicting = {
                        **late,
                        "source": "other-band-fixture",
                        "center_hz": 915_000_000,
                    }
                    before_link = await ws_call(
                        admin, next(admin_ids), DOMAIN + "/snapshot"
                    )
                    for report in (late, conflicting):
                        async with client.post(
                            telemetry, json=report, headers=auth
                        ) as link:
                            assert link.status == 202, (link.status, await link.text())
                    linked = await ws_call(admin, next(admin_ids), DOMAIN + "/snapshot")
                    [related] = linked["recent_rises"][0]["radio_context"]
                    assert related["id"] == "window-fixture" and related["metrics"] == {
                        "loss_pct": 6
                    }, related
                    assert related["measured_at"] == late["measured_at"], related
                    assert linked["alarm"] == before_link["alarm"] and rises == [
                        evidence
                    ], linked
                    assert "radio_context" not in evidence
                    print(
                        "PASS: late overlapping telemetry added historical context without changing the RF event or alarm"
                    )
                    second_export = await ws_call(
                        admin,
                        next(admin_ids),
                        EVIDENCE_COMMAND,
                        evidence_id=evidence_id,
                    )
                    assert (
                        linked["power"]["start_hz"]
                        != first_export["spectrum"]["start_hz"]
                    )

                    def later_check(data, reason):
                        return {
                            "reason": reason,
                            "received_later": True,
                            **{
                                key: data[key]
                                for key in (
                                    "measured_at",
                                    "window_s",
                                    "center_hz",
                                    "bandwidth_hz",
                                )
                            },
                        }

                    assert second_export == {
                        **first_export,
                        "exported_at": second_export["exported_at"],
                        "radio_context": [related],
                        "context_review": {
                            "at_detection": first_export["context_review"][
                                "at_detection"
                            ],
                            "at_export": [
                                initial_checks[0],
                                later_check(conflicting, "outside_band"),
                                initial_checks[1],
                                {**later_check(late, "matched"), "context_index": 0},
                            ],
                        },
                    }, second_export
                    assert first_export["exported_at"] < second_export["exported_at"]
                    assert "other-band-fixture" not in json.dumps(second_export)
                    assert "context_review" not in linked["recent_rises"][0]
                    print(
                        "PASS: admin review separates detection from late matches and anonymous exclusions"
                    )
                    print(
                        "PASS: admin-only JSON export preserved the original spectrum and reference after receiver recovery"
                    )

                    before_wifi = await ws_call(
                        admin, next(admin_ids), DOMAIN + "/snapshot"
                    )
                    relative = {"count": 2, "median": 42.5, "strongest": 85}
                    remote = {
                        "kind": "wifi_cache",
                        "source": "remote-wifi",
                        "station_interface_total": 7,
                        "station_link_revision": {"radio-3": 1234},
                        "station_expected_kbps": {"radio-3": 52123},
                        "station_connected_s": {"radio-3": 3605},
                        "station_beacon_interval_tu": {"radio-3": 200},
                        "station_dtim_period": {"radio-3": 1},
                        "station_airtime_weight": {"radio-3": 512},
                        "station_tid_stats": {
                            "radio-3": [
                                {"tid": 0, "rx_msdu": 0, "retries": 8},
                                {"tid": 16, "tx_msdu": 120},
                            ]
                        },
                        "station_cached_ap": {"radio-3": {"age_ms": 0, "score": 65}},
                        "station_bss_flags": {"radio-3": ["short_slot_time"]},
                        "station_traffic": {
                            "radio-3": {
                                "tx_bytes": 4000,
                                "tx_delta_bytes": 123,
                                "window_s": 20,
                            }
                        },
                        "station_packets": {
                            "radio-3": {
                                "rx_packets": 20,
                                "rx_delta_packets": 0,
                                "window_s": 20,
                            }
                        },
                        "station_modulation": {
                            "radio-3": {"tx": {"guard_ns": 1600, "ru_tones": [106]}}
                        },
                        "station_coding": {"radio-3": {"tx": {"mode": "he", "mcs": 0}}},
                        "station_rates": {"radio-3": {"rx": {"rate_100kbps": 8667}}},
                        "station_beacons": {
                            "radio-3": {
                                "loss_events": 2,
                                "loss_events_delta": 1,
                                "window_s": 20,
                            }
                        },
                        "station_receive": {
                            "radio-3": {
                                "frames": 410,
                                "frames_delta": 25,
                                "fcs_errors": 1,
                                "fcs_errors_delta": 0,
                                "window_s": 20,
                            }
                        },
                        "station_airtime": {
                            "radio-3": {
                                "rx_us": 140000,
                                "rx_delta_us": 13000,
                                "window_s": 20,
                            }
                        },
                        "station": {
                            "state": "checked",
                            "links": [
                                {
                                    "id": "radio-3",
                                    "state": "reported",
                                    "ack_avg_dbm": -72,
                                    "inactive_ms": 0,
                                    "interval_reason": "no_counters",
                                },
                                {"id": "radio-4", "state": "no_association"},
                                {"id": "radio-5", "state": "no_metrics"},
                                {"id": "radio-6", "state": "unavailable"},
                            ],
                        },
                        "measured_at": time.time(),
                        "backend": "nl80211",
                        "state": "fresh",
                        "interfaces": [
                            {
                                "name": "wlan0",
                                "state": "waiting",
                                "channels": [],
                                "survey": [
                                    {
                                        "frequency_mhz": 2412,
                                        "active_ms": 10000,
                                        "busy_ms": 1,
                                        "channel_scan_ms": {
                                            "active": 10000,
                                            "scan": 16,
                                        },
                                        "channel_times_ms": {
                                            "active": 10000,
                                            "bss_rx": 0,
                                            "ext_busy": 500,
                                        },
                                        "airtime_ms": {
                                            "active": 10000,
                                            "rx": 0,
                                            "tx": 124,
                                        },
                                    }
                                ],
                            },
                            {
                                "name": "wlan2",
                                "state": "waiting",
                                "channels": [],
                                "survey": [
                                    {"frequency_mhz": 5180, "busy_issue": "baseline"}
                                ],
                            },
                            {
                                "name": "wlan1",
                                "state": "fresh",
                                "survey_issue": "not_supported",
                                "channels": [
                                    {
                                        "frequency_mhz": 915.005,
                                        "count": 2,
                                        "median_dbm": None,
                                        "strongest_dbm": None,
                                        "relative_signal": relative,
                                    }
                                ],
                            },
                        ],
                    }
                    airtime_by_channel = [
                        {"frequency_mhz": 915.005},
                        {
                            "frequency_mhz": 2412,
                            "airtime_ms": {"active": 2500, "rx": 0, "tx": 500},
                        },
                        {
                            "frequency_mhz": 5180,
                            "channel_times_ms": {
                                "active": 10000,
                                "ext_busy": 1,
                                "bss_rx": 0,
                            },
                            "channel_scan_ms": {"active": 10000, "scan": 120},
                        },
                    ]
                    busy_by_channel = [
                        {"frequency_mhz": 915.005, "busy_issue": "baseline"},
                        {"frequency_mhz": 2412, "active_ms": 2500, "busy_ms": 0},
                        {"frequency_mhz": 5180, "active_ms": 10000, "busy_ms": 1},
                    ]
                    noise_by_channel = [
                        {"frequency_mhz": 915.005, "noise_dbm": -91},
                        {"frequency_mhz": 2412, "noise_dbm": None},
                        {"frequency_mhz": 5180, "noise_dbm": 0},
                    ]
                    remote["interfaces"].append(
                        {
                            "name": "wlan3",
                            "state": "waiting",
                            "channels": [],
                            "noise_by_channel": noise_by_channel,
                            "busy_by_channel": busy_by_channel[::-1],
                            "airtime_by_channel": airtime_by_channel,
                        }
                    )
                    remote["interfaces"][0]["tx_levels"] = [
                        {"link": 0, "mbm": 0},
                        {"link": 14, "mbm": -125},
                    ]
                    remote["interfaces"][1]["operating_channels"] = [
                        {"frequency_mhz": 914, "width_mhz": 4}
                    ]
                    remote["interfaces"][1]["s1g_channels"] = [
                        {"center_khz": 915500, "primary_2mhz": True}
                    ]
                    remote["interfaces"][0]["reported_links"] = [0, 7, 14]
                    remote["interfaces"][0]["puncturing"] = [
                        {"link": 14, "center_mhz": 6105, "bitmap": 12}
                    ]
                    remote["interfaces"][0]["channel_centers"] = [
                        {"link": 0, "centers_mhz": [5210, 5775]}
                    ]
                    remote["interfaces"][0]["operating_channels"] = [
                        {"link": 0, "frequency_mhz": 5180, "width_mhz": "80+80"},
                        {"link": 14, "frequency_mhz": 5955, "width_mhz": 320},
                    ]
                    remote["cache_since"] = remote["measured_at"]
                    async with client.post(
                        endpoint, json=remote, headers=auth
                    ) as response:
                        assert response.status == 202, (
                            response.status,
                            await response.text(),
                        )
                    snap = await ws_call(admin, next(admin_ids), DOMAIN + "/snapshot")
                    remote_snapshot = next(
                        row
                        for row in snap["wifi_sources"]
                        if row["id"] == "remote-wifi"
                    )
                    assert remote_snapshot["backend"] == "nl80211", remote_snapshot
                    assert remote_snapshot["station"] == {
                        **remote["station"],
                        "links": [
                            {
                                **remote["station"]["links"][0],
                                "link_revision": 1234,
                                "expected_kbps": 52123,
                                "connected_s": 3605,
                                "beacon_interval_tu": 200,
                                "dtim_period": 1,
                                "airtime_weight": 512,
                                "tid_stats": remote["station_tid_stats"]["radio-3"],
                                "cached_ap": {"age_ms": 0, "score": 65},
                                "bss_flags": ["short_slot_time"],
                                "traffic": remote["station_traffic"]["radio-3"],
                                "packets": remote["station_packets"]["radio-3"],
                                "airtime": remote["station_airtime"]["radio-3"],
                                "receive": remote["station_receive"]["radio-3"],
                                "beacons": remote["station_beacons"]["radio-3"],
                                "modulation": remote["station_modulation"]["radio-3"],
                                "coding": remote["station_coding"]["radio-3"],
                                "rates": remote["station_rates"]["radio-3"],
                            },
                            *remote["station"]["links"][1:],
                        ],
                        "interface_total": 7,
                    }
                    assert "station_airtime" not in remote_snapshot
                    assert "station_receive" not in remote_snapshot
                    assert "station_beacons" not in remote_snapshot
                    assert (
                        not {
                            "station_traffic",
                            "station_packets",
                            "station_expected_kbps",
                            "station_connected_s",
                            "station_beacon_interval_tu",
                            "station_dtim_period",
                            "station_airtime_weight",
                            "station_cached_ap",
                            "station_tid_stats",
                            "station_bss_flags",
                        }
                        & remote_snapshot.keys()
                    )
                    print(
                        "PASS: Wi-Fi traffic and throughput estimates stayed on their own links"
                    )
                    print("PASS: Wi-Fi connection time stayed with each source")
                    print(
                        "PASS: Wi-Fi protection and timing options stayed with their sources"
                    )
                    print(
                        "PASS: Wi-Fi airtime weights stayed with the local and relay links"
                    )
                    assert "station_link_revision" not in remote_snapshot
                    print(
                        "PASS: Local and relay link revisions reached the admin snapshot"
                    )
                    assert "station_modulation" not in remote_snapshot
                    print(
                        "PASS: Wi-Fi guard intervals and tone allocations stayed on their own links"
                    )
                    assert "station_coding" not in remote_snapshot
                    assert "station_rates" not in remote_snapshot
                    print(
                        "PASS: Wi-Fi transmit and receive rates stayed on separate sources"
                    )
                    print(
                        "PASS: beacon loss events reached local and relay station rows"
                    )
                    print(
                        "PASS: independent Wi-Fi receive counters reached local and relay station rows"
                    )
                    print(
                        "PASS: station airtime stayed with its local or relayed Wi-Fi link"
                    )
                    assert "interface_total" not in remote_snapshot
                    print(
                        "PASS: managed link coverage stayed separate from cache coverage"
                    )
                    idle, warming, reporting, multi = remote_snapshot["interfaces"]
                    assert multi["noise_by_channel"] == noise_by_channel
                    assert multi["busy_by_channel"] == busy_by_channel
                    assert multi["airtime_by_channel"] == airtime_by_channel
                    assert not multi["survey"] and "survey_issue" not in multi
                    print(
                        "PASS: several in-use Wi-Fi channels retained independent noise, busy time and airtime"
                    )
                    assert (
                        warming["s1g_channels"]
                        == remote["interfaces"][1]["s1g_channels"]
                    )
                    print(
                        "PASS: S1G operating center and primary width survived the relay"
                    )
                    assert (
                        idle["channel_centers"]
                        == remote["interfaces"][0]["channel_centers"]
                    )
                    assert idle["puncturing"] == remote["interfaces"][0]["puncturing"]
                    assert idle["reported_links"] == [0, 7, 14]
                    assert idle["tx_levels"] == remote["interfaces"][0]["tx_levels"]
                    assert (
                        idle["operating_channels"]
                        == remote["interfaces"][0]["operating_channels"]
                    )
                    print(
                        "PASS: per-link control channel survived relay independently of survey frequency"
                    )
                    print(
                        "PASS: Wi-Fi transmit levels survived fallback and relay without changing counts"
                    )
                    [baseline] = warming["survey"]
                    assert (
                        baseline["busy_issue"] == "baseline"
                        and baseline["busy_pct"] is None
                    )
                    print(
                        "PASS: busy counter baseline survived authenticated relay without a percentage"
                    )
                    assert idle["state"] == "waiting" and remote_snapshot["count"] == 2
                    assert idle["survey"] == [
                        {
                            "frequency_mhz": 2412,
                            "active_ms": 10000,
                            "busy_ms": 1,
                            "channel_scan_ms": {"active": 10000, "scan": 16},
                            "channel_times_ms": {
                                "active": 10000,
                                "bss_rx": 0,
                                "ext_busy": 500,
                            },
                            "airtime_ms": {"active": 10000, "rx": 0, "tx": 124},
                            "busy_pct": 0.01,
                            "noise_dbm": None,
                        }
                    ]
                    print(
                        "PASS: local BSS and extension channel durations survived relay"
                    )
                    print(
                        "PASS: Wi-Fi busy duration survived relay and snapshot at 0.01 percent with RX 0 ms and TX 124 ms"
                    )
                    assert (
                        reporting["survey_issue"] == "not_supported"
                        and not reporting["survey"]
                    )
                    assert "survey_issue" not in idle
                    print(
                        "PASS: relay survey status stayed separate from sibling measurements and cached access points"
                    )
                    [channel] = reporting["channels"]
                    assert channel["relative_signal"] == relative
                    assert (
                        channel["frequency_mhz"] == 915.005
                        and channel["channel"] is None
                    )
                    assert channel["median_dbm"] is channel["strongest_dbm"] is None
                    assert snap["alarm"] == before_wifi["alarm"]
                    print(
                        "PASS: relative Wi-Fi signal survived authenticated upload and snapshot without dBm conversion"
                    )
                    runtime = entry.runtime_data
                    runtime._record_trend()
                    assert "wifi_omitted" not in runtime.trends[-1]
                    # A lost first report after replacement must not hide the change.
                    start = remote["measured_at"]
                    revision = reporting["channel_revision"]
                    assert "channel_revision" not in idle
                    for offset, since, changed in (
                        (1, 0, False),
                        (3, 2, True),
                        (4, 2, False),
                    ):
                        runtime.remote_wifi.accept(
                            {
                                **remote,
                                "measured_at": start + offset,
                                "cache_since": start + since,
                                **({"interface_total": 6} if offset != 4 else {}),
                            },
                            start + offset,
                            steady_now=time.monotonic(),
                        )
                        runtime._record_trend()
                        current = await ws_call(
                            admin, next(admin_ids), DOMAIN + "/snapshot", view="summary"
                        )
                        assert "cache_since" not in json.dumps(current)
                        updated = next(
                            row
                            for row in current["wifi_sources"]
                            if row["id"] == "remote-wifi"
                        )
                        latest = updated["interfaces"][2]["channel_revision"]
                        assert (revision != latest) is changed
                        revision = latest
                        point = current["trends"][-1]
                        assert point.get("wifi_changed", False) is changed, offset
                        assert point.get("wifi_omitted") == (None if offset == 4 else 2)
                        assert point["wifi"] == sum(
                            source["count"] or 0 for source in snap["wifi_sources"]
                        )
                    print(
                        "PASS: relay history detected replacement across a missed report without disclosing the marker"
                    )
                    print(
                        "PASS: Wi-Fi history kept cache and managed link limits separate"
                    )
                    started.clear()
                    release.clear()
                    link_started.clear()
                    link_release.clear()
                    with (
                        patch.object(inventory, "async_refresh", new=delayed_inventory),
                        patch.object(link_reader, "async_refresh", new=delayed_links),
                    ):
                        runtime.async_tick()
                        await asyncio.wait_for(started.wait(), 3)
                        await asyncio.wait_for(link_started.wait(), 3)
                        active_timer = runtime.receiver_timer
                        pending_inventory = runtime.wifi_hardware_task
                        pending_links = runtime.wifi_link_task
                        assert active_timer is not None
                        assert (
                            pending_inventory is not None
                            and not pending_inventory.done()
                        )
                        assert pending_links is not None and not pending_links.done()
                        now = time.monotonic()
                        runtime.ble.clear()
                        runtime.ble.record([], scanners=1, at=100, steady=now - 10)
                        runtime.ble.record(
                            [SimpleNamespace(time=now, rssi=-56)],
                            scanners=1,
                            at=110,
                            steady=now,
                        )
                        assert runtime.ble.signal_history(now)[-1]["count"] == 1
                        runtime.async_publish()
                        [entity] = [
                            listener.__self__
                            for listener, bluetooth in runtime.listeners.items()
                            if bluetooth
                        ]
                        timer = entity._timer
                        assert timer is not None
                        runtime.wifi_checked = now
                        runtime.wifi_epoch = (
                            integration.observation_clock.suspend_epoch()
                        )
                        runtime.wifi = {**runtime.wifi, "state": "fresh", "count": 3}
                        runtime.async_publish()
                        wifi_entity = wifi_count_entity(entry)
                        wifi_timer = wifi_entity._timer
                        assert wifi_timer is not None
                        assert entity._timer is timer
                        assert await hass.config_entries.async_unload(entry.entry_id)
                        assert timer.cancelled() and entity._timer is None
                        assert wifi_timer.cancelled() and wifi_entity._timer is None
                    assert not runtime.ble.signal_history(time.monotonic())
                    assert pending_inventory.cancelled()
                    assert pending_links.cancelled()
                    assert runtime.receiver_timer is None and active_timer.cancelled()
                    assert not runtime.managed_signals.active
                    signal_fixture(hass, "fixture_after_unload")
                    await hass.async_block_till_done()
                    assert runtime.managed_signals.summary(time.monotonic()) == []
                    async with client.post(
                        endpoint, json=payload, headers=auth
                    ) as disabled:
                        assert disabled.status == 404
                    panels = await ws_call(admin, next(admin_ids), "get_panels")
                    assert "spectrum-observatory" not in panels
                    await ws_call(
                        admin,
                        next(admin_ids),
                        EVIDENCE_COMMAND,
                        error="not_loaded",
                        evidence_id=evidence_id,
                    )
                    await ws_call(
                        admin,
                        next(admin_ids),
                        DOMAIN + "/snapshot",
                        view="power",
                        error="not_loaded",
                    )
                    assert await hass.config_entries.async_setup(entry.entry_id)
                    await ws_call(
                        admin,
                        next(admin_ids),
                        EVIDENCE_COMMAND,
                        error="not_found",
                        evidence_id=evidence_id,
                    )
                    await check_rise_retention(hass, entry, admin, admin_ids)
                    await check_collector_rotation(
                        hass, client, entry, key, admin, admin_ids
                    )
                    await check_rapid_options(
                        hass, entry, integration, admin, admin_ids
                    )
                    await check_signal_selection(hass, entry, admin, admin_ids)
                    await check_disabled_signal_hint(
                        hass, entry.runtime_data, admin, admin_ids
                    )
                    assert await hass.config_entries.async_unload(entry.entry_id)
                    async with client.post(
                        endpoint, json=payload, headers=auth
                    ) as result:
                        assert result.status == 404, result.status
                    print(
                        "PASS: remote Wi-Fi ingest; clean unload removes panel and revokes ingestion"
                    )
    finally:
        await hass.async_stop(force=True)


if __name__ == "__main__":
    require_core()
    # The disposable container removes its tmpfs; HA instruments filesystem calls.
    sys.exit(asyncio.run(run(tempfile.mkdtemp(prefix="spectrum-ha-"))))
