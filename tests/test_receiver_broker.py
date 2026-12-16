"""Executable invariants for the proposed receiver control plane."""

import unittest
from dataclasses import replace

from receiver_broker.planner import (
    Band,
    Grant,
    Intent,
    Mode,
    Offer,
    RouteKey,
    State,
    WakeEffect,
    plan,
)

BAND = Band(2_437_000_000, 2_438_000_000)
KEY = RouteKey("example-provider", "receive-1", "receiver-group", 7)
NOW = 10_000


def offer(**changes):
    return replace(
        Offer(
            KEY,
            Mode.RECEIVE,
            "live-power",
            State.READY,
            NOW - 20,
            1_000,
            (BAND,),
            BAND.high_hz - BAND.low_hz,
        ),
        **changes,
    )


def request(**changes):
    return replace(Intent(Mode.RECEIVE, "live-power", 500, BAND, True), **changes)


def grant(**changes):
    return replace(
        Grant(KEY, Mode.RECEIVE, "live-power", BAND, 700, NOW + 2_000, True, True),
        **changes,
    )


class ReceiverPolicyTests(unittest.TestCase):
    def decision(self, offers, *, intent=None, grants=None, busy=frozenset(), now=NOW):
        return plan(
            offers,
            intent or request(),
            (grant(),) if grants is None else grants,
            now_ms=now,
            busy_domains=busy,
        )

    def test_unknown_provider_is_supported_by_capabilities_not_brand(self):
        new = RouteKey("new-vendor", "wideband", "new-group", 1)
        got = self.decision((offer(key=new),), grants=(grant(key=new),))
        self.assertEqual(got.choice.key, new)
        self.assertEqual(got.choice.steps, ("receive",))
        self.assertEqual(got.choice.budget_ms, 500)
        self.assertEqual(got.rejected, ())

    def test_sleeping_rx_requires_separate_request_and_grant_plus_verified_wake(self):
        sleeping = offer(state=State.SUSPENDED, wake=WakeEffect.RX_SAFE)
        explicit = request(allow_wake=True)
        single = (sleeping,)
        self.assertEqual(self.decision(single).rejected[0].reason, "wake_not_requested")
        self.assertEqual(
            self.decision(single, intent=explicit, grants=(grant(wake=False),))
            .rejected[0]
            .reason,
            "wake_not_granted",
        )
        self.assertEqual(
            self.decision(
                (replace(sleeping, wake=WakeEffect.UNKNOWN),), intent=explicit
            )
            .rejected[0]
            .reason,
            "wake_not_rx_safe",
        )
        got = self.decision(single, intent=explicit)
        self.assertEqual(got.choice.steps, ("wake", "receive"))
        self.assertEqual(got.choice.key, KEY)

    def test_ready_route_wins_without_wake_even_if_ordered_after_sleeping_route(self):
        ready_key = RouteKey("later-provider", "alternate", "other-group", 1)
        asleep = offer(state=State.SUSPENDED, wake=WakeEffect.RX_SAFE)
        ready = offer(key=ready_key)
        settings = dict(
            intent=request(allow_wake=True), grants=(grant(), grant(key=ready_key))
        )
        for rows in ((asleep, ready), (ready, asleep)):
            got = self.decision(rows, **settings)
            self.assertEqual(got.choice.key, ready_key)
            self.assertEqual(got.choice.steps, ("receive",))

    def test_read_only_observation_does_not_need_control_grant_or_exclusive_domain(
        self,
    ):
        cache = offer(
            mode=Mode.OBSERVE, kind="ble-ads", bands=(), instantaneous_hz=None
        )
        got = self.decision(
            (cache,),
            intent=Intent(Mode.OBSERVE, "ble-ads", 100),
            grants=(),
            busy=frozenset({KEY.domain}),
        )
        self.assertEqual(got.choice.steps, ("observe",))
        self.assertIsNone(got.choice.band)

    def test_no_unrequested_fallback_from_rf_power_to_advertisements_or_surveys(self):
        for kind in ("ble-ads", "swept-power", "recorded-iq", "driver-inventory"):
            with self.subTest(kind=kind):
                got = self.decision((offer(kind=kind),))
                self.assertIsNone(got.choice)
                self.assertEqual(got.rejected[0].reason, "kind_mismatch")

    def test_unrelated_or_expired_approval_never_controls_device(self):
        for bad in (
            grant(key=replace(KEY, revision=6)),
            grant(key=replace(KEY, domain="another-group")),
            grant(kind="swept-power"),
            grant(mode=Mode.ACTIVE_SCAN),
            grant(expires_ms=NOW + 499),
            grant(exclusive=False),
        ):
            with self.subTest(grant=bad):
                self.assertIsNone(self.decision((offer(),), grants=(bad,)).choice)
        self.assertIsNone(self.decision((offer(),), grants=()).choice)

    def test_control_budget_and_frequency_cannot_exceed_the_grant(self):
        upper_half = Band(2_437_500_000, BAND.high_hz)
        for permission in (grant(band=upper_half), grant(max_ms=499)):
            with self.subTest(permission=permission):
                got = self.decision((offer(),), grants=(permission,))
                self.assertIsNone(got.choice)
                self.assertEqual(got.rejected[0].reason, "grant_scope")

    def test_active_scan_needs_its_own_grant_even_when_already_awake(self):
        scan = offer(
            mode=Mode.ACTIVE_SCAN, kind="wifi-observations", instantaneous_hz=None
        )
        action = Intent(Mode.ACTIVE_SCAN, "wifi-observations", 500, BAND)
        self.assertIsNone(self.decision((scan,), intent=action).choice)
        chosen = self.decision(
            (scan,),
            intent=action,
            grants=(grant(mode=Mode.ACTIVE_SCAN, kind="wifi-observations"),),
        )
        self.assertEqual(chosen.choice.steps, ("active_scan",))

    def test_driver_unknown_off_and_rf_blocks_do_not_trigger_wake(self):
        for state in (
            State.UNKNOWN,
            State.OFF,
            State.OFFLINE,
            State.SOFT_BLOCKED,
            State.HARD_BLOCKED,
        ):
            with self.subTest(state=state):
                got = self.decision(
                    (offer(state=state, wake=WakeEffect.RX_SAFE),),
                    intent=request(allow_wake=True),
                )
                self.assertIsNone(got.choice)
                self.assertEqual(got.rejected[0].reason, state.value)

    def test_resource_aliases_share_busy_domain_and_dont_get_second_lease(self):
        alias = RouteKey(
            "different-provider", "different-route", KEY.domain, KEY.revision
        )
        got = self.decision(
            (offer(), offer(key=alias)),
            grants=(grant(), grant(key=alias)),
            busy=frozenset({KEY.domain}),
        )
        self.assertIsNone(got.choice)
        self.assertEqual({item.reason for item in got.rejected}, {"resource_busy"})

    def test_tuning_ranges_or_nominal_sample_rate_do_not_prove_contiguous_coverage(
        self,
    ):
        left = Band(BAND.low_hz, BAND.low_hz + 10)
        right = Band(BAND.high_hz - 10, BAND.high_hz)
        self.assertEqual(
            self.decision((offer(bands=(left, right)),)).rejected[0].reason,
            "band_unproven",
        )
        self.assertEqual(
            self.decision((offer(instantaneous_hz=None),)).rejected[0].reason,
            "span_unproven",
        )
        self.assertEqual(
            self.decision((offer(instantaneous_hz=50),)).rejected[0].reason,
            "span_unproven",
        )

    def test_stale_or_future_proof_is_ineligible(self):
        for bad in (
            offer(checked_ms=NOW + 1),
            offer(checked_ms=NOW - 1_000, valid_for_ms=1_000),
        ):
            with self.subTest(offer=bad):
                got = self.decision((bad,))
                self.assertIsNone(got.choice)
                self.assertEqual(got.rejected[0].reason, "offer_not_current")

    def test_limit_duplicate_route_and_conflicting_grants_fail_closed(self):
        with self.assertRaises(ValueError):
            self.decision((offer(), offer(key=replace(KEY, revision=8))))
        with self.assertRaises(ValueError):
            self.decision((offer(),), grants=(grant(), grant(wake=False)))
        with self.assertRaises(ValueError):
            self.decision((offer(),) * 129)

    def test_invalid_control_band_duration_and_identifiers_are_not_coerced(self):
        for make in (
            lambda: request(band=None),
            lambda: request(duration_ms=True),
            lambda: RouteKey("<radio>", "path", "domain", 1),
            lambda: Band(100, 100),
            lambda: Intent(Mode.OBSERVE, "ble-ads", 10, allow_wake=True),
        ):
            with self.subTest(make=make), self.assertRaises(ValueError):
                make()

    def test_route_revision_cannot_have_two_approved_conflict_domains(self):
        actual = grant()
        other = grant(key=replace(KEY, domain="other-domain"))
        self.assertIsNotNone(self.decision((offer(),), grants=(actual,)).choice)
        self.assertIsNone(self.decision((offer(),), grants=(other,)).choice)
        for pair in ((actual, other), (other, actual)):
            with self.subTest(pair=pair), self.assertRaises(ValueError):
                self.decision((offer(),), grants=pair)
