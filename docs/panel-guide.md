# Using Spectrum Observatory

This guide follows the development version. [Check your version](../README.md#which-version-do-i-have)
if the names on your screen differ. For a first installation, start with
[Marketplace](marketplace-install.md).

| In the sidebar | What you can do |
| --- | --- |
| [Overview](#nearby-activity) | Find the last reading before a gap and check its source. |
| [Sources](#source-status) | Check [Wi-Fi](#wi-fi-results), [Bluetooth](#bluetooth-scanners), [sensors](#signal-sensors) or [mesh networks](#mesh-networks). |
| [Spectrum](#spectrum) | Try the sample or compare measured power with the baseline. |
| [Surveys](#surveys) | Inspect a recorded sweep and the gaps between ranges. |
| [Events](#events) | Review a change, save its evidence and [check alert behavior](#alerts-and-freshness). |

## First steps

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
interface or a Bluetooth scanner. Select **Source status** to see
what each check found. **View Bluetooth adapters** lists adapters and
proxies. If Bluetooth hasn’t been set up, select **Open Devices & services**
and add the Bluetooth integration.

With the keyboard, use Left and Right to browse the tabs. Press Enter or
Space to open a view, or Escape to return to the current tab.
On **Events**, choose **Receiver settings** to open the integration page
if external reports are off.

If Home Assistant disconnects, leave the panel open. Your tab will update
automatically when it reconnects. If you see **Readings unavailable**, the
panel will retry. You can also select **Refresh**.

## Nearby activity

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

## Source status

Follow a shortcut from **Overview** to put that report first. For example,
**View Bluetooth** opens the scanner summary above Wi-Fi. On a wide screen,
the signal chart sits beside the scanner summary. Choose **Overview** beside
the report title to go back. Opening the **Sources** tab directly starts
with Wi-Fi and Bluetooth. Use **Jump to** to find another section.

The [Source status](receiver-paths.md) table shows what Home Assistant
can read and when each source last reported. Its count includes entries
for disabled sources and checks with no readings. One adapter can have
several entries. Check the status beside a value to see whether it’s current.
On Linux, it also shows whether visible Wi-Fi interfaces are administratively
up or down, without treating that as reception.

**Measurements** names the source of each reading. Select a value to
open its report. A Home Assistant sensor, a saved access point reading,
a Wi-Fi link and a Bluetooth scanner can each have a row. If several
sources of the same kind report, the row shows the first with a usable
reading. Open **Sources** for the others. If a single signal sensor
is all you have, select its name on the chart to see its report.
You’ll find **Measurements** under **About these readings**.

### Signal sensors

[HA signal strength](ha-signal-strength.md) adds reports from eligible
existing sensors without opening a device or assuming what medium they observed.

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
empty at first to use [automatic selection](ha-signal-strength.md#choose-your-sensors).
If you see **Disabled sensor found**, choose **Open Entities** and filter
by **Disabled**. Spectrum Observatory leaves those sensors off.

### Bluetooth scanners

[Bluetooth scanner diagnostics](bluetooth-scanner-paths.md) show existing
Home Assistant scanners and the age of cache records selected from them,
without starting discovery or exposing device identities. An incomplete
scanner list is shown separately from the advertiser count.

**0 addresses seen in the last minute** means Home Assistant has a
scanner but no recent addresses in its cache. Select the count to see
the scanner details. If the last scanner disappears, the count goes
away and **View Bluetooth adapters** opens Home Assistant’s adapter list.

If a scanner was idle at the last complete check, administrators can
choose **View scanner activity** on Overview to see the affected
scanner. A connection can temporarily pause scanning while earlier
advertisements remain visible.

To see which scanners were set to ask for more details, choose
**Active** under **Sources → Bluetooth nearby**. Choose **Passive**
for a scanner that was only listening. These [scan mode links](bluetooth-scanner-paths.md#requested-and-current-scanning-modes)
open reports without changing how Home Assistant scans.

In **Sources → Bluetooth nearby**, the chart shows the signal strength
of new reports at each check. A gap can appear while the one-minute count
still includes earlier reports. If the latest check has no new signal,
choose **Last reading** to see the most recent signal in the chart.
**Show latest** returns to the newest check, even when it’s a gap.

To find a Bluetooth adapter or proxy with room for another connection,
open **Sources → Source status → Review scanners**. With three
or more matches, [Free slots first](bluetooth-scanner-paths.md#read-a-group-before-it-changes)
can move scanners with space to the top. Slot counts reflect the last check.

In **Sources → Source status**, a Bluetooth scanner can also show
**Cached advertiser TX power**. This optional value describes what the
remote device advertised. Its update time is unknown. Use the separate
received signal reading for RSSI. Neither value measures spectrum power.
See [Bluetooth transmit metadata](bluetooth-scanner-paths.md#cached-advertiser-tx-power).

### Mesh networks

[Mesh diagnostics](mesh-diagnostics.md) read existing ZHA Zigbee and
Z-Wave JS caches, Matter's Thread/Wi-Fi/Ethernet diagnostic attributes, and
Thread border-router integration state. They don't start new radio work.
Keep the Z-Wave JS controller registered and enabled in Home Assistant.
You can leave its statistics sensors disabled. If you have several Matter
servers, only the first one Home Assistant loads contributes readings.
**Source status** shows when a check covers only part of your setup.

When Overview shows device diagnostics and one source is unavailable,
choose **View issue** to open its report. You can still use the other
readings. If the problem clears while you’re reading, the selection
clears too. Choose **Overview** to see what’s changed. If several
sources are unavailable, check each one under **Mesh networks**.

In **Sources → Mesh history**, use **Previous change** and **Next change**
to see which networks changed together. If the only change is at the
latest check, choose **Before change**. A hollow mark means Home Assistant
loaded the integration. The radio may still be offline.

## Wi-Fi results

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
[power limits](observation-continuity.md#wi-fi-transmit-limits)
for each frequency in use. **Transmit** is the driver’s power limit.
**Density** is its power spectral density limit. Neither tells you how
much power the adapter is sending. **Unknown** means Home Assistant
couldn’t confirm a value for that frequency.

**0% busy** means the adapter reported no busy time during the interval
shown. A missing percentage means there’s no comparable interval yet.
After a gap, wait for a second reading. An adapter can report noise
and busy time even when there are no saved networks.

The driver may also show a **Transmit power setting** while the radio
is idle. A 0 dBm setting tells you nothing about channel activity.
Look under **Wi-Fi channel settings** or **Channel and power settings**
for the limit at each link’s control frequency. A 12.5 dBm setting
and a 17.5 dBm limit can both be correct.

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

### Compare interfaces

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

## Local driver channel inventory

In **Sources**, **Compare by band** filters the local Wi-Fi chart and
frequency table when the driver lists more than one group. The antenna
table still covers all local radios. A reading of **13 of 14** means the
driver lists 14 frequencies and marks one disabled. The bars share a count
scale across radios and keep that scale when you filter. If the selected
band disappears, the panel returns to all bands. Filtering uses the current
report and doesn’t change the radio.

Choose **Sub-1 GHz** to check for [Wi-Fi HaLow details](observation-continuity.md#wi-fi-halow).
If your adapter reports them, you can compare channel width, receive and
transmit streams, short guard intervals and target wake time support.
**Conflicting reports** means the driver listed a wider channel than its
stated maximum. Other readings remain available.

With the local Wi-Fi observer enabled, Spectrum Observatory reads
the kernel's PHY inventory directly from the Home Assistant runtime. The
split `nl80211` metadata query does not need `iw`, trigger a scan, retune the
adapter, or change its mode.[^24] The integration checks at most once a minute
and hides overdue inventories rather than keeping an old result on screen.

Each row shows the lowest and highest reported channel centers, the number
of distinct centers, and how many the driver marked disabled. Centers are
grouped by actual frequency rather than assuming the driver's band label is
accurate. For example, centers in the 5.925–7.125 GHz range appear in the
6 GHz group.[^25] Unmapped centers are shown individually under their driver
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
[local link readings](local-wifi-links.md) for counter semantics and limits.
On supported Linux adapters, **Local Wi-Fi links** also shows the last
and average [signal per receive chain](local-wifi-links.md#per-chain-signal).
Chain numbers come from the driver. Missing numbers are skipped.

If you see **[Saved access point](local-wifi-links.md#saved-access-point)**,
the adapter kept a signal reading for your connection. It can appear
even when the driver has no packet signal to show. **Entry age** tells
you how old the saved record was at the check. The signal can be older.
An adapter score out of 100 uses the adapter’s own scale.

[Beacon and acknowledgement signals](local-wifi-links.md#station-activity-and-frame-signals)
appear separately when available. Driver inactivity includes both
transmitting and receiving, so signal sample times remain unknown.
[Wi-Fi traffic](local-wifi-links.md#traffic-and-estimated-throughput)
shows how much data the radio sent and received. Some adapters also
estimate how fast they can send data to the access point.
If the driver splits its counts by traffic ID, open
[Traffic by ID](local-wifi-links.md#traffic-by-id) below the link table
to see which groups recorded retries or failed transmissions.
If you see [Airtime weight](local-wifi-links.md#airtime-weight),
that’s a scheduling setting. To see how long the link actually spent
sending or receiving data, look for **Airtime**.

Some drivers also report [Wi-Fi protection and timing options](local-wifi-links.md#protection-and-timing).
When comparing two links, **On** means the driver confirmed the option.
A dash means it didn’t say.

## Spectrum

On **Spectrum**, **Show sample**
opens a simulated chart. Tap a point or move the slider to compare the
power at that frequency with the baseline. Choose **Set marker**, then
move to another point to compare the two. **Back to peak** selects the
strongest signal. The sample won’t be saved or trigger alerts.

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

## Surveys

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

For help importing a recording, see [wideband surveys](receiver-guide.md#wideband-surveys).

## Events

On **Overview**, **Latest power event** shows the last rise the panel
received, even after the power has dropped. Check the time and receiver.
Choose **View in Events** to go straight to that row. If you filtered
the list to a different receiver, **Show all events** clears that
filter. Any file you’ve already prepared stays open. Preparing a
different event replaces it.

**This is not an alarm system or a jammer detector.** A sustained rise is
evidence that the received power changed on the measured frequencies. It does
not identify a transmitter, establish intent, or prove an intrusion. An
unreported band, sleeping device, disconnected receiver, or affected telemetry
link can be invisible. Do not make this the sole basis for a security decision.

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

If you see **Waiting for Spectrum Observatory** after saving, give the
integration a moment to restart. If the message stays, check its status
under **Settings → Devices & services**. **Administrator access required**
means Home Assistant has refused the request. Switch to an administrator
account. A prepared download disappears when access ends. Open the event
again to prepare a new file if the event is still available.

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
receiver. See the [review contract](incident-review.md) for precise
boundaries, retention and examples.

The admin WebSocket command is `spectrum_observatory/export_rise`, with an
`evidence_id` taken from `recent_rises` in the admin snapshot. Snapshots and
automation events do not include the full evidence arrays for historical rises.

## Alerts and freshness

If the sidebar goes eight seconds without an update, it hides the old
readings and alarm and shows **Updating readings…**. You’ll also see
this when you return after switching apps. A hidden alarm doesn’t mean
the signal returned to normal. Home Assistant keeps monitoring while
the [panel waits for an update](scoped-snapshots.md#returning-to-the-panel).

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

After a [detected Core host suspend](incident-review.md#host-suspend),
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
receiver.[^18] The event fires when an individual receiver first enters the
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
example [corroborated RF advisory](../examples/corroborated_rf_advisory.yaml) waits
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

See [the receiver guide](receiver-guide.md) for accepted formats and reporting intervals.

## Sources

[^18]: <https://raw.githubusercontent.com/home-assistant/home-assistant.io/current/source/_docs/automation/trigger.markdown>

[^24]: <https://raw.githubusercontent.com/torvalds/linux/v6.18/Documentation/netlink/specs/nl80211.yaml>

[^25]: <https://docs.fcc.gov/public/attachments/fcc-20-51a1.pdf>
