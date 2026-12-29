# Receivers and measurements

Start with the readings Home Assistant already has. Check [Sources](panel-guide.md#receiver-reports)
before deciding whether you need a separate receiver. These instructions
follow the development version. [Check the version you installed](../README.md#which-version-do-i-have)
before choosing a collector.

| If you have | Start here |
| --- | --- |
| Home Assistant sensors, radios or proxies | [What each source can measure](#what-each-source-can-measure) |
| A bridge with existing measurements | [Passive telemetry](#passive-telemetry-from-other-radios) |
| A separate Linux host or dedicated receiver | [Optional collectors](#optional-collectors) |
| A CSV sweep, SigMF capture or Wi-Fi FFT recording | [Wideband surveys](#wideband-surveys) |
| Your own sender | [Collector payloads](#collector-payloads) and [receiver keys](../SECURITY.md) |

Use dedicated hardware for capture. Leave the radios that run your home
connected and under their existing management. If a sender stops
reporting, [check its status](panel-guide.md#when-a-receiver-stops-reporting)
before interpreting a change in power.

## What each source can measure

- **Existing HA Bluetooth:** Count of recent Bluetooth addresses, scanner count, median and
  strongest RSSI, plus up to 20 minutes of anonymous signal history. Uses
  the HA discovery cache, including reports already
  received from compatible proxies. No new scanners, active scan requests,
  packet contents or per-channel energy.[^2] After a detected host suspend,
  the [Bluetooth window](bluetooth-scanner-paths.md#suspend-and-cache-recovery)
  starts again with newer cache records.
- **Local or relayed Linux Wi-Fi:** Cached access points and signal by primary
  frequency. Adapters can report dBm or a relative value out of 100.
  Operating-channel busy time and noise appear when the driver provides them. Home Assistant reads the Linux `nl80211` cache directly, even with `iw`
  installed. It uses `iw` only when Python lacks the required socket API. No scan is triggered and no radio settings are
  changed.[^3][^9][^16] Use a Linux relay if Core can't see the device or read the
  cache.
- **Dedicated SoapySDR receiver:** FFT bin mean and held peak, reference trace,
  waterfall and sustained rises; burst or continuous reports. Requires a
  compatible receive driver, a suitable antenna and a supported tuning
  range/sample rate. The supplied collector uses the standard SoapySDR RX stream
  and reports relative power, not calibrated dBm.[^4][^5]
  The [Linux collector image](soapy-collector-container.md) packages the
  native dependencies and starts with a software check that does not open a radio.
- **Stock `rtl_power` or `hackrf_sweep` CSV:** Sequential power survey, measured
  bandwidth versus total span, unmeasured gaps, and band zoom. Use a dedicated
  tuner and one CSV reporting interval or sweep. The bridge reads the output of
  the native tools; it doesn't open, configure, or retune a radio. The values
  are reported as uncalibrated dB relative.[^12][^13][^14]
- **SigMF I/Q recordings:** Import power from compatible captures without a
  vendor SDK on the import host. The bridge keeps original measurement time
  and does not operate the receiver or feed the live alert.[^19][^20]
- **Other power source:** The same measurements and UI through the scoped JSON
  input. A receiver or adapter that supplies a documented stream of
  frequency-bin powers can translate it into the [collector format](#collector-payloads). Ordinary RSSI and
  AP counts are not valid spectrum input.
- **Other radio telemetry:** A trusted relay can submit existing link and
  channel metrics for any medium. Reports keep their source, units, reporting
  window and freshness. They are never interpreted as spectrum bins.

Some dedicated USB Wi-Fi adapters can expose actual I/Q through a separate
receiver driver. Kismet documents a SoapySDR path for specific MediaTek
MT7921AU/MT7925 hardware.[^6] It is a **candidate** for the Soapy collector, not
a verified or automatic conversion. Exact hardware, firmware and driver matter.
Never replace or detach the driver for the adapter carrying Home Assistant’s
network. An SDR can observe energy from supported bands used by Zigbee, Thread,
other ISM protocols or non-decoded signals; it does not decode them here or
cover every band at once.

### Compatibility and comparisons

See the [comparison and hardware guide](evidence/competitive-review/README.md).

See [how we test compatibility without owning every adapter](evidence/device-compatibility/README.md)
for test methods, evidence limits and a guide to reporting device differences.

**How this compares:** Kismet's Wi-Fi source is built for packet capture;
QSpectrumAnalyzer already offers multiple SDR backends and a waterfall.[^7][^8]
This integration's focus is combining managed Wi-Fi caches, HA Bluetooth
proxies, and measured power without repurposing in-service radios, then making a
sustained change and missing coverage visible to HA automations. It does not
replace a protocol sniffer or a lab spectrum analyzer. Hardware compatibility,
sensitivity and latency have not been benchmarked against other products.
See [comparison and diagnostic benchmarks](diagnostics-quality.md) for
other projects and the criteria for claiming better performance.
The [matched Bluetooth payload benchmark](comparative-evidence.md)
measures a specific diagnostic advantage rather than ranking unlike hardware.
The [offline loss benchmark](offline-loss-benchmark.md) tests one small
predictor on public lab measurements without deploying it or opening a radio.
The [multi-radio pilot](offline-multi-radio-pilot.md) combines measured
link, application and peer-radio observations. It was not enabled as a live
diagnostic because it did not beat persistence on the held-out recordings.

The [receiver architecture](receiver-architecture.md) defines how new
adapters report capabilities without a model allowlist, and how a future
host broker could wake or scan an explicitly dedicated receiver. The included
reference planner is an offline proof; it does not change the integration's
passive behavior.

## Passive telemetry from other radios

An existing receiver, hub or authorized bridge can push an aggregate it already
has. This path opens no radio and makes no scan, poll, connection, or tuning
request to the source. It accepts IEEE 802.15.4, sub-GHz, cellular, Wi-Fi and
other sources through the same contract, provided the source exports the named
metrics. It does not turn a device without telemetry into a receiver.

Use `POST /api/spectrum_observatory/telemetry` with
`Content-Type: application/json` and the existing `X-Spectrum-Key` header.
Send only through a trusted relay: the collector key also authorizes RF power
submissions on the separate `/power` endpoint. Do not hand it to an untrusted
sensor. Replace the example timestamp with the actual end of the observation,
not the time the relay forwards it.

```json
{
  "kind": "radio_telemetry",
  "version": 1,
  "source": "example-bridge",
  "medium": "ieee802154",
  "measured_at": 1800000000,
  "center_hz": 2440000000,
  "bandwidth_hz": 2000000,
  "window_s": 10,
  "metrics": {"rssi_dbm": -74, "lqi": 170, "retry_pct": 3}
}
```

Use an anonymous source and medium label (letters, digits, hyphens and
underscores, at most 32 characters each; start with a letter or digit). The
optional `center_hz` is a **reported channel**, not measured bandwidth.
The optional `bandwidth_hz` is the full width of that reported channel. Send
it only with a center, and only when the producer knows the width. Both fields
are integer Hz. The integration does not infer a width from the medium.
Send a nonempty subset of `rssi_dbm`, `snr_db`, `noise_dbm`, `lqi`,
`busy_pct`, `retry_pct` and `loss_pct`. Percentages require a `window_s`
between 0.001 and 300 seconds. Compare LQI and vendor-estimated noise only
where the producing receiver documents their meaning. Do not send packet
payloads, SSIDs, MAC addresses or raw samples through this input.

Keep reports infrequent, for example every 5–10 seconds if new data exists.
The telemetry endpoint accepts bodies of at most 2 KiB and has its own
eight-request-per-second limit, separate from the RF spectrum input. The
integration shows one current aggregate per source for up to eight sources.
It hides values once the observation is 45 seconds old. Within one loaded
instance, reusing an old timestamp fails even after a source loses its slot.
See [clock corrections and cached bridge data](evidence/external-radio/README.md#clock-corrections-and-cached-bridge-data).
Zero is a reading. Stale or missing values remain unknown.
On **Overview**, select the report count under **External radios** to
jump to the first current report. When there’s no activity chart or signal
sensor, Overview shows the first three current reports. Choose a source
name to open its row in the table. Select **Show all** to see up to eight
current reports. Neither action asks a radio for new data.

In **Sources → Radio readings**, open **What do these readings mean?**
for an explanation of the numbers on screen. **Radio label** is the name
the sender supplies in `medium`. Check **Last report** for the time window
behind each percentage. The reported channel and its width don’t measure
power across a band or trigger sustained-power advisories.
See [display behavior and verification](evidence/external-radio/README.md).

For related events, see [how reports are matched](panel-guide.md#reported-overlap-with-recent-rf-rises).

## Optional collectors

Run these commands from the extracted project directory, on a separate collector
host or test machine. The Wi-Fi relay needs Python 3.11+ on Linux and a kernel
that exposes the adapter in that namespace. The relay uses the same reader as Home Assistant.
Neither retries a denied kernel read through `iw`. The SDR relay
additionally requires NumPy, SoapySDR Python bindings, and the relevant Soapy
driver in that Python environment. Install those using the operating system's
supported package method on the collector only. The integration itself has no
third-party requirements beyond Home Assistant.

The native Wi-Fi backend opens a bounded local Generic Netlink socket. It dumps
already registered families, then uses only interface, scan-cache, and survey
dumps; it doesn't send scan triggers, request module loading, or change
interface modes.[^15][^16][^17] It uses private-data-free interface labels based on
kernel interface indexes and handles failed or interrupted dumps as unavailable.
Coverage is still limited to what the kernel and driver already expose. Wi-Fi
cache readings do not measure RF power across a spectrum.

Inspect without sending anything:

```sh
python -m collectors.wifi_cache --source wifi_probe --stdout --once
python -m collectors.soapy_rx --help
```

On a Linux relay, add `--station-links` to the Wi-Fi command to include
existing managed connections. The default interval becomes 20 seconds.
Look under **Wi-Fi links** for the relay name, driver signals and transmit
counters. Remove the flag to return to cache-only reporting.
See [relay support and privacy](local-wifi-links.md#linux-relays).

The SoapySDR collector requires an explicit unique selector, RX tuning and fixed
gain for the dedicated receiver. Check supported values in the receiver's
documentation and Soapy driver. `--stdout --once` provides a single local
measurement with no network access. The example center frequency is only
appropriate for a receiver and antenna that support it. Re-tuning, gain, antenna
or sample-rate changes require a fresh baseline. The development collector
and integration together restart learning when the requested burst gain,
RX channel, sample format, conversion scale or driver-reported gain stages
change. Stage readings are taken once during burst setup. Continuous capture
already uses a new session on restart. Change the source ID or reload the
integration after an antenna or hardware change, for older versions, or if
the actual gain changes independently. Do not run a collector against the
radio carrying your network.

In the integration options, open **External receivers** and turn on
**Allow external receiver reports**. Generate a high-entropy key with
`python -c "import secrets; print(secrets.token_urlsafe(32))"` locally. Enter it
in the options and provide it to the collector as `SPECTRUM_COLLECTOR_KEY`
through a local secret file or service environment. The integration stores only
a SHA-256 digest. The key grants report submission, not access to HA or to the
dashboard. Use HTTPS; confirm TLS certificates normally. The bundled clients do
not follow redirects or use proxies. Plain HTTP is available only with explicit
opt-in and a literal loopback IP for local testing. Do not expose the collector
route to the public internet; on a public reverse proxy block the route
externally.

```sh
python -m collectors.wifi_cache --source wifi_probe --ha-url https://ha.example

python -m collectors.soapy_rx --device 'driver=rtlsdr,serial=YOUR_SERIAL' \
  --source ism_receiver --center-hz 915000000 --rate-hz 2048000 --gain-db 20 \
  --continuous --window-s 1 --ha-url https://ha.example
```

**Continuous RX** keeps the stream active at one tuned center and summarizes
0.5–5 seconds of samples per report (one second by default), with the requested
duration rounded up to complete FFT blocks. It still needs a driver and host
that can sustain the chosen sample rate. It drops incomplete windows instead
of padding them. It checks read failures, abrupt
endings and, where the driver supplies timestamps, timing
discontinuities.[^10][^11] When uploads fall behind, the latest pending report
replaces the older one. Home Assistant marks missing reports and does not count
a rise across a known gap. It cannot guarantee that every loss was reported by
the receiver. When timestamps are present, continuity is checked against the
cumulative sample count, including reads that omit timestamps. The collector
discards windows that fall persistently behind their nominal sample schedule.
If the driver supports only snapshots, omit `--continuous` to use spaced
bursts; short signals can fall between them.

The example does not cover an entire band. Both modes apply a Hann window and a
fast Fourier transform (FFT) to received I/Q samples. They average linear power
before converting to dB, keep the highest short-FFT reading per bin in a
separate peak trace, and discard FFT edge bins. Use one source ID per physical
capture configuration and synchronized clocks. A calibrated receiver may submit
dBm; do not sum or compare raw dBFS across different receivers. The integration
does not retain raw I/Q, MAC addresses, SSIDs or BLE payloads. Home Assistant's
Recorder may retain aggregate entity states and RF events according to its
configuration. The sidebar histories and baseline live in memory and reset on
reload.

The live collector prefers `CF32`. If the driver explicitly lists other
formats but not `CF32`, the collector can read `CF64`, `CS32`, `CS16` or `CS8`
using buffers sized for that advertised encoding.[^21][^22] If none are available,
it also accepts [unsigned I/Q](receiver-compatibility-testing.md#unsigned-iq)
in `CU8`, `CU16` or `CU32` with standard offset binary. Newer Python bindings
can expose native format and full scale together. When the reported native
format matches the chosen encoding, the collector uses that scale, including
for [native CF32](receiver-compatibility-testing.md#native-sample-scale).[^23]
Otherwise integer formats use storage width as the numerical reference and both integer and
`CF64` fallbacks report dB relative. A driver with no format list retains the
existing `CF32` behavior. The collector does not guess packed sample layouts.
The [burst settings check](receiver-compatibility-testing.md#burst-power-reference)
covers reported settings only. The collector stops before stream setup if
advertised gain control cannot confirm manual mode or if advertised burst
gain stages return incomplete or invalid values. Drivers without named stages
retain the requested-gain check.

## Wideband surveys

Use this mode to survey more than one tuned range and decide which ranges
warrant continuous monitoring. On a dedicated receiver and a test machine, stock
`rtl_power -1` saves a single reporting interval and
`hackrf_sweep -1 -r survey.csv` saves one sweep, using the frequency and
resolution options documented by those tools.[^12][^13][^14] Do not attach or
reconfigure a working network adapter. Import the resulting CSV, not raw I/Q. No
SDR drivers or NumPy are needed on the import host. For example, to validate a
stock `hackrf_sweep` capture made on a machine whose clock used UTC:

```sh
python -m collectors.sweep_csv --format hackrf_sweep --source rf_survey \
  --input survey.csv --utc-offset Z --stdout
```

Use `--format rtl_power` for the stock RTL-SDR tool. Set `--utc-offset` to the
offset **at capture time**, e.g. `--utc-offset=+02:00`; the CSV timestamps don't
encode a zone.[^12][^13] `--input -` reads one complete CSV from stdin. To deliver
it to a disposable HA instance with the collector feed enabled, use
`--ha-url https://ha.example` instead of `--stdout` and set the same scoped
collector key used by the other relays. Old files can be inspected with
`--stdout` but are not uploaded as fresh measurements.

Input limits are 1,536 segments and 4,096 power bins per report. Choose a
smaller span or coarser resolution if a capture exceeds them. The parser checks
each declared width and bin count against its interval, allowing for the CSV
writers' rounding. Stock `rtl_power` can write its last FFT bin twice.[^12] The
importer removes the repeated value only when the two literals match and only
the shorter row fits. It rejects ambiguous geometry, duplicate segments,
multiple RTL reporting intervals and nonfinite values instead of guessing.
Overlapping ranges with different edges remain separate and count once toward
measured bandwidth. If segments overlap, use **Measured bin** to pick a
reading and **Isolate segment** to inspect its range, peak and timing.
**Show all segments** restores the combined view at the same bin, even
if another segment has a reading at the same frequency.

The cursor shows each bin's nominal width. When widths
vary, the panel shows the narrowest and widest bins in the selected range.
Match widths, gain, receiver and processing settings before comparing noise
levels. A wider bin can include more noise. The reported width describes
the frequency grid and does not establish receiver calibration.
Sweeps measure different ranges at different times; a strong bin does not prove
a simultaneous, sustained or malicious event.

### Portable SigMF captures

Use the paired `.sigmf-meta` and `.sigmf-data` files from a receiver or recording
tool that exports SigMF 1.x. On the import host this requires Python and NumPy,
not SoapySDR or a connected radio. The bridge needs the sample rate, selected
capture's center frequency, and its UTC `core:datetime`. It supports complex
8-, 16-, and 32-bit signed or unsigned integers and 32- or 64-bit floats in the
defined byte orders. It reads I then Q, honors `core:offset`, and can select a
channel from interleaved data.[^19][^20]

```sh
python -m collectors.sigmf_survey --meta capture.sigmf-meta \
  --source recording --stdout
```

To see all distinct tunings from one recording in a single survey, add
`--all-captures`. Each capture needs its own center frequency, UTC timestamp
and at least one full FFT block. The bridge keeps each timestamp with its
range and emits nothing if any capture fails. Capture times must span less
than 120 seconds even for offline output. For repeated tunings, use
`--capture-index` to choose one occurrence instead.

The 4,096-bin limit allows 39 captures at FFT size 128, 19 at 256 or 9 at
512. Each gets up to `--averages` whole blocks, capped at 64 divided by
the capture count and rounded down. Unused blocks stay unused. See the
[retune tests](evidence/rx-1/README.md#multi-capture-sigmf-surveys).

The default is the first capture and first channel. Use zero-based
`--capture-index` or `--channel` to select another. The bridge analyzes up to
64 complete FFT blocks from the selected capture's start without crossing a
retune. It accepts metadata up to 512 KiB and up to 16 channels. This is a
spectrum snapshot, not a full-file spectrogram. It does not read real-only
samples, archives, or non-conforming datasets with extra headers or trailers.
Unknown required extensions are rejected instead of being silently ignored.
Integer results are storage-referenced dBFS; floats are dB relative, not dBm.

With `--stdout`, old captures can be inspected without a network request. To
show a recent capture under **Measured surveys**, use the scoped collector key
and `--ha-url` instead. The original capture timestamp must be within the
120-second survey freshness window; an upload never makes old RF data new.
Only frequency bounds, the selected source ID, time, and FFT-bin powers are
sent. Raw samples and sidecar annotations are not sent. Surveys cannot trigger
the sustained-rise alarm.

### Wi-Fi chipset FFT recordings

Inspect existing `ath9k` or `ath10k` FFT files without activating the adapter.
For `ath9k` HT40, choose `--half lower` or `--half upper`. Each uses its own
relative scale and omits the center region.
A recent sample with a known UTC observation time can appear under **Measured
surveys**. See [Wi-Fi FFT recordings](wifi-fft-recordings.md) for the exact
formats, limits and reproducible checks against physical recordings.

## Collector payloads

`POST /api/spectrum_observatory/power` with `Content-Type: application/json` and
`X-Spectrum-Key` set to the collector key. The endpoint is disabled by default.
It accepts bounded JSON, rejects replay/stale frames, and keeps a limited number
of independent sources. A successful report returns HTTP 202. Timestamps are UTC
Unix seconds. Use unique case-sensitive source names made of up to 32 ASCII
letters, digits, underscores and hyphens, beginning with a letter or digit.
Upload at normal collector cadence, not packet rates.

Preserve the original measurement time when forwarding a report. A loaded
integration rejects duplicate or older timestamps for the same source
within each feed, including after a source loses its slot. A large clock
correction can delay new sources. Reloading clears this history. See
[collector clocks and slot reuse](observation-continuity.md#collector-clocks-and-slot-reuse).

Power uses a uniform grid of bin centers (`start_hz + index × step_hz`), 2–512
finite values, and one of `dBm`, `dBFS`, `dB relative`. Example (fictional
measurement):

```json
{
  "kind": "power",
  "source": "receiver_a",
  "measured_at": 1800000000.25,
  "start_hz": 2430000000,
  "step_hz": 100000,
  "unit": "dBFS",
  "values_db": [-80.2, -78.5, -75.2]
}
```

For optional peak hold, send `peak_hold_db` with the same grid and units as
`values_db`. Each peak must be at least as high as that bin's mean. To describe
a burst, send `"acquisition": {"mode": "burst", "window_s": 0.004}`.

For a continuous stream, include this `acquisition` object:

```json
{
  "acquisition": {
    "mode": "continuous",
    "window_s": 1,
    "report_interval_s": 1,
    "session": "boot_a",
    "sequence": 1
  }
}
```

`report_interval_s` is optional and must be 0.5–10 seconds when supplied; it
describes normal report cadence, not FFT duration. Use a fresh session ID when
the stream restarts and increment the sequence for every attempted window,
including windows dropped before delivery. The `session` uses the same
identifier format as `source`. Missing-window counts measure sequence gaps for
the currently retained session, not missing I/Q samples. If these fields are
omitted, HA accepts the legacy mean-only report and does not claim continuity.

An optional `acquisition.reference_id` identifies comparable power settings.
Supply exactly 32 lowercase hexadecimal characters or omit the field. Keep
it stable across comparable reports. Adding, removing or changing the ID
restarts learning and clears that source's waterfall. A reference change
does not permit a replayed timestamp or a repeated sequence in the same
continuous session. Never use a credential or device identifier as this ID.

Wi-Fi relays use `kind: "wifi_cache"`, `source`, `measured_at`, `state`, and an
`interfaces` list. Optionally report `backend` as `iw`, `nl80211` or `null`;
reports from older relays remain valid. Each interface has `name`, `state`, and
`channels`; each channel has `frequency_mhz`, `count`, `median_dbm` and
`strongest_dbm`. A channel with relative readings also includes
`relative_signal` with `count`, `median` and `strongest` on a 0–100 scale.
The channel count includes both groups. Only absolute readings contribute
to dBm statistics. Both dBm fields are null when every reading is relative.
Upgrade the integration before updating a relay that reports relative
signals. Older receivers of these reports require numeric dBm fields.
See [signal units and fixtures](observation-continuity.md#relative-wi-fi-signal).

Channel and operating survey frequencies use MHz with up to three
fractional digits. Whole-MHz observations retain integer values. Upgrade
Core's integration before using a relay that sends fractional centers.
See [Linux frequency handling](observation-continuity.md#linux-frequency-offsets).

The optional [`station` object](local-wifi-links.md#linux-relays)
travels alongside `interfaces`. Its status is independent of cached channel
availability. The relay timestamps the start of the collection cycle.

An optional `survey` list holds one operating-channel object
with `frequency_mhz`, `noise_dbm` and `busy_pct`. Unknown values are `null`.
A relay may include both `busy_ms` and `active_ms` as interval differences.
For example, 1 ms busy out of 10,000 ms active gives 0.01%. Omit
`busy_pct` with that pair or supply the unrounded result of
`100 * busy_ms / active_ms`. Percentage-only reports remain supported.
See [Wi-Fi busy time](observation-continuity.md#wi-fi-busy-time).

If the survey marks several frequencies in use, leave `survey` empty.
You can send [noise levels](observation-continuity.md#noise-by-channel)
in `noise_by_channel`, [busy intervals](observation-continuity.md#busy-time-by-channel)
in `busy_by_channel` and [airtime](observation-continuity.md#airtime-by-channel)
in `airtime_by_channel`. Each list can stand alone. Include the same
frequencies in every list you send. In **Sources → Wi-Fi channels**,
choose a frequency under **Airtime by channel**. Each bar uses the time
the adapter spent on that frequency.

When the adapter reports one frequency, **Channel activity**
shows each direction separately. A survey may include
`"airtime_ms": {"active": 10000, "rx": 4213, "tx": 690}` even without
busy or noise measurements. Use interval differences in milliseconds.
Omit missing directions. Do not add these times to the busy counter.
See [driver support and validation](observation-continuity.md#adapter-airtime).

**Scan time** shows the time the driver spent scanning on the
operating channel during the measured active interval. The integration
only reads the counter. This duration can overlap other bars and does
not tell you which application requested a scan. See [channel timing](observation-continuity.md#operating-channel-scan-time).

**Whole-radio timing** shows how long a Wi-Fi radio was on, receiving,
transmitting or scanning between checks, where Linux supplies those counters.
It can work even when no operating channel is reported. Times may overlap
and multiple interfaces may share the same radio. Spectrum Sentinel requests
no scan. See [timing limits](observation-continuity.md#whole-radio-timing).

An observer reports `fresh` only with fresh channel rows, `waiting` when its cache
has no fresh rows, or a diagnostic such as `unsupported`, `no_interface` or
`unavailable`. HA derives channel labels and totals instead of trusting uploaded
labels. A remote Wi-Fi report expires after 45 seconds.

For a survey report, send `kind: "sweep"`, `source`, `unit`, optional
`backend` (`external`, `rtl_power`, `hackrf_sweep`, `sigmf`, `ath9k_fft`,
`ath9k_ht40_lower`, `ath9k_ht40_upper`, or
`ath10k_fft`), and `segments`. Each segment is
`[lower_edge_hz, upper_edge_hz, observed_at_utc_seconds, [powers_db]]`. Bins
span the segment evenly; gaps between segments are not filled. A report becomes
stale 120 seconds after its oldest segment timestamp. A later segment cannot
renew older segments or change the live alert. The dashboard holds only the
latest sweep per source.

## Further reading

See [release verification](release-readiness.md) for reproducible source
candidates and upgrade checks, and [security policy](../SECURITY.md) for private
reporting and collector credential handling.

[Receiver compatibility tests](receiver-compatibility-testing.md) explain
how we verify driver behavior without treating synthetic input as hardware
qualification. Spectrum Sentinel source is [MIT licensed](../LICENSE); packaged
third-party components keep their own licenses.

## Sources

[^2]: <https://raw.githubusercontent.com/home-assistant/core/2026.12.2/homeassistant/components/bluetooth/api.py>

[^3]: <https://raw.githubusercontent.com/Distrotech/iw/master/scan.c>

[^4]: <https://github.com/pothosware/SoapySDR/wiki/PythonSupport>

[^5]: <https://github.com/pothosware/SoapySDR/wiki>

[^6]: <https://raw.githubusercontent.com/kismetwireless/kismet/master/capture_userspace_usb_wifi/userspace-wifi/SDR.md>

[^7]: <https://github.com/xmikos/qspectrumanalyzer>

[^8]: <https://kismetwireless.net/docs/readme/datasources_wifi>

[^9]: <https://raw.githubusercontent.com/Distrotech/iw/master/survey.c>

[^10]: <https://raw.githubusercontent.com/pothosware/SoapySDR/master/include/SoapySDR/Device.hpp>

[^11]: <https://raw.githubusercontent.com/pothosware/SoapySDR/master/include/SoapySDR/Constants.h>

[^12]: <https://raw.githubusercontent.com/osmocom/rtl-sdr/master/src/rtl_power.c>

[^13]: <https://raw.githubusercontent.com/greatscottgadgets/hackrf/main/host/hackrf-tools/src/hackrf_sweep.c>

[^14]: <https://raw.githubusercontent.com/greatscottgadgets/hackrf/main/docs/source/hackrf_tools.rst>

[^15]: <https://raw.githubusercontent.com/torvalds/linux/v6.18/include/uapi/linux/nl80211.h>

[^16]: <https://raw.githubusercontent.com/torvalds/linux/v6.18/net/wireless/nl80211.c>

[^17]: <https://raw.githubusercontent.com/torvalds/linux/v6.18/Documentation/userspace-api/netlink/intro.rst>

[^19]: <https://raw.githubusercontent.com/sigmf/SigMF/v1.2.6/sigmf-schema.json>

[^20]: <https://sigmf.org>

[^21]: <https://raw.githubusercontent.com/pothosware/SoapySDR/soapy-sdr-0.8.1/include/SoapySDR/Device.hpp>

[^22]: <https://raw.githubusercontent.com/pothosware/SoapySDR/soapy-sdr-0.8.1/python/SoapySDR.in.i>

[^23]: <https://raw.githubusercontent.com/pothosware/SoapySDR/640ac414f7c8bd77a581661d5d99372cd79419f3/swig/python/SoapySDR.in.i>
