# Spectrum Sentinel for Home Assistant

Spectrum Observatory is the Home Assistant integration in this repository.
Open **Overview** to see what your home is picking up. Choose **View Wi-Fi**,
**View Bluetooth** or **View signal sensors** for details. If you see
**Waiting for Wi-Fi results**, Home Assistant has no recent saved results.
Refreshing the panel won’t start a scan. You can leave
**External receivers** closed unless you run a separate sender.

Open **Sources** next to **Overview** to see what Home Assistant can read
without a spectrum receiver. On a narrow screen, the list icon opens
**All views**. You can check for live power, recent surveys and past events
before choosing a page.

If **Check your sources** appears, Home Assistant couldn’t see a Wi-Fi
interface or a Bluetooth scanner. Select **Receiver reports** to see
what each check found. **View Bluetooth adapters** lists adapters and
proxies. If Bluetooth hasn’t been set up, select **Open Devices & services**
and add the Bluetooth integration.

With the keyboard, use Left and Right to browse the tabs. Press Enter or
Space to open a view, or Escape to return to the current tab.
On **Events**, choose **Receiver settings** to open the integration page
if external reports are off.

On **Spectrum**, **Show sample**
opens a simulated chart. Tap a point or move the slider to compare the
power at that frequency with the baseline. Choose **Set marker**, then
move to another point to compare the two. **Back to peak** selects the
strongest signal. The sample won’t be saved or trigger alerts.

If Home Assistant disconnects, leave the panel open. Your tab will update
automatically when it reconnects. If you see **Readings unavailable**, the
panel will retry. You can also select **Refresh**.

In **Nearby activity**, choose **Wi-Fi** or **Bluetooth** to see small
changes more clearly. **Both** puts the lines back on the same scale.
Switching lines keeps the time you picked on the chart or slider.
Only sources with a reading in the time shown appear on the chart.

Select **Show gap** to find a missing count. For example, you can see
how many Bluetooth addresses appeared while Wi-Fi had no reading.
**Next gap** takes you to the next stretch of missing counts. If there’s
only one gap and you’re partway through it, **Gap start** takes you
back to the first missing count. A zero is a reading.

If the newest check has no values on the lines you’re viewing,
**Last reading** takes you to the most recent value on the chart.
**Show latest** resumes live updates.

Picking a time changes only the chart. The channel list, **Sources** and
**Measurements** keep updating. **Latest update** tells you when Home
Assistant put the reports together. Some readings may be older.

When you pick a time, look below the slider to see how many interfaces
the Wi-Fi reports left out of that count. Only reports that supplied
results and listed a total can tell us this. One radio can have several
interfaces.

If some Bluetooth addresses lack signal readings, choose **Bluetooth**
to compare two counts. The dashed line shows all addresses seen in the
last minute. The solid line shows how many had a signal reading.
With only Bluetooth history, the comparison opens automatically.

**Measurements** names the source of each reading. Select a value to
open its report. A Home Assistant sensor, a saved access point reading,
a Wi-Fi link and a Bluetooth scanner can each have a row. If several
sources of the same kind report, the row shows the first with a usable
reading. Open **Sources** for the others.

**By channel** opens the adapter’s results by frequency. **dBm and score**
means that the adapter reported two different scales for one frequency.
**By chain** opens the Wi-Fi link’s individual receive chains.

Busy time and noise can come from different radios. Each percentage
shows how much of the measured time the adapter sensed activity on
that frequency. A reading of 0% means it sensed none. **No reading** in
the noise list means the driver supplied no usable noise level there.
**No report** means there’s no current reading available to you.

If several sources report busy time or noise, look for **Compare Wi-Fi
readings** under **Measurements**. Each row pairs the readings from one
interface. Select it to see the report. Two interfaces can share a radio,
and their readings may cover different times.

If **Overview** shows **Operating channel noise**, use the arrows to
browse the interfaces. Two interfaces can use the same adapter. When
Home Assistant can group them, both show the same adapter number.
Select a reading for details. Press Escape at the report heading to
return to the same interface and frequency, even if a
refresh moved it to another page. If the reading is gone, focus moves
to the main source shortcut.

The Wi-Fi comparisons under **Sources** and **Measurements** show three
rows at a time. Use the arrows to browse or **Show all** to compare
interfaces from different pages. Each list remembers its own page.
Select a row to open its report. Press Escape at the report heading
to return to that row while it’s still available.

If **Sources** says **2 interfaces not shown**, expand that line to see
which host left them out. Each page shows the four interfaces that host
included. Select one to check its results or find out why a reading is
missing. Use the arrows to switch hosts. The group can change between
checks.

See the [comparison and hardware guide](docs/evidence/competitive-review/README.md).

When Home Assistant reports signal strength, Overview shows up to three
anonymous readings at first. A bar shows power in dBm. A tick marks the
previous report from that sensor. Relative readings in dB show the
previous value in numbers because a larger number can mean more gain
or more loss. Select a sensor to check both reports and their ages.
Home Assistant can receive the same reading again.

