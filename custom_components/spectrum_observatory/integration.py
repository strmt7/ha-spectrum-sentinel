"""Home Assistant lifecycle, authenticated transport and sidebar registration."""

import asyncio
import logging
import sys
import time
from collections import deque
from collections.abc import Callable
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import timedelta
from uuid import uuid4

from homeassistant.components import frontend, panel_custom
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import Platform
from homeassistant.core import callback
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers.event import async_track_time_interval

from . import observation_clock
from .config_flow import (
    BLE,
    DIGEST,
    HA_SIGNAL,
    MESH,
    NAME,
    SIGNAL_IDS,
    WIFI,
    preferences,
)
from .ha_signal_source import ManagedSignalSource
from .measurements import DOMAIN
from .mesh_observations import MeshCache
from .nl80211 import InterfaceRotation
from .observations import (
    WIFI_STALE_S,
    BluetoothCache,
    cache_contributors,
    cache_omissions,
    channel_revisions,
    read_wifi_cache,
    run_iw,
    stale_wifi_reading,
)
from .power import PowerFeed, PowerRise
from .radio_telemetry import DecisionContext, RadioTelemetry
from .receiver_health import EXPECTED_RECEIVERS, ReceiverWatch
from .remote_wifi import RemoteWifiFeed
from .snapshots import build_snapshot
from .sweeps import SweepFeed
from .transport import async_register_routes
from .wifi_hardware import WifiHardware
from .wifi_link import WifiLinks

PANEL = "spectrum-observatory"
PANEL_MODULE_URL = f"{DOMAIN}_panel_module_url"
PLATFORMS = [Platform.SENSOR, Platform.BINARY_SENSOR]
TELEMETRY_REQUESTS_PER_SECOND = 8
RECENT_RISES = 24
_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class _Subscription:
    bluetooth: bool
    on_withdraw: Callable[[], None] | None


@dataclass(frozen=True, slots=True)
class _RecordedRise:
    evidence_id: str
    detection: PowerRise
    received_at: float
    receiver_coverage: str
    decision: DecisionContext

    def event_data(self) -> dict:
        return {
            **self.detection.event_data(),
            "received_at": self.received_at,
            "receiver_coverage": self.receiver_coverage,
        }


def _loaded_bluetooth():
    """Look up Core's Bluetooth API only after Core has set up the component."""
    return sys.modules.get("homeassistant.components.bluetooth")


