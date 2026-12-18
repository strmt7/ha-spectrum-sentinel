"""Cross-feed clock correction and source rotation contracts."""

import unittest
from unittest.mock import patch

from custom_components.spectrum_observatory import observation_clock
from custom_components.spectrum_observatory.measurements import MAX_SOURCES
from custom_components.spectrum_observatory.power import (
    POWER_TTL,
    PowerFeed,
    SpectrumFrame,
)
from custom_components.spectrum_observatory.radio_telemetry import (
    RADIO_TTL,
    RadioTelemetry,
)
from custom_components.spectrum_observatory.remote_wifi import WIFI_TTL, RemoteWifiFeed
from custom_components.spectrum_observatory.sweeps import SWEEP_TTL, SweepFeed

NOW = 1_800_000_000
FEEDS = (
    (PowerFeed, POWER_TTL),
    (RemoteWifiFeed, WIFI_TTL),
    (SweepFeed, SWEEP_TTL),
    (RadioTelemetry, RADIO_TTL),
)


def submit(feed, source, at, wall, steady):
    stamp = {"source": source, "measured_at": NOW + at}
    now = NOW + wall
    if isinstance(feed, PowerFeed):
        frame = SpectrumFrame.from_json(
            dict(
                stamp,
                start_hz=2412000000,
                step_hz=1000,
                unit="dBFS",
                values_db=[-80, -81],
            ),
            now,
        )
        return feed.accept(frame, now, steady_now=steady)
    if isinstance(feed, SweepFeed):
        report = {
            "kind": "sweep",
            "source": source,
            "unit": "dBFS",
            "segments": [[2412000000, 2412001000, NOW + at, [-81]]],
        }
    elif isinstance(feed, RemoteWifiFeed):
        report = dict(
            stamp,
            kind="wifi_cache",
            state="waiting",
            interfaces=[
                {
                    "name": "wifi0",
                    "state": "waiting",
                    "channels": [],
                    "survey": [{"frequency_mhz": 2412, "busy_pct": 0.01}],
                }
            ],
        )
    else:
        return feed.accept(
            dict(
                stamp,
                kind="radio_telemetry",
                version=1,
                medium="test",
                metrics={"lqi": 1},
            ),
            now,
            steady,
        )
    return feed.accept(report, now, steady_now=steady)


