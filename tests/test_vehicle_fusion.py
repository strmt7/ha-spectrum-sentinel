"""The measured-data fusion pilot must not turn gaps into evidence."""

import unittest
from dataclasses import replace
from unittest.mock import patch

import benchmarks.vehicle_fusion as vf
from benchmarks.vehicle_fusion import (
    FEATURES,
    Observation,
    Window,
    make_windows,
    parse_rows,
    score_metrics,
    split_by_day,
)


def sightings(*, trace="302", start=0, second_count=20):
    for second in range(start, start + second_count):
        for radio, signal in (("ac", -65.0), ("n", -75.0), ("ad", 16.0)):
            # The network outcome changes after the first history window.
            goodput = 40.0 if radio != "ac" or second < start + 5 else 4.0
            yield Observation(trace, second, radio, goodput, signal, 2.0)


def _pilot_csv(missing="402"):
    # Fit targets [0, 2, 2] give an inclusive first quartile of 1.
    # Both 401's first window and 402 are first drops.
    # 405 is already low in its history, so it is not a first drop.
    cases = (
        ("302", 0, 1, 0, -65),
        ("303", 0, 1, 2, -55),
        ("304", 0, 1, 2, -55),
        ("401", 0, 1, 0, -65),
        ("401", 10, 1, 2, -55),
        ("402", 0, 1, 0, -65),
        ("403", 0, 1, 1, -55),
        ("404", 0, 1, 2, -55),
        ("405", 0, 0, 0, -65),
    )
    rows = [
        "traceNr,systime,wifiType,isIperfOn,isInLap,tghptConsumer,"
        "rssiMean,snrMean,nRetries,nBytesReceived"
    ]
    for trace, start, past, future, signal in cases:
        for offset in range(10):
            second = 1234567890 + start + offset
            value = past if offset < 5 else future
            rows.append(f"{trace},{second}.0,ac,1,1,{value},{signal},0,2,100")
            if trace != missing and offset < 5:
                rows.append(f"{trace},{second}.0,n,1,1,1,-70,0,2,100")
    return ("\n".join(rows) + "\n").encode("ascii")


def _fixed_fit(mode, examples, cutoff):
    # Real scorer and vector handling; no external trainer or randomness.
    fields = vf.MODES[mode]
    model = vf.Logistic(
        fields,
        tuple(-60.0 if k == "ac_rssi_dbm" else 0.0 for k in fields),
        (1.0,) * len(fields),
        tuple(-1.0 if mode == "fusion" and k == "ac_rssi_dbm" else 0.0 for k in fields),
        0.0,
    )
    return model, sum(w.vector(mode) is not None for w in examples)


class VehicleFusionTests(unittest.TestCase):
    def test_supplied_windows_do_not_claim_verified_csv_or_gain_promotion(self):
        windows = make_windows(parse_rows(_pilot_csv(missing="405").decode("ascii")))
        with patch.object(vf, "_fit", side_effect=_fixed_fit):
            report, _ = vf.evaluate(windows)
        self.assertNotIn("source_doi", report)
        self.assertNotIn("source_sha256", report)
        self.assertFalse(report["passes_pilot_gate"])

    def test_abstaining_on_a_first_drop_cannot_satisfy_the_paired_gate(self):
        windows = make_windows(parse_rows(_pilot_csv(missing="402").decode("ascii")))
        with patch.object(vf, "_fit", side_effect=_fixed_fit):
            report, _ = vf.evaluate(windows)
        self.assertGreater(
            report["full_holdout"]["fusion"]["onsets"],
            report["paired_holdout"]["fusion"]["onsets"],
        )
        self.assertFalse(report["meets_metric_gate"])

    def test_radio_metrics_align_only_inside_the_same_history(self):
        rows = list(sightings(second_count=10))
        [original] = make_windows(rows)
        changed = [
            replace(r, signal=99.0, goodput=400.0, retries=1000.0)
            if r.second >= 5 and r.radio != "ac"
            else r
            for r in rows
        ]
        [candidate] = make_windows(changed)
        self.assertEqual(original, candidate)
        self.assertEqual(candidate.history["ac_goodput"], 40.0)
        self.assertEqual(candidate.history["n_goodput"], 40.0)
        self.assertEqual(candidate.history["ad_snr_db"], 16.0)
        self.assertEqual(candidate.future_goodput, 4.0)

    def test_no_peer_rows_do_not_become_a_zero_signal(self):
        rows = [r for r in sightings(second_count=10) if r.radio == "ac"]
        [window] = make_windows(rows)
        self.assertIsNone(window.history["n_rssi_dbm"])
        self.assertIsNone(window.history["ad_goodput"])
        self.assertIsNone(window.vector("fusion"))
        self.assertIsNotNone(window.vector("same_radio"))

    def test_a_peer_from_a_different_trace_does_not_fill_a_gap(self):
        rows = [
            r if r.radio == "ac" else replace(r, trace="303")
            for r in sightings(second_count=10)
        ]
        [window] = make_windows(rows)
        self.assertIsNone(window.vector("fusion"))

    def test_windows_do_not_cross_a_gap_or_overlap(self):
        rows = [r for r in sightings(second_count=24) if r.second != 10]
        windows = make_windows(rows)
        self.assertEqual([w.start for w in windows], [0, 11])
        self.assertEqual([w.trace for w in windows], ["302", "302"])

    def test_duplicate_radio_at_the_same_second_fails(self):
        rows = list(sightings(second_count=10))
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            make_windows([*rows, rows[0]])

    def test_holdout_is_a_whole_recording_day(self):
        windows = [
            Window(t, 0, {k: None for k in FEATURES}, 0.0)
            for t in ("402", "302", "304")
        ]
        fit, test = split_by_day(windows)
        self.assertEqual([w.trace for w in fit], ["302", "304"])
        self.assertEqual([w.trace for w in test], ["402"])
        with self.assertRaises(ValueError):
            split_by_day([*windows, replace(windows[0], trace="999")])

    def test_parser_whitelists_selected_fields_and_preserves_reported_zero(self):
        header = "traceNr,systime,wifiType,isIperfOn,isInLap,tghptConsumer,rssiMean,snrMean,nRetries,nBytesReceived,receiverId,channelUtil\n"
        body = "302,1234567890.0,ac,1,1,0,-100,-100,0,0,fixture-id,95\n"
        [r] = list(parse_rows(header + body))
        self.assertEqual(r, Observation("302", 1234567890, "ac", 0.0, None, None))
        self.assertEqual(list(parse_rows(header + body.replace(",1,1,", ",0,1,"))), [])
        with self.assertRaises(ValueError):
            list(parse_rows(header + body.replace("1234567890.0", "1234567890.25")))

    def test_abstentions_are_reported_and_not_counted_as_healthy(self):
        summary = score_metrics([1, 0, 1], [0.9, 0.1, None], [True, False, True])
        self.assertEqual(summary["eligible"], 3)
        self.assertEqual(summary["scored"], 2)
        self.assertEqual(summary["abstained_low_goodput"], 1)
        self.assertEqual(summary["onsets"], 2)
        self.assertEqual(summary["onsets_flagged"], 1)
        self.assertAlmostEqual(summary["brier"], 0.01)
