"""Process-local fencing for a single serialized simulator."""

from dataclasses import dataclass

from .planner import MAX_CLOCK_MS, Intent, RouteKey, _integer


@dataclass(frozen=True, slots=True, eq=False)
class Lease:
    request: int
    key: RouteKey
    intent: Intent
    deadline: int
    fault: str | None


class Leases:
    """The simulation lock protects all access. Uncertain ownership survives expiry."""

    def __init__(self):
        self._active: dict[str, Lease] = {}
        self.quarantined: set[str] = set()
        self._watermark = 0

    def reserve(self, request, key, intent, now, fault):
        _integer(request, 1, MAX_CLOCK_MS, "request sequence")
        if request <= self._watermark:
            return None
        self._watermark = request
        domain = key.domain
        if domain in self.quarantined or domain in self._active:
            return None
        deadline = now + intent.duration_ms
        _integer(deadline, 1, MAX_CLOCK_MS, "deadline")
        lease = Lease(request, key, intent, deadline, fault)
        self._active[domain] = lease
        return lease

    def owns(self, lease):
        return type(lease) is Lease and self._active.get(lease.key.domain) is lease

    def retire(self, lease, *, uncertain=False):
        if not self.owns(lease):
            raise ValueError("Stale lease")
        domain = lease.key.domain
        if uncertain:
            self.quarantined.add(domain)
        del self._active[domain]

    def current(self):
        return tuple(self._active.values())
