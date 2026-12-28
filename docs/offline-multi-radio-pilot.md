# Offline multi-radio goodput pilot

The verified-data CLI is the only entry point that attaches the published
dataset identity. Evaluating supplied windows is useful for synthetic tests,
but cannot promote a measured pilot. The first-drop comparison must include
every eligible first drop before a pilot can pass; skipping difficult cases
cannot improve eligibility.

Can observations from other radios improve a near-term Wi-Fi quality forecast
beyond the affected link's own history? This pilot trained a small model on
measured data and tested it on recordings from a different day. It is not a
classifier for congestion causes, RF interference, jamming, theft, or intent.
Nothing in Home Assistant imports or acts on the model.

## Measurements and protocol

The CC BY 4.0 dataset by Meireles, Rodrigues, Stanciu, Aguiar and Steenkiste
records 802.11n, ac and ad links in parallel in a vehicle-to-infrastructure
experiment. The publishers used NTP and report rows at one-second
resolution.[1][2] The adapter admits only the pinned CSV: 11,281,179 bytes
and the SHA-256 recorded in the [benchmark result](../benchmarks/results/vehicle_fusion_6884095.json).
No captured frames, geographic fields, device identifiers or source rows are
published with the model. Identifiers and time are not predictors.

Train on the entire earlier day (traces `302`–`304`); hold out the later day
(traces `401`–`405`). They share a site and study; this is not an unseen-site
validation. Within a trace, ten consecutive seconds of known 802.11ac
application reporting form one non-overlapping example. The first five seconds
supply features and the next five supply the target. An unobserved ac second
breaks the segment. The positive class is future median `tghptConsumer` below
the first quartile of fit-day future medians (about 0.972 in the reported
units). This is a benchmark threshold, not a requirement for a healthy network.

- The **signal-only** model uses past ac RSSI. The **same-radio** model also uses
  past ac application goodput and MAC retry counts.
- **Multi-radio fusion** adds corresponding 802.11n and ad observations joined
  within the same trace and history interval. It keeps RSSI in dBm and the ad
  SNR in dB distinct. Medians need at least three known values per feature.
  When peers are missing, the model uses fitted means and presence flags; it
  abstains if required ac features or both complete peer groups are absent.
- Ambiguous signal placeholders are not measurements. Retry counts are used
  only for seconds with received bytes; they are not packet-loss estimates.
  Reported application goodput of zero is retained when the consumer is known
  active. Channel utilization is excluded: the publishers approximated it for
  n/ac in the held-out traces.[2]
- L2 logistic regression, fit-day standardization and fixed decision threshold
  0.5 are used for the three learned variants. The exported numeric parameters
  reproduce the trainer's scores; they are not a calibrated confidence claim.[3][5]

A separate real testbed has association, channel load, RTT and iperf data, but
its published aggregation forward-fills lower-rate reports.[4] The sampled
schema did not establish the original timestamp of every feature. It was not
used to claim an independently timed host-state feature or merged into this fit.

## Held-out result

The first day provided 870 windows, of which 596 supported the fusion fit.
The second provided 678, with 11 low-goodput windows across two of five traces.
Fusion scored 675 (one of the three abstentions was low-goodput). The first
four rows below compare exactly those same 675 windows, with ten positives.
Brier is mean squared probability error; lower is better.[5]

| Method | Scope | Brier | True alerts | False alerts | First drops flagged |
| --- | --- | ---: | ---: | ---: | ---: |
| Persistence | Paired | 0.00889 | 5 | 1 | 0/5 |
| Signal only | Paired | 0.03825 | 10 | 42 | 5/5 |
| Same radio, multiple measures | Paired | 0.02288 | 7 | 15 | 2/5 |
| Multi-radio fusion | Paired | 0.02456 | 7 | 17 | 2/5 |
| Persistence | All 678 | 0.01180 | 6 | 3 | 0/5 |

A first drop here means the past median was not low and the future median was
low, not that the cause was identified. In the timing control's 670 paired
windows, using peer inputs from ten seconds earlier, while retaining current
ac history, yielded Brier 0.02089 versus 0.02475 with the aligned peers.
That comparison does not show an advantage for the measured alignment.

**Decision: not promoted.** The fixed pilot gate required at least 80% coverage,
a Brier reduction of 0.01 against the best paired baseline, and no loss in
paired first-drop recall against the alternatives. Fusion improved recall over
persistence but produced more false alerts and did not improve Brier. Only a
few positive episodes and one held-out day are available, so this result does
not determine whether fusion helps in other environments.

## Reproduce

Use a separate Python 3.14 environment, not the Home Assistant interpreter.
This optional command reads the public CSV and writes numeric JSON to a new
file. Use `--csv` with an exact local copy to run offline instead.

```sh
python -m pip install -r requirements-fusion.txt
python -W error -m benchmarks.vehicle_fusion --download --model-out model.json > metrics.json
```

The [result](../benchmarks/results/vehicle_fusion_6884095.json) includes the
model parameters, the full-coverage and paired comparisons, and per-trace
results. It does not include GPS, device names, raw samples, or a serialized
Python object. The `--download` path rejects redirects and mismatched file bytes.

On 28 December 2026 a clean Windows x64 run with Python 3.14.11,
NumPy 2.6.0 and scikit-learn 1.10.0 reproduced the saved model and
metrics. The historical record retains NumPy 2.5.5 and `C=1.0`.
The trainer uses [the equivalent `alpha=1.0`](https://scikit-learn.org/stable/whats_new/v1.10.html)
to avoid a deprecation warning. The two fits on NumPy 2.6.0 produced
byte-identical model files and byte-identical metric reports. The
decision to keep the pilot offline stands.

Compare both outputs with the original record. Exact equality here
checks reproduction on a matching platform. Results from other math
libraries or architectures can differ in the last decimal places.

```python
import json
from pathlib import Path


def load(path):
    return json.loads(Path(path).read_bytes())


reference = load("benchmarks/results/vehicle_fusion_6884095.json")
assert load("model.json") == reference["artifact"]
assert load("metrics.json") == reference["metrics"]
```

## Requirements for broader diagnosis

Add independently timestamped network, host and receiver-health inputs before
asking a model to distinguish packet delivery problems from an RF rise. Join
observations by documented scope and overlapping intervals, label stale and
absent sources, and preserve whether each reading is measured, reported or
inferred. Verify non-RF outages and ordinary contention as well as RF events
on additional independent sites and receiver families. An advisory may report
observed changes and suggest passive checks; it must not identify a person or
infer intent, and it must not operate a radio.

## Sources

[1] <https://zenodo.org/records/6884095>

[2] <https://zenodo.org/api/records/6884095/files/README.md/content>

[3] <https://scikit-learn.org/stable/modules/generated/sklearn.linear_model.LogisticRegression.html>

[4] <https://zenodo.org/api/records/20706738>

[5] <https://scikit-learn.org/stable/modules/calibration.html>
