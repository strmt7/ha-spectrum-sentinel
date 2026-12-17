# Diagnostic quality and comparative benchmarks

Spectrum Sentinel aims to diagnose radio and network problems without taking
control of shared devices. Comparable projects already do substantial parts
of this job. The capabilities below come from project documentation. See
[comparative evidence](comparative-evidence.md) for the measured payload
benchmark and for comparisons that remain open.

- **SigRift** is the closest broad comparison. It combines SDR classification,
  learned frequency baselines, alerts, and Wi-Fi, Bluetooth and Zigbee
  observations. Its published classifier was trained on synthetic signals and
  has not been validated against real captures.[1][2]
- **Sniff-Sight** combines a live 2.4 GHz spectrum and waterfall with an
  IEEE 802.15.4 packet view on a common timeline. It supports user labeling of
  bursts and requires its compatible capture hardware.[3]
- **The ESP32 Home Assistant detector** is a focused example of dedicated
  2.4/5 GHz FFT-based monitoring with Home Assistant delivery via MQTT.[4]
- **Kismet** is a reference for multi-source capture, not a safe acquisition
  default for an in-service Wi-Fi adapter. Its Linux Wi-Fi capture uses
  monitor mode and can change interface or channel state.[5]
- **Chanalyzer with Wi-Spy** is a reference for visually comparing Wi-Fi
  observations with independently measured RF energy and a waterfall.[6]

## When a source may be used

- **Existing cache, inventory or counters:** Read available data without
  changing settings. This does not reveal a full spectrum or prove a fault.
- **Existing external radio aggregate:** Accept a versioned, bounded report
  without polling the source. It is not an independent band power measurement.
- **Documented RF bins or I/Q:** Prefer an existing output. Acquire directly
  only on an explicitly dedicated receive device. Coverage is limited to the
  measured frequencies and time.
- **No safe, supported input:** Leave the hardware alone and report a coverage
  gap, not an all-clear.

No automatic activation, channel hopping, firmware changes, exclusive opens
of shared receivers or transmission are permitted on the shared-device path.
A dedicated collector is separate from this path. Any claim of bounded
impact for direct capture needs a measured CPU, memory, I/O and sample-rate
budget for the supported configuration. A missed window stays a gap.

## Measure before claiming an advantage

Use the same labeled workload and report capture bandwidth, receivers,
firmware, sample-rate and time coverage alongside results. Set targets before
testing. Benchmark each competitor only where it supports the same task.

- **Shared-device impact:** Zero configuration changes or radio-control calls.
  Compare CPU, memory, I/O, and link loss and latency with and without
  collection.
- **Coverage accuracy:** Check reported band/time coverage, receiver outages,
  stale windows and gaps. Unobserved cases are not true negatives.
- **Interference advisories:** Measure delay from labeled onset, missed
  episodes, and false advisories per monitored receiver-day. Report duration
  and coverage, not just aggregate accuracy.
- **Diagnostics:** Distinguish evidence consistent with RF interference,
  ordinary congestion, link or receiver failure, and insufficient evidence.
  Report confusion and abstention rates by receiver family.
- **Confidence:** Compare calibrated confidence with outcomes on unseen
  captures. Report calibration and false high-confidence diagnoses.
- **Usability:** Time how long it takes to identify the affected band, source,
  supporting evidence and missing coverage on desktop and mobile.

## Small local model

No trained diagnostic classifier ships with this version. Start with a small
CPU model and a simple baseline, not a language model deciding from dashboard
text. Use compact features from timestamped summaries: RF change relative to
the same receiver's baseline, busy time, link RSSI/SNR, loss and retry rates,
and missing-source flags. Keep measurement definitions and coverage explicit.

The [offline loss benchmark](offline-loss-benchmark.md) is an initial check
of one predictability question with real measured outcomes. It is not an
interference classifier. Its learned table did not beat persistence on the
held-out topology and is not promoted to the live path.
The [multi-radio pilot](offline-multi-radio-pilot.md) measures whether combined
Wi-Fi link and application observations help predict near-term goodput. It
compares single-radio and multi-radio models with persistence on a held-out
recording day and keeps model parameters and aggregate results offline.

Train and calibrate offline on separate labeled recordings, and evaluate on
held-out sites, time periods and receiver families. Fit calibration on data
independent of the classifier training data.[7] Synthetic data can test the
pipeline, not establish real-world accuracy. When inputs are missing, outside
the validation domain, or do not support the conclusion, report insufficient
evidence. Report reasons and data age with each conclusion. Never infer intent
or issue any radio-control action from a diagnosis.

## Sources

[1] <https://raw.githubusercontent.com/SigRift/SigRift/main/README.md>

[2] <https://raw.githubusercontent.com/SigRift/SigRift/main/docs/detection-coverage.md>

[3] <https://raw.githubusercontent.com/z2labs/Sniff-Sight/main/README.md>

[4] <https://raw.githubusercontent.com/TheDigital1/ESP-WiFi-Jam-Detector/main/README.md>

[5] <https://www.kismetwireless.net/docs/readme/datasources/wifi-linux>

[6] <https://support.metageek.com/hc/en-us/articles/201872824-Chanalyzer-Wi-Spy-User-Guide>

[7] <https://scikit-learn.org/stable/modules/calibration.html>
