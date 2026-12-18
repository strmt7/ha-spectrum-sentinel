# Offline link-loss benchmark

This benchmark checks one narrow question: does a small trained predictor
anticipate high reported packet loss better than carrying the latest condition
forward? It does not identify interference, diagnose an outage, run in Home
Assistant, or start any radio.

## Measurements and split

The NIST LTE/Wi-Fi coexistence study used a conducted, cabled laboratory
setup and logged actual downlink performance.[1][2][3] The adapter reads only
elapsed seconds and packet-loss percentages from four fingerprinted workbooks.
Study case B (two LTE links) fits the model. All of case C (LTE with Wi-Fi) is
held out. Case A sheets do not supply the one-second loss series used here.
The datasets share one study and are not independent sites or receivers.

For each run, a block of 20 consecutive one-second observations yields one
example. The first ten seconds supply the mean reported loss percentage. The
second ten supply the target: whether their mean is at least 5%. The benchmark
averages reported percentages, not an inferred packet-count-weighted rate.
Blocks never overlap or bridge gaps, and run aliases cannot cross topologies.
Neither elapsed time nor programmed attenuation is a predictor. The learned
risk table uses four fixed loss bins and Laplace smoothing, and abstains with
fewer than three training windows in a bin. This is not a calibrated live
confidence estimate.

## Measured result

The archive supplied 1,320 one-second observations. Fitting used 32
windows; the held-out topology supplied 32. The model scored 23 and
abstained on 9, including all seven high-loss windows in the Wi-Fi trace.
The two baselines are persistence (carry forward the previous high-loss state)
and the smoothed training prevalence. Brier is mean squared probability error;
lower is better. The first three rows use the exact same scored windows.

| Forecast | Scope | Correct / scored | Brier |
| --- | --- | --- | --- |
| Learned | Paired | 23/23 | 0.009475 |
| Persistence | Paired | 23/23 | 0.000000 |
| Training prevalence | Paired | 10/23 | 0.374868 |
| Persistence | Full | 31/32 | 0.031250 |

The learned table does **not** beat persistence. It gives the same decisions
on the supported subset with worse Brier error. It declines to score the
harder windows, including the Wi-Fi loss cases. No learned model is enabled
in the integration. A future diagnostic benchmark needs time-aligned RF and
link outcomes, independent hardware and environments, and on-air examples of
radio interference as well as non-RF faults.

## Compact model comparison on 17 December 2026

Run `python -m benchmarks.nist_loss --compact` with the same optional
dependencies. This repeats the original table and adds two experimental
full-coverage fits. The archive reader verified the same four workbooks
using 63,938 range bytes. Case B supplied 32 training windows (26 positive).
Case C supplied 32 held-out windows (19 positive). The target spans the
next ten seconds with no gap. Onset lead time cannot be inferred from this
window label.

| Model | Held-out Brier | TP / TN / FP / FN | Abstained |
| --- | ---: | --- | ---: |
| Logistic | 0.062965 | 18 / 13 / 0 / 1 | 0 |
| Decision stump | 0.030991 | 18 / 13 / 0 / 1 | 0 |
| Persistence | 0.031250 | 18 / 13 / 0 / 1 | 0 |

The logistic fit uses log1p(previous loss) divided by log1p(100), with
intercept -0.863017 and slope 4.223844. The stump split at 2.859% with
six training cases below and 26 above, giving smoothed probabilities
0.125 and 27/28. The command prints full parameters and per-run scores.
A synthetic held-out label reversal changes scores while preserving both
fits. All three methods made the same decisions. The small Brier difference
on one previously examined study does not justify promotion. These models
have no role in device scheduling, HA entities or alarms.

### Repeat run on 18 December 2026

At commit `41dc49b29e030c601d00f6265d3f0c641bcd42cf`, a separate
Python 3.14.10 environment with the pinned workbook dependencies retrained
both compact fits using the command above. The bounded archive read again
used 63,938 bytes. The 1,320 rows reproduced the split, both parameter
sets, all three Brier scores to six decimal places and every confusion
count in the table. The decision stump and persistence still missed the
same number of positives. Reusing these recordings provides no independent
validation or basis for controlling devices.

## Reproduce outside Home Assistant

Run on a separate Python 3.11+ environment. Only the NIST workbook reader
requires `requirements-benchmark.txt`; the CSV benchmark uses the standard
library. Neither is imported by the integration.

```sh
python -m pip install -r requirements-benchmark.txt
python -m benchmarks.nist_loss
python -m benchmarks.link_loss observations.csv --holdout topology-b
```

The NIST command accepts an existing verified source archive via `--archive`,
or reads just the ZIP directory and needed members from NIST's published
storage endpoint. It caps reads in both modes and refuses HTTP redirects or
a full-archive response. This execution read
63,938 range-body bytes and did not read any raw I/Q member. The adapter
verifies workbook sizes and SHA-256 fingerprints before parsing. No workbook
or observation rows are bundled in the repository.

For a CSV run, use the header `scenario,run,second,loss_pct`. Use anonymous,
uniquely assigned run IDs and a topology label that reflects the originating
setup. Seconds are integer elapsed indices at one-second cadence. A gap drops
an incomplete block; it is not filled with zeros. The JSON output includes
paired metrics and full-coverage baselines, including per-run results.

## Sources

[1] <https://www.nist.gov/data-publications/lte-and-wi-fi-coexistence-measurement-data>

[2] <https://www.nist.gov/publications/sdr-based-performance-measurement-lte-and-wlan-coexistence>

[3] <https://data.nist.gov/od/ds/ark:/88434/mds2-2789/2789_README%20v1.txt>
