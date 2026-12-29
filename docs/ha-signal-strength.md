# Home Assistant signal-strength reports

**Overview** shows up to three recent reports at first. If more are available,
select **Show all** to compare up to eight sensors. Expanding the list keeps
the same scale. The numbers in labels such as **HA signal 1** match those
in **Sources**. The panel keeps entity names private.

Times show when Home Assistant received each report. A sensor can repeat
an older reading. Open **About these readings** below the sensors for
help with the labels and units. Select a sensor to see its report times.

A bar shows the latest value in dBm. A tick marks the preceding report
the integration saw from that sensor. For example, a change from −68 dBm
to −62 dBm reads **6 dB higher**. **No change** means two different
reports contained the same value. If only some sensors have two recent
reports, **No comparison** marks those with just one.

## What’s the difference between dB and dBm?

**dBm** measures a power level relative to one milliwatt. The bars use
this scale. The source might be reporting received strength or a device’s
advertised transmit power.

**dB** describes a relative level. A sensor might report antenna gain,
signal quality or line loss. Higher can mean more loss. The panel shows
the current and previous numbers side by side or on separate lines on
a phone. Compare the same sensor over time. For example, 9 dB followed
by 12.5 dB reads **3.5 dB higher**. To find only relative sensor readings,
select **Sensors** in Source status and search for `dB`.

The [source review](evidence/device-compatibility/signal-units.md) explains
why the panel shows these readings separately.

## When did the report arrive?

In **Sources → Source status**, search for a sensor such as
**HA signal 4**. Select its age, for example **28 s ago**, to see when
Home Assistant received the latest report and the previous one, if
available. You can keep several reports open at once. Select
the age again or press Escape there to close the details. Your search
stays in place.

The times follow your Home Assistant profile. Check the date and UTC
offset when comparing reports across midnight or a daylight saving
change. A sensor can repeat an older reading, so the time it took the
measurement may be unknown.

From **Overview**, select a sensor number to open its report with the
times already visible. **Back to sensors** returns to the reading. From
**Measurements**, **Back to measurements** returns to the shortcut.
Escape works from the row or the back button.
An existing search stays in place if it includes the report. Otherwise,
the panel clears the filter to show the row. Choose **Restore previous
filter** to return to the search.

**View signal sensors** takes you to the first current match if your
search includes one. Otherwise, it shows the sensor group. Return to
**Overview** to restore your original filter. A search you edit yourself
stays in place.

## Choose your sensors

If **Signal sensors** says **Monitoring is off**, turn on **Signal strength
sensors** in **Settings → Devices & services → Spectrum Observatory →
Configure**. Your saved list stays in place. If you see **Disabled sensor
found**, select **Open Entities** to check which sensors Home Assistant
has disabled.

By default, the observer follows up to eight sensors. If all eight keep
reporting, another sensor can stay out of view. To choose which ones
to follow, open **Settings → Devices & services → Spectrum Observatory
→ Configure → Signal sensors**. Pick up to eight and drag them into
the order you want. The first is **HA signal 1**. The panel uses those
positions even after a restart or an entity rename.

You can keep a saved sensor in the list while it’s disabled or waiting
for setup. Move it or add another sensor as usual. The panel waits for
a usable reading and won’t enable the sensor for you.

After you save changes, **HA signal 1** could refer to a different
sensor. If the panel says **Sensor numbers may have changed**, check
the order in **Signal sensors** and open the report again. Your search
still matches the number you typed.

If you delete the second sensor, **HA signal 3** keeps its number and
**HA signal 2** shows **Sensor not found** after the next check. A replacement with the same
entity name won't take its place. Only the remaining sensors appear
in the picker. If at least one remains, **Close gaps in the panel**
lists the missing numbers. Select it or edit the list to renumber
the remaining sensors.
If none remain, choose new sensors or select **Clear
my list and choose automatically**. That option is also how to return
to automatic selection at any time.

To pause observation and keep your choices, turn off **Signal strength
sensors** and save. Spectrum Observatory ignores queued sensor updates
as soon as Home Assistant saves the change. The sensors themselves keep
working. Your list is ready when you turn observation back on.

## Why did a reading disappear?

