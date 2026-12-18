"""Bounded virtual-time scheduling rehearsal. No driver or device authority."""

from dataclasses import dataclass, field
from threading import Lock

from .planner import MAX_CLOCK_MS, MAX_PATHS, Choice, Mode, candidates

# Conservative simulation assumptions, not hardware operating limits.
WINDOW_MS = 60_000
BUDGET_MS = 1_000
COOLDOWN_MS = 5_000


@dataclass(frozen=True, slots=True, eq=False)
class Reservation:
    choice: Choice
    deadline_ms: int


@dataclass(slots=True)
class _Domain:
    active: Reservation | None = None
    available_ms: int = 0
    history: list[Reservation] = field(default_factory=list)
    fault: bool = False

    def advance(self, now):
        if self.active and now > self.active.deadline_ms:
            self.fault = True
            self.active = None
        # Charge the entire reservation until even its last millisecond ages out.
        self.history[:] = [r for r in self.history if r.deadline_ms + WINDOW_MS > now]

    def permits(self, now, duration):
        return (
            not self.fault
            and self.active is None
            and self.available_ms <= now
            and duration + sum(r.choice.budget_ms for r in self.history) <= BUDGET_MS
        )


class Scheduler:
    """One instance per simulation. A reservation is never an execution token."""

    def __init__(self):
        self._domains = {}
        self._lock = Lock()
        self._now = 0

    @property
    def quarantined(self):
        with self._lock:
            return frozenset(key for key, d in self._domains.items() if d.fault)

    def _advance(self, now):
        if type(now) is not int or not self._now <= now <= MAX_CLOCK_MS:
            raise ValueError("Invalid or reversed simulation clock")
        self._now = now
        for state in self._domains.values():
            state.advance(now)
        self._domains = {k: v for k, v in self._domains.items() if v.history or v.fault}

    def reserve(
        self,
        offers,
        intent,
        grants,
        *,
        now_ms,
        busy_domains=frozenset(),
        required_key=None,
    ):
        with self._lock:
            self._advance(now_ms)
            # Validate the full input before filtering. Never hide duplicate routes.
            choices, _ = candidates(
                offers, intent, grants, now_ms=now_ms, busy_domains=busy_domains
            )
            if intent.mode is not Mode.RECEIVE or intent.allow_wake:
                return None
            end = now_ms + intent.duration_ms
            if end > MAX_CLOCK_MS or intent.duration_ms > BUDGET_MS:
                return None
            for choice in choices:
                if required_key is not None and choice.key != required_key:
                    continue
                domain = self._domains.get(choice.key.domain)
                if domain is None and len(self._domains) >= MAX_PATHS:
                    continue
                if domain and not domain.permits(now_ms, intent.duration_ms):
                    continue
                ticket = Reservation(choice, end)
                state = self._domains.setdefault(choice.key.domain, _Domain())
                state.active = ticket
                state.history.append(ticket)
                return ticket
            return None

    def finish(self, ticket, *, now_ms, verified):
        with self._lock:
            self._advance(now_ms)
            state = self._domains.get(ticket.choice.key.domain)
            if state is None or state.active is not ticket:
                return False
            state.active = None
            if verified is not True:
                state.fault = True
                return False
            state.available_ms = now_ms + COOLDOWN_MS
            return True