To follow specific sensors, open **Settings → Devices & services →
Spectrum Observatory → Configure → Signal sensors**. Choose up to eight
in the order you want. **HA signal 1** is the first sensor on your list.
If it stops reporting, the others keep their numbers. Leave the list
empty at first to use [automatic selection](docs/ha-signal-strength.md#choose-your-sensors).
If you see **Disabled sensor found**, choose **Open Entities** and filter
by **Disabled**. Spectrum Observatory leaves those sensors off.

**Wi-Fi results by channel** shows up to three channels, starting with
the one that has the most saved results. Expand a
channel to see its frequency, median signal and strongest signal.
The panel lists adapter scores out of 100 separately from dBm readings.
Several results can come from one access point. The counts alone can’t
tell you how busy a channel is.

If no channel counts are available, the preview can show adapter busy
time or the local driver's frequency inventory. **Sources**
shows Wi-Fi access points by channel, adapter busy time when reported, and
driver-listed bands even when the Wi-Fi cache is empty. **Bluetooth nearby**
charts the median and strongest signal from new Bluetooth reports. Move its
slider to inspect a reading. Gaps mean no new usable signal, not zero power.
These charts do not require separate receiver software.

If a Wi-Fi interface can’t read its saved access points, choose **Check
missing results** in **Overview**. When several interfaces have this
problem, the **Source** menu shows just those interfaces. You can still
check noise or busy time if the radio reports them.

Under **Wi-Fi channels**, a local adapter can show
[power limits](docs/observation-continuity.md#wi-fi-transmit-limits)
for each frequency in use. **Transmit** is the driver’s power limit.
**Density** is its power spectral density limit. Neither tells you how
much power the adapter is sending. **Unknown** means Home Assistant
couldn’t confirm a value for that frequency.

Some adapters report their settings even when they can’t measure
channel activity. Look under **Wi-Fi channel settings** or **Channel
and transmit power** for the limit at each link’s control frequency.
For example, a 12.5 dBm setting and a 17.5 dBm limit can both be correct.

With one Wi-Fi source, **Sources** shows its name without a menu.
If the selected source disappears, its readings disappear too. Choose
another source or wait for the same source and interface to return. **Overview** continues to show available readings.

To see which Wi-Fi sources stopped reporting, open the stale source count
in **Overview**. The last report time appears in UTC when available.
If you were already inspecting an interface, its selection survives expiry.
If you selected a source while it was stale, choose an interface when
several return together.

Both shortcuts filter the menu when there are several matches and other
sources to hide. **Clear filter** brings back the full list and keeps
your selection.

**Spectrum** shows measured power, a locally learned baseline, peak hold
and a waterfall when a compatible receiver reports. **Surveys** shows recorded
measurements. **Events** explains recent changes and offers an evidence export.
Automations can use the frequency and size of a sustained rise. The integration
ID remains `spectrum_observatory`.

**Spectrum** automatically prioritizes a sustained rise, then a possible
rise, monitoring and baseline learning. Choose a receiver to follow its source
ID. If it stops reporting, the trace and waterfall clear until it returns.
**Select automatically** switches back when another receiver is reporting.
The status above the chart covers all receivers, including those outside the
selected trace. Changing the selection never starts a radio or changes alerts.

Select the **Peak frequency** to move the cursor to the highest average
power in the latest report. Once the receiver has a baseline, the cursor
shows how far that reading is above or below it in dB. A single difference
doesn’t tell you whether the increase lasted long enough to trigger an alert.

To compare two frequencies, move the **Frequency** slider to the first
and select **Set marker**. A diamond follows that frequency. Move the
cursor to the second point to see the distance between them and which
signal is stronger. Both means update together with each new report.
Select the marked frequency to return to it. **Clear marker** removes
the diamond and leaves the cursor where it is.

To read an earlier value, choose a **Report time** under **Power over time**.
The dot marks the selected row and column. The mean is for your exact
frequency bin. A column can contain several bins, so its color follows
the column maximum. Choose **Follow latest** to resume tracking incoming
reports. The upper trace always shows the latest report.

A dashed line marks a break in continuous capture. **Show gap** takes
you to the first report after the most recent break at your selected
frequency. Use **Next gap** to work back through earlier breaks.
**Show latest** returns to live readings. One gap can span several
missing windows.

**This is not an alarm system or a jammer detector.** A sustained rise is
evidence that the received power changed on the measured frequencies. It does
not identify a transmitter, establish intent, or prove an intrusion. An
unreported band, sleeping device, disconnected receiver, or affected telemetry
link can be invisible. Do not make this the sole basis for a security decision.

**Development status:** This README describes `main`. Check the
[latest release](https://github.com/strmt7/ha-spectrum-sentinel/releases/latest)
for what ships. For the next change, start with the [handoff](AGENTS.md),
[implementation plan](docs/implementation-plan.md),
[catalog review](docs/hacs-readiness.md) and
[reproducible evidence](docs/evidence/2026-12-17/README.md).

The [receiver architecture](docs/receiver-architecture.md) defines how new
adapters report capabilities without a model allowlist, and how a future
host broker could wake or scan an explicitly dedicated receiver. The included
reference planner is an offline proof; it does not change the integration's
passive behavior.

The [Receiver reports](docs/receiver-paths.md) table shows what each input
actually reported and when. Use it to distinguish a visible driver or empty
cache from a current sample, stale relay, or receiver that never reported.
On Linux, it also shows whether visible Wi-Fi interfaces are administratively
up or down, without treating that as reception.
[Bluetooth scanner diagnostics](docs/bluetooth-scanner-paths.md) show existing
Home Assistant scanners and the age of cache records selected from them,
without starting discovery or exposing device identities. An incomplete
scanner list is shown separately from the advertiser count.
If a scanner was idle at the last complete check, administrators can
choose **View scanner activity** on Overview to see the affected
scanner. A connection can temporarily pause scanning while earlier
advertisements remain visible.

To see which scanners were set to ask for more details, choose
**Active** under **Sources → Bluetooth nearby**. Choose **Passive**
for a scanner that was only listening. These [scan mode links](docs/bluetooth-scanner-paths.md#requested-and-current-scanning-modes)
open reports without changing how Home Assistant scans.

In **Sources → Bluetooth nearby**, the chart shows the signal strength
of new reports at each check. A gap can appear while the one-minute count
still includes earlier reports. If the latest check has no new signal,
choose **Last reading** to see the most recent signal in the chart.
**Show latest** returns to the newest check, even when it’s a gap.

To find a Bluetooth adapter or proxy with room for another connection,
open **Sources → Receiver reports → Review scanners**. With three
or more matches, [Free slots first](docs/bluetooth-scanner-paths.md#read-a-group-before-it-changes)
can move scanners with space to the top. Slot counts reflect the last check.

In **Sources → Receiver reports**, a Bluetooth scanner can also show
**Cached advertiser TX power**. This optional value describes what the
remote device advertised. Its update time is unknown. Use the separate
received signal reading for RSSI. Neither value measures spectrum power.
See [Bluetooth transmit metadata](docs/bluetooth-scanner-paths.md#cached-advertiser-tx-power).
See [how we test compatibility without owning every adapter](docs/evidence/device-compatibility/README.md)
for test methods, evidence limits and a guide to reporting device differences.
[HA signal strength](docs/ha-signal-strength.md) adds reports from eligible
existing sensors without opening a device or assuming what medium they observed.
[Mesh diagnostics](docs/mesh-diagnostics.md) read existing ZHA Zigbee and
Z-Wave JS caches, Matter's Thread/Wi-Fi/Ethernet diagnostic attributes, and
Thread border-router integration state. They don't start new radio work.
Keep the Z-Wave JS controller registered and enabled in Home Assistant.
You can leave its statistics sensors disabled. If you have several Matter
servers, only the first one Home Assistant loads contributes readings.
**Receiver reports** shows when a check covers only part of your setup.

In **Sources → Mesh history**, use **Previous change** and **Next change**
to see which networks changed together. If the only change is at the
latest check, choose **Before change**. A hollow mark means Home Assistant
loaded the integration. The radio may still be offline.

See [release verification](docs/release-readiness.md) for reproducible source
candidates and upgrade checks, and [security policy](SECURITY.md) for private
reporting and collector credential handling.

[Receiver compatibility tests](docs/receiver-compatibility-testing.md) explain
how we verify driver behavior without treating synthetic input as hardware
qualification. Spectrum Sentinel source is [MIT licensed](LICENSE); packaged
third-party components keep their own licenses.

## What each source can measure

- **Existing HA Bluetooth:** Count of recent Bluetooth addresses, scanner count, median and
  strongest RSSI, plus up to 20 minutes of anonymous signal history. Uses
  the HA discovery cache, including reports already
  received from compatible proxies. No new scanners, active scan requests,
  packet contents or per-channel energy.[2] After a detected host suspend,
  the [Bluetooth window](docs/bluetooth-scanner-paths.md#suspend-and-cache-recovery)
  starts again with newer cache records.
- **Local or relayed Linux Wi-Fi:** Cached access points and signal by primary
  frequency. Adapters can report dBm or a relative value out of 100.
  Operating-channel busy time and noise appear when the driver provides them. Home Assistant reads the Linux `nl80211` cache directly, even with `iw`
  installed. It uses `iw` only when Python lacks the required socket API. No scan is triggered and no radio settings are
  changed.[3][9][16] Use a Linux relay if Core can't see the device or read the
  cache.
- **Dedicated SoapySDR receiver:** FFT bin mean and held peak, reference trace,
  waterfall and sustained rises; burst or continuous reports. Requires a
  compatible receive driver, a suitable antenna and a supported tuning
  range/sample rate. The supplied collector uses the standard SoapySDR RX stream
  and reports relative power, not calibrated dBm.[4][5]
  The [Linux collector image](docs/soapy-collector-container.md) packages the
  native dependencies and starts with a software check that does not open a radio.
- **Stock `rtl_power` or `hackrf_sweep` CSV:** Sequential power survey, measured
  bandwidth versus total span, unmeasured gaps, and band zoom. Use a dedicated
  tuner and one CSV reporting interval or sweep. The bridge reads the output of
  the native tools; it doesn't open, configure, or retune a radio. The values
  are reported as uncalibrated dB relative.[12][13][14]
- **SigMF I/Q recordings:** Import power from compatible captures without a
  vendor SDK on the import host. The bridge keeps original measurement time
  and does not operate the receiver or feed the live alert.[19][20]
- **Other power source:** The same measurements and UI through the scoped JSON
  input. A receiver or adapter that supplies a documented stream of
  frequency-bin powers can translate it into the schema below. Ordinary RSSI and
  AP counts are not valid spectrum input.
- **Other radio telemetry:** A trusted relay can submit existing link and
  channel metrics for any medium. Reports keep their source, units, reporting
  window and freshness. They are never interpreted as spectrum bins.

Some dedicated USB Wi-Fi adapters can expose actual I/Q through a separate
receiver driver. Kismet documents a SoapySDR path for specific MediaTek
MT7921AU/MT7925 hardware.[6] It is a **candidate** for the Soapy collector, not
a verified or automatic conversion. Exact hardware, firmware and driver matter.
Never replace or detach the driver for the adapter carrying Home Assistant’s
network. An SDR can observe energy from supported bands used by Zigbee, Thread,
other ISM protocols or non-decoded signals; it does not decode them here or
cover every band at once.

**How this compares:** Kismet's Wi-Fi source is built for packet capture;
QSpectrumAnalyzer already offers multiple SDR backends and a waterfall.[7][8]
This integration's focus is combining managed Wi-Fi caches, HA Bluetooth
proxies, and measured power without repurposing in-service radios, then making a
sustained change and missing coverage visible to HA automations. It does not
replace a protocol sniffer or a lab spectrum analyzer. Hardware compatibility,
sensitivity and latency have not been benchmarked against other products.
See [comparison and diagnostic benchmarks](docs/diagnostics-quality.md) for
other projects and the criteria for claiming better performance.
The [matched Bluetooth payload benchmark](docs/comparative-evidence.md)
measures a specific diagnostic advantage rather than ranking unlike hardware.
The [offline loss benchmark](docs/offline-loss-benchmark.md) tests one small
predictor on public lab measurements without deploying it or opening a radio.
The [multi-radio pilot](docs/offline-multi-radio-pilot.md) combines measured
link, application and peer-radio observations. It was not enabled as a live
diagnostic because it did not beat persistence on the held-out recordings.

## Install on a test instance first

For an install without copying files, see the
[Home Assistant Marketplace custom repository](docs/marketplace-install.md).
Use **Add from link**. The custom repository is **Spectrum Sentinel** and
setup calls the integration **Spectrum Observatory**. The
[default catalog submission](https://github.com/hacs/default/pull/16607)
is awaiting changes and another review. Custom installation does not
require catalog approval.
See [installation modes](docs/installation-modes.md) for HA OS, Container,
existing legacy installs, and how to route dedicated or remote receivers.

### Manual fallback

Nothing in this archive installs itself. Keep the live system unchanged until
there is a maintenance window and a tested backup. For a disposable Home
Assistant instance:

1. Copy the `custom_components/spectrum_observatory` directory into the
   instance's configuration directory, under `custom_components/`. Do not
   overwrite unrelated components or edit `configuration.yaml` for this
   integration.
2. Restart **that test instance**. In **Settings → Devices & services → Add
   integration**, select **Spectrum Observatory**. The sidebar is visible to
   administrators only; no Lovelace or `panel_custom` YAML is needed.[1]
3. Keep the defaults to use existing reports. **Nearby Wi-Fi** is enabled
   for new Linux setups and reads only existing results. If you previously
   left it disabled, use **Settings** in the sidebar to enable it. If the
   adapter is not visible or accessible, leave working network settings alone.
   An empty cache is not proof that no access points are nearby. **External
   receivers (optional)** is only for a separate device sending reports.
4. To remove it, delete the integration entry first. A later restart after
   removing its directory clears its registered asset/API paths. No radios,
   drivers, or network settings are changed by installation or removal.

## Local driver channel inventory

In **Sources**, **Compare by band** filters the local Wi-Fi chart and
frequency table when the driver lists more than one group. The antenna
table still covers all local radios. A reading of **13 of 14** means the
driver lists 14 frequencies and marks one disabled. The bars share a count
scale across radios and keep that scale when you filter. If the selected
band disappears, the panel returns to all bands. Filtering uses the current
report and doesn’t change the radio.

Choose **Sub-1 GHz** to check for [Wi-Fi HaLow details](docs/observation-continuity.md#wi-fi-halow).
If your adapter reports them, you can compare channel width, receive and
transmit streams, short guard intervals and target wake time support.
**Conflicting reports** means the driver listed a wider channel than its
stated maximum. Other readings remain available.

With the local Wi-Fi observer enabled, Spectrum Observatory reads
the kernel's PHY inventory directly from the Home Assistant runtime. The
split `nl80211` metadata query does not need `iw`, trigger a scan, retune the
adapter, or change its mode.[24] The integration checks at most once a minute
and hides overdue inventories rather than keeping an old result on screen.

Each row shows the lowest and highest reported channel centers, the number
of distinct centers, and how many the driver marked disabled. Centers are
grouped by actual frequency rather than assuming the driver's band label is
accurate. For example, centers in the 5.925–7.125 GHz range appear in the
6 GHz group.[25] Unmapped centers are shown individually under their driver
band IDs. A center marked disabled by any duplicate driver entry is counted
as disabled. These groups are for display, not a regulatory ruling or
a claim of continuous bandwidth. A reported frequency does not mean it was
monitored, can be tuned by the integration, or is clear of interference.

The inventory is separate from the Wi-Fi cache, live spectrum, and RF alert.
It describes adapters visible to Home Assistant Core, not adapters attached
to an external Wi-Fi relay. If the kernel returns no frequencies or access
fails, the sidebar states that rather than displaying zero activity.

## Local Wi-Fi links

The local Wi-Fi observer also shows driver-reported signal, retry counts and
failed-transmit counts for managed Wi-Fi connections. This works without `iw`
where the Linux driver supplies the data. It uses existing associations, does
not start a scan, and never exports AP addresses. See
[local link readings](docs/local-wifi-links.md) for counter semantics and limits.
On supported Linux adapters, **Local Wi-Fi links** also shows the last
and average [signal per receive chain](docs/local-wifi-links.md#per-chain-signal).
Chain numbers come from the driver. Missing numbers are skipped.

If you see **[Saved access point](docs/local-wifi-links.md#saved-access-point)**,
the adapter kept a signal reading for your connection. It can appear
even when the driver has no packet signal to show. **Entry age** tells
you how old the saved record was at the check. The signal can be older.
An adapter score out of 100 uses the adapter’s own scale.

[Beacon and acknowledgement signals](docs/local-wifi-links.md#station-activity-and-frame-signals)
appear separately when available. Driver inactivity includes both
transmitting and receiving, so signal sample times remain unknown.
[Wi-Fi traffic](docs/local-wifi-links.md#traffic-and-estimated-throughput)
shows how much data the radio sent and received. Some adapters also
estimate how fast they can send data to the access point.
If the driver splits its counts by traffic ID, open
[Traffic by ID](docs/local-wifi-links.md#traffic-by-id) below the link table
to see which groups recorded retries or failed transmissions.
If you see [Airtime weight](docs/local-wifi-links.md#airtime-weight),
that’s a scheduling setting. To see how long the link actually spent
sending or receiving data, look for **Airtime**.

Some drivers also report [Wi-Fi protection and timing options](docs/local-wifi-links.md#protection-and-timing).
When comparing two links, **On** means the driver confirmed the option.
A dash means it didn’t say.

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
See [clock corrections and cached bridge data](docs/evidence/external-radio/README.md#clock-corrections-and-cached-bridge-data).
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
See [display behavior and verification](docs/evidence/external-radio/README.md).

### Reported overlap with recent RF rises

**Radio context** shows a report only if the strongest sustained RF bin center
is inside its declared channel and the RF measurement timestamp is inside its
observation window. Start of the time window is exclusive and end is
inclusive. The lower frequency edge is inclusive and upper edge is exclusive.
Use synchronized producer clocks; admission tolerance does not correct skew.
The join uses the reported timestamp, not an inferred start time or the length
of the RF rise. A report without an explicit width or window remains valid
telemetry but never matches a rise.

Context is bounded in memory to 32 usable reports for each active source ID.
A report stops matching after 180 seconds or a detected Core host suspend,
whichever comes first. A retired source loses its history. At most one report per source is shown: the shortest matching
window, then the earliest end in a tie. Late reports can add context to a
past event. This does not modify the automation event, re-fire it, or change
the RF alarm. Overlap is not evidence of cause; no retained overlap does not
mean a channel is clear.

### Export one RF rise

In **Events**, use **Receiver** to narrow the list when several receivers
have reported a rise. Names are case-sensitive. **Show all** brings back
the other events. Filtering only changes this list. It leaves the receiver
watch and live spectrum alone. Use the arrows above or below the list
to browse four events at a time, newest first.

Choose **Review event**. The chart opens at the frequency
that triggered the event. Move the slider to compare the recorded power
with the baseline at other frequencies. **Back to event frequency** takes you back.
The chart uses the report from detection and stays fixed as new reports
arrive. **Back to review** returns to the same file. **Refresh review**
checks for related reports that arrived later. If the check times out,
**Save JSON** still downloads the earlier file. **File prepared** shows
when Home Assistant created it. The link disappears if Home Assistant
disconnects, denies access or can no longer confirm the same event.

Home Assistant admins can export one of the latest 24 rises kept in memory.
You can rename the integration or save unchanged settings without losing events.
Before changing a setting, save any events you need. The integration reloads
when settings change, clearing this history and restarting baseline learning.
During the reload, the five automation entities become **unavailable**.
Wait for new readings before using the counts or checking for alarms.

Preparing a file uses existing readings. It starts no scans, writes no server
file and uploads nothing. Keep the download private because it contains
source labels and times.

The export uses the versioned `rf_rise_evidence` format. `rise` is the original
automation payload, and `spectrum` contains the admitted mean-power bins and
the detector's per-bin median reference when the event fired. Both arrays use
the same unit and bin centers (`start_hz + index * step_hz`, zero-based).
Reported peak hold and acquisition metadata are separate and may be `null`.
This is the triggering frame, not a raw I/Q recording or every frame in the
sustained rise. It cannot recreate the full detection history.

`radio_context` includes only the overlap reports still retained at export
time, using the time and bin-center rule above. Late reports can appear in a
later export of the same rise, and aged or evicted context can disappear.
This is observational evidence for analysis, not a labeled interference event
or proof that a nearby transmitter caused a link problem.

The review starts with the receiver and the size of the increase. **Close
review** clears the download link and returns you to the event. Any copy
you already saved stays on your device.

**At detection** counts the reasons recorded when Home
Assistant accepted the rise. **Last checked** shows the
results for reports still in memory at that point. For each
route it shows the chosen match, or the first failed check for the latest
report when nothing matched. A later receipt can still describe an earlier
measurement. A report already present may also become eligible once its
reported window ends. Prepare the file again to update the review.

Times follow your Home Assistant preferences. Expand **Timestamps in UTC**
for exact UTC times. Unknown windows, missing channel ranges and expired
context do not imply quiet air. Different routes can share one physical
receiver. See the [review contract](docs/incident-review.md) for precise
boundaries, retention and examples.

The admin WebSocket command is `spectrum_observatory/export_rise`, with an
`evidence_id` taken from `recent_rises` in the admin snapshot. Snapshots and
automation events do not include the full evidence arrays for historical rises.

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
interface modes.[15][16][17] It uses private-data-free interface labels based on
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
See [relay support and privacy](docs/local-wifi-links.md#linux-relays).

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
discontinuities.[10][11] When uploads fall behind, the latest pending report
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
using buffers sized for that advertised encoding.[21][22] If none are available,
it also accepts [unsigned I/Q](docs/receiver-compatibility-testing.md#unsigned-iq)
in `CU8`, `CU16` or `CU32` with standard offset binary. Newer Python bindings
can expose native format and full scale together. When the reported native
format matches the chosen encoding, the collector uses that scale, including
for [native CF32](docs/receiver-compatibility-testing.md#native-sample-scale).[23]
Otherwise integer formats use storage width as the numerical reference and both integer and
`CF64` fallbacks report dB relative. A driver with no format list retains the
existing `CF32` behavior. The collector does not guess packed sample layouts.
The [burst settings check](docs/receiver-compatibility-testing.md#burst-power-reference)
covers reported settings only. The collector stops before stream setup if
advertised gain control cannot confirm manual mode or if advertised burst
gain stages return incomplete or invalid values. Drivers without named stages
retain the requested-gain check.

## Wideband surveys

Use this mode to survey more than one tuned range and decide which ranges
warrant continuous monitoring. On a dedicated receiver and a test machine, stock
`rtl_power -1` saves a single reporting interval and
`hackrf_sweep -1 -r survey.csv` saves one sweep, using the frequency and
resolution options documented by those tools.[12][13][14] Do not attach or
reconfigure a working network adapter. Import the resulting CSV, not raw I/Q. No
SDR drivers or NumPy are needed on the import host. For example, to validate a
stock `hackrf_sweep` capture made on a machine whose clock used UTC:

```sh
python -m collectors.sweep_csv --format hackrf_sweep --source rf_survey \
  --input survey.csv --utc-offset Z --stdout
```

Use `--format rtl_power` for the stock RTL-SDR tool. Set `--utc-offset` to the
offset **at capture time**, e.g. `--utc-offset=+02:00`; the CSV timestamps don't
encode a zone.[12][13] `--input -` reads one complete CSV from stdin. To deliver
it to a disposable HA instance with the collector feed enabled, use
`--ha-url https://ha.example` instead of `--stdout` and set the same scoped
collector key used by the other relays. Old files can be inspected with
`--stdout` but are not uploaded as fresh measurements.

Input limits are 1,536 segments and 4,096 power bins per report. Choose a
smaller span or coarser resolution if a capture exceeds them. The parser checks
each declared width and bin count against its interval, allowing for the CSV
writers' rounding. Stock `rtl_power` can write its last FFT bin twice.[12] The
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
channel from interleaved data.[19][20]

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
[retune tests](docs/evidence/rx-1/README.md#multi-capture-sigmf-surveys).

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
surveys**. See [Wi-Fi FFT recordings](docs/wifi-fft-recordings.md) for the exact
formats, limits and reproducible checks against physical recordings.

## Alerts and freshness

If the sidebar goes eight seconds without an update, it hides the old
readings and alarm and shows **Updating readings…**. You’ll also see
this when you return after switching apps. A hidden alarm doesn’t mean
the signal returned to normal. Home Assistant keeps monitoring while
the [panel waits for an update](docs/scoped-snapshots.md#returning-to-the-panel).

After eight fresh frames on a stable grid, the receiver has an initial median
per bin. A candidate must rise at least 10 dB above baseline, and at least six
median absolute deviations, on two adjacent bins. The rise must persist in the
same adjacent bins for three consecutive received frames before the binary
sensor turns on. A brief sequence gap restarts the streak, but preserves the
learned reference instead of letting a short upload interruption recalibrate it.
A stale feed, a new stream session, or a changed capture grid restarts the
baseline. The detector uses mean power, not peak hold. A short peak is visible
without automatically turning on the alert. The reference does not learn
candidate frames. There is no fixed latency guarantee: alerts depend on
collection cadence, compatible coverage, clock, and delivery. If all receivers
are stale or still learning, the binary sensor is **unavailable**, not `off`.

After a [detected Core host suspend](docs/incident-review.md#host-suspend),
pre-suspend RF reports become stale. The next valid power frame restores
receiver coverage and starts a new baseline. An upload interrupted during
the request body returns HTTP 408. The original rise and its spectrum
remain available in the current session's event history.

Use the **Sustained power rise** entity in HA automations for advisory
notifications. Check **Reporting power receivers** separately for outages. Find
their actual IDs on the Spectrum Observatory device page. Wi-Fi and Bluetooth
observations are never used to trigger the power alert. Wi-Fi counts may
double-count observations from different views. Survey busy percentage uses the
change in the driver's busy and active counters since the previous read of the
same operating channel; it is not a full-band measurement. For stronger
interpretation, compare against normal activity and independent wired sensors,
and use wired telemetry when possible.

### Automations with measurement evidence

Trigger on `spectrum_observatory_power_rise` and read its fields from
`trigger.event.data`. You can filter on `event_data.source` to use only one
receiver.[18] The event fires when an individual receiver first enters the
sustained-rise state. It does not repeat for the same sustained episode. A
second receiver can fire independently even if the aggregate binary sensor is
already on. Peak hold, surveys, Wi-Fi and BLE observations, and missing
telemetry do not fire this RF event.

- `source`, `measured_at`, `received_at`: Collector ID and UTC Unix timestamps
  for the sample and its receipt. Use the sample timestamp when comparing with
  independent events.
- `frequency_hz`, `hot_start_hz`, `hot_end_hz`, `step_hz`: Bin center with the
  largest sustained rise, outer bin centers of its contiguous sustained region,
  and bin spacing. These are not the transmitter's occupied-bandwidth
  boundaries.
- `rise_db`, `power_db`, `baseline_db`, `unit`: Change in dB and the mean
  current/reference powers at that bin, in the source's stated unit.
- `held_frames`, `capture_mode`, `capture_seconds`, `report_interval_s`,
  `missing_windows`: Evidence of persistence and capture context. Unreported
  metadata is `null`.
- `receiver_coverage`: Expected-receiver watch status when HA received the
  event: `reporting`, `fault`, `waiting`, `not_configured`, or `disabled`. It is
  not a statement about every frequency or a measure of confidence in an
  intrusion.

The sidebar keeps the most recent 24 events during the integration session. The
example [corroborated RF advisory](examples/corroborated_rf_advisory.yaml) waits
up to 15 seconds for an RF event after an independent contact changes from `off`
to `on`, then verifies the timing and that the contact is still open. A contact
coming online already open does not arm the automation. The example only creates
a local Home Assistant notification. It does not install itself, monitor the
reverse event order, or command physical devices. Use a trusted independent
sensor, ideally a wired one. A collector key can submit measurements that
influence automation; keep it private and do not use RF alone as proof of
intrusion.

### When a receiver stops reporting

Choose **Check receiver** in the warning above the current view. If you
watch several receivers, choose **Check** next to the ID you want to inspect.
**Spectrum** opens that receiver, even when another device is still
reporting. Check the last measurement time or compare the sender’s ID
with the one Home Assistant expects. **Select automatically** returns
to a reporting receiver when one is available.

If only the capitalization differs, **Spectrum** underlines the letters
to check. **View** followed by the sender ID opens its readings without
changing the watch. If you meant to watch that sender, choose **Review
receiver IDs**, then **Configure → External receivers → Receiver IDs to
watch**. Keep the IDs separate if they belong to different receivers.
If reports are paused, choose **Receiver settings** to review the input
switch and key.

### Expected receiver watch

Open **External receivers** during setup or in the integration options.
Under **Receiver IDs to watch**, enter up to eight fixed-band receiver IDs
separated by commas. Match each collector's `--source` exactly.
Capitalization matters. For example, a report from `studio` cannot clear
a missing-report warning for `Studio`. If Overview suggests checking the
capitalization, verify which sender you intended to watch before changing
either ID. Leave the list empty if no receiver should be watched. Listed IDs reserve
fixed-band feed slots. The Bluetooth and Wi-Fi observations and the sequential
sweep feed cannot satisfy this watch.

To stop missing-report warnings, select **Stop watching all receiver IDs**
in the integration options. This removes every expected ID, ignores the list
in that submission and leaves the input switch under your control. To stop
accepting reports, turn off **Allow external receiver reports** and save.
If you disable an active input with an invalid list, the integration revokes
the key and keeps the previous list unless you explicitly clear the watch.
To turn reports back on, enter an access key. If reports are already on,
leave **New receiver access key** blank to keep the current key. If the
form asks you to correct an error, check the list and the watch setting
before saving. Re-enter a new key if the field is empty and you want to
replace the current one. Manage each sender on the device where it runs.

If the settings changed while the options form was open, that form closes
without saving any edits. Reopen options and review the current settings
before trying again. This also applies when turning off external reports.
Confirm the switch is off after saving.

Use **Expected RF receiver not reporting** for a separate advisory notification
when a listed collector stops supplying fresh measured-power frames. A
previously reporting ID turns stale at its deadline. A never-seen ID waits 15
seconds after startup or reload before counting as missing. The binary sensor is
`on` when any listed receiver is missing or stale, `off` only when all are
reporting, and unavailable when the watch is unconfigured, the feed is disabled,
or the first reports are still pending during the grace period. A receiver can
be reporting while its power baseline is still learning. The sidebar shows the
coverage state separately from the RF power-rise status. Open **Receiver
coverage** on Overview to inspect a missing receiver by ID. The monitoring
count includes both configured and additional reporting IDs in its total.
Only receivers with a current baseline can detect rises.

When a collector explicitly declares a nominal report interval, the freshness
period is three report intervals, with a four-second minimum. The bundled
continuous collector declares its complete-FFT aggregation duration as the
nominal interval. Older collectors without cadence keep the 35-second freshness
period. An already-aged sample gets a shorter remaining period at receipt. Home
Assistant schedules expiry on its monotonic clock rather than waiting for the
dashboard or the Wi-Fi/Bluetooth refresh. This detects missing **telemetry**,
not the cause; it cannot notify if Home Assistant itself or its notification
path is down.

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
[collector clocks and slot reuse](docs/observation-continuity.md#collector-clocks-and-slot-reuse).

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
See [signal units and fixtures](docs/observation-continuity.md#relative-wi-fi-signal).

Channel and operating survey frequencies use MHz with up to three
fractional digits. Whole-MHz observations retain integer values. Upgrade
Core's integration before using a relay that sends fractional centers.
See [Linux frequency handling](docs/observation-continuity.md#linux-frequency-offsets).

The optional [`station` object](docs/local-wifi-links.md#linux-relays)
travels alongside `interfaces`. Its status is independent of cached channel
availability. The relay timestamps the start of the collection cycle.

An optional `survey` list holds one operating-channel object
with `frequency_mhz`, `noise_dbm` and `busy_pct`. Unknown values are `null`.
A relay may include both `busy_ms` and `active_ms` as interval differences.
For example, 1 ms busy out of 10,000 ms active gives 0.01%. Omit
`busy_pct` with that pair or supply the unrounded result of
`100 * busy_ms / active_ms`. Percentage-only reports remain supported.
See [Wi-Fi busy time](docs/observation-continuity.md#wi-fi-busy-time).

If the survey marks several frequencies in use, leave `survey` empty.
You can send [noise levels](docs/observation-continuity.md#noise-by-channel)
in `noise_by_channel`, [busy intervals](docs/observation-continuity.md#busy-time-by-channel)
in `busy_by_channel` and [airtime](docs/observation-continuity.md#airtime-by-channel)
in `airtime_by_channel`. Each list can stand alone. Include the same
frequencies in every list you send. In **Sources → Wi-Fi channels**,
choose a frequency under **Airtime by channel**. Each bar uses the time
the adapter spent on that frequency.

When the adapter reports one frequency, **Channel activity**
shows each direction separately. A survey may include
`"airtime_ms": {"active": 10000, "rx": 4213, "tx": 690}` even without
busy or noise measurements. Use interval differences in milliseconds.
Omit missing directions. Do not add these times to the busy counter.
See [driver support and validation](docs/observation-continuity.md#adapter-airtime).

**Scan time** shows the time the driver spent scanning on the
operating channel during the measured active interval. The integration
only reads the counter. This duration can overlap other bars and does
not tell you which application requested a scan. See [channel timing](docs/observation-continuity.md#operating-channel-scan-time).

**Whole-radio timing** shows how long a Wi-Fi radio was on, receiving,
transmitting or scanning between checks, where Linux supplies those counters.
It can work even when no operating channel is reported. Times may overlap
and multiple interfaces may share the same radio. Spectrum Sentinel requests
no scan. See [timing limits](docs/observation-continuity.md#whole-radio-timing).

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

In **Surveys**, **Newest survey** follows the latest current report. Choose a
receiver to stay with its source ID. If it stops reporting or disappears,
the chart clears until that source reports again. When another receiver has
a current survey, **Follow latest** switches back to automatic selection.
The selection is local to the panel and resets on viewer or connection change.

Choose a frequency range to see its peak, bin count and
observation times. Stripes show gaps between measured ranges. Focus
**Frequency bin** and use the arrow keys to step through samples or Home and
End to reach the first and last. The slider moves by reading, so crossing a
gap can move the marker a long way. Overlapping segments can contain more
than one reading at the same frequency.

Select the value under **Peak in view** to jump to the strongest reading
in the current range or isolated segment. Use **Back to** below the slider
to return to the exact reading you were inspecting. Changing the selection
or receiving a different reading clears the shortcut. Neither action asks
the receiver for a new survey.

## Verification

```sh
python -m pip install -r requirements-test.txt
python -m unittest discover -s tests -v
npm ci --ignore-scripts && npm test     # Node 20.19+; DOM checks, no browser launch
```

`tests/ha_smoke.py` is for a disposable Linux container with the matching,
official HA Core image. Do not run it against a live installation. It starts its
own HA server on container loopback and submits labeled test measurements. See
`docs/verification.md` for the exact isolation command and test scope.
The [RF rise replay](docs/rf-alert-replay.md) reports latency, misses and
unmatched advisories on labeled cases and two public measured backgrounds.

## Sources

[1] <https://raw.githubusercontent.com/home-assistant/core/2026.12.2/homeassistant/components/panel_custom/__init__.py>

[2] <https://raw.githubusercontent.com/home-assistant/core/2026.12.2/homeassistant/components/bluetooth/api.py>

[3] <https://raw.githubusercontent.com/Distrotech/iw/master/scan.c>

[4] <https://github.com/pothosware/SoapySDR/wiki/PythonSupport>

[5] <https://github.com/pothosware/SoapySDR/wiki>

[6] <https://raw.githubusercontent.com/kismetwireless/kismet/master/capture_userspace_usb_wifi/userspace-wifi/SDR.md>

[7] <https://github.com/xmikos/qspectrumanalyzer>

[8] <https://kismetwireless.net/docs/readme/datasources_wifi>

[9] <https://raw.githubusercontent.com/Distrotech/iw/master/survey.c>

[10] <https://raw.githubusercontent.com/pothosware/SoapySDR/master/include/SoapySDR/Device.hpp>

[11] <https://raw.githubusercontent.com/pothosware/SoapySDR/master/include/SoapySDR/Constants.h>

[12] <https://raw.githubusercontent.com/osmocom/rtl-sdr/master/src/rtl_power.c>

[13] <https://raw.githubusercontent.com/greatscottgadgets/hackrf/main/host/hackrf-tools/src/hackrf_sweep.c>

[14] <https://raw.githubusercontent.com/greatscottgadgets/hackrf/main/docs/source/hackrf_tools.rst>

[15] <https://raw.githubusercontent.com/torvalds/linux/v6.18/include/uapi/linux/nl80211.h>

[16] <https://raw.githubusercontent.com/torvalds/linux/v6.18/net/wireless/nl80211.c>

[17] <https://raw.githubusercontent.com/torvalds/linux/v6.18/Documentation/userspace-api/netlink/intro.rst>

[18] <https://raw.githubusercontent.com/home-assistant/home-assistant.io/current/source/_docs/automation/trigger.markdown>

[19] <https://raw.githubusercontent.com/sigmf/SigMF/v1.2.6/sigmf-schema.json>

[20] <https://sigmf.org>

[21] <https://raw.githubusercontent.com/pothosware/SoapySDR/soapy-sdr-0.8.1/include/SoapySDR/Device.hpp>

[22] <https://raw.githubusercontent.com/pothosware/SoapySDR/soapy-sdr-0.8.1/python/SoapySDR.in.i>

[23] <https://raw.githubusercontent.com/pothosware/SoapySDR/640ac414f7c8bd77a581661d5d99372cd79419f3/swig/python/SoapySDR.in.i>

[24] <https://raw.githubusercontent.com/torvalds/linux/v6.18/Documentation/netlink/specs/nl80211.yaml>

[25] <https://docs.fcc.gov/public/attachments/fcc-20-51a1.pdf>
