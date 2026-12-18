"""Shared fixture clock, labels and wire check for offline FFT replays."""

import json

from collectors.ath_fft import survey_report
from custom_components.spectrum_observatory.sweeps import Sweep

SOURCE_REF = "93eb01e6a653917819a2e46e8561b3026625016a"
HT20_OFFSETS = (-9, -6, -3, -1, 1, 3, 6, 9)
HT40_OFFSETS = (-19, -15, -11, -7, -3, -1, 1, 3, 7, 11, 15, 19)


def verified_peak(sample):
    """Round-trip through the actual wire contract with a fixed test clock."""
    report = survey_report(sample, "offline_fixture", "2000-01-01T00:00:00Z")
    wire = json.loads(json.dumps(report, allow_nan=False))
    detail = Sweep.from_json(wire, 946684800).detail(946684800)
    count = len(sample.values_db)
    low = sample.first_bin_hz - sample.step_hz / 2
    if (
        detail["backend"] != sample.backend
        or detail["unit"] != "dB relative"
        or detail["peak_hz"] != sample.peak_hz
        or detail["peak_db"] != 0
        or detail["segments"]
        != [[low, low + count * sample.step_hz, 946684800, list(sample.values_db)]]
    ):
        raise ValueError("FFT survey changed during the JSON round trip")
    return detail["peak_hz"]
