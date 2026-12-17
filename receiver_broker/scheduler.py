"""Bounded virtual-time scheduling rehearsal. No driver or device authority."""

from dataclasses import dataclass, field
from threading import Lock

from .planner import MAX_CLOCK_MS, MAX_PATHS, Choice, Mode, State, plan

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

    def reserve(self, offers, intent, grants, *, now_ms, busy_domains=frozenset()):
        with self._lock:
            self._advance(now_ms)
            # Validate the full input before filtering. Never hide duplicate routes.
            decision = plan(
                offers, intent, grants, now_ms=now_ms, busy_domains=busy_domains
            )
            if intent.mode is not Mode.RECEIVE or decision.choice is None:
                return None
            end = now_ms + intent.duration_ms
            if end > MAX_CLOCK_MS or intent.duration_ms > BUDGET_MS:
                return None
            eligible = []
            for row in offers:
                domain = self._domains.get(row.key.domain)
                if (
                    row.state is not State.READY
                    or row.checked_ms + row.valid_for_ms < end
                ):
                    continue
                if domain is None and len(self._domains) >= MAX_PATHS:
                    continue
                if domain and not domain.permits(now_ms, intent.duration_ms):
                    continue
                eligible.append(row)
            choice = plan(
                tuple(eligible),
                intent,
                grants,
                now_ms=now_ms,
                busy_domains=busy_domains,
            ).choice
            if choice is None:
                return None
            ticket = Reservation(choice, end)
            state = self._domains.setdefault(choice.key.domain, _Domain())
            state.active = ticket
            state.history.append(ticket)
            return ticket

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