**Sources → Signal sensors** shows how many tracked sensors have a
recent reading. For example, **2 of 3 reporting** means two sensors
have readings in Overview. The third still has a row in **Receiver
reports**. Select **Check missing readings** or, when it’s the main
action, **Check signal sensors**.
The panel keeps your search if it matches a missing reading.

If none of your selected sensors has a current reading and there’s no
other activity to show, Overview lists each sensor with its status.
Select a sensor number to open its report. **Back to sensors** or
Escape takes you back to that number. If your search hid the report,
**Restore previous filter** brings the search back. **Check signal
sensors** opens the first matching report. You can leave Wi-Fi and
Bluetooth off.

Each settings link appears beside the first visible report that needs it.
Search for a sensor number to see its own guidance and available actions.

| Status | What to check |
| --- | --- |
| Sensor not found | Home Assistant no longer lists this sensor. Select **Review sensor list** to replace it or close the gap. |
| Sensor disabled | Select **Open Entities** and filter by **Disabled**. The panel keeps the sensor's number. |
| Waiting for setup | Home Assistant has [restored details](https://www.home-assistant.io/docs/configuration/state_object/) for this sensor. Check whether its integration has loaded. |
| Check sensor type | Check that the selected sensor still reports signal strength in dBm or dB. |
| No reading yet | Check that the selected sensor still exists, is enabled and has sent a recent reading in dBm or dB. |
| Stale | The report expired or the host resumed from sleep. Some sensors only update when the value changes. |
| Value unknown | Home Assistant has no value for this sensor. Check its next update. |
| Sensor unavailable | Home Assistant marked the sensor unavailable. Check the integration that provides it. |
| Invalid reading | Check for a number within the panel’s range of −200 to 100 dBm or −300 to 300 dB. |
| Reading unavailable | The panel has no further details. Check the sensor’s state in Home Assistant. |

**Last valid report** shows when Home Assistant received the last usable reading.
The gap may have started later. The reading returns with a new valid
report. **Reporting again** means the observer saw an interruption,
even if the sensor recovered before you saw the gap. A comparison
needs two recent reports after the interruption. The first can repeat
the value you saw before the gap.

With a saved list, the count includes every position. In automatic mode
a sensor only joins after a valid report. A new sensor can take the place of one without
a recent reading, so the count can change even if the missing sensor
hasn’t recovered.

## Which sensors can appear?

**Signal strength** in Source status shows values already reported to
Home Assistant. It is enabled by default. To turn it off, clear **Signal
strength sensors** in the integration options.
It makes no service calls or device, network, driver, or radio requests.

In automatic mode, **Disabled sensor found** means a recent check found
at least one disabled entity marked as a signal strength sensor. Select
**Open Entities** and filter by **Disabled**. This tells you there is
an entry to investigate. Its unit and ability to report may still be unknown.

If the row says **Waiting**, check **Settings → Devices & services →
Entities**. Look under **Disabled** as well as **Enabled**. In the
[Home Assistant table](https://www.home-assistant.io/docs/organizing/tables/),
filter by activation first. A disabled entity has no state, so filtering by
device class can hide it. Spectrum Observatory never enables a sensor.

For example, [Matter Wi-Fi diagnostics](https://github.com/home-assistant/core/blob/2026.12.3/homeassistant/components/matter/sensor.py)
can include a received signal reading that starts disabled. [iBeacon](https://github.com/home-assistant/core/blob/2026.12.3/homeassistant/components/ibeacon/sensor.py)
uses the same device class and unit for received strength and advertised
power. Check what the source measures before interpreting a change.

Any loaded integration can supply an eligible report. The source must be an
existing, enabled HA registry sensor with `signal_strength` as its device class,
a finite reading in `dBm` from −200 to +100 or `dB` from −300 to +300,
and a valid report time.[1][2] These bounds are input checks in
Spectrum Observatory. The two units share the eight slots.
Disabled sources, restored placeholders, and writes that predate registration
are excluded.
It also requires a newer write when a tracked ID changes registry owner.
An unrelated registry edit does not invalidate a report. No brand or model
match is required. Percentages, `dBFS` and other units are excluded.
No new native sensor is created by this view.

**Received by Home Assistant** uses the [last reported time](https://www.home-assistant.io/docs/configuration/state_object/). It is not necessarily the time
of a new physical measurement. An unchanged value can be written again and
have a later report time; merely reading it does not renew it.[1] An admitted
value expires after 120 seconds of report age, anchored on the monotonic clock.
Outdated or unavailable rows do not display a current value. Within one loaded
observer, a retained report or recently removed source cannot regain freshness
from the same write after a clock correction. When the bounded record of removed
sources fills, its oldest cutoff becomes a shared minimum report time for new
sources. After a backward clock correction this can delay their admission.

## Which reports can be compared?

Both reports must be less than 120 seconds old and belong to the same
registry owner and unit. A checked change from dBm to dB or back starts
a new comparison history and, in automatic mode, a new number.
A brief switch between checks interrupts the comparison even
if the original unit returns. The new report must have a later Home Assistant write
time. Reading the same cached state twice leaves the tick where it was.
The observer can miss writes between checks. Some integrations only
write a state when it changes. The interval between reports varies,
and two readings alone cannot establish a trend.

An outage observed by the integration, removal, owner change, expiry,
or detected host resume breaks the comparison. The earlier reading
expires on its original deadline, even when the current one is renewed.
The observer checks both report ages on each tick and snapshot.
A forward clock correction can shorten either deadline. Setting the
clock back cannot restore the lost time or revive an expired report.

For example, suppose a sensor reports −64 dBm, becomes unavailable
and returns at −58 dBm before the next check. You’ll see −58 dBm and
**Reporting again**. If the next check finds a newer report at −60 dBm,
the comparison reads **2 dB lower**. It starts with the −58 dBm report.

If Home Assistant removes the sensor state, the observer drops its
comparison immediately. This works even when the registry entry stays
in place and the state returns before the next tick. A new write gets
a new number in automatic mode. A saved sensor keeps its position.
Both need another fresh write before showing a comparison.

## Scope and privacy

The observer tracks up to eight sensors with local aliases. It refreshes those
cached states on the existing ten-second tick. For a saved list it resolves
only those registry entries and listens for changes to tracked states.
The ordered references stay in Home Assistant's integration options.
The panel identifies each choice with its number and a `selected` flag.
A selected position with no usable report yet has `state: waiting`,
no measurement and null time and basis. The optional `waiting_reason`
can be `missing`, `disabled`, `restored`, `incompatible`, `unknown`,
`unavailable` or `invalid`. Without a known reason, the panel says
**No reading yet**. Opening a report uses the last check.

In automatic mode, when space is available it walks
a registry values view in batches of 128, without copying every state or
storing a separate entity inventory.[3] Discovery pauses for 60 seconds after a
complete pass. If registry changes invalidate the cursor, it resumes on the
next tick by skipping up to 4,096 previously examined entries, or restarts if
the skip would be larger.

While looking for the first report, discovery can keep one local reference
to a disabled signal strength sensor. The next ten-second check rechecks
that registry entry only while no sensor occupies a slot. The reference
is discarded on removal, enablement, a change of class, a tracked report,
host resume or shutdown. Only `disabled_signal: true` can appear on the
anonymous waiting row. No enabled state, sensor reading or count is implied.

Automatic selection uses Home Assistant's [state addition and removal listeners](https://developers.home-assistant.io/docs/integration_listen_events/).
It accepts up to 32 addition events per tick interval. On the next event
loop turn it reads each pending entity at most once, in arrival order,
while a slot is available. A sensor can return as unavailable and then supply a reading
in the same Home Assistant callback. The queue holds only local IDs.
Duplicates consume budget. Removal drops the pending ID and stopping the
observer cancels the queued work. Pending IDs count against the next
budget if a tick occurs before the read. Later discovery can pick up
other current states when space is available.
Removal frees a tracked slot even when all eight slots are full. The
[removal event](https://github.com/home-assistant/core/blob/2026.12.3/homeassistant/core.py#L2206-L2220)
can carry a later write than the observer saw. Its timestamp helps keep
that old report from returning under a new owner. Only stale or unavailable
slots can be reclaimed for a new sensor. A rejected newcomer leaves those
rows in place. The list shows a sample of the sensors Home Assistant knows
about.

A [filtered listener](https://developers.home-assistant.io/docs/integration_listen_events/)
receives state changes only for the tracked IDs. A change to an unknown,
unavailable, invalid, restored or incompatible value interrupts the pair.
Valid readings still enter through the existing observer checks. The listener
uses the event’s [update time](https://github.com/home-assistant/core/blob/2026.12.3/homeassistant/core.py#L1880-L1892)
because a repeated write can change the report time on the same state
object. If a delayed event falls between two checked reports, only the
comparison is removed. The observer stores no event backlog and skips
registry lookups on changes. A device outage that Home Assistant never
reports can go unnoticed.

The admin-only snapshot exposes an alias, report time, state and current
value. Existing `ha_signal` rows use `signal_dbm`. Relative readings have
their own `ha_signal_db` kind and `signal_db` field. Older panels skip
the unfamiliar kind. A current row can also include `previous_report`
with only `at` and the corresponding value field. The comparison stays
in memory. A panel cannot reconstruct a pair by matching aliases
across snapshots.

When the observer has numbered sensors, the snapshot includes one
random `receiver_paths.signal_revision` for the whole list. The observer
generates it on startup and discards it on shutdown. It contains no host
or registry data. A change closes open sensor details and retires the
old shortcuts, even if the readings look identical. Ordinary refreshes
keep them open. Older integrations omit the field, so the panel cannot
detect a reload between two such snapshots.

A current row can carry `resumed_after_gap: true` in place of
`previous_report`. This applies only to the first checked reading after
the interruption under the same alias. Automatic selection gives a
replacement a new alias. A saved list excludes the replacement.

For an unavailable row, the optional `reading_issue` field distinguishes
[Home Assistant’s two missing states](https://developers.home-assistant.io/docs/core/integration-quality-scale/rules/entity-unavailable/)
(`unknown` and `unavailable`) from an unusable reading (`invalid`).
The row keeps `state: unavailable` for older clients and omits the
value, the previous report and the original state text. A write without
a valid time cannot supply a reason.

The observer does not expose entity names, registry IDs, source locations or raw
attributes. It does not infer a Wi-Fi or Bluetooth channel, RF spectrum,
frequency coverage, a transmitter, interference, or intent. These reports are
not fed into the live RF alarm or RF evidence. See
[installation modes](installation-modes.md) for routing other receivers.

## After a detected host resume

An active observer marks previous readings stale before returning the next
snapshot or examining cached states. Explicit outages remain unavailable.
The last report time and anonymous alias remain visible until the slot is
reused or the source is removed. No device is polled to replace a reading.

The observer compares [Linux clocks](https://docs.kernel.org/core-api/timekeeping.html)
using [Python's boot clock](https://docs.python.org/3/library/time.html#time.CLOCK_BOOTTIME).
Where the boot clock is unavailable, the ordinary monotonic expiry remains
and sleep detection cannot be guaranteed.

Home Assistant timestamps writes in wall time. The observer requires a
write strictly later than the time it first detected the interruption.
This also covers a cached write that discovery had yet to see. A reading
written between wake and detection can therefore be skipped. A backward
clock correction can delay recovery until writes pass the previous cutoff.
The cutoff applies for the life of the loaded observer and clears on stop.

A sensor can recover by reporting the same dBm value again. See the
[Home Assistant announcement](https://contributors.home-assistant.io/blog/2024/03/20/state_reported_timestamp/)
and [Core's unchanged-state branch](https://github.com/home-assistant/core/blob/9bb855bb1b7c3ac0427c71e3f6a77af9b6a27dcd/homeassistant/core.py#L2547-L2558).
The existing tick reads the updated timestamp without subscribing to
every state report.

[Unit tests](../tests/test_managed_signals.py) cover slot reclamation,
unseen writes and rollback. [Isolated Core tests](../tests/ha_smoke.py)
simulate resume before a snapshot, tick or added-state callback and
verify recovery through the admin WebSocket. The [research receipts](evidence/signalresume/receipts.json)
retain the old blog URL's HTTP 301 error and the separate successful
canonical capture. Only the canonical page supplied blog evidence.

## Sources

[1] <https://contributors.home-assistant.io/core/internals/states/>

[2] <https://raw.githubusercontent.com/home-assistant/core/2026.12.2/homeassistant/components/sensor/const.py>

[3] <https://raw.githubusercontent.com/home-assistant/core/2026.12.2/homeassistant/helpers/registry.py>

This product includes software developed by UncleCode (https://x.com/unclecode) as part of the Crawl4AI project (https://github.com/unclecode/crawl4ai).
