"""Bounded OBS-3 workload for before/after source checkouts."""

import json
import resource
import time
from statistics import median, quantiles

from custom_components.spectrum_observatory.radio_telemetry import RadioTelemetry


def measure(offset):
    feed = RadioTelemetry()
    now = 1800000000
    for source in range(8):
        for index in range(32):
            feed.accept(
                dict(
                    kind="radio_telemetry",
                    version=1,
                    source=f"route-{source}",
                    medium="fixture",
                    measured_at=now - 31 + index,
                    window_s=40,
                    center_hz=2400000000,
                    bandwidth_hz=2000000,
                    metrics={"snr_db": 0},
                ),
                now,
                100,
            )
    times = [now - offset - j / (3 if offset else 1) for j in range(24)]
    for hz in (2400000000, 915000000):
        samples = []
        for i in range(210):
            start = time.perf_counter_ns()
            rows = [feed.matching_rise(at, hz, now=now, steady=100) for at in times]
            elapsed = time.perf_counter_ns() - start
            if i >= 10:
                samples.append(elapsed / 1e6)
        assert all(len(row) == (8 if hz == 2400000000 else 0) for row in rows)
        print(hz, round(median(samples), 4), round(quantiles(samples, n=20)[18], 4))
        if hasattr(feed, "review"):
            event = {
                "measured_at": times[-1],
                "frequency_hz": hz,
            }
            decision = feed.decision(event, now, 100)
            matched, review = feed.review(event, decision, now, 100)
            assert matched == rows[-1]
            print("review bytes", len(json.dumps(review, separators=(",", ":"))))
    print("peak KiB", resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)


if __name__ == "__main__":
    measure(0)
    measure(31)
