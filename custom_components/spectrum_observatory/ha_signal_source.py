"""Observe signal reports already in Home Assistant's in-memory state machine."""

from contextlib import ExitStack
from itertools import islice
from time import monotonic, time

from homeassistant.core import callback
from homeassistant.helpers import entity_registry
from homeassistant.helpers.event import (
    async_track_state_added_domain,
    async_track_state_removed_domain,
)

from . import observation_clock
from .managed_signals import SignalReports
from .measurements import DOMAIN

DISCOVERY_INTERVAL_S = 60
DISCOVERY_BATCH = 128
DISCOVERY_RESUME_LIMIT = 4096
ADDED_PER_TICK = 32


class ManagedSignalSource:
    """Track a fixed number of existing sensors without polling their devices."""

    def __init__(self, hass):
        self._hass = hass
        self._registry = entity_registry.async_get(hass)
        self._reports = SignalReports()
        self._epoch = observation_clock.suspend_epoch()
        self._listeners = None
        self._next_discovery = None
        self._entries = None
        self._examined = 0
        self._added_budget = ADDED_PER_TICK

    @property
    def active(self):
        return self._listeners is not None

    @callback
    def async_start(self):
        if self.active:
            return
        with ExitStack() as listeners:
            listeners.callback(
                async_track_state_added_domain(self._hass, "sensor", self._async_added)
            )
            listeners.callback(
                async_track_state_removed_domain(
                    self._hass, "sensor", self._async_removed
                )
            )
            self._listeners = listeners.pop_all()

    @callback
    def async_stop(self):
        listeners, self._listeners = self._listeners, None
        if listeners is not None:
            listeners.close()
        self._reports.clear()
        self._next_discovery = None
        self._entries = None
        self._examined = 0
        self._added_budget = ADDED_PER_TICK

    def _check_resume(self):
        epoch = observation_clock.suspend_epoch()
        if epoch != self._epoch:
            # HA timestamps writes in wall time. Neither the wake time nor
            # the age of an unseen cached state is known across a suspend.
            self._reports.invalidate_through(time())
            self._epoch = epoch

    def summary(self, steady, *, now=None):
        if self.active:
            self._check_resume()
        return self._reports.summary(steady, now=time() if now is None else now)

    @callback
    def _async_removed(self, event):
        # A state can disappear and return under the same registry owner
        # between ticks. Retire its slot even when admission is at capacity.
        if self.active:
            self._reports.forget(event.data["entity_id"])

    @callback
    def _async_added(self, event):
        if not self.active or not self._added_budget:
            return
        self._added_budget -= 1
        self._check_resume()
        steady = monotonic()
        if self._reports.can_admit(steady):
            self._consider(
                event.data["entity_id"],
                now=time(),
                steady=steady,
                added=event.data.get("new_state"),
            )

    def _consider(self, entity_id, *, now, steady, entry=None, added=None):
        if entry is None:
            entry = self._registry.async_get(entity_id)
        if (
            entry is None
            or entry.domain != "sensor"
            or entry.disabled
            or entry.platform == DOMAIN
        ):
            self._reports.forget(entity_id)
            return
        state = self._hass.states.get(entity_id)
        # Core can queue add, remove and re-add in one callback. The first
        # add must not admit the final state before the removal retires it.
        if added is not None and added is not state:
            return
        if state is None or state.last_reported < entry.created_at:
            # Ordinary registry edits can follow a valid write. Compare with
            # creation here; SignalReports fences a tracked change of owner.
            self._reports.forget(entity_id)
            return
        self._reports.consider(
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
        self._added_budget = ADDED_PER_TICK
        self._check_resume()
        now, steady = time(), monotonic()
        for entity_id in self._reports.ids():
            self._consider(entity_id, now=now, steady=steady)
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
                self._consider(entry.entity_id, now=now, steady=steady, entry=entry)
            if not self._reports.can_admit(steady):
                break
