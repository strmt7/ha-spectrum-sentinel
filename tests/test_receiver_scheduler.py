"""Only virtual time and synthetic receiver offers, never device access."""

import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

from receiver_broker.planner import Intent, Mode, State, WakeEffect, plan
from receiver_broker.registry import Registry
from receiver_broker.scheduler import Scheduler
from tests.test_receiver_broker import KEY, NOW, grant, offer, request


class SchedulingTests(unittest.TestCase):
    def setUp(self):
        self.scheduler = Scheduler()

    def reserve(self, t=0, key=KEY, **kwargs):
        return self.scheduler.reserve(
            (offer(key=key, checked_ms=NOW + t),),
            request(),
            (grant(key=key, expires_ms=NOW + t + 1000),),
            now_ms=NOW + t,
            **kwargs,
        )

    def test_alias_veto_matches_registry_and_planner_before_filtering(self):
        alias = replace(KEY, provider="another-provider", route="inventory")
        cache = offer(key=alias, kind="inventory", mode=Mode.OBSERVE)
        unsafe = [replace(cache, state=s) for s in State if s is not State.READY]
        unsafe.extend(
            [
                replace(cache, checked_ms=NOW + 1),
                replace(cache, checked_ms=NOW - 1000),
                replace(cache, checked_ms=NOW, valid_for_ms=499),
            ]
        )
        for bad in unsafe:
            for rows in ((offer(), bad), (bad, offer())):
                with self.subTest(rows=rows):
                    grants = (grant(),)
                    decision = plan(rows, request(), grants, now_ms=NOW)
                    self.assertIsNone(decision.choice)
                    self.assertEqual(
                        {r.key: r.reason for r in decision.rejected}[KEY],
                        "alias_not_ready",
                    )
                    self.assertFalse(
                        Registry(rows, grants).permits(KEY, request(), NOW)
                    )
                    self.assertIsNone(
                        self.scheduler.reserve(rows, request(), grants, now_ms=NOW)
                    )
        # Denials spent no budget. Evidence through the exact deadline is sufficient.
        ready = replace(cache, checked_ms=NOW, valid_for_ms=500)
        self.assertIsNotNone(
            self.scheduler.reserve((offer(), ready), request(), (grant(),), now_ms=NOW)
        )

    def test_alias_checks_do_not_block_cached_observation_or_independent_group(self):
        cache = offer(
            key=replace(KEY, route="cached"), mode=Mode.OBSERVE, kind="inventory"
        )
        rows = (offer(state=State.HARD_BLOCKED), cache)
        intent = Intent(Mode.OBSERVE, "inventory", 100)
        self.assertEqual(plan(rows, intent, now_ms=NOW).choice.key, cache.key)
        self.assertTrue(Registry(rows, ()).permits(cache.key, intent, NOW))
        other = replace(KEY, provider="separate", domain="independent")
        rows = (offer(), replace(cache, state=State.OFFLINE), offer(key=other))
        grants = (grant(), grant(key=other))
        self.assertEqual(plan(rows, request(), grants, now_ms=NOW).choice.key, other)
        self.assertIsNone(
            self.scheduler.reserve(
                rows, request(), grants, now_ms=NOW, required_key=KEY
            )
        )
        self.assertEqual(
            self.scheduler.reserve(rows, request(), grants, now_ms=NOW).choice.key,
            other,
        )

    def test_window_and_wake_policy_at_the_scheduler_boundary(self):
        short = offer(checked_ms=NOW, valid_for_ms=499)
        self.assertEqual(
            plan((short,), request(), (grant(),), now_ms=NOW).rejected[0].reason,
            "offer_window",
        )
        waking = request(allow_wake=True)
        self.assertIsNone(
            self.scheduler.reserve((offer(),), waking, (grant(),), now_ms=NOW)
        )
        alias = offer(
            key=replace(KEY, route="sleeping"),
            state=State.SUSPENDED,
            wake=WakeEffect.RX_SAFE,
        )
        rows = (offer(), alias)
        grants = (grant(), grant(key=alias.key))
        self.assertIsNone(plan(rows, waking, grants, now_ms=NOW).choice)
        scan = request(mode=Mode.ACTIVE_SCAN, simultaneous=False)
        self.assertIsNone(
            plan(
                (offer(mode=Mode.ACTIVE_SCAN), alias),
                scan,
                (grant(mode=Mode.ACTIVE_SCAN),),
                now_ms=NOW,
            ).choice
        )

    def test_full_snapshot_competing_reservations_cannot_bypass_late_veto(self):
        keys = tuple(
            replace(KEY, route=f"route-{i}", domain=f"group-{i % 8}")
            for i in range(128)
        )
        rows = tuple(offer(key=key) for key in keys)
        rows = (*rows[:-1], replace(rows[-1], state=State.HARD_BLOCKED))
        grants = tuple(grant(key=key) for key in keys)

        def reserve(key):
            return self.scheduler.reserve(
                rows, request(), grants, now_ms=NOW, required_key=key
            )

        with ThreadPoolExecutor(max_workers=8) as pool:
            jobs = list(pool.map(reserve, keys))
        winners = [job.choice.key for job in jobs if job]
        self.assertEqual(len(winners), 7)
        self.assertEqual(
            {key.domain for key in winners}, {f"group-{i}" for i in range(7)}
        )
        for requested, job in zip(keys, jobs, strict=True):
            if job:
                self.assertEqual(job.choice.key, requested)
                self.assertTrue(
                    self.scheduler.finish(job, now_ms=NOW + 500, verified=True)
                )

    def test_domain_contention_budget_and_cooldown(self):
        alias = replace(KEY, route="alias")
        self.assertIsNone(self.reserve(busy_domains=frozenset({KEY.domain})))
        first = self.reserve()
        self.assertIsNotNone(first)
        self.assertIsNone(self.reserve(1, alias))
        self.assertTrue(self.scheduler.finish(first, now_ms=NOW + 200, verified=True))
        self.assertIsNone(self.reserve(5199, alias))
        second = self.reserve(5200, alias)
        self.assertIsNotNone(second)
        self.assertFalse(self.scheduler.finish(first, now_ms=NOW + 5201, verified=True))
        self.assertIsNone(self.reserve(5202))
        self.assertTrue(self.scheduler.finish(second, now_ms=NOW + 5400, verified=True))
        self.assertIsNone(self.reserve(12000))
        self.assertIsNotNone(self.reserve(60500))

    def test_timeout_and_uncertain_release_quarantine_aliases(self):
        for fault in ("overrun", "lost", "unverified"):
            with self.subTest(fault=fault):
                self.scheduler = Scheduler()
                ticket = self.reserve()
                if fault != "lost":
                    self.assertFalse(
                        self.scheduler.finish(
                            ticket,
                            now_ms=NOW + (501 if fault == "overrun" else 10),
                            verified=fault != "unverified",
                        )
                    )
                self.assertIsNone(self.reserve(80000, replace(KEY, revision=8)))
                self.assertIn(KEY.domain, self.scheduler.quarantined)

    def test_no_permission_escalation_or_clock_reversal(self):
        for change in (
            {"state": State.HARD_BLOCKED},
            {"state": State.SUSPENDED},
            {"valid_for_ms": 100},
        ):
            self.assertIsNone(
                self.scheduler.reserve(
                    (offer(**change),), request(), (grant(),), now_ms=NOW
                )
            )
        self.assertIsNone(self.scheduler.reserve((offer(),), request(), (), now_ms=NOW))
        self.assertIsNone(
            self.scheduler.reserve(
                (offer(mode=Mode.ACTIVE_SCAN),),
                request(mode=Mode.ACTIVE_SCAN, simultaneous=False),
                (grant(mode=Mode.ACTIVE_SCAN),),
                now_ms=NOW,
            )
        )
        with self.assertRaises(ValueError):
            self.reserve(-1)
