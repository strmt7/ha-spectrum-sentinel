"""Bounded, anonymous reports of HA signal-strength writes."""

import unittest
from collections import UserString
from enum import StrEnum

from custom_components.spectrum_observatory.managed_signals import (
    MAX_TRACKED,
    REPORT_TTL_S,
    SignalReports,
)

NOW = 1_800_000_000.0
STEADY = 500.0
KEY = "sensor.private_name"
ATTRS = {"device_class": "signal_strength", "unit_of_measurement": "dBm"}
DB_ATTRS = {**ATTRS, "unit_of_measurement": "dB"}


class SignalReportTests(unittest.TestCase):
    def setUp(self):
        self.book = SignalReports()

    def write(self, key=KEY, **changes):
        data = {
            "owner": ("private-registry-id", key),
            "attributes": ATTRS,
            "value": "-61.5",
            "report_at": NOW,
            "now": NOW,
            "steady": STEADY,
            **changes,
        }
        return self.book.consider(key, **data)

    def test_waiting_reasons_explain_only_a_selected_slot_without_a_valid_report(self):
        private = "private-registry-owner"
        for attrs, value, reason in (
            ({**ATTRS, "restored": True}, "unavailable", "restored"),
            ({**ATTRS, "device_class": "power"}, "-10", "incompatible"),
            ({"unit_of_measurement": "private-unit"}, "unavailable", "unavailable"),
            (ATTRS, "unknown", "unknown"),
            (DB_ATTRS, "unavailable", "unavailable"),
            (DB_ATTRS, "301", "invalid"),
            (ATTRS, "private-value", "invalid"),
        ):
            with self.subTest(reason=reason):
                self.book.clear()
                issue = self.write(owner=private, attributes=attrs, value=value)
                self.assertEqual(issue, reason)
                self.assertEqual(self.book.summary(STEADY), [])
                options = {"selected": (private,), "waiting": {private: issue}}
                self.assertEqual(
                    self.book.summary(STEADY, **options),
                    [
                        {
                            "source": "HA signal 1",
                            "selected": True,
                            "state": "waiting",
                            "waiting_reason": reason,
                        }
                    ],
                )
                self.write(owner=private, report_at=NOW + 1, now=NOW + 1)
                current = self.book.summary(STEADY + 1, **options)[0]
                self.assertEqual(current["state"], "reported")
                self.assertNotIn("waiting_reason", current)
                self.assertNotIn("previous_report", current)

    def test_first_write_reasons_cannot_cross_suspend_or_use_a_future_write(self):
        self.book.invalidate_through(NOW)
        for attrs in (ATTRS, {}, {**ATTRS, "restored": True}):
            for stamp in (NOW - 1, NOW, NOW + 2):
                self.assertIsNone(
                    self.write(
                        attributes=attrs, value="unknown", report_at=stamp, now=NOW + 1
                    )
                )
        self.assertEqual(
            self.write(value="unknown", now=NOW + 1, report_at=NOW + 1), "unknown"
        )

    def test_selected_positions_survive_gaps_without_admitting_another_owner(self):
        chosen = ("ratio", "missing", "power")
        self.write(owner="power")
        self.write("sensor.other", owner="ratio", attributes=DB_ATTRS, value="12")
        self.write("sensor.unrelated", owner="other")
        rows = self.book.summary(STEADY, selected=chosen)
        self.assertEqual(
            [row["source"] for row in rows],
            ["HA signal 1", "HA signal 2", "HA signal 3"],
        )
        self.assertTrue(all(row["selected"] is True for row in rows))
        self.assertEqual(rows[0]["signal_db"], 12)
        self.assertEqual(
            rows[1], {"source": "HA signal 2", "selected": True, "state": "waiting"}
        )
        self.assertEqual(rows[2]["signal_dbm"], -61.5)
        self.book.forget(KEY)
        self.write(owner="replacement")
        rows = self.book.summary(STEADY, selected=chosen)
        self.assertEqual(
            rows[2], {"source": "HA signal 3", "selected": True, "state": "waiting"}
        )
        self.assertFalse(any("selected" in row for row in self.book.summary(STEADY)))

    def test_previous_is_one_fresh_observed_write_even_when_values_match(self):
        self.write(report_at=NOW - 20)
        self.write(report_at=NOW - 10, value="-57")
        expected = {"at": NOW - 20, "signal_dbm": -61.5}
        [row] = self.book.summary(STEADY)
        self.assertEqual(row["previous_report"], expected)
        row["previous_report"].clear()
        # Neither polling nor an out-of-order write advances the comparison.
        self.write(report_at=NOW - 10, value="-80")
        self.write(report_at=NOW - 11, value="-80")
        self.assertEqual(self.book.summary(STEADY)[0]["previous_report"], expected)
        self.write(value="-57")
        [row] = self.book.summary(STEADY)
        self.assertEqual(row["signal_dbm"], -57)
        self.assertEqual(row["previous_report"], {"at": NOW - 10, "signal_dbm": -57})
        self.assertNotIn("previous_report", self.book.summary(STEADY + 110)[0])
        self.assertEqual(self.book.summary(STEADY + 110)[0]["signal_dbm"], -57)
        self.assertEqual(self.book.summary(STEADY + 120)[0]["state"], "stale")

    def change(self, value, *, key=KEY, at=NOW - 3, attributes=ATTRS):
        self.book.observe_change(
            key, value=value, attributes=attributes, changed_at=at, now=NOW
        )

    def test_change_events_cannot_admit_renew_or_replace_a_current_reading(self):
        self.change("-51")
        self.assertEqual(self.book.ids(), ())
        self.write(report_at=NOW - 20)
        self.write(report_at=NOW - 10, value="-57")
        before = self.book.summary(STEADY)
        for value in ("0", "-40", "-57"):
            self.change(value)
        self.change("unknown", key="untracked")
        self.change("unavailable", at=NOW - 21)
        self.assertEqual(self.book.summary(STEADY), before)
        self.assertEqual(self.book.summary(STEADY + 110)[0]["state"], "stale")

    def test_brief_gaps_hide_both_values_until_the_next_checked_write(self):
        for value, attrs, issue in (
            ("unknown", ATTRS, "unknown"),
            ("unavailable", ATTRS, "unavailable"),
            ("private-value", ATTRS, "invalid"),
            ("NaN", ATTRS, "invalid"),
            ("-44", {**ATTRS, "restored": True}, None),
            ("-44", {**ATTRS, "unit_of_measurement": "dB"}, None),
        ):
            with self.subTest(value=value, issue=issue):
                self.book = SignalReports()
                self.write(report_at=NOW - 8)
                self.write(report_at=NOW - 4)
                self.change(value, attributes=attrs)
                self.change("-42", at=NOW - 2)
                self.write(report_at=NOW - 3)
                gap = {
                    "source": "HA signal 1",
                    "state": "unavailable",
                    "reported_at": NOW - 4,
                }
                if issue:
                    gap["reading_issue"] = issue
                self.assertEqual(self.book.summary(STEADY), [gap])
                self.write(report_at=NOW - 2, value="-42")
                [first] = self.book.summary(STEADY)
                self.assertEqual(
                    first,
                    {
                        "source": "HA signal 1",
                        "state": "reported",
                        "reported_at": NOW - 2,
                        "signal_dbm": -42,
                        "resumed_after_gap": True,
                    },
                )
                self.write(value="-42")
                [second] = self.book.summary(STEADY)
                self.assertNotIn("resumed_after_gap", second)
                self.assertEqual(
                    second["previous_report"], {"at": NOW - 2, "signal_dbm": -42}
                )

    def test_late_change_inside_a_pair_only_breaks_the_comparison(self):
        self.write(report_at=NOW - 6, value="-70")
        self.write(report_at=NOW - 1, value="-55")
        self.change("unavailable")
        [row] = self.book.summary(STEADY)
        self.assertEqual(
            row,
            {
                "source": "HA signal 1",
                "state": "reported",
                "reported_at": NOW - 1,
                "signal_dbm": -55,
                "resumed_after_gap": True,
            },
        )
        self.change("unknown", at=NOW - 5)
        self.assertEqual(self.book.summary(STEADY), [row])
        self.assertEqual(
            self.book.summary(STEADY + 119),
            [{"source": "HA signal 1", "state": "stale", "reported_at": NOW - 1}],
        )

    def test_delayed_change_cannot_cross_resume_or_retirement(self):
        self.write(report_at=NOW - 6)
        self.book.invalidate_through(NOW - 3)
        self.change("unknown")
        self.assertEqual(self.book.summary(STEADY)[0]["state"], "stale")
        self.write(report_at=NOW - 1)
        self.book.forget(KEY)
        self.change("unavailable", at=NOW)
        self.assertEqual(self.book.ids(), ())
        self.write(owner="replacement")
        self.change("unknown", at=NOW - 1)
        [row] = self.book.summary(STEADY)
        self.assertEqual(row["source"], "HA signal 2")
        self.assertNotIn("resumed_after_gap", row)

    def test_previous_never_crosses_a_break_in_the_source(self):
        for gap in ("outage", "owner", "resume", "removal", "expired", "clock"):
            with self.subTest(gap=gap):
                self.book = SignalReports()
                self.write(report_at=NOW - 2)
                self.write(report_at=NOW - 1, value="-55")
                self.assertIn("previous_report", self.book.summary(STEADY)[0])
                options = {}
                if gap == "owner":
                    options["owner"] = "replacement"
                elif gap == "outage":
                    self.write(value="unavailable", report_at=NOW - 0.5)
                elif gap == "resume":
                    self.book.invalidate_through(NOW - 0.5)
                elif gap == "removal":
                    self.book.forget(KEY)
                elif gap == "expired":
                    options["steady"] = STEADY + REPORT_TTL_S
                elif gap == "clock":
                    options.update(now=NOW + REPORT_TTL_S, report_at=NOW + REPORT_TTL_S)
                self.write(value="0", **options)
                [row] = self.book.summary(options.get("steady", STEADY))
                self.assertEqual(row["signal_dbm"], 0)
                self.assertNotIn("previous_report", row)

    def test_previous_expires_on_the_earlier_clock_deadline(self):
        self.write(report_at=NOW - 100)
        self.write(now=NOW + 15, report_at=NOW + 15)
        self.assertIn("previous_report", self.book.summary(STEADY + 4)[0])
        self.assertNotIn("previous_report", self.book.summary(STEADY + 5)[0])
        self.write(now=NOW + 16, report_at=NOW + 16, steady=STEADY + 119)
        self.assertIn("previous_report", self.book.summary(STEADY + 119)[0])
        self.assertNotIn("previous_report", self.book.summary(STEADY + 120)[0])

    def test_existing_pair_loses_only_the_expired_prior_after_a_wall_step(self):
        for contact in ("duplicate", "snapshot"):
            with self.subTest(contact=contact):
                self.book = SignalReports()
                self.write(report_at=NOW - 110)
                self.write(value="-57")
                self.assertIn("previous_report", self.book.summary(STEADY)[0])
                # Only one steady second passed, but the prior is now 120 s old.
                if contact == "duplicate":
                    self.write(value="-57", now=NOW + 10, steady=STEADY + 1)
                    [row] = self.book.summary(STEADY + 1)
                else:
                    [row] = self.book.summary(STEADY + 1, now=NOW + 10)
                self.assertEqual(row["signal_dbm"], -57)
                self.assertNotIn("previous_report", row)
                self.assertEqual(self.book.summary(STEADY + 2, now=NOW + 2), [row])

    def test_rollback_cannot_extend_a_shortened_existing_comparison(self):
        self.write(report_at=NOW - 100)
        self.write(value="-57")
        # Five seconds remain at the snapshot, down from 19 on the steady clock.
        [row] = self.book.summary(STEADY + 1, now=NOW + 15)
        self.assertIn("previous_report", row)
        self.assertEqual(self.book.summary(STEADY + 5, now=NOW + 5), [row])
        [current] = self.book.summary(STEADY + 6, now=NOW + 6)
        self.assertNotIn("previous_report", current)
        self.assertEqual(current["signal_dbm"], -57)

    def test_wall_expired_current_cannot_become_a_prior_after_rollback(self):
        for contact in ("duplicate", "snapshot"):
            with self.subTest(contact=contact):
                self.book = SignalReports()
                self.write()
                if contact == "duplicate":
                    self.write(now=NOW + REPORT_TTL_S, steady=STEADY + 1)
                else:
                    self.book.summary(STEADY + 1, now=NOW + REPORT_TTL_S)
                # The first contact after rollback is a newer HA write.
                self.write(
                    value="-59", report_at=NOW + 2, now=NOW + 2, steady=STEADY + 2
                )
                [row] = self.book.summary(STEADY + 2)
                self.assertEqual(row["signal_dbm"], -59)
                self.assertNotIn("previous_report", row)
                self.write(
                    value="-58", report_at=NOW + 3, now=NOW + 3, steady=STEADY + 3
                )
                [renewed] = self.book.summary(STEADY + 3)
                self.assertEqual(
                    renewed["previous_report"], {"at": NOW + 2, "signal_dbm": -59}
                )

    def test_only_alias_and_report_fields_leave_the_book(self):
        class Metadata(StrEnum):
            SIGNAL = "signal_strength"
            UNIT = "dBm"

        self.write(
            attributes={
                "device_class": Metadata.SIGNAL,
                "unit_of_measurement": Metadata.UNIT,
                "restored": False,
                "friendly_name": "private room",
                "extra": object(),
            },
            owner=object(),
        )
        self.assertEqual(self.book.ids(), (KEY,))
        [row] = self.book.summary(STEADY)
        self.assertEqual(
            row,
            {
                "source": "HA signal 1",
                "state": "reported",
                "reported_at": NOW,
                "signal_dbm": -61.5,
            },
        )
        row.clear()
        self.assertEqual(self.book.summary(STEADY)[0]["signal_dbm"], -61.5)

    def test_exact_metadata_required_even_for_a_known_key(self):
        for attributes in (
            {},
            {"device_class": "signal_strength"},
            {"unit_of_measurement": "dBm"},
            {**ATTRS, "device_class": "power"},
            {**ATTRS, "device_class": UserString("signal_strength")},
            {**ATTRS, "unit_of_measurement": UserString("dBm")},
            {**ATTRS, "unit_of_measurement": "dBW"},
            {**ATTRS, "unit_of_measurement": "dBFS"},
            {**ATTRS, "unit_of_measurement": "db"},
            {**ATTRS, "unit_of_measurement": "%"},
            {**ATTRS, "unit_of_measurement": "dbm"},
            {**ATTRS, "restored": True},
        ):
            with self.subTest(attributes=attributes):
                self.book.clear()
                self.write()
                self.assertEqual(self.book.ids(), (KEY,))
                self.write(attributes=attributes)
                self.assertEqual(self.book.ids(), ())
                self.write(attributes=attributes)
                self.assertEqual(self.book.summary(STEADY), [])

    def test_relative_reports_keep_their_unit_through_comparison_outage_and_expiry(
        self,
    ):
        self.write(value="0", attributes=DB_ATTRS, report_at=NOW - 30)
        self.write(value="125.5", attributes=DB_ATTRS, report_at=NOW - 10)
        identity = {"unit": "dB", "source": "HA signal 1"}
        self.assertEqual(
            self.book.summary(STEADY),
            [
                {
                    **identity,
                    "reported_at": NOW - 10,
                    "state": "reported",
                    "signal_db": 125.5,
                    "previous_report": {"at": NOW - 30, "signal_db": 0},
                }
            ],
        )
        self.change("-120", attributes=DB_ATTRS)
        self.assertIn("previous_report", self.book.summary(STEADY)[0])
        self.change("private-label", attributes=DB_ATTRS, at=NOW - 1)
        self.assertEqual(
            self.book.summary(STEADY),
            [
                {
                    **identity,
                    "state": "unavailable",
                    "reading_issue": "invalid",
                    "reported_at": NOW - 10,
                }
            ],
        )
        self.write(value="-12.25", attributes=DB_ATTRS)
        self.assertEqual(
            self.book.summary(STEADY),
            [
                {
                    **identity,
                    "state": "reported",
                    "reported_at": NOW,
                    "signal_db": -12.25,
                    "resumed_after_gap": True,
                }
            ],
        )
        self.assertEqual(
            self.book.summary(STEADY + REPORT_TTL_S),
            [
                {
                    **identity,
                    "state": "stale",
                    "reported_at": NOW,
                }
            ],
        )

    def test_unit_changes_reset_the_alias_and_require_newer_writes_in_both_directions(
        self,
    ):
        self.write(report_at=NOW - 3)
        self.write(attributes=DB_ATTRS, report_at=NOW - 3)
        self.assertEqual(self.book.ids(), ())
        self.write(attributes=DB_ATTRS, report_at=NOW - 2)
        [relative] = self.book.summary(STEADY)
        self.assertEqual(relative["source"], "HA signal 2")
        self.assertEqual(relative["signal_db"], -61.5)
        self.assertNotIn("previous_report", relative)
        self.write(report_at=NOW - 1)
        self.assertEqual(
            self.book.summary(STEADY),
            [
                {
                    "source": "HA signal 3",
                    "state": "reported",
                    "reported_at": NOW - 1,
                    "signal_dbm": -61.5,
                }
            ],
        )

    def test_change_listener_does_not_consume_the_first_write_in_another_unit(self):
        self.write(report_at=NOW - 5)
        for i, (attrs, field) in enumerate(
            ((DB_ATTRS, "signal_db"), (ATTRS, "signal_dbm"))
        ):
            at = NOW - 4 + i
            self.change("-51", attributes=attrs, at=at)
            self.assertEqual(self.book.summary(STEADY)[0]["state"], "unavailable")
            self.write(report_at=at, attributes=attrs, value="-51")
            [current] = self.book.summary(STEADY)
            self.assertEqual(current["source"], f"HA signal {i + 2}")
            self.assertEqual(current[field], -51)
            self.assertNotIn("previous_report", current)
            self.write(report_at=at - 1, attributes=ATTRS if i == 0 else DB_ATTRS)
            self.assertEqual(self.book.summary(STEADY), [current])

    def test_pending_unit_change_blocks_old_units_and_does_not_transfer_to_another_owner(
        self,
    ):
        self.write(report_at=NOW - 10)
        self.change("12", attributes=DB_ATTRS, at=NOW - 4)
        self.write(report_at=NOW - 5)
        self.write(report_at=NOW - 4)
        self.write(attributes=DB_ATTRS, report_at=NOW - 5)
        self.assertEqual(self.book.summary(STEADY)[0]["state"], "unavailable")
        self.write(owner="new", attributes=DB_ATTRS, report_at=NOW - 4)
        self.assertEqual(self.book.summary(STEADY), [])
        self.write(owner="new", attributes=DB_ATTRS, report_at=NOW - 3)
        self.assertEqual(self.book.summary(STEADY)[0]["source"], "HA signal 2")

    def test_relative_and_absolute_reports_share_one_budget(self):
        for value in ("301", "-300.1", "nan", "-inf", "3 dB", "0" * 33, None, 1):
            self.write(attributes=DB_ATTRS, value=value)
            self.assertEqual(self.book.ids(), ())
        for i in range(MAX_TRACKED):
            self.write(
                f"key{i}",
                attributes=DB_ATTRS if i % 2 else ATTRS,
                value=str(300 if i == 1 else -300 if i == 3 else 0),
            )
        self.write("excess", attributes=DB_ATTRS)
        rows = self.book.summary(STEADY)
        self.assertEqual(len(rows), MAX_TRACKED)
        self.assertEqual(
            [r["signal_db"] for r in rows if "signal_db" in r], [300, -300, 0, 0]
        )
        self.assertTrue(all(("signal_db" in r) != ("signal_dbm" in r) for r in rows))

    def test_only_bounded_finite_numeric_strings_in_range(self):
        for value in (
            None,
            True,
            0,
            -60.5,
            "",
            "unknown",
            "unavailable",
            "-60 dBm",
            "nan",
            "inf",
            "-inf",
            "1e999",
            "-200.01",
            "100.01",
            "0" * 1000,
        ):
            with self.subTest(value=value):
                self.write(value=value)
                self.assertEqual(self.book.ids(), ())
        for value in ("-200", "0", "100"):
            self.write(value, value=value)
        self.assertEqual(
            [row["signal_dbm"] for row in self.book.summary(STEADY)], [-200, 0, 100]
        )

    def test_invalid_times_and_already_expired_writes_cannot_admit(self):
        self.assertEqual(REPORT_TTL_S, 120)
        for at in (0.0, -1.0, 10.001, float("nan"), float("inf"), float("-inf")):
            with self.subTest(at=at):
                self.write(report_at=at, now=10.0)
                self.assertEqual(self.book.ids(), ())
        self.write(report_at=NOW - REPORT_TTL_S)
        self.write(now=float("nan"))
        self.write(steady=float("inf"))
        self.assertEqual(self.book.summary(STEADY), [])

    def test_suspend_requires_a_later_write_even_for_an_unseen_source(self):
        self.write()
        self.book.invalidate_through(NOW + 5)
        for key in (KEY, "sensor.unseen"):
            for offset in (0, 3, 5):
                self.write(key, report_at=NOW + offset, now=NOW + 6, steady=STEADY + 1)
        self.assertEqual(
            self.book.summary(STEADY + 1),
            [{"source": "HA signal 1", "state": "stale", "reported_at": NOW}],
        )
        self.write(report_at=NOW + 6, now=NOW + 6, steady=STEADY + 1)
        [fresh] = self.book.summary(STEADY + 1)
        self.assertEqual(
            fresh,
            {
                "source": "HA signal 1",
                "state": "reported",
                "reported_at": NOW + 6,
                "signal_dbm": -61.5,
            },
        )
        self.assertEqual(self.book.summary(STEADY + 121)[0]["state"], "stale")

    def test_resume_cutoff_cannot_move_backward_or_mask_outages(self):
        self.write()
        self.write(value="unavailable", now=NOW + 1, report_at=NOW + 1)
        self.book.invalidate_through(NOW + 10)
        self.book.invalidate_through(NOW + 2)
        self.write(report_at=NOW + 8, now=NOW + 12)
        [row] = self.book.summary(STEADY)
        self.assertEqual(
            row,
            {
                "source": "HA signal 1",
                "state": "unavailable",
                "reported_at": NOW,
                "reading_issue": "unavailable",
            },
        )
        self.write(report_at=NOW + 11, now=NOW + 12, value="0")
        self.assertEqual(self.book.summary(STEADY)[0]["signal_dbm"], 0)

    def test_resume_releases_all_slots_without_recycling_aliases(self):
        for i in range(MAX_TRACKED):
            self.write(f"sensor.old_{i}")
        self.assertFalse(self.book.can_admit(STEADY))
        self.book.invalidate_through(NOW + 1)
        self.assertTrue(self.book.can_admit(STEADY))
        for i in range(MAX_TRACKED):
            self.write(f"sensor.new_{i}", report_at=NOW + 2, now=NOW + 2)
        rows = self.book.summary(STEADY)
        self.assertEqual(
            [r["source"] for r in rows],
            [f"HA signal {i}" for i in range(MAX_TRACKED + 1, 2 * MAX_TRACKED + 1)],
        )
        self.book.clear()
        self.write()
        self.assertEqual(self.book.summary(STEADY)[0]["state"], "reported")

    def test_initial_age_and_wall_rollback_cannot_redate_a_write(self):
        at = NOW - 119.5
        self.write(report_at=at)
        for replay in (at, at - 1):
            self.write(report_at=replay, now=at, steady=STEADY + 0.25, value="-10")
        self.assertEqual(self.book.summary(STEADY + 0.49)[0]["signal_dbm"], -61.5)
        self.write(report_at=at, now=at, steady=STEADY + 0.5)
        self.assertEqual(
            self.book.summary(STEADY + 0.5),
            [{"source": "HA signal 1", "state": "stale", "reported_at": at}],
        )
        self.write(report_at=NOW, steady=STEADY + 1)
        [renewed] = self.book.summary(STEADY + 1)
        self.assertEqual(renewed["source"], "HA signal 1")
        self.assertEqual(renewed["state"], "reported")
        self.assertEqual(renewed["reported_at"], NOW)
        self.assertEqual(renewed["signal_dbm"], -61.5)

    def test_unavailable_hides_value_and_only_a_later_write_recovers(self):
        self.write(report_at=NOW - 5)
        self.write(value="unavailable", report_at=NOW - 1)
        unavailable = {
            "source": "HA signal 1",
            "state": "unavailable",
            "reported_at": NOW - 5,
            "reading_issue": "unavailable",
        }
        for at in (NOW - 5, NOW - 2, NOW - 1):
            self.write(report_at=at)
            self.assertEqual(self.book.summary(STEADY), [unavailable])
        self.write(value="0")
        [row] = self.book.summary(STEADY)
        self.assertEqual(row["source"], "HA signal 1")
        self.assertEqual(row["signal_dbm"], 0)
        self.write(value="nan")
        self.assertEqual(self.book.summary(STEADY)[0]["state"], "unavailable")

    def test_only_a_tracked_sensor_can_explain_a_gap_without_redating_its_value(self):
        self.write(value="unknown", report_at=NOW - 20)
        self.assertEqual(self.book.summary(STEADY), [])
        self.write(report_at=NOW - 10)
        self.write(report_at=NOW - 9)
        gap = {"source": "HA signal 1", "state": "unavailable", "reported_at": NOW - 9}
        cases = [
            ("unknown", "unknown"),
            ("private-fixture", "invalid"),
            (["private-fixture"], "invalid"),
            ("101", "invalid"),
            ("unavailable", "unavailable"),
        ]
        for offset, (value, code) in enumerate(cases, 1):
            at = NOW - 9 + offset
            self.write(value=value, report_at=at)
            self.write(value="older", report_at=at - 1)
            self.assertEqual(
                self.book.summary(STEADY), [{**gap, "reading_issue": code}]
            )
        self.write(value="unknown", report_at=NOW + 1)
        self.assertEqual(self.book.summary(STEADY), [gap])
        self.write(value="0")
        self.assertEqual(
            self.book.summary(STEADY),
            [
                {
                    "source": "HA signal 1",
                    "state": "reported",
                    "reported_at": NOW,
                    "signal_dbm": 0,
                    "resumed_after_gap": True,
                }
            ],
        )

    def test_old_outage_and_reassigned_write_cannot_replace_newer_state(self):
        self.write()
        self.write(value="unavailable", report_at=NOW - 1)
        self.assertEqual(self.book.summary(STEADY)[0]["signal_dbm"], -61.5)
        self.write(owner="new", value="unavailable", report_at=NOW + 2, now=NOW + 2)
        self.write(owner="new", report_at=NOW + 1, now=NOW + 3)
        self.assertEqual(self.book.summary(STEADY), [])
        self.write(owner="new", report_at=NOW + 3, now=NOW + 3)
        self.assertEqual(self.book.summary(STEADY)[0]["source"], "HA signal 2")

    def test_owner_change_discards_history_before_validation_or_replay_checks(self):
        self.write()
        self.write(owner="replacement")
        self.assertEqual(self.book.summary(STEADY), [])
        self.write(owner="replacement")
        self.assertEqual(self.book.summary(STEADY), [])
        self.write(
            owner="replacement", report_at=NOW + 1, now=NOW + 1, steady=STEADY + 1
        )
        self.assertEqual(self.book.summary(STEADY)[0]["source"], "HA signal 2")
        self.write(owner="another", value="unavailable")
        self.assertEqual(self.book.ids(), ())
        self.write(owner="another")
        self.assertEqual(self.book.summary(STEADY), [])
        self.write(owner="another", report_at=NOW + 2, now=NOW + 2, steady=STEADY + 2)
        self.assertEqual(self.book.summary(STEADY)[0]["source"], "HA signal 3")

    def test_removal_fences_the_last_write_even_between_ticks(self):
        self.write(report_at=NOW - 5)
        self.book.forget(KEY, last_report_at=NOW - 3, now=NOW)
        self.write(owner="replacement", report_at=NOW - 3)
        self.assertEqual(self.book.ids(), ())
        # A second short-lived state can also disappear before the queued read.
        self.book.forget(KEY, last_report_at=NOW - 1, now=NOW)
        self.book.forget(KEY, last_report_at=NOW - 4, now=NOW)
        self.write(owner="replacement", report_at=NOW - 1)
        self.assertEqual(self.book.ids(), ())
        self.write(owner="replacement")
        [fresh] = self.book.summary(STEADY)
        self.assertEqual(fresh["source"], "HA signal 2")
        self.assertNotIn("previous_report", fresh)

    def test_invalid_removal_time_preserves_the_known_cutoff(self):
        for at in (NOW - 5, NOW + 1, float("nan"), float("inf"), None):
            with self.subTest(at=at):
                self.book = SignalReports()
                self.write(report_at=NOW - 2)
                self.book.forget(KEY, last_report_at=at, now=NOW)
                self.write(report_at=NOW - 2)
                self.assertEqual(self.book.ids(), ())
                self.write()
                self.assertEqual(self.book.ids(), (KEY,))

    def test_unknown_removals_cannot_displace_retirement_history(self):
        self.write(report_at=NOW - 3)
        self.book.forget(KEY)
        for index in range(MAX_TRACKED + 1):
            key = f"sensor.unrelated_{index}"
            self.book.forget(key, last_report_at=NOW, now=NOW)
            self.assertFalse(self.book.has_history(key))
        self.assertTrue(self.book.has_history(KEY))
        self.write("sensor.new", report_at=NOW - 4)
        self.assertEqual(self.book.ids(), ("sensor.new",))

    def test_full_retirement_history_changes_only_on_successful_admission(self):
        # Retirement order need not match write order. The oldest cutoff is
        # newer than both the returning sensor's old write and its fresh one.
        for i in range(MAX_TRACKED):
            key = f"sensor.removed_{i}"
            self.write(key, report_at=NOW - (10 if i == 0 else 50))
            self.book.forget(key)
        for i in range(MAX_TRACKED):
            self.write(f"sensor.live_{i}", report_at=NOW - 20)
        self.write("sensor.live_0", value="unavailable")
        original = self.book.summary(STEADY)
        for offset in (15, 10):
            self.write("sensor.new", report_at=NOW - offset)
            self.assertEqual(self.book.summary(STEADY), original)

        # A returning key frees its own retirement slot. No overflow or
        # shared cutoff increase is necessary to admit this fresh write.
        self.write("sensor.removed_1", report_at=NOW - 15)
        *unchanged, fresh = self.book.summary(STEADY)
        self.assertEqual(unchanged, original[1:])
        self.assertEqual(fresh["source"], f"HA signal {2 * MAX_TRACKED + 1}")
        self.assertEqual(fresh["reported_at"], NOW - 15)
        self.assertNotIn("previous_report", fresh)
        self.write("sensor.live_1", value="unavailable")
        self.write("sensor.new", report_at=NOW - 9)
        self.assertIn("sensor.new", self.book.ids())
        self.book.forget("sensor.new")
        self.write("sensor.removed_0", report_at=NOW - 10)
        self.assertNotIn("sensor.removed_0", self.book.ids())

    def test_full_book_only_reclaims_stale_or_unavailable_for_fresh_data(self):
        self.assertEqual(MAX_TRACKED, 8)
        keys = tuple(f"sensor.private_{i}" for i in range(MAX_TRACKED))
        for key in keys:
            self.assertTrue(self.book.can_admit(STEADY))
            self.write(key, report_at=NOW - 119 if key == keys[3] else NOW)
        self.assertFalse(self.book.can_admit(STEADY))
        self.write("new")
        self.assertEqual(self.book.ids(), keys)
        later = STEADY + 1
        self.assertTrue(self.book.can_admit(later))
        self.write("new", steady=later, value="unknown")
        self.write("new", steady=later, report_at=NOW - REPORT_TTL_S)
        self.assertEqual(self.book.ids(), keys)
        self.write("new", steady=later)
        self.assertCountEqual(self.book.ids(), (*keys[:3], *keys[4:], "new"))
        self.assertFalse(self.book.can_admit(later))
        self.write(keys[5], steady=later, value="unavailable")
        self.assertTrue(self.book.can_admit(later))
        self.write("next", steady=later)
        self.assertFalse(self.book.can_admit(later))
        self.assertNotIn(keys[5], self.book.ids())
        self.assertEqual(
            [row["source"] for row in self.book.summary(later)],
            [f"HA signal {i}" for i in (1, 2, 3, 5, 7, 8, 9, 10)],
        )

    def test_evicted_stale_report_does_not_resurrect_after_clock_rollback(self):
        self.write()
        younger = NOW + REPORT_TTL_S - 1
        for i in range(MAX_TRACKED - 1):
            self.write(
                f"sensor.fixture_{i}",
                report_at=younger,
                now=younger,
                steady=STEADY + REPORT_TTL_S - 1,
            )
        expiry = STEADY + REPORT_TTL_S
        self.write(
            "sensor.replacement", report_at=younger + 1, now=younger + 1, steady=expiry
        )
        self.assertNotIn(KEY, self.book.ids())
        self.book.forget("sensor.replacement")
        self.write(report_at=NOW, now=NOW + 1, steady=expiry + 1)
        self.assertNotIn(KEY, self.book.ids())
        self.write(report_at=NOW + 2, now=NOW + 3, steady=expiry + 2)
        self.assertIn(KEY, self.book.ids())

    def test_invalidated_expired_slot_does_not_resurrect_after_clock_rollback(self):
        self.write()
        expiry = STEADY + REPORT_TTL_S
        self.write(attributes={**ATTRS, "restored": True}, steady=expiry)
        self.assertNotIn(KEY, self.book.ids())
        self.write(now=NOW + 1, steady=expiry + 1)
        self.assertNotIn(KEY, self.book.ids())

    def test_early_forget_and_later_churn_cannot_make_a_replay_current(self):
        self.write()
        self.book.forget(KEY)
        # Fill more than a whole set of bounded retirement fences.
        for i in range(MAX_TRACKED + 1):
            other = f"sensor.fixture_retired_{i}"
            t = NOW + i + 1
            self.write(other, report_at=t, now=t, steady=STEADY + i + 1)
            self.book.forget(other)
        self.write(now=NOW + 1, steady=STEADY + REPORT_TTL_S + 1)
        self.assertEqual(self.book.summary(STEADY + REPORT_TTL_S + 1), [])

    def test_forget_and_clear_do_not_recycle_runtime_aliases(self):
        self.write()
        self.book.forget(KEY)
        self.book.forget(KEY)
        self.assertEqual(self.book.ids(), ())
        self.write(report_at=NOW + 1, now=NOW + 1, steady=STEADY + 1)
        self.book.clear()
        self.assertEqual(self.book.summary(STEADY), [])
        self.write()
        self.assertEqual(self.book.summary(STEADY)[0]["source"], "HA signal 3")
