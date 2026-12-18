"""Interleave simulated clients without loading a receiver or a driver."""

import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from itertools import permutations

from receiver_broker.planner import Band, Grant, Intent, Mode, Offer, RouteKey, State
from receiver_broker.registry import Registry
from receiver_broker.session import Simulation

BAND = Band(100_000_000, 101_000_000)
KEY = RouteKey("virtual", "first", "shared", 1)
ALIAS = replace(KEY, route="second")
INTENT = Intent(Mode.RECEIVE, "power", 10, BAND)


def offer(key=KEY, state=State.READY):
    return Offer(key, Mode.RECEIVE, "power", state, 0, 120_000, (BAND,))


def grant(key=KEY):
    return Grant(key, Mode.RECEIVE, "power", BAND, 1000, 120_000, True)


def simulation():
    return Simulation(Registry((offer(), offer(ALIAS)), (grant(), grant(ALIAS))))


def independent_jobs(deadlines):
    keys = tuple(
        replace(KEY, domain=f"group{i}", route=f"radio{i}")
        for i in range(len(deadlines))
    )
    sim = Simulation(Registry(tuple(map(offer, keys)), tuple(map(grant, keys))))
    jobs = [
        sim.reserve(i + 1, keys[i], replace(INTENT, duration_ms=t))
        for i, t in enumerate(deadlines)
    ]
    return sim, jobs


