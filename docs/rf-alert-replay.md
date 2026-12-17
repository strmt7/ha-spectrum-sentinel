# RF rise replay

This evaluates the shipped `SpectrumFrame` parser and `PowerFeed`, not a
reimplementation. It submits recorded or simulated **window power** to the
production detector with a simulated 125 ms delivery delay. It does not start
radio scans, transmit anything or send data to a Home Assistant server.

## What the replay found

| Input | Labeled events | Detected | Missed | Unmatched advisories |
| --- | ---: | ---: | ---: | ---: |
| Synthetic cases (11) | 9 | 4 | 5 | 1 |
| Digital additions on two measured backgrounds | 6 | 2 | 4 | 0 |
| Unmodified excerpts (two, 7 s each) | None | — | — | — |

Latencies in the synthetic positives were 1.625 s, 3.125 s (twice) and
6.125 s at 0.5 s, 1 s and 2 s reporting intervals, respectively. Power rises
that were too short, too weak, isolated to one bin, present during learning,
or interrupted by dropped reports were missed. Quiet and slow-drift controls
had no advisories. One deliberately ordinary sustained rise produced an
unmatched advisory. That is a false alarm for an *interference attribution*
task, not a defect in detecting a change in received power.

Both measured backgrounds detected the strong digital addition in 1.625 s;
neither detected the weak or short additions. Neither unmodified excerpt
produced an advisory. These unlabeled, short excerpts do not establish a
false-alarm rate or show that real interference was absent. The repeated tests
on each background are not independent field trials.

## Method

Each result matches an advisory to at most one event. A match requires the
measurement window to be inside the labeled event and the reported hot region
to overlap its labeled bin span. Latency is from simulated event onset to
simulated receipt of the qualifying report, not processing wall-clock time.
The counts distinguish advisory events outside labeled time from unmatched
advisories during a labeled event. Synthetic labels are fixed independently of
the reported output. No threshold, detector, or policy was tuned here.

The WSS24 authors describe an analyzer sampling the 2.4 GHz band at 100 µs
intervals in a laboratory and airport.[1] The replay uses the first 70,000
consecutive rows of each pinned CSV. It averages 5,000 samples per bin in
linear power to obtain 14 half-second windows. The actual CSV header has 79
numbered columns. The replay preserves those indices and uses an abstract
frequency grid; it does not infer the absolute RF center of a CSV column.
The strong, weak, and short additions are generated in linear power using the
first eight measured windows as the reference. The added signal is not a
recorded transmission, link outage, sensor measurement, or known cause.

## Reproduce

The synthetic replay needs only Python. It is also exercised in the unit
suite. For the measured replay, download the two exact prefixes to an empty
scratch directory using the commands below. Each download is capped at 32 MiB;
no raw recordings are distributed with Spectrum Sentinel. The parser requires
the recorded size, SHA-256, header, row shape and sample cadence.

```sh
commit=e455cf1711ad8da036b7a75729a505cfe8dff586
root="https://raw.githubusercontent.com/ttwang-szu/Wireless-Signal-Strength-on-2.4GHz-WSS24-dataset/$commit"
curl --fail --proto '=https' --max-time 60 --max-filesize 33554432 \
  --header 'Accept-Encoding: identity' --range 0-33554431 \
  --output airport.prefix "$root/B%20Small%20batch.csv"
curl --fail --proto '=https' --max-time 60 --max-filesize 33554432 \
  --header 'Accept-Encoding: identity' --range 0-33554431 \
  --output lab.prefix "$root/laboratory%20small%20batch.csv"
```

From the repository root:

```sh
python -B -m benchmarks.rf_alerts
python -B -m benchmarks.rf_alerts \
  --airport /path/to/airport.prefix --laboratory /path/to/lab.prefix
```

See the [measured and synthetic result](../benchmarks/results/rf_alert_replay_wss24.json).
For operational use, qualify actual receiver cadence, coverage, background
exposure and independently labeled RF changes. An advisory is not a burglar
alarm, direction estimate, or proof of intent. Do not test by interfering
with working networks.

## Sources

[1] <https://raw.githubusercontent.com/ttwang-szu/Wireless-Signal-Strength-on-2.4GHz-WSS24-dataset/e455cf1711ad8da036b7a75729a505cfe8dff586/README.md>
