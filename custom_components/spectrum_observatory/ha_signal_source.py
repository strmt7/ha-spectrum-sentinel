"""Observe signal reports already in Home Assistant's in-memory state machine."""

from asyncio import Handle, get_running_loop
from collections.abc import Callable
from contextlib import ExitStack
from itertools import islice
from secrets import token_hex
from time import monotonic, time

from homeassistant.core import callback
from homeassistant.helpers import entity_registry
from homeassistant.helpers.event import (
    TrackStates,
    async_track_state_added_domain,
    async_track_state_change_filtered,
    async_track_state_removed_domain,
)

from . import observation_clock
from .managed_signals import MAX_TRACKED, SignalReports
from .measurements import DOMAIN

DISCOVERY_INTERVAL_S = 60
DISCOVERY_BATCH = 128
DISCOVERY_RESUME_LIMIT = 4096
ADDED_PER_TICK = 32


def _disabled_signal(entry):
    """A registry hint only. Disabled entities need not have states or units."""
    return (
        entry is not None
        and entry.domain == "sensor"
        and entry.platform != DOMAIN
        and entry.disabled
        and (entry.device_class or entry.original_device_class) == "signal_strength"
    )


class ManagedSignalSource:
    """Track a fixed number of existing sensors without polling their devices."""

    def __init__(self, hass, selected=()):
        if len(selected) > MAX_TRACKED or len(set(selected)) != len(selected):
            raise ValueError("Invalid signal sensor selection")
        self._selected = tuple(selected)
        self._is_current: Callable[[], bool] | None = None
        self._waiting: dict[str, str] = {}
        self._disabled_id: str | None = None
        self._hass = hass
        self._registry = entity_registry.async_get(hass)
        self._reports = SignalReports()
        self.revision: str | None = None
        self._epoch = observation_clock.suspend_epoch()
        self._listeners = None
        self._changes = None
        self._next_discovery = None
        self._entries = None
        self._examined = 0
        self._added_budget = ADDED_PER_TICK
        self._pending: dict[str, None] = {}
        self._drain: Handle | None = None

    @property
    def active(self):
        # A queued addition can run before Core dispatches the options listener.
        return self._is_current is not None and self._is_current()

    @callback
    def async_start(self, *, is_current: Callable[[], bool]):
        if self._listeners is not None:
            return
        with ExitStack() as listeners:
            if not self._selected:
                listeners.callback(
                    async_track_state_added_domain(
                        self._hass, "sensor", self._async_added
                    )
                )
                listeners.callback(
                    async_track_state_removed_domain(
                        self._hass, "sensor", self._async_removed
                    )
                )
            self._changes = async_track_state_change_filtered(
                self._hass, self._tracked_states(), self._async_changed
            )
            listeners.callback(self._changes.async_remove)
            # A reload can reuse every number for different sensors. Nothing
            # in this temporary marker is derived from the registry or host.
            self.revision = token_hex(8)
            self._listeners = listeners.pop_all()
            self._is_current = is_current

    @callback
    def async_stop(self):
        self._is_current = None
        listeners, self._listeners = self._listeners, None
        self.revision = None
        self._changes = None
        if self._drain is not None:
            self._drain.cancel()
            self._drain = None
        self._pending.clear()
        self._waiting.clear()
        self._disabled_id = None
        self._reports.clear()
        self._next_discovery = None
        self._entries = None
        self._examined = 0
        self._added_budget = ADDED_PER_TICK
        if listeners is not None:
            listeners.close()

    def _check_resume(self):
        epoch = observation_clock.suspend_epoch()
        if epoch != self._epoch:
            # HA timestamps writes in wall time. Neither the wake time nor
            # the age of an unseen cached state is known across a suspend.
            self._reports.invalidate_through(time())
            self._waiting.clear()
            self._disabled_id = None
            self._epoch = epoch

    def summary(self, steady, *, now=None):
        if not self.active:
            return []
        self._check_resume()
        rows = self._reports.summary(
            steady,
            now=time() if now is None else now,
            selected=self._selected,
            waiting=self._waiting,
        )
        if not rows and self._disabled_id is not None:
            return [{"state": "waiting", "disabled_signal": True}]
        return rows

    def _tracked_states(self):
        return TrackStates(
            all_states=False, entities=set(self._reports.ids()), domains=set()
        )

    def _watch_tracked(self):
        # Core only replaces its keyed listener when the membership changes.
        states = self._tracked_states()
        if states.entities:
            self._disabled_id = None
        self._changes.async_update_listeners(states)

    @callback
    def _async_changed(self, event):
        # Auto discovery has its own removal listener. With a selection we
        # listen only to tracked keys and pick up additions on the next tick.
        if not self.active or event.data["old_state"] is None:
            return
        state = event.data["new_state"]
        if state is None:
            if self._selected:
                self._async_removed(event)
            return
        # Later unchanged writes can advance last_reported on the same State.
        # Inspect the transition itself even if HA already has a newer value.
        self._reports.observe_change(
            event.data["entity_id"],
            attributes=state.attributes,
            value=state.state,
            # Use the same datetime precision as last_reported in _consider.
            changed_at=state.last_updated.timestamp(),
            now=time(),
        )

    @callback
    def _async_removed(self, event):
        # A state can disappear and return under the same registry owner
        # between ticks. Retire its slot even when admission is at capacity.
        if self.active:
            key = event.data["entity_id"]
            self._pending.pop(key, None)
            if self._reports.has_history(key):
                old = event.data["old_state"]
                self._reports.forget(
                    key, last_report_at=old.last_reported.timestamp(), now=time()
                )
                self._watch_tracked()

    @callback
    def _async_added(self, event):
        if not self.active or not self._added_budget:
            return
        self._added_budget -= 1
        self._check_resume()
        # Nested Core events may replace the state again before dispatch ends.
        # Read current memory once per key on the next loop turn, in arrival order.
        self._pending[event.data["entity_id"]] = None
        if self._drain is None:
            self._drain = get_running_loop().call_soon(self._read_additions)

    @callback
    def _read_additions(self):
        self._drain = None
        pending, self._pending = self._pending, {}
        if not self.active:
            return
        self._check_resume()
        now, steady = time(), monotonic()
        for key in pending:
            if not self._reports.can_admit(steady):
                break
            self._consider(key, now=now, steady=steady)
        self._watch_tracked()

    def _consider(self, entity_id, *, now, steady, entry=None):
        if entry is None:
            entry = self._registry.async_get(entity_id)
        if entry is None or entry.domain != "sensor" or entry.platform == DOMAIN:
            self._reports.forget(entity_id)
            return "incompatible"
        if entry.disabled:
            self._reports.forget(entity_id)
            return "disabled"
        state = self._hass.states.get(entity_id)
        if state is None or state.last_reported < entry.created_at:
            # Ordinary registry edits can follow a valid write. Compare with
            # creation here; SignalReports fences a tracked change of owner.
            self._reports.forget(entity_id)
            return
        return self._reports.consider(
            entity_id,
            owner=entry.id,
            attributes=state.attributes,
            value=state.state,
            report_at=state.last_reported.timestamp(),
            now=now,
            steady=steady,
        )

    @callback
    def async_tick(self):
        if not self.active:
            return
        self._added_budget = ADDED_PER_TICK - len(self._pending)
        self._check_resume()
        now, steady = time(), monotonic()
        if self._selected:
            self._refresh_selected(now, steady)
        else:
            tracked = self._reports.ids()
            # Recheck at most one registry hint, only when no report uses
            # the lookup budget. Snapshots never resolve the reference.
            if self._disabled_id is not None and not tracked:
                entry = self._registry.async_get(self._disabled_id)
                if not _disabled_signal(entry) or entry.id != self._disabled_id:
                    self._disabled_id = None
            for entity_id in tracked:
                self._consider(entity_id, now=now, steady=steady)
            self._discover(now, steady)
        self._watch_tracked()

    def _refresh_selected(self, now, steady):
        # Registry IDs survive renames. Never follow a different sensor that
        # takes over the old entity ID or fill an empty slot by discovery.
        entries = {}
        self._waiting.clear()
        for owner in self._selected:
            entry = self._registry.async_get(owner)
            if entry is not None and entry.id == owner:
                entries[entry.entity_id] = entry
            else:
                self._waiting[owner] = "missing"
        for entity_id in self._reports.ids():
            if entity_id not in entries:
                self._reports.forget(entity_id)
        for entity_id, entry in entries.items():
            if reason := self._consider(entity_id, now=now, steady=steady, entry=entry):
                self._waiting[entry.id] = reason

    def _discover(self, now, steady):
        if (
            self._next_discovery is not None and steady < self._next_discovery
        ) or not self._reports.can_admit(steady):
            return
        # Use a values view, not a copy of every state. On invalidation retry
        # the cursor next tick without re-reading the already examined states.
        if self._entries is None:
            self._entries = islice(
                self._registry.entities.values(), self._examined, None
            )
        for _ in range(DISCOVERY_BATCH):
            try:
                entry = next(self._entries, None)
            except RuntimeError:
                self._entries = None
                if self._examined > DISCOVERY_RESUME_LIMIT:
                    self._examined = 0
                return
            if entry is None:
                self._entries = None
                self._examined = 0
                self._next_discovery = steady + DISCOVERY_INTERVAL_S
                break
            self._examined += 1
            if entry.domain == "sensor":
                if self._disabled_id is None and _disabled_signal(entry):
                    self._disabled_id = entry.id
                self._consider(entry.entity_id, now=now, steady=steady, entry=entry)
            if not self._reports.can_admit(steady):
                break