class LeaseTests(unittest.TestCase):
    def test_shutdown_preserves_shared_cleanup_deadlines(self):
        for deadlines in [
            *permutations((5, 7, 9)),
            (9, 9, 9),
            tuple(range(130, 385, 2)),
        ]:
            for caller in range(min(3, len(deadlines))):
                with self.subTest(deadlines=deadlines, caller=caller):
                    sim, jobs = independent_jobs(deadlines)
                    # The five-tick job needs four ticks left at acquisition.
                    for job in sorted(jobs, key=lambda job: job.deadline != 5):
                        self.assertEqual(sim.step(job), "acquired")
                    self.assertEqual(sim.cancel(jobs[caller], "shutdown"), "cancelled")
                    self.assertFalse(sim.quarantined)
                    expected = sorted(jobs, key=lambda job: (job.deadline, job.request))
                    self.assertEqual(
                        sim.timeline[len(jobs) :],
                        tuple(
                            (len(jobs) + 2 * i + offset, job.request, operation)
                            for i, job in enumerate(expected)
                            for offset, operation in enumerate(("release", "verify"), 1)
                        ),
                    )
                    for tick, request, _ in sim.timeline:
                        self.assertLessEqual(tick, deadlines[request - 1])

    def test_overload_refuses_second_acquisition(self):
        sim, (first, second) = independent_jobs((5, 5))
        self.assertEqual(sim.step(first), "acquired")
        self.assertEqual(sim.step(second), "cancelled")
        self.assertEqual(sim.finish(first), "verified")
        self.assertEqual(sim.calls, ["acquire", "receive", "release", "verify"])
        self.assertFalse(sim.quarantined)

    def test_optional_receive_yields_to_shared_cleanup(self):
        sim, (first, second) = independent_jobs((4, 6))
        self.assertEqual(sim.step(first), "acquired")
        self.assertEqual(sim.step(second), "acquired")
        self.assertEqual(sim.finish(second), "cancelled")
        self.assertEqual(sim.finish(first), "stale")
        self.assertEqual(
            sim.timeline[2:],
            ((3, 1, "release"), (4, 1, "verify"), (5, 2, "release"), (6, 2, "verify")),
        )
        self.assertFalse(sim.quarantined)

    def test_one_tick_short_for_receive_preserves_other_owner(self):
        sim, (first, second) = independent_jobs((6, 9))
        self.assertEqual(sim.step(first), "acquired")
        self.assertEqual(sim.step(second), "acquired")
        self.assertEqual(sim.finish(second), "cancelled")
        self.assertEqual(sim.cancel(first, "disconnect"), "cancelled")
        self.assertNotIn("receive", sim.calls)
        self.assertFalse(sim.quarantined)

    def test_disconnect_preserves_unrelated_slack(self):
        sim, jobs = independent_jobs((5, 15, 20))
        for job in jobs:
            self.assertEqual(sim.step(job), "acquired")
        self.assertEqual(sim.cancel(jobs[2], "disconnect"), "cancelled")
        self.assertEqual(sim.finish(jobs[0]), "stale")
        self.assertEqual(sim.finish(jobs[1]), "verified")
        self.assertFalse(sim.quarantined)

    def test_requested_alias_survives_whole_snapshot_reservation(self):
        sim = simulation()
        job = sim.reserve(1, ALIAS, INTENT)
        self.assertEqual(job.key, ALIAS)
        self.assertEqual(sim.finish(job), "verified")
        self.assertIsNone(sim.reserve(2, KEY, INTENT))
        self.assertEqual(sim.calls, ["acquire", "receive", "release", "verify"])

    def test_atomic_alias_reservation_and_stale_completion(self):
        sim = simulation()
        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs = list(
                pool.map(
                    lambda n, key: sim.reserve(n, key, INTENT), (1, 2), (KEY, ALIAS)
                )
            )
        self.assertEqual(jobs.count(None), 1)
        job = next(j for j in jobs if j)
        self.assertIsNone(sim.reserve(2, ALIAS, INTENT))
        self.assertEqual(sim.finish(job), "verified")
        self.assertIsNone(sim.reserve(1, KEY, INTENT))
        sim.advance(5000)
        other = sim.reserve(3, ALIAS, INTENT)
        self.assertIsNotNone(other)
        self.assertEqual(sim.finish(job), "stale")
        self.assertIsNone(sim.reserve(4, KEY, INTENT))
        self.assertEqual(sim.finish(other), "verified")
        self.assertEqual(sim.calls, ["acquire", "receive", "release", "verify"] * 2)

    def test_unknown_blocked_ambiguous_stale_and_ungranted(self):
        with self.assertRaises(ValueError):
            Registry((offer(), offer(replace(KEY, domain="other"))), ())
        for state in State:
            if state is State.READY:
                continue
            sim = Simulation(Registry((offer(state=state),), (grant(),)))
            self.assertIsNone(sim.reserve(1, KEY, INTENT))
            self.assertFalse(sim.calls)
        for grants in (
            (),
            (grant(replace(KEY, revision=2)),),
            (replace(grant(), exclusive=False),),
        ):
            sim = Simulation(Registry((offer(),), grants))
            self.assertIsNone(sim.reserve(1, KEY, INTENT))
            self.assertFalse(sim.calls)
        passive = replace(offer(), mode=Mode.OBSERVE)
        sim = Simulation(Registry((passive,), ()))
        self.assertTrue(sim.observe(KEY, replace(INTENT, mode=Mode.OBSERVE)))
        self.assertFalse(sim.calls)

    def test_faults_at_every_transition(self):
        for fault, expected, calls in (
            ("plan", "denied", []),
            ("reserve", "denied", []),
            ("revalidate", "cancelled", []),
            ("acquire", "quarantined", ["acquire"]),
            ("receive", "cancelled", ["acquire", "receive", "release", "verify"]),
            ("release", "quarantined", ["acquire", "receive", "release"]),
            ("verify", "quarantined", ["acquire", "receive", "release", "verify"]),
        ):
            with self.subTest(fault=fault):
                sim = simulation()
                job = sim.reserve(1, KEY, INTENT, fault=fault)
                self.assertEqual(sim.finish(job) if job else "denied", expected)
                self.assertEqual(sim.calls, calls)
                sim.advance(5000)
                self.assertEqual(
                    sim.reserve(2, ALIAS, INTENT) is None, expected == "quarantined"
                )

    def test_cancellation_retains_only_owned_cleanup(self):
        for cause in ("disconnect", "revoke", "shutdown", "crash"):
            sim = simulation()
            job = sim.reserve(1, KEY, INTENT)
            self.assertEqual(sim.step(job), "acquired")
            self.assertEqual(sim.cancel(job, cause), "cancelled")
            self.assertEqual(sim.calls, ["acquire", "release", "verify"])
            sim.advance(5000)
            if cause == "shutdown":
                self.assertIsNone(sim.reserve(2, ALIAS, INTENT))
            if cause == "revoke":
                self.assertIsNone(sim.reserve(2, KEY, INTENT))

    def test_replacement_never_restores_a_different_device(self):
        for acquired in (True, False):
            sim = simulation()
            job = sim.reserve(1, KEY, INTENT)
            if acquired:
                sim.step(job)
            sim.replace_group("shared", State.OFFLINE)
            sim.replace_group("shared", State.READY)
            self.assertEqual(
                sim.finish(job), "quarantined" if acquired else "cancelled"
            )
            self.assertEqual(sim.calls, ["acquire"] if acquired else [])
            self.assertIsNone(sim.reserve(2, KEY, INTENT))
            self.assertIsNone(sim.reserve(3, replace(ALIAS, revision=3), INTENT))

    def test_unsafe_alias_vetoes_control_and_active_operations_are_unreachable(self):
        for state in (State.HARD_BLOCKED, State.SOFT_BLOCKED, State.UNKNOWN):
            sim = Simulation(Registry((offer(), offer(ALIAS, state)), (grant(),)))
            self.assertIsNone(sim.reserve(1, KEY, INTENT))
        active = Mode.ACTIVE_SCAN
        sim = Simulation(
            Registry((replace(offer(), mode=active),), (replace(grant(), mode=active),))
        )
        self.assertIsNone(sim.reserve(1, KEY, replace(INTENT, mode=active)))
        self.assertIsNone(
            simulation().reserve(1, KEY, replace(INTENT, allow_wake=True))
        )

    def test_shutdown_drains_independent_owners_and_reports_uncertainty(self):
        other = replace(ALIAS, domain="second")
        sim = Simulation(Registry((offer(), offer(other)), (grant(), grant(other))))
        first = sim.reserve(1, KEY, INTENT)
        second = sim.reserve(2, other, INTENT, fault="verify")
        self.assertEqual(sim.step(first), "acquired")
        self.assertEqual(sim.step(second), "acquired")
        self.assertEqual(sim.cancel(first, "shutdown"), "cancelled")
        self.assertEqual(sim.quarantined, {"second"})
        self.assertEqual(sim.finish(second), "stale")
        self.assertEqual(sim.calls, ["acquire"] * 2 + ["release", "verify"] * 2)

    def test_tight_deadline_skips_receive_and_preserves_cleanup(self):
        sim = simulation()
        job = sim.reserve(1, KEY, INTENT)
        sim.step(job)
        sim.advance(7)
        self.assertEqual(sim.finish(job), "cancelled")
        self.assertEqual(sim.calls, ["acquire", "release", "verify"])
        self.assertFalse(sim.quarantined)

    def test_expired_reservation_cannot_complete_a_new_generation(self):
        sim = simulation()
        old = sim.reserve(1, KEY, INTENT)
        sim.advance(5010)
        current = sim.reserve(2, KEY, INTENT)
        self.assertEqual(sim.finish(old), "stale")
        self.assertEqual(sim.cancel(replace(current), "disconnect"), "stale")
        self.assertEqual(sim.finish(current), "verified")
        self.assertEqual(sim.calls, ["acquire", "receive", "release", "verify"])

    def test_proof_and_grant_must_cover_the_entire_budget(self):
        for row, permit in (
            (replace(offer(), valid_for_ms=9), grant()),
            (offer(), replace(grant(), expires_ms=9)),
        ):
            sim = Simulation(Registry((row,), (permit,)))
            self.assertIsNone(sim.reserve(1, KEY, INTENT))
            self.assertFalse(sim.calls)

    def test_cooldown_and_rolling_charge_survive_alias_changes(self):
        sim = simulation()
        intent = replace(INTENT, duration_ms=500)
        self.assertEqual(sim.finish(sim.reserve(1, KEY, intent)), "verified")
        sim.advance(4999)
        self.assertIsNone(sim.reserve(2, ALIAS, intent))
        sim.advance(1)
        self.assertEqual(sim.finish(sim.reserve(3, ALIAS, intent)), "verified")
        sim.advance(5000)
        self.assertIsNone(sim.reserve(4, KEY, intent))
        sim.advance(50_491)
        self.assertIsNone(sim.reserve(5, ALIAS, intent))
        sim.advance(1)
        self.assertIsNotNone(sim.reserve(6, KEY, intent))

    def test_wait_and_cleanup_share_deadline(self):
        sim = simulation()
        job = sim.reserve(1, KEY, INTENT)
        sim.advance(7)
        self.assertEqual(sim.finish(job), "cancelled")
        self.assertFalse(sim.calls)
        sim.advance(5000)
        job = sim.reserve(2, KEY, INTENT)
        sim.step(job)
        sim.advance(10)
        self.assertEqual(sim.quarantined, {"shared"})
        self.assertEqual(sim.finish(job), "stale")
        self.assertIsNone(sim.reserve(3, ALIAS, INTENT))
        self.assertEqual(sim.calls, ["acquire"])
        with self.assertRaises(ValueError):
            sim.advance(-1)