class FeedRotationTests(unittest.TestCase):
    def test_host_resume_expires_all_feeds_without_releasing_ordering(self):
        for factory, ttl in FEEDS:
            with (
                self.subTest(feed=factory.__name__),
                patch.object(
                    observation_clock, "suspend_epoch", return_value=1
                ) as epoch,
            ):
                feed = factory()
                for index in range(MAX_SOURCES):
                    submit(feed, f"source-{index}", 0, 0, 10)
                epoch.return_value = 2
                rows = feed.summary(11)
                self.assertEqual(len(rows), MAX_SOURCES)
                self.assertTrue(all(row["state"] == "stale" for row in rows))
                if isinstance(feed, SweepFeed):
                    self.assertIsNone(feed.detail(None, 11))
                    self.assertIsNone(feed.detail("source-0", 11))
                if isinstance(feed, RadioTelemetry):
                    self.assertTrue(all(row["metrics"] == {} for row in rows))
                with self.assertRaisesRegex(ValueError, "not newer"):
                    submit(feed, "source-0", 0, 1, 11)
                with self.assertRaisesRegex(ValueError, "limit"):
                    submit(feed, "replacement", 1, 1, 11)
                self.assertEqual(feed.summary(11), rows)
                # Wall age allows rotation even though little awake time passed.
                submit(feed, "replacement", ttl, ttl, 12)
                current = feed.summary(12)
                self.assertEqual(
                    [row["id"] for row in current if row["state"] != "stale"],
                    ["replacement"],
                )
                with self.assertRaisesRegex(ValueError, "not newer"):
                    submit(feed, "source-0", 0, 1, 13)

    def test_exact_deadline_expires_display_and_rejects_late_arrival(self):
        for factory, ttl in FEEDS:
            with self.subTest(feed=factory.__name__):
                feed = factory()
                submit(feed, "original", 0, 0, 0)
                self.assertNotEqual(feed.summary(ttl - 0.01)[0]["state"], "stale")
                self.assertEqual(feed.summary(ttl)[0]["state"], "stale")
                with self.assertRaises(ValueError):
                    submit(feed, "late", 0, ttl, ttl)
                self.assertEqual(len(feed.summary(ttl)), 1)

    def test_evicted_source_after_backward_clock_step(self):
        for factory, ttl in FEEDS:
            with self.subTest(feed=factory.__name__):
                feed = factory()
                submit(feed, "first", 0, 0, 0)
                # Older measurements arrived later and have a later deadline.
                for i in range(1, MAX_SOURCES):
                    submit(feed, f"older-{i}", -10, 0, 11)
                submit(feed, "new", ttl + 1, ttl + 1, ttl + 1)
                steady = ttl + 2
                before = feed.summary(steady)
                self.assertNotIn("first", {row["id"] for row in before})
                # The wall clock now admits the first timestamp again and
                # another stale source is eligible for eviction.
                for at in (0, -1):
                    with self.assertRaisesRegex(ValueError, "not newer"):
                        submit(feed, "first", at, ttl - 5, steady)
                self.assertEqual(before, feed.summary(steady))
                self.assertIsNone(submit(feed, "first", 1, ttl - 5, steady))
                current = {row["id"]: row for row in feed.summary(steady)}
                self.assertEqual(len(current), MAX_SOURCES)
                self.assertNotEqual(current["first"]["state"], "stale")
                if isinstance(feed, PowerFeed):
                    self.assertIsNone(feed.alarm(steady))
                    self.assertEqual(current["first"]["state"], "learning")

    def test_overflow_preserves_active_sources_and_separate_feeds(self):
        for factory, ttl in FEEDS:
            with self.subTest(feed=factory.__name__):
                feed = factory()
                for index in range(3 * MAX_SOURCES):
                    at = index * ttl
                    submit(feed, f"source-{index}", at, at, at)
                self.assertEqual(len(feed._retired), MAX_SOURCES)
                with self.assertRaisesRegex(ValueError, "not newer"):
                    submit(feed, "source-0", 0, 0, at + 1)
                # History belongs to this feed instance alone.
                submit(factory(), "source-0", 0, 0, at + 1)
                # An unrelated active slot uses its own cutoff.
                submit(feed, f"source-{index}", at + 1, at + 1, at + 1)

    def test_sweep_expiry_uses_oldest_and_ordering_uses_newest(self):
        feed = SweepFeed()
        parts = [[10000, 11000, NOW - 5, [-70]], [12000, 13000, NOW, [-80]]]
        report = {
            "kind": "sweep",
            "source": "overlap",
            "unit": "dBFS",
            "segments": parts,
        }
        feed.accept(report, NOW, steady_now=0)
        self.assertIsNone(feed.detail(None, SWEEP_TTL - 5))
        with self.assertRaisesRegex(ValueError, "segment timestamp"):
            feed.accept(
                dict(report, source="other"),
                NOW + SWEEP_TTL - 5,
                steady_now=SWEEP_TTL - 5,
            )
        with self.assertRaisesRegex(ValueError, "not newer"):
            submit(feed, "overlap", -1, 0, SWEEP_TTL)

    def test_reserved_receiver_is_independent_of_unreserved_overflow(self):
        feed = PowerFeed(expected=("reserved",))
        for index in range(3 * MAX_SOURCES):
            timestamp = index * (POWER_TTL + 1)
            submit(feed, f"rotate-{index}", timestamp, timestamp, timestamp)
        with self.assertRaisesRegex(ValueError, "not newer"):
            submit(feed, "rotate-0", 0, 0, timestamp + 1)
        submit(feed, "reserved", 0, 0, timestamp + 1)
        self.assertEqual(feed.status("reserved", timestamp + 1)["state"], "reporting")
