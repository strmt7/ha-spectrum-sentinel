"""Select a capability path; never reserve, start, wake, or scan a device."""

import re
from collections import Counter
from dataclasses import dataclass
from enum import StrEnum

MAX_PATHS = 128
MAX_BANDS = 16
MAX_HZ = 10**12
MAX_CLOCK_MS = 2**53 - 1
MAX_JOB_MS = 60_000
MAX_PROOF_MS = 120_000
IDENTIFIER = re.compile(r"[a-z][a-z0-9_.-]{0,47}\Z")


class Mode(StrEnum):
    OBSERVE = "observe"
    RECEIVE = "receive"
    ACTIVE_SCAN = "active_scan"


class State(StrEnum):
    READY = "ready"
    SUSPENDED = "suspended"
    OFF = "off"
    OFFLINE = "offline"
    UNKNOWN = "unknown"
    HARD_BLOCKED = "hard_blocked"
    SOFT_BLOCKED = "soft_blocked"


class WakeEffect(StrEnum):
    UNKNOWN = "unknown"
    UNSUPPORTED = "unsupported"
    RX_SAFE = "rx_safe"
    MAY_TRANSMIT = "may_transmit"


def _integer(value, low, high, label):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"Invalid {label}")


def _identifier(value):
    if (
        type(value) is not str
        or not 1 <= len(value) <= 48
        or not IDENTIFIER.fullmatch(value)
    ):
        raise ValueError("Invalid opaque identifier")


def _boolean(value):
    if type(value) is not bool:
        raise ValueError("Expected an explicit boolean")


def _batch(value, item_type, limit):
    if (
        type(value) is not tuple
        or len(value) > limit
        or any(type(row) is not item_type for row in value)
    ):
        raise ValueError("Invalid or oversized record batch")


@dataclass(frozen=True, slots=True)
class Band:
    """Half-open range in integer Hz; no implicit coverage between ranges."""

    low_hz: int
    high_hz: int

    def __post_init__(self):
        _integer(self.low_hz, 1, MAX_HZ, "lower frequency")
        _integer(self.high_hz, self.low_hz + 1, MAX_HZ, "upper frequency")

    def covers(self, requested: "Band") -> bool:
        return self.low_hz <= requested.low_hz and self.high_hz >= requested.high_hz


@dataclass(frozen=True, slots=True, order=True)
class RouteKey:
    provider: str
    route: str
    domain: str
    revision: int

    def __post_init__(self):
        for val in (self.provider, self.route, self.domain):
            _identifier(val)
        _integer(self.revision, 1, MAX_CLOCK_MS, "route revision")


@dataclass(frozen=True, slots=True)
class Offer:
    """A locally normalized observation or acquisition path, not evidence."""

    key: RouteKey
    mode: Mode
    kind: str
    state: State
    checked_ms: int
    valid_for_ms: int
    bands: tuple[Band, ...] = ()
    instantaneous_hz: int | None = None
    wake: WakeEffect = WakeEffect.UNKNOWN

    def __post_init__(self):
        if (
            type(self.key) is not RouteKey
            or type(self.mode) is not Mode
            or type(self.state) is not State
            or type(self.wake) is not WakeEffect
        ):
            raise ValueError("Invalid capability types")
        _identifier(self.kind)
        _integer(self.checked_ms, 0, MAX_CLOCK_MS, "check time")
        _integer(self.valid_for_ms, 1, MAX_PROOF_MS, "proof lifetime")
        _batch(self.bands, Band, MAX_BANDS)
        if self.instantaneous_hz is not None:
            _integer(self.instantaneous_hz, 1, MAX_HZ, "instantaneous span")


@dataclass(frozen=True, slots=True)
class Intent:
    mode: Mode
    kind: str
    duration_ms: int
    band: Band | None = None
    simultaneous: bool = False
    allow_wake: bool = False

    def __post_init__(self):
        if type(self.mode) is not Mode or (
            self.band is not None and type(self.band) is not Band
        ):
            raise ValueError("Invalid intent mode or band")
        _identifier(self.kind)
        _integer(self.duration_ms, 1, MAX_JOB_MS, "job duration")
        _boolean(self.simultaneous)
        _boolean(self.allow_wake)
        if self.band is None and (self.mode is not Mode.OBSERVE or self.simultaneous):
            raise ValueError("This request requires an explicit band")
        if self.allow_wake and self.mode is Mode.OBSERVE:
            raise ValueError("Observation may not wake a receiver")
        if self.simultaneous and self.mode is Mode.ACTIVE_SCAN:
            raise ValueError("A discovery scan does not promise simultaneous capture")


@dataclass(frozen=True, slots=True)
class Grant:
    """A trusted local policy input, never accepted from a telemetry producer."""

    key: RouteKey
    mode: Mode
    kind: str
    band: Band
    max_ms: int
    expires_ms: int
    exclusive: bool
    wake: bool = False

    def __post_init__(self):
        if (
            type(self.key) is not RouteKey
            or type(self.band) is not Band
            or type(self.mode) is not Mode
            or self.mode is Mode.OBSERVE
        ):
            raise ValueError("Invalid control grant scope")
        _identifier(self.kind)
        _integer(self.max_ms, 1, MAX_JOB_MS, "grant budget")
        _integer(self.expires_ms, 1, MAX_CLOCK_MS, "grant expiry")
        _boolean(self.exclusive)
        _boolean(self.wake)


