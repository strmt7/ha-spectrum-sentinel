"""Immutable host-local snapshots for the offline broker simulation."""

from dataclasses import dataclass, replace

from .planner import Grant, Intent, Mode, Offer, RouteKey, State, candidates, plan


@dataclass(frozen=True, slots=True)
class Registry:
    offers: tuple[Offer, ...]
    grants: tuple[Grant, ...]

    def __post_init__(self):
        # Apply the same type, size and route uniqueness checks as the CLI.
        plan(self.offers, Intent(Mode.OBSERVE, "inventory", 1), self.grants, now_ms=0)

    def lookup(self, key: RouteKey):
        return next((row for row in self.offers if row.key == key), None)

    def permits(self, key, intent, now_ms):
        row = self.lookup(key)
        if row is None or row.state is not State.READY:
            return False
        if (
            intent.allow_wake
            or now_ms + intent.duration_ms > row.checked_ms + row.valid_for_ms
        ):
            return False
        choices, _ = candidates(self.offers, intent, self.grants, now_ms=now_ms)
        return any(choice.key == key for choice in choices)

    def replace_group(self, domain, state, now_ms):
        """Fence every alias and invalidate old consent even on quick replug."""
        if not any(row.key.domain == domain for row in self.offers):
            raise ValueError("Unknown group")
        return Registry(
            tuple(
                replace(
                    row,
                    key=replace(row.key, revision=row.key.revision + 1),
                    state=state,
                    checked_ms=now_ms,
                )
                if row.key.domain == domain
                else row
                for row in self.offers
            ),
            tuple(g for g in self.grants if g.key.domain != domain),
        )

    def revoke(self, key):
        return replace(self, grants=tuple(g for g in self.grants if g.key != key))
