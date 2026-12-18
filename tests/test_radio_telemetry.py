"""Passive radio statistics are bounded observations, not spectrum frames."""

import unittest
from unittest.mock import patch

from custom_components.spectrum_observatory import observation_clock
from custom_components.spectrum_observatory.radio_telemetry import (
    RADIO_SOURCE_LIMIT,
    RADIO_TTL,
    RadioTelemetry,
)

NOW = 1_800_000_000
STEADY = 500


def report(**changes):
    return {
        "kind": "radio_telemetry",
        "version": 1,
        "source": "example-relay",
        "medium": "ieee802154",
        "measured_at": NOW,
        "center_hz": 2_440_000_000,
        "metrics": {"rssi_dbm": -70, "snr_db": 16},
        **changes,
    }


class RadioTelemetryTests(unittest.TestCase):
    def setUp(self):
        self.feed = RadioTelemetry()

    def test_suspend_expires_even_shortest_context_and_keeps_frozen_decision(self):
        event = {"measured_at": NOW, "frequency_hz": 2440000000}
        with patch.object(observation_clock, "suspend_epoch", return_value=1) as epoch:
            self.feed.accept(report(window_s=1, bandwidth_hz=1000), NOW, STEADY)
            decision = self.feed.decision(event, NOW, STEADY)
            self.assertEqual(decision.reasons, ("matched",))
            epoch.return_value = 2
            matches, review = self.feed.review(event, decision, NOW + 1, STEADY + 1)
            self.assertEqual(matches, [])
            self.assertEqual(
                review,
                {
                    "at_detection": ["matched"],
                    "at_export": [{"reason": "expired", "received_later": False}],
                },
            )
            self.assertEqual(self.feed.summary(STEADY + 1)[0]["metrics"], {})
            self.feed.accept(
                report(window_s=5, bandwidth_hz=1000, measured_at=NOW + 2),
                NOW + 2,
                STEADY + 2,
            )
            matches, review = self.feed.review(event, decision, NOW + 2, STEADY + 2)
            self.assertEqual([item["window_s"] for item in matches], [5])
            self.assertEqual(review["at_detection"], ["matched"])
            self.assertTrue(review["at_export"][0]["received_later"])

    def test_missing_clock_rejected_and_unknown_window_never_guessed(self):
        data = report(bandwidth_hz=1)
        del data["measured_at"]
        with self.assertRaisesRegex(ValueError, "measured_at"):
            self.feed.accept(data, NOW, STEADY)
        event = {"measured_at": NOW, "frequency_hz": data["center_hz"]}
        decision = self.feed.decision(event, NOW, STEADY)
        self.assertEqual(decision.reasons, ())
        self.feed.accept(report(bandwidth_hz=1), NOW, STEADY)
        matches, review = self.feed.review(event, decision, NOW, STEADY)
        self.assertFalse(matches)
        self.assertEqual(review["at_export"][0]["reason"], "unknown_window")

    def test_accepts_documented_metrics_without_a_vendor_allowlist(self):
        raw = report(medium="generic-fsk", center_hz=None)
        self.feed.accept(raw, NOW, STEADY)
        raw["metrics"]["rssi_dbm"] = -1
        [row] = self.feed.summary(STEADY)
        self.assertEqual(
            row,
            {
                "id": "example-relay",
                "medium": "generic-fsk",
                "measured_at": NOW,
                "center_hz": None,
                "window_s": None,
                "state": "fresh",
                "metrics": {"rssi_dbm": -70.0, "snr_db": 16.0},
            },
        )
        row["metrics"].clear()
        self.assertEqual(self.feed.summary(STEADY)[0]["metrics"]["snr_db"], 16)

    def test_rejects_expired_and_replayed_reports_without_replacing_fresh_evidence(
        self,
    ):
        self.feed.accept(report(measured_at=NOW - 10), NOW, STEADY)
        for timestamp in (NOW - 10, NOW - RADIO_TTL - 1, NOW + 6):
            with self.subTest(timestamp=timestamp), self.assertRaises(ValueError):
                self.feed.accept(report(measured_at=timestamp), NOW, STEADY + 1)
        self.assertEqual(self.feed.summary(STEADY + 1)[0]["measured_at"], NOW - 10)

    def test_freshness_accounts_for_sample_age_and_does_not_refresh_on_poll(self):
        self.feed.accept(report(measured_at=NOW - 10), NOW, STEADY)
        self.assertEqual(
            self.feed.summary(STEADY + RADIO_TTL - 11)[0]["state"], "fresh"
        )
        [expired] = self.feed.summary(STEADY + RADIO_TTL - 10)
        self.assertEqual(expired["state"], "stale")
        self.assertEqual(expired["metrics"], {})
        self.assertEqual(expired["measured_at"], NOW - 10)

    def test_rates_need_a_reporting_window_and_keep_zero_as_a_measurement(self):
        metrics = {"busy_pct": 0, "retry_pct": 8}
        with self.assertRaisesRegex(ValueError, "window"):
            self.feed.accept(report(metrics=metrics), NOW, STEADY)
        self.feed.accept(report(metrics=metrics, window_s=10), NOW, STEADY)
        [row] = self.feed.summary(STEADY)
        self.assertEqual(row["window_s"], 10)
        self.assertEqual(row["metrics"], {"busy_pct": 0.0, "retry_pct": 8.0})

    def test_rejects_unbounded_fields_raw_payloads_and_ambiguous_values(self):
        for changes in (
            {"version": True},
            {"medium": []},
            {"medium": "unknown protocol"},
            {"center_hz": 1.5},
            {"window_s": 0},
            {"sample_bytes": "fixture"},
            {"metrics": {}},
            {"metrics": {"rssi_dbm": True}},
            {"metrics": {"rssi_dbm": float("nan")}},
            {"metrics": {"snr_db": float("inf")}},
            {"metrics": {"captured_iq": [0, 0]}},
            {"metrics": {"busy_pct": 101}, "window_s": 1},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.feed.accept(report(**changes), NOW, STEADY)
        self.assertEqual(self.feed.summary(STEADY), [])

    def _rotate_sources(self, count):
        # The first reading expires before an older delayed batch because
        # the latter arrives after a wall clock correction.
        self.feed.accept(report(bandwidth_hz=1, window_s=1), NOW, STEADY)
        for slot in range(1, RADIO_SOURCE_LIMIT):
            self.feed.accept(
                report(source=f"old-{slot}", measured_at=NOW - 30),
                NOW,
                STEADY + 40,
            )
        for slot in range(count):
            offset = RADIO_TTL * (2 + slot // RADIO_SOURCE_LIMIT)
            wall = NOW + (offset if slot == 0 else 15 + slot)
            self.feed.accept(
                report(source=f"new-{slot}", measured_at=wall - 44),
                wall,
                STEADY + offset,
            )
        return STEADY + offset + RADIO_TTL

    def test_evicted_report_cannot_return_as_fresh_or_incident_context(self):
        steady = self._rotate_sources(1)
        before = self.feed.summary(steady)
        event = {"measured_at": NOW, "frequency_hz": 2_440_000_000}
        with self.assertRaisesRegex(ValueError, "metrics"):
            self.feed.accept(report(measured_at=NOW + 1, metrics={}), NOW + 20, steady)
        for at in (NOW, NOW - 1):
            with self.assertRaisesRegex(ValueError, "not newer"):
                self.feed.accept(
                    report(measured_at=at, bandwidth_hz=1, window_s=1), NOW + 20, steady
                )
        self.assertEqual(self.feed.summary(steady), before)
        self.assertFalse(
            self.feed.review(
                event, self.feed.decision(event, NOW + 20, steady), NOW + 20, steady
            )[0]
        )
        self.feed.accept(report(measured_at=NOW + 1), NOW + 20, steady)
        self.assertEqual(
            [r["id"] for r in self.feed.summary(steady) if r["state"] == "fresh"],
            ["example-relay"],
        )

    def test_recent_eviction_does_not_block_independent_older_clock(self):
        steady = self._rotate_sources(1)
        self.feed.accept(
            report(source="unrelated", measured_at=NOW - 1), NOW + 20, steady
        )

    def test_rotation_overflow_bounds_history_and_keeps_replay_cutoff(self):
        steady = self._rotate_sources(RADIO_SOURCE_LIMIT + 1)
        # At least one delayed replacement is eligible for eviction.
        # Overflow must still reject the very first source.
        self.assertLessEqual(len(self.feed._retired), RADIO_SOURCE_LIMIT)
        with self.assertRaisesRegex(ValueError, "not newer"):
            self.feed.accept(report(), NOW + 20, steady)
        self.feed.accept(report(measured_at=NOW + 1), NOW + 20, steady)

    def test_capacity_never_evicts_a_fresh_receiver(self):
        for slot in range(RADIO_SOURCE_LIMIT):
            self.feed.accept(report(source=f"receiver-{slot}"), NOW, STEADY)
        new = report(source="late-source", measured_at=NOW + RADIO_TTL)
        with self.assertRaisesRegex(ValueError, "limit"):
            self.feed.accept(report(source="late-source"), NOW, STEADY + 1)
        self.feed.accept(new, NOW + RADIO_TTL, STEADY + RADIO_TTL)
        rows = self.feed.summary(STEADY + RADIO_TTL)
        self.assertEqual(len(rows), RADIO_SOURCE_LIMIT)
        self.assertEqual(
            [r["id"] for r in rows if r["state"] == "fresh"], ["late-source"]
        )

    def test_expired_slot_keeps_replay_protection_until_source_time_expires(self):
        future = report(source="ahead", measured_at=NOW + 4)
        self.feed.accept(future, NOW, STEADY)
        for slot in range(RADIO_SOURCE_LIMIT - 1):
            self.feed.accept(
                report(source=f"other-{slot}", measured_at=NOW + 1), NOW + 1, STEADY + 1
            )
        at = NOW + RADIO_TTL
        steady = STEADY + RADIO_TTL
        newcomer = report(source="late-source", measured_at=at)
        with self.assertRaisesRegex(ValueError, "limit"):
            self.feed.accept(newcomer, at, steady)
        self.feed.accept(newcomer, at + 1, steady + 1)
        with self.assertRaisesRegex(ValueError, "not newer"):
            self.feed.accept(future, at + 1, steady + 1)
        [old] = [row for row in self.feed.summary(steady + 1) if row["id"] == "ahead"]
        self.assertEqual(old["state"], "stale")
        self.assertEqual(old["metrics"], {})


if __name__ == "__main__":
    unittest.main()