class Runtime:
    def __init__(self, hass, entry):
        self.hass = hass
        self.entry = entry
        self.options = preferences(entry)
        self.resources = ExitStack()
        self.ready = False
        self._reload_pending = False
        expected = self.options.get(EXPECTED_RECEIVERS, ())
        self.power = PowerFeed(expected=expected)
        self.watch = ReceiverWatch(expected, started=time.monotonic())
        self.receiver_timer = None
        self.sweeps = SweepFeed()
        self.remote_wifi = RemoteWifiFeed()
        self.radio_telemetry = RadioTelemetry()
        self.managed_signals = (
            ManagedSignalSource(hass, self.options.get(SIGNAL_IDS, ()))
            if self.options.get(HA_SIGNAL, True)
            else None
        )
        self.mesh = MeshCache(hass) if self.options.get(MESH, True) else None
        self.wifi = None
        self.wifi_epoch = observation_clock.suspend_epoch()
        self.wifi_checked: float | None = None
        self.wifi_hardware = WifiHardware() if self.options.get(WIFI) else None
        self.wifi_link = WifiLinks() if self.options.get(WIFI) else None
        self.survey_counters = {}
        self._cache_rotation = InterfaceRotation()
        self._wifi_ids = {}
        self._channel_revision = 0
        self._wifi_contributors = None
        self.ble = BluetoothCache(enabled=bool(self.options.get(BLE)))
        self._trend_epoch = self.wifi_epoch
        self._trends = deque(maxlen=120)
        self.recent_rises: deque[_RecordedRise] = deque(maxlen=RECENT_RISES)
        self.listeners: dict[Callable[[], None], _Subscription] = {}
        self.requests = deque(maxlen=32)
        self.telemetry_requests = deque(maxlen=TELEMETRY_REQUESTS_PER_SECOND)
        self.refresh_task = None
        self._wifi_pending = False
        self._tick = 0
        self.wifi_hardware_task = None
        self.wifi_link_task = None

    async def async_options_updated(self, hass, entry):
        # Core also calls update listeners for metadata changes such as
        # renaming the entry. Those must not discard observations.
        if (
            self.current_options
            or self._reload_pending
            or hass.data.get(DOMAIN) is not self
        ):
            return
        # Core schedules a listener for each edit. One reload reads the
        # latest preferences, even when it has to wait for the entry lock.
        self.async_withdraw_readings()
        self._reload_pending = True
        try:
            self.async_cancel_reads()
            if self.managed_signals is not None:
                try:
                    self.managed_signals.async_stop()
                except Exception:
                    _LOGGER.exception("Could not remove a signal sensor subscription")
            await hass.config_entries.async_reload(entry.entry_id)
        finally:
            self._reload_pending = False

    @callback
    def async_cancel_reads(self):
        """Stop pending reads without waiting for Core to unload the platforms."""
        for task in (self.refresh_task, self.wifi_hardware_task, self.wifi_link_task):
            if task is not None and not task.done():
                task.cancel()

    @property
    def digest(self):
        # Core replaces the immutable options mapping before the reload listener
        # runs. Don't accept reports against a previous configuration epoch.
        if not self.active:
            return ""
        return self.options.get(DIGEST, "")

    @callback
    def async_listen(self, listener, *, bluetooth=False, on_withdraw=None):
        self.listeners[listener] = _Subscription(bluetooth, on_withdraw)

        @callback
        def unsubscribe():
            self.listeners.pop(listener, None)

        return unsubscribe

    @callback
    def async_publish(self, *, bluetooth_only=False):
        if not self.active:
            return
        for listener, subscription in tuple(self.listeners.items()):
            if bluetooth_only and not subscription.bluetooth:
                continue
            try:
                listener()
            except Exception:
                _LOGGER.exception("A Spectrum Observatory entity failed to update")

    @callback
    def async_withdraw_readings(self):
        """Clear automation state without publishing superseded observations."""
        if self._reload_pending:
            return  # Already withdrawn before Core started unloading the platforms.
        self.async_cancel_receiver_timer()
        for subscription in tuple(self.listeners.values()):
            if subscription.on_withdraw is None:
                continue
            try:
                subscription.on_withdraw()
            except Exception:
                _LOGGER.exception("Could not withdraw a Spectrum Observatory reading")

    @callback
    def async_record_power_rise(self, evidence: PowerRise, received_at: float) -> dict:
        steady = time.monotonic()
        record = _RecordedRise(
            uuid4().hex,
            evidence,
            received_at,
            self.receiver_health(steady)["state"],
            self.radio_telemetry.decision(evidence.event_data(), received_at, steady),
        )
        self.recent_rises.appendleft(record)
        return record.event_data()

    def _rise_context(self, event, now, steady):
        return self.radio_telemetry.matching_rise(
            event["measured_at"], event["frequency_hz"], now=now, steady=steady
        )

    def _rise_summary(self, record, now, steady):
        event = record.event_data()
        return {
            **event,
            "evidence_id": record.evidence_id,
            "radio_context": self._rise_context(event, now, steady),
        }

    def export_rise(self, evidence_id: str) -> dict | None:
        record = next(
            (row for row in self.recent_rises if row.evidence_id == evidence_id), None
        )
        if record is None:
            return None
        now = time.time()
        steady = time.monotonic()
        event = record.event_data()
        matches, review = self.radio_telemetry.review(
            event, record.decision, now, steady
        )
        return {
            "kind": "rf_rise_evidence",
            "version": 1,
            "evidence_id": record.evidence_id,
            "exported_at": now,
            "rise": event,
            "spectrum": record.detection.spectrum_data(),
            "context_basis": "reported_timestamp_and_bin_center",
            "radio_context": matches,
            "context_review": review,
        }

    def receiver_health(self, steady=None):
        now = time.monotonic() if steady is None else steady
        return self.watch.snapshot(self.power, now, enabled=bool(self.digest))

    @callback
    def async_cancel_receiver_timer(self):
        if self.receiver_timer is not None:
            self.receiver_timer.cancel()
            self.receiver_timer = None

    @callback
    def async_schedule_receiver_timer(self):
        self.async_cancel_receiver_timer()
        if not self.active:
            return
        now = time.monotonic()
        deadlines = (
            self.power.next_expiry(now),
            self.watch.deadline(self.power, now, enabled=bool(self.digest)),
        )
        deadline = min(
            (value for value in deadlines if value is not None), default=None
        )
        if deadline is not None:
            delay = max(0.001, deadline - time.monotonic())
            self.receiver_timer = self.hass.loop.call_later(
                delay, self._async_receiver_expired
            )

    @callback
    def _async_receiver_expired(self):
        self.receiver_timer = None
        self.async_publish()
        self.async_schedule_receiver_timer()

    @callback
    def async_tick(self, _=None):
        if not self.active:
            return
        self._tick += 1
        if self.refresh_task is None or self.refresh_task.done():
            self.refresh_task = self.entry.async_create_background_task(
                self.hass, self.async_refresh(), f"{DOMAIN} refresh"
            )
        elif self._wifi_pending:
            # Keep sampling the Bluetooth cache without queuing a driver request.
            self._observe_bluetooth()
            self._record_trend()
        # A pending driver inventory must not occupy the observation slot.
        if self.wifi_hardware is not None and (
            self.wifi_hardware_task is None or self.wifi_hardware_task.done()
        ):
            self.wifi_hardware_task = self.entry.async_create_background_task(
                self.hass,
                self.wifi_hardware.async_refresh(),
                f"{DOMAIN} Wi-Fi driver inventory",
            )
        if self.wifi_link is not None and (
            self.wifi_link_task is None or self.wifi_link_task.done()
        ):
            self.wifi_link_task = self.entry.async_create_background_task(
                self.hass,
                self.wifi_link.async_refresh(),
                f"{DOMAIN} Wi-Fi link counters",
            )
        if self.mesh is not None:
            self.mesh.refresh(at=time.time(), steady=time.monotonic())
        self.async_publish()
        self.async_schedule_receiver_timer()
        if self.managed_signals is not None:
            self.managed_signals.async_tick()

    async def async_refresh(self):
        if not self.active:
            return
        self._observe_bluetooth()
        if self.wifi_hardware is not None:
            # Update the Bluetooth sensor and its deadline before waiting on Wi-Fi.
            self.async_publish(bluetooth_only=True)
            tick = self._tick
            self._wifi_pending = True
            started = time.monotonic()
            epoch = observation_clock.suspend_epoch()
            if epoch != self.wifi_epoch:
                self.survey_counters.clear()
                self._cache_rotation.interrupt()
            # Keep the current report and its IDs together during overlapping ticks.
            local_ids = {}
            members = set()
            try:
                cache = await read_wifi_cache(
                    run_iw,
                    self.survey_counters,
                    deadline=started + WIFI_STALE_S,
                    rotation=self._cache_rotation,
                    local_ids=local_ids,
                    local_members=members,
                    include_phy=True,
                )
            finally:
                self._wifi_pending = False
            if not self.active:
                return
            self._channel_revision += 1
            previous = self._local_wifi(time.monotonic())
            self.wifi_hardware.observe_interfaces(
                members,
                continuous=previous is not None
                and previous["state"] != "stale"
                and previous.get("backend") == cache.get("backend"),
            )
            cache = channel_revisions(
                cache,
                previous,
                self._channel_revision,
                ids=local_ids,
                previous_ids=self._wifi_ids,
            )
            self._wifi_ids = local_ids
            self.wifi = {
                "id": "Home Assistant",
                **cache,
                "measured_at": time.time(),
            }
            self.wifi_epoch = epoch
            self.wifi_checked = started
            if tick != self._tick:
                # The newer tick already sampled the aggregate while we waited.
                self.async_publish()
                return
        self._record_trend()
        self.async_publish()

    @callback
    def _observe_bluetooth(self):
        if not self.options.get(BLE):
            return
        # A Python module can exist before Core has set up the component.
        if "bluetooth" not in self.hass.config.components:
            self.ble.clear()
            return
        self._read_bluetooth_cache()

    @property
    def trends(self):
        """Keep the activity graph on one continuous observation interval."""
        return (
            self._trends
            if self._trend_epoch == observation_clock.suspend_epoch()
            else ()
        )

    @callback
    def _record_trend(self):
        epoch = observation_clock.suspend_epoch()
        now = time.time()
        # A check's wall time is also its cursor identity. Never connect
        # repeated or reversed times, even if the same adapters are present.
        if epoch != self._trend_epoch or (
            self._trends and self._trends[-1]["at"] >= now
        ):
            self._trends.clear()
            self._trend_epoch = epoch
            self._wifi_contributors = None
        steady = time.monotonic()
        remote = self.remote_wifi.trend_sample(steady, epoch)
        wifi = remote.count
        omitted = remote.omitted
        local = None
        if self._counted_wifi_deadline(steady, epoch) is not None:
            local = self.wifi
            wifi = (wifi or 0) + local["count"]
            omitted += cache_omissions(local)
        point = {
            "at": now,
            "wifi": wifi,
            **self.ble.activity_counts(steady),
        }
        contributors = None
        if wifi is not None:
            # Keep only the last set locally. History exposes a break, never aliases.
            contributors = (
                cache_contributors(local, self._wifi_ids),
                remote.contributors,
            )
            if omitted:
                point["wifi_omitted"] = omitted
            if (
                self._wifi_contributors is not None
                and contributors != self._wifi_contributors
            ):
                point["wifi_changed"] = True
        self._wifi_contributors = contributors
        self._trends.append(point)

    @callback
    def _read_bluetooth_cache(self):
        bluetooth = _loaded_bluetooth()
        if bluetooth is None:
            self.ble.unavailable(time.time(), time.monotonic())
            return
        try:
            infos = bluetooth.async_discovered_service_info(
                self.hass, connectable=False
            )
            count = bluetooth.async_scanner_count(self.hass, connectable=False)
            if type(count) is not int or count < 0:
                raise ValueError("Invalid Bluetooth scanner count")
        except Exception:
            # Bluetooth backends can raise provider-specific errors on removal.
            # Do not log addresses or mask errors in our own cache processing.
            self.ble.unavailable(time.time(), time.monotonic())
            return

        inventory = scanner_state = None
        if count:
            try:
                list_scanners = getattr(bluetooth, "async_current_scanners", None)
                if callable(list_scanners):
                    inventory = list_scanners(self.hass)
            except Exception:
                scanner_state = "unavailable"
        self.ble.record(
            infos,
            scanners=count,
            at=time.time(),
            steady=time.monotonic(),
            scanner_inventory=inventory,
            scanner_state=scanner_state,
        )

    def _wifi_deadline(self, epoch):
        if self.wifi_checked is None or self.wifi_epoch != epoch:
            return None
        return self.wifi_checked + WIFI_STALE_S

    def _local_wifi(self, steady):
        deadline = self._wifi_deadline(observation_clock.suspend_epoch())
        if self.wifi is not None and (deadline is None or steady >= deadline):
            return stale_wifi_reading(self.wifi)
        # Re-evaluate the join at projection time. A newer inventory can land
        # while the last survey is still fresh.
        if (
            self.wifi_hardware is not None
            and self.wifi
            and self.wifi.get("backend") in ("nl80211", "iw")
        ):
            rows = []
            for row in self.wifi["interfaces"]:
                if "local_phy" in row:
                    identity = self._wifi_ids.get(row["name"])
                    matched = (
                        identity is not None
                        and self.wifi_hardware.matches_interface(
                            identity, self.wifi_checked, steady
                        )
                    )
                    row = {**row, "inventory_matched": matched}
                    if identity is not None and identity[1] is None:
                        row["inventory_issue"] = (
                            "missing_wdev"
                            if self.wifi["backend"] == "nl80211"
                            else "incomplete_identity"
                        )
                else:
                    # Missing, conflicting and malformed PHY numbers are
                    # indistinguishable here. Never infer one from a WDEV.
                    row = {**row, "inventory_issue": "unknown_phy"}
                rows.append(row)
            return {**self.wifi, "interfaces": rows}
        return self.wifi

    def _counted_wifi_deadline(self, steady, epoch):
        local = self._wifi_deadline(epoch)
        if (
            local is not None
            and steady < local
            and self.wifi is not None
            and self.wifi["count"] is not None
        ):
            return local
        return None

    def wifi_count_update(self, steady: float) -> tuple[int | None, float | None]:
        """Use one suspend epoch for the local cache and every relay."""
        epoch = observation_clock.suspend_epoch()
        count, deadline = self.remote_wifi.count_update(steady, epoch)
        local = self._counted_wifi_deadline(steady, epoch)
        if local is not None:
            count = (count or 0) + self.wifi["count"]
            deadline = min(local, deadline) if deadline is not None else local
        return count, deadline

    @property
    def active(self):
        """Fence callbacks even while Core is waiting to start an options reload."""
        return self.ready and self._owns_observations()

    def _owns_observations(self):
        # A direct request can be declined while the entry stays loaded.
        # Core's own unload has already committed to stopping the entry.
        return (
            self.entry.disabled_by is None
            and self.entry.state is not ConfigEntryState.UNLOAD_IN_PROGRESS
            and self.current_options
            and self.hass.data.get(DOMAIN) is self
        )

    @property
    def current_options(self):
        return preferences(self.entry) is self.options

    def snapshot(self, source=None, sweep_source=None, *, view=None):
        return build_snapshot(
            self, time.time(), time.monotonic(), source, sweep_source, view=view
        )

    def admit(self, *, telemetry=False):
        requests = self.telemetry_requests if telemetry else self.requests
        now = time.monotonic()
        if len(requests) == requests.maxlen and now - requests[0] < 1:
            return False
        requests.append(now)
        return True


