"""Clock-safe coverage watchdog; tested independently of hardware and HA."""

import json
import unittest
from pathlib import Path

from custom_components.spectrum_observatory.power import (
    POWER_TTL,
    PowerFeed,
    SpectrumFrame,
)
from custom_components.spectrum_observatory.receiver_health import (
    ReceiverListError,
    ReceiverWatch,
    parse_receiver_ids,
)

UTC = 1_800_000_000.0


def frame(
    source="Probe_A", *, captured=UTC, received=UTC, cadence=None, include_clock=True
):
    raw = {
        "source": source,
        "measured_at": captured,
        "unit": "dBFS",
        "start_hz": 100_000_000,
        "step_hz": 10_000,
        "values_db": [-82, -80],
    }
    if include_clock:
        raw["acquisition"] = {
            "mode": "continuous",
            "session": "factory",
            "sequence": 1,
            "window_s": 0.5,
        }
        if cadence is not None:
            raw["acquisition"]["report_interval_s"] = cadence
    return SpectrumFrame.from_json(raw, received)


class WatchTests(unittest.TestCase):
    def test_ids_stay_case_sensitive_and_invalid_entries_are_rejected(self):
        self.assertEqual(
            parse_receiver_ids("  Probe_A,probe_a  "), ("Probe_A", "probe_a")
        )
        self.assertEqual(parse_receiver_ids(""), ())
        for raw in ("a,,b", "a,a", "lo/w", "-b", "a,", ",".join("abcde1234")):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                parse_receiver_ids(raw)

    def test_invalid_lists_have_specific_setup_and_options_guidance(self):
        translations = (
            Path(__file__).resolve().parents[1]
            / "custom_components/spectrum_observatory/translations/en.json"
        )
        messages = json.loads(translations.read_text(encoding="utf-8"))
        for raw, code in (
            ("test," * 65, "invalid_receivers"),
            ("a,b,c,d,e,f,g,h,i", "too_many_receivers"),
            ("attic,  ,office", "empty_receiver_id"),
            ("attic,", "empty_receiver_id"),
            ("-office", "invalid_receiver_id"),
            ("office 1", "invalid_receiver_id"),
            ("x" * 33, "invalid_receiver_id"),
            ("office, office", "duplicate_receiver_id"),
        ):
            with (
                self.subTest(code=code, raw=raw),
                self.assertRaises(ReceiverListError) as error,
            ):
                parse_receiver_ids(raw)
            self.assertEqual(error.exception.code, code)
            self.assertNotIn(raw, str(error.exception))
            for section in ("config", "options"):
                self.assertTrue(messages[section]["error"][code])
        ids = tuple(str(i) + "x" * 31 for i in range(8))
        self.assertEqual(parse_receiver_ids(", ".join(ids)), ids)

    def test_never_seen_is_not_reported_ok_during_grace(self):
        watch = ReceiverWatch(["Probe_A"], started=10, grace=15)
        power = PowerFeed()
        before = watch.snapshot(power, 24.9, enabled=True)
        self.assertEqual(before["state"], "waiting")
        self.assertIsNone(before["fault"])
        self.assertEqual(before["receivers"][0]["state"], "waiting")
        self.assertEqual(watch.deadline(power, 24.9, enabled=True), 25)
        after = watch.snapshot(power, 25, enabled=True)
        self.assertIs(after["fault"], True)
        self.assertEqual(after["receivers"][0]["state"], "missing")
        self.assertIsNone(watch.deadline(power, 25, enabled=True))

    def test_coverage_reports_separately_from_baseline_readiness(self):
        watch = ReceiverWatch(["Probe_A"], started=10)
        power = PowerFeed()
        power.accept(frame(cadence=1), UTC, steady_now=100)
        self.assertEqual(watch.snapshot(power, 100, enabled=True)["state"], "reporting")
        self.assertIsNone(power.alarm(100))
        self.assertEqual(watch.deadline(power, 100, enabled=True), 104)
        self.assertEqual(
            watch.snapshot(power, 104, enabled=True)["receivers"][0]["state"], "stale"
        )
        self.assertIs(watch.snapshot(power, 104, enabled=True)["fault"], True)
        self.assertIsNone(power.alarm(104))

    def test_optional_empty_and_disabled_watch_never_raises_fault(self):
        power = PowerFeed()
        self.assertIsNone(
            ReceiverWatch([], started=1).snapshot(power, 300, enabled=True)["fault"]
        )
        self.assertEqual(
            ReceiverWatch(["Probe_A"], started=1).snapshot(power, 300, enabled=False)[
                "state"
            ],
            "disabled",
        )
        self.assertIsNone(
            ReceiverWatch(["Probe_A"], started=1).deadline(power, 300, enabled=False)
        )

    def test_freshness_uses_publishing_cadence_not_fft_window_length(self):
        power = PowerFeed()
        power.accept(frame(cadence=8), UTC, steady_now=100)
        self.assertEqual(power.next_expiry(100), 124)
        self.assertEqual(power.next_expiry(124), None)
        power.accept(frame(source="legacy", include_clock=False), UTC, steady_now=100)
        self.assertEqual(power.next_expiry(125), 100 + POWER_TTL)

    def test_expiry_requires_no_panel_and_does_not_assert_power_alarm(self):
        power = PowerFeed()
        watch = ReceiverWatch(("Probe_A",), started=100)
        power.accept(frame(cadence=1), UTC, steady_now=100)
        deadline = watch.deadline(power, 100, enabled=True)
        self.assertEqual(deadline, 104)
        self.assertFalse(watch.snapshot(power, 103.999, enabled=True)["fault"])
        self.assertTrue(watch.snapshot(power, deadline, enabled=True)["fault"])
        self.assertIsNone(power.alarm(deadline))
        self.assertIsNone(watch.deadline(power, deadline, enabled=True))

    def test_wall_clock_age_shortens_deadline_and_future_skew_cannot_extend_it(self):
        power = PowerFeed()
        power.accept(
            frame(source="delayed", captured=UTC - 2, cadence=1), UTC, steady_now=100
        )
        power.accept(
            frame(source="skewed", captured=UTC + 4, cadence=1), UTC, steady_now=100
        )
        self.assertEqual(power.next_expiry(100), 102)
        self.assertEqual(power.status("delayed", 102)["state"], "stale")
        self.assertEqual(power.status("skewed", 104)["state"], "stale")
        for cadence in (0.01, 40, True, float("nan")):
            with self.subTest(cadence=cadence), self.assertRaises(ValueError):
                frame(cadence=cadence)
        with self.assertRaisesRegex(ValueError, "past.*deadline"):
            frame(captured=UTC - 5, cadence=1)

    def test_expected_slot_stays_available_under_unrelated_ingest(self):
        power = PowerFeed(expected=["Probe_A"])
        for index in range(7):
            power.accept(frame(source=f"unwatched{index}"), UTC, steady_now=100)
        with self.assertRaisesRegex(ValueError, "limit"):
            power.accept(frame(source="overflow"), UTC, steady_now=100)
        power.accept(frame(), UTC, steady_now=100)
        self.assertEqual(len(power.summary(100)), 8)
        self.assertIs(
            ReceiverWatch(["Probe_A"], started=100).snapshot(power, 115, enabled=True)[
                "fault"
            ],
            False,
        )

    def test_recovery_and_unrelated_sources_do_not_mask_a_missing_expected_receiver(
        self,
    ):
        power = PowerFeed(expected=["Probe_A"])
        watch = ReceiverWatch(["Probe_A"], started=10)
        power.accept(frame(source="another"), UTC, steady_now=100)
        self.assertIs(watch.snapshot(power, 100, enabled=True)["fault"], True)
        power.accept(frame(source="probe_a"), UTC, steady_now=100)
        missing = watch.snapshot(power, 100, enabled=True)
        self.assertEqual(missing["state"], "fault")
        self.assertIs(missing["fault"], True)
        self.assertEqual(missing["reporting"], 0)
        [expected] = missing["receivers"]
        self.assertEqual((expected["id"], expected["state"]), ("Probe_A", "missing"))
        power.accept(frame(cadence=1), UTC, steady_now=101)
        self.assertIs(watch.snapshot(power, 101, enabled=True)["fault"], False)
        self.assertEqual(
            {row["id"] for row in power.summary(101)}, {"another", "probe_a", "Probe_A"}
        )
