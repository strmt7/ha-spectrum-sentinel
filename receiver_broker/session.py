"""Deterministic fake-clock receiver sessions. No plug-in or I/O boundary."""

from collections import deque
from dataclasses import replace
from threading import RLock

from .leases import Lease, Leases
from .planner import MAX_CLOCK_MS, Mode, _integer
from .registry import Registry

FAULTS = ("plan", "reserve", "revalidate", "acquire", "receive", "release", "verify")


class Simulation:
    """One local authority. Each fake adapter call costs one millisecond."""

    def __init__(self, registry: Registry):
        self._registry = registry
        self._lock = RLock()
        self._leases = Leases()
        self._now = 0
        self._closed = False
        self._trace = deque(maxlen=512)
        self._acquired: set[Lease] = set()

    @property
    def calls(self):
        with self._lock:
            return [operation for _, _, operation in self._trace]

    @property
    def timeline(self):
        """Completion tick, request number and operation, including failed calls."""
        with self._lock:
            return tuple(self._trace)

    @property
    def quarantined(self):
        with self._lock:
            return self._leases.quarantined

    def advance(self, ms):
        with self._lock:
            _integer(ms, 0, MAX_CLOCK_MS - self._now, "elapsed time")
            target = self._now + ms
            # Process timers at their deadlines even on a large virtual jump.
            for deadline in sorted(
                {
                    job.deadline
                    for job in self._leases.current()
                    if job.deadline <= target
                }
            ):
                self._now = deadline
                self._expire()
            self._now = target

    def _expire(self, completing=None):
        # A silent client cannot keep ownership past the whole-job deadline.
        for job in self._leases.current():
            if job is not completing and self._now >= job.deadline:
                self._retire(
                    job, "quarantined" if job in self._acquired else "cancelled"
                )

    def replace_group(self, domain, state):
        with self._lock:
            self._registry = self._registry.replace_group(domain, state, self._now)

    def observe(self, key, intent):
        with self._lock:
            return intent.mode is Mode.OBSERVE and self._registry.permits(
                key, intent, self._now
            )

    def reserve(self, request, key, intent, *, fault=None):
        with self._lock:
            if fault is not None and fault not in FAULTS:
                raise ValueError("Unknown fault")
            if (
                self._closed
                or intent.mode is not Mode.RECEIVE
                or intent.allow_wake
                or fault in ("plan", "reserve")
                or not self._registry.permits(key, intent, self._now)
            ):
                return None
            return self._leases.reserve(
                request,
                key,
                self._registry,
                intent,
                self._now,
                fault,
            )

    def _call(self, lease, operation):
        # A fault here models a lost acknowledgement after dispatch.
        if (
            not self._leases.owns(lease)
            or self._registry.lookup(lease.key) is None
            or self._now >= lease.deadline
        ):
            return False
        self._now += 1
        self._expire(completing=lease)
        self._trace.append((self._now, lease.request, operation))
        return lease.fault != operation

    def _retire(self, lease, result):
        self._acquired.discard(lease)
        self._leases.retire(lease, self._now, uncertain=result == "quarantined")
        return result

    def _cleanup(self, lease, result):
        if lease in self._acquired:
            if not self._call(lease, "release") or not self._call(lease, "verify"):
                return self._retire(lease, "quarantined")
        return self._retire(lease, result)

    def _ordered(self, jobs):
        return sorted(jobs, key=lambda job: (job.deadline, job.request))

    def _cleanup_fits(self, jobs, after):
        # The single fake dispatcher must serialize release and verification.
        return all(
            after + 2 * slot <= job.deadline
            for slot, job in enumerate(self._ordered(jobs), start=1)
        )

    def _cancel_one(self, lease):
        if lease in self._acquired:
            # Inserting this cleanup first may push an earlier deadline out
            # of reach. Move only the necessary prefix ahead of this lease.
            others = self._ordered(self._acquired - {lease})
            urgent = 0
            for slot, job in enumerate(others, start=1):
                if job.deadline >= lease.deadline:
                    break
                if self._now + 2 + 2 * slot > job.deadline:
                    urgent = slot
            for job in others[:urgent]:
                if self._leases.owns(job):
                    self._cleanup(job, "cancelled")
            if not self._leases.owns(lease):
                return "quarantined"
        return self._cleanup(lease, "cancelled")

    def step(self, lease):
        """Pause after acquisition so another client or clock can intervene."""
        with self._lock:
            if not self._leases.owns(lease):
                return "stale"
            started = lease in self._acquired
            remaining = lease.deadline - self._now
            if (
                self._closed
                or lease.fault == "revalidate"
                or remaining < (3 if started else 4)
                or not self._registry.permits(
                    lease.key, replace(lease.intent, duration_ms=remaining), self._now
                )
            ):
                return self._cancel_one(lease)
            if not started:
                if not self._cleanup_fits(self._acquired | {lease}, self._now + 1):
                    return self._retire(lease, "cancelled")
                if not self._call(lease, "acquire"):
                    return self._retire(lease, "quarantined")
                self._acquired.add(lease)
                return "acquired"
            if not self._cleanup_fits(self._acquired - {lease}, self._now + 3):
                return self._cancel_one(lease)
            received = self._call(lease, "receive")
            return self._cleanup(lease, "verified" if received else "cancelled")

    def finish(self, lease):
        result = self.step(lease)
        if result == "acquired":
            return self.step(lease)
        return result

    def cancel(self, lease, cause):
        with self._lock:
            if not self._leases.owns(lease):
                return "stale"
            if cause == "revoke":
                self._registry = self._registry.revoke(lease.key)
            elif cause == "shutdown":
                self._closed = True
                for job in self._ordered(self._leases.current()):
                    if self._leases.owns(job):
                        self._cleanup(job, "cancelled")
                return (
                    "quarantined"
                    if lease.key.domain in self._leases.quarantined
                    else "cancelled"
                )
            elif cause not in ("disconnect", "crash"):
                raise ValueError("Unknown cancellation")
            return self._cancel_one(lease)