async def async_register(hass):
    hass.data[PANEL_MODULE_URL] = await async_register_routes(hass)


async def async_add_entry(hass, entry):
    if DOMAIN in hass.data:
        return False
    runtime = Runtime(hass, entry)
    hass.data[DOMAIN] = entry.runtime_data = runtime
    resources = runtime.resources
    registered = False
    try:
        await panel_custom.async_register_panel(
            hass,
            PANEL,
            "spectrum-observatory-panel",
            sidebar_title=NAME,
            sidebar_icon="mdi:chart-bell-curve-cumulative",
            module_url=hass.data[PANEL_MODULE_URL],
            require_admin=True,
            embed_iframe=False,
        )
        registered = True
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
        if preferences(entry) is not runtime.options:
            raise ConfigEntryNotReady(
                "Spectrum Observatory options changed during setup"
            )
        if runtime.managed_signals is not None:
            resources.callback(runtime.managed_signals.async_stop)
            runtime.managed_signals.async_start(is_current=runtime._owns_observations)
        resources.callback(runtime.ble.clear)
        resources.callback(entry.add_update_listener(runtime.async_options_updated))
        resources.callback(runtime.async_cancel_receiver_timer)
        resources.callback(
            async_track_time_interval(hass, runtime.async_tick, timedelta(seconds=10))
        )
        runtime.ready = True
        runtime.async_tick()
    except (Exception, asyncio.CancelledError):
        runtime.ready = False
        runtime.async_cancel_reads()
        try:
            resources.close()
        except Exception:
            _LOGGER.exception(
                "Could not remove an observation subscription after setup failure"
            )
        try:
            if registered and not await hass.config_entries.async_unload_platforms(
                entry, PLATFORMS
            ):
                _LOGGER.error(
                    "Could not unload every Spectrum Observatory platform after setup failure"
                )
        except Exception:
            _LOGGER.exception("Could not roll back Spectrum Observatory platforms")
        finally:
            if hass.data.get(DOMAIN) is runtime:
                hass.data.pop(DOMAIN)
                if registered:
                    frontend.async_remove_panel(hass, PANEL)
            if getattr(entry, "runtime_data", None) is runtime:
                del entry.runtime_data
        raise
    entry.async_on_unload(resources.close)
    return True


async def async_remove_entry(hass, entry):
    runtime = entry.runtime_data
    was_ready = runtime.ready
    runtime.ready = False
    runtime.async_withdraw_readings()
    unloaded = False
    try:
        unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    finally:
        # A local refusal can roll back only while the same entry is still
        # loaded. During Core unload a refusal becomes FAILED_UNLOAD. Core
        # skips async_on_unload and may delete the entry immediately.
        if (
            not unloaded
            and entry.state is ConfigEntryState.LOADED
            and runtime._owns_observations()
        ):
            runtime.ready = was_ready
            runtime.async_schedule_receiver_timer()
            runtime.async_publish()
        elif hass.data.get(DOMAIN) is runtime:
            hass.data.pop(DOMAIN)
            try:
                if not unloaded:
                    runtime.async_cancel_reads()
                    runtime.resources.close()
            finally:
                frontend.async_remove_panel(hass, PANEL)
    return unloaded
