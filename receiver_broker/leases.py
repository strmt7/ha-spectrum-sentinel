"""Process-local fencing for a single serialized simulator."""

from dataclasses import dataclass

from .planner import MAX_CLOCK_MS, Intent, _integer
from .scheduler import Reservation, Scheduler


@dataclass(frozen=True, slots=True, eq=False)
class Lease:
    request: int
    ticket: Reservation
    intent: Intent
    fault: str | None

    @property
    def key(self):
        return self.ticket.choice.key

    @property
    def deadline(self):
        return self.ticket.deadline_ms


class Leases:
    """The simulation lock protects all access. Uncertain ownership survives expiry."""

    def __init__(self):
        self._active: dict[str, Lease] = {}
        self._scheduler = Scheduler()
        self._watermark = 0

    @property
    def quarantined(self):
        return self._scheduler.quarantined

    def reserve(self, request, row, grants, intent, now, fault):
        _integer(request, 1, MAX_CLOCK_MS, "request sequence")
        if request <= self._watermark:
            return None
        self._watermark = request
        domain = row.key.domain
        ticket = self._scheduler.reserve((row,), intent, grants, now_ms=now)
        if ticket is None:
            return None
        lease = Lease(request, ticket, intent, fault)
        self._active[domain] = lease
        return lease

    def owns(self, lease):
        return type(lease) is Lease and self._active.get(lease.key.domain) is lease

    def retire(self, lease, now, *, uncertain=False):
        if not self.owns(lease):
            raise ValueError("Stale lease")
        domain = lease.key.domain
        self._scheduler.finish(lease.ticket, now_ms=now, verified=not uncertain)
        del self._active[domain]

    def current(self):
        return tuple(self._active.values())
