"""Only virtual time and synthetic receiver offers, never device access."""

import unittest
from dataclasses import replace

from receiver_broker.planner import Mode, State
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