@dataclass(frozen=True, slots=True)
class Choice:
    key: RouteKey
    kind: str
    band: Band | None
    budget_ms: int
    steps: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Rejection:
    key: RouteKey
    reason: str


@dataclass(frozen=True, slots=True)
class Decision:
    choice: Choice | None
    rejected: tuple[Rejection, ...]


def _reason(offer, intent, grant, now, busy):
    if offer.kind != intent.kind:
        return "kind_mismatch"
    if offer.mode is not intent.mode:
        return "mode_mismatch"
    if not offer.checked_ms <= now < offer.checked_ms + offer.valid_for_ms:
        return "offer_not_current"
    if offer.state is not State.READY and (
        offer.state is not State.SUSPENDED or intent.mode is Mode.OBSERVE
    ):
        return offer.state.value
    band = intent.band
    if band is not None and not any(
        supported.covers(band) for supported in offer.bands
    ):
        return "band_unproven"
    if (
        intent.simultaneous
        and band is not None
        and (
            offer.instantaneous_hz is None
            or offer.instantaneous_hz < band.high_hz - band.low_hz
        )
    ):
        return "span_unproven"
    if intent.mode is Mode.OBSERVE:
        return None
    if grant is None or grant.mode is not intent.mode or grant.kind != intent.kind:
        return "no_matching_grant"
    if not grant.exclusive:
        return "not_dedicated"
    if offer.key.domain in busy:
        return "resource_busy"
    if band is None or not grant.band.covers(band) or intent.duration_ms > grant.max_ms:
        return "grant_scope"
    if now + intent.duration_ms > grant.expires_ms:
        return "grant_window"
    if offer.state is State.SUSPENDED:
        if not intent.allow_wake:
            return "wake_not_requested"
        if not grant.wake:
            return "wake_not_granted"
        if offer.wake is not WakeEffect.RX_SAFE:
            return "wake_not_rx_safe"
    return None


def candidates(
    offers: tuple[Offer, ...],
    intent: Intent,
    grants: tuple[Grant, ...] = (),
    *,
    now_ms: int,
    busy_domains: frozenset[str] = frozenset(),
) -> tuple[tuple[Choice, ...], tuple[Rejection, ...]]:
    """Check the whole snapshot before selecting or scheduling any route."""
    if (
        type(intent) is not Intent
        or type(busy_domains) is not frozenset
        or len(busy_domains) > MAX_PATHS
    ):
        raise ValueError("Invalid intent or domain state")
    _batch(offers, Offer, MAX_PATHS)
    _batch(grants, Grant, MAX_PATHS)
    _integer(now_ms, 0, MAX_CLOCK_MS, "broker time")
    for domain in busy_domains:
        _identifier(domain)
    if len({(row.key.provider, row.key.route) for row in offers}) != len(offers):
        raise ValueError("Multiple offers for the same route")
    revisions = {(g.key.provider, g.key.route, g.key.revision) for g in grants}
    if len(revisions) != len(grants):
        raise ValueError("Multiple grants for the same route revision")
    by_key = {grant.key: grant for grant in grants}

    # Different kinds or providers can describe the same physical receiver.
    # Inspect even routes without a grant before discarding ineligible offers.
    end = now_ms + intent.duration_ms
    counts = Counter(row.key.domain for row in offers)
    uncertain = {
        row.key.domain
        for row in offers
        if row.state is not State.READY
        or row.checked_ms > now_ms
        or row.checked_ms + row.valid_for_ms < end
    }
    eligible = []
    rejected = []
    for row in sorted(offers, key=lambda item: item.key):
        reason = _reason(row, intent, by_key.get(row.key), now_ms, busy_domains)
        if reason is None and intent.mode is not Mode.OBSERVE:
            if row.checked_ms + row.valid_for_ms < end:
                reason = "offer_window"
            elif counts[row.key.domain] > 1 and row.key.domain in uncertain:
                reason = "alias_not_ready"
        if reason is not None:
            rejected.append(Rejection(row.key, reason))
            continue
        steps = (intent.mode.value,)
        if row.state is State.SUSPENDED:
            steps = ("wake", *steps)
        eligible.append(
            Choice(row.key, intent.kind, intent.band, intent.duration_ms, steps)
        )
    # Stable route order within each priority. Only a sole route can propose wake.
    eligible.sort(key=lambda choice: choice.steps[0] == "wake")
    return tuple(eligible), tuple(rejected)


def plan(
    offers: tuple[Offer, ...],
    intent: Intent,
    grants: tuple[Grant, ...] = (),
    *,
    now_ms: int,
    busy_domains: frozenset[str] = frozenset(),
) -> Decision:
    """Advisory selection for this sample only; never an execution token."""
    choices, rejected = candidates(
        offers, intent, grants, now_ms=now_ms, busy_domains=busy_domains
    )
    return Decision(choices[0] if choices else None, rejected)
