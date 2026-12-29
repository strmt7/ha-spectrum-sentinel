# Bluetooth scanner diagnostics

The administrator's **Source status** table distinguishes a scanner that
Home Assistant has registered from one that supplied an eligible recent entry
in Home Assistant's Bluetooth cache. Home Assistant exposes both connectable
and non-connectable registered scanners through its read-only inspection
API.[1] The check works with existing local adapters and remote proxies; it
does not set up Bluetooth or start, stop, connect, or change a scanner.

- **Reported:** Home Assistant selected a cached advertisement from this
  scanner with a recent timestamp, even if its signal value is a placeholder.
  The row shows the age of the newest
  matching record checked, not when the cache was read.
- **No report selected:** The scanner is registered, but the eligible
  cache records did not include it. Home Assistant selects a record per
  advertiser, so another scanner can have heard the same advertiser without
  owning that record.[2] This is not proof the scanner is quiet or broken.
- **Partial check**, **Not accessible**, and **Unsupported here:** Incomplete
  or unavailable information. Missing record attribution is not a negative
  match. An unavailable scanner list does not erase a valid aggregate; a
  capped cache read does not show a numeric cache total.
- **Stale:** The cache check was not renewed within 40 seconds or the host
  clock lost continuity. The row keeps its alias. Check age is available
  only across a continuous interval. Mode, type and record age are hidden.

When available, the row shows Home Assistant's reported active, passive or automatic mode
and USB, UART, or remote type.[3] The [requested mode](#requested-and-current-scanning-modes)
can differ from the mode at check time. The newest record must be at most 60 seconds old. Both ages
use elapsed monotonic time, consistent with the timestamp Home Assistant
converts to wall time for its own Bluetooth WebSocket.[4]

## Scanner groups

With 17 to 128 registered scanners, **View this group** opens the reports
for up to 16 scanners. Each scheduled check moves to the next group. A
stable list of 17 takes two checks to cover, even if Home Assistant changes
the order. The Bluetooth address count still uses the shared cache. The
panel leaves out totals for scan activity and connection slots while only
one group is visible.

**Reporting in this group** shows how many scanners on screen supplied each
reading. For example, **Connection slots · 1 of 2** means one of the two
scanners reported its capacity. Select it to see that scanner’s free slots.
**Activity** takes you to a paused scanner first, if there is one. The
shortcuts follow the group as it changes. They use the existing
[Home Assistant scanner diagnostics](https://contributors.home-assistant.io/core/integrations/bluetooth/#inspect-scanners)
without starting a scan or testing a connection.

If the scanner list is incomplete and Home Assistant’s count can’t be
matched to a group, **Available scanner reports** links to individual
readings without a total. A missing slot count doesn’t mean a scanner is
full. [Bluetooth proxies](https://esphome.io/components/bluetooth_proxy/)
can have different connection limits.

### Read a group before it changes

Under **Source status**, search for the scanners you want to inspect.
With two matches, choose **Compare scanners** to read their settings and
measurements side by side. With one match, choose **Review scanner**.
With three to 16 matches, **Review scanners** shows a short list. Open
a scanner to see its readings. You can leave several open at once.
A scanner with no further details shows just its status.

If you search for `scanner 1` and see **The scanner list changed**, check
the adapter details before comparing readings. Another scanner may have
taken that number. The change could also be elsewhere in the list, or
Home Assistant may have restarted. Two adapters can have the same type.

**Dismiss** keeps the search and returns you to the search field. The
panel can warn you again after another change. If a shortcut clears your
search, **Restore previous filter** brings back the warning too. Moving
between groups alone won’t trigger it.

Choose **Free slots first** to move scanners that reported room for a
connection to the top. The checkbox appears only when it would change
the order. **Free slots 0 of 3** means all three slots were in use.
**No slot count** means the scanner supports connections but didn’t
report a usable count. **Advertisements only** means the scanner can
listen but can’t connect. The order applies only to this snapshot.
Home Assistant still chooses which scanner to use for a connection.

Choose **Compare two scanners** to see the first two in the list side by
side. Use the menus to pick a different pair. Changing the order keeps
your comparison and any open rows. Both columns show the same check,
even if Home Assistant has moved on to another group. **Show scanner list**
takes you back to the summaries and remembers your pair until you close
the review.

**Scanning** shows whether the adapter was scanning at the last check.
**Reports chosen** counts how many addresses have a report from this
scanner in the minute before the snapshot. Home Assistant keeps
[one report per address](https://github.com/Bluetooth-Devices/habluetooth/blob/v7.2.1/src/habluetooth/manager.py#L1721-L1726).
If two scanners heard the same device, one can show zero even though
both are working. [Some devices change addresses](https://www.home-assistant.io/integrations/private_ble_device/),
so the count can also exceed the number of devices.

**With signal strength** counts the chosen reports that include a usable
reading. For example, if two of three reports have readings, the latest
one might be the one without a reading. In that case **Received signal**
says **Missing from latest report**. The comparison shows a dash for
that reading.

**Earlier signal** shows the most recent usable reading from the same
scanner in the last minute. For example, the latest report arrived
3 seconds ago with no reading. Another arrived 13 seconds ago at −61 dBm.
The panel shows −61 dBm with the older report’s age. A different device
may have sent it. You can’t tell whether one device got closer or compare
that reading with the latest device’s TX power.

Search for `earlier signal` to find these rows. A search for `-61 dBm`
or a limit such as `< -60 dBm` skips the earlier value. A saved comparison
shows both report ages as they were when you opened it.

In **Bluetooth nearby**, choose **View affected scanner** to see a
scanner with missing readings. The shortcut prefers a match in your
current search. If it needs to clear the search, you can restore it.
The shortcut only appears when the displayed group includes a match.

When either scanner lacks a **Reports chosen** total, **Report chosen**
shows whether Home Assistant selected a recent report from each scanner.
A positive match can survive an interrupted check even when the total is
unknown.

**Unknown** means a report had no scanner ID or the check reached its
limit before reading every report. You can still compare adapter settings,
scan activity and free slots. The panel leaves out the count of scanners
with selected reports until it can confirm the result.

For example, a UART adapter can report **0 of 3** free slots while a USB
adapter reports no count. The dash in the USB column means there’s no
reading. Zero is also a valid transmit power in dBm. The two scanners can
report different advertisers, so a stronger signal alone can’t tell you
which adapter performs better. A USB connection alone doesn't tell you
whether the radio is built in or plugged into an external port.

The timestamp tells you when Home Assistant supplied the snapshot.
**Report age at capture** tells you how old a selected report was then.
A slot that was free at that time may be occupied now.

If you see **The live list changed**, your comparison still shows the
original readings. For example, if the count drops from 18 to 16, the
live reports fit on one list again. You can finish comparing scanners
17 and 18. An incomplete list alone won’t trigger this notice.

The notice describes the first confirmed change. It stays even if the
count returns to 18. Scanner numbers can be reused, so check the adapter
type when you return to live reports. The panel can also flag a different
registration under the same number and adapter type. A hardware swap
that keeps both the source ID and the reported type can go unnoticed.

Choose **Back to live reports** or press Escape to return to the latest
group with your filter intact. If your scanner is in another group, the
search will keep checking as the groups change. Live updates continue
throughout. The review stays in this panel only. Leaving the workspace,
hiding the page, losing access or losing the scanner list clears it.

### When a scanner changes type

If Home Assistant changes a scanner from **Remote** to **USB**, for
example, a saved reading could belong to either adapter. The address
still counts in **Bluetooth nearby**. The scanner row waits for a new
report before showing signal strength or advertiser transmit power.
When both checks are complete, older records count toward **Reports
with no scanner match** until they expire or Home Assistant replaces
them. This count stays hidden during a window reset.

The check compares the last two known [scanner types](https://github.com/Bluetooth-Devices/habluetooth/blob/v7.2.1/src/habluetooth/models.py)
for the same source. Only USB, UART and remote are comparable. A missing
type, a change in scan mode or a different number of free slots alone
doesn't establish a change. For a rotating list, the integration can
detect a type change only when it next reads that scanner's details.
It cannot establish exactly when the hardware changed.

### Incomplete groups

If you see **Details available for 17 of 18 scanners**, one registration
couldn’t be identified. Choose **View scanner details** to inspect the
current group. With 17 identifiable scanners, the first group shows 16
and the second shows one. **Partial check** stays visible until Home
Assistant supplies a complete list. A missing registration alone doesn’t
mean an adapter is offline.

The integration checks identities across a list or tuple of up to 128
entries and reads optional details for at most 16 scanners per poll.
[Home Assistant warns that scanner properties can be missing](https://contributors.home-assistant.io/core/integrations/bluetooth/).
An unreadable or duplicate source cannot claim a reading. Other unique
registrations keep rotating even if the scanner count disagrees with
the list length. In that case the panel omits the coverage count.
Larger lists and streams keep the 16-scanner limit with one extra item
to detect truncation. Missing optional fields affect only that scanner.

If an adapter stops reporting signal strength, the device still counts.
If Home Assistant can't list the scanners, you can still see the overall
advertiser count. If the scanner count or the discovery cache fails,
the sensor becomes unavailable and its history in the panel resets.
That includes a cache read that stops with an error halfway through.
The panel never shows a partial count from that failed read.

The integration checks again on the next scheduled poll. It doesn't
store the provider's error message or delay other radios with retries.
[Task cancellation](https://docs.python.org/3/library/asyncio-exceptions.html#asyncio.CancelledError)
still stops the poll.

The poll processes up to 2,048 cached records and checks for one more.
These limits apply to the integration's work. Home Assistant builds its
own list. The integration never walks individual scanner device caches or
subscribes to advertisements. It exports no scanner or advertiser
addresses, names, payloads or private identifiers.

Only a complete list can confirm removal. Missing scanners keep their
anonymous numbers during an incomplete check, which can leave new scanners
unnamed. Numbers can be reused after confirmed removal and across restarts.
A new scanner cannot claim a record from before the last complete check.
A change of group alone does not break the signal chart.

A complete, nonempty list includes `ble.scanner_revision` in the
administrator snapshot. These 16 random hexadecimal characters refer to
the entire list. They contain no device information. The value changes
when a check confirms different registrations, a known scanner changes
type or the cache starts over.
Reordering the same list, rotating groups and receiving new advertisements
leave it unchanged. An incomplete list omits the field and keeps the last
confirmed set for the next comparison. If a scanner on that set changes
type during a partial check, the next complete list gets a new revision.
Nothing is written to disk.

The administrator overview summarizes how many registered scanners supplied
selected records only when attribution is complete. A missing selection
does not measure reception quality. See the [compatibility matrix](evidence/device-compatibility/README.md#what-changed-in-this-repository).

The aggregate Bluetooth chart, RF receiver
watch, power alarm and RF event exports remain separate. Bluetooth cache data
cannot provide channel power, I/Q samples, or interference attribution.

## Reading the Bluetooth chart

The address count on Overview, in **Bluetooth nearby** and on the
**Recent Bluetooth advertisers** sensor covers the same minute. A
completed check with a registered scanner can return zero. In the API
that is `waiting` with `count: 0`. A `fresh` total also works when the
provider has no scanner details. After a timing gap, `count: null`
means the new window has no total yet. A missing scanner or an expired
check also makes the sensor unavailable. None of these states measures
how busy a radio channel is.

On **Overview**, select the Bluetooth address count to open **Bluetooth nearby**.
Home Assistant keeps one discovery record per address, even when several
scanners hear it. [Some devices change their address](https://www.home-assistant.io/integrations/private_ble_device/),
so one device can count twice in a minute. Home Assistant sends the panel
the count without the addresses. The **Recent Bluetooth advertisers** sensor
keeps its existing name and reports the same count.

In **Sources → Bluetooth nearby**, the numbers above the chart describe
Home Assistant's selected records from the last minute. The chart answers
**How strong were the new reports since the last check?**
Use **Previous change** and **Next change** to find changes in scanner
coverage. The slider lands on the first reading after the change. Press
Left to compare it with the previous reading. These buttons appear only
when the chart has readings on both sides of a change. If the only change
just happened, choose **Before change** and **Show latest** to compare
the last two readings.

Use the slider or its arrow keys to inspect a check time, report count,
median and strongest signal. For example, **19 reports from 17 scanners**
means Home Assistant selected 19 new signal readings from 17 different
scanners. A scanner can supply more than one report. The count includes
scanners outside the group on screen. It describes the time you selected,
so it can differ from the number connected now.

**Reports with no scanner match** above the chart counts reports from the
whole minute, including those without a signal reading. For example, if
you see **2 of 5**, three reports matched current scanners and two didn’t.
Those two still count toward the five addresses. A scanner can disconnect
while its reports remain in Home Assistant. A missing scanner ID can also
prevent a match. Scanners in another group still qualify as matches.

On the chart, **2 without a matching scanner** means two new signal
reports couldn’t be linked
to a registered scanner. Both could have come from the same adapter.
For example, a proxy can disconnect between the discovery check and
the [scanner list check](https://contributors.home-assistant.io/core/integrations/bluetooth/#inspect-scanners).
The chart still includes both signal readings. **No matching scanner**
means none of the reports could be linked. Diamonds mark these checks
and checks with a mix of matched and unmatched reports. The lines stop
on either side because the same scanners may not have supplied both
readings. A diamond alone doesn’t mean a scanner changed.
If the list itself is incomplete,
only the report count appears alongside the signal values.

Move to the newest check to follow updates
again. The chart also resumes following updates when your selected check
leaves the window. A higher dBm value means a stronger signal.
Changes in which advertisers or scanners supplied reports can move both
lines. They do not measure a particular device over time.

Home Assistant selects cached records rather than returning every received
packet.[1][2] The first check establishes a starting point. Each subsequent
check reuses the same pass over those records and counts usable signal values
with timestamps after the previous check and up to and including this check.
A retained record can still contribute to the last-minute count without
making another chart point. No address is needed for the chart.

A scanner can hear a device without measuring signal strength.
[Bluetooth LE advertising reports](https://www.bluetooth.com/wp-content/uploads/Files/Specification/HTML/Core-60/out/en/host-controller-interface/host-controller-interface-functional-specification.html)
use `0x7F` (127) for unavailable RSSI in both standard and extended reports
(sections 7.7.65.2 and 7.7.65.13). [Zephyr uses the same code](https://docs.zephyrproject.org/latest/doxygen/html/group__bt__gap__defines.html#ga64b5c5e429dadf1e875984f69cd399dc).
The address still counts, and the device can still report transmit power.
We also leave `-127` and `0` out of signal statistics because some
scanner software uses those values for missing readings.[2]

If Home Assistant saw 14 addresses and only nine had signal strength,
**Bluetooth nearby** shows both numbers. The median and strongest values
use those nine readings. The address count still includes all 14. These
counts cover the same time window and can change between checks as
older reports expire. In **Overview → Nearby activity**, choose **Bluetooth**
to compare these counts across checks. **Bluetooth nearby** has a separate
signal chart that uses only new readings.

[BlueZ marks RSSI as optional](https://bluez.readthedocs.io/en/latest/device-api/).
The integration reads the [Home Assistant discovery cache](https://contributors.home-assistant.io/core/integrations/bluetooth/).
A current record with absent, null or temporarily unreadable RSSI still
counts. A malformed or out-of-range value rejects that record. The
snapshot's `ble.signal_count` counts usable signal values on complete
checks. Older snapshots can omit it. The panel only shows the extra
explanation in **Bluetooth nearby** when the address count exceeds the
number of usable values.

### Address counts in Nearby activity

Each check takes `trends[].ble` and `ble_signals` from one cache snapshot.
They count addresses seen in the preceding minute and those with a
usable signal reading in that same window. Transmit power alone doesn't
qualify. One reading can count at several checks until it expires. A
check can therefore show nine addresses with signal readings even when
no new reading arrived in the last ten seconds.

All snapshot views share these anonymous counts. A known zero stays
zero. An unknown total omits `ble_signals`. The panel leaves missing or
inconsistent signal counts blank, including on earlier snapshots without
that field. When `ble_reset` is true the window only includes reports
since monitoring resumed. The chart marks this shorter window at the
selected check.

### New readings in Bluetooth nearby

- Normal checks are ten seconds apart. A check with no new usable reading,
  or an interval longer than 20 seconds, leaves a gap. A gap does not mean
  zero signal or that a device stopped transmitting.
- The chart keeps at most 120 checks from the last 20 minutes in memory.
  The horizontal axis uses the check's local display time, not an individual
  packet's arrival time. Elapsed-time checks govern inclusion and expiry.
- An incomplete discovery pass, a missing scanner, an unavailable cache or
  a 40-second lapse retires the series. The first complete check after that
  reestablishes the starting point. A clock reversal or a wall-clock step of
  more than two seconds relative to elapsed time also resets the axis.
- Disabling Bluetooth observation or unloading the integration clears this
  history. It never feeds an RF alarm or a claim about interference.

## Suspend and cache recovery

A Linux host can sleep for an hour while its monotonic clock advances only
a few seconds. A retained discovery can then look recent even though the
scanner last heard it before sleep. The integration uses the same
[host timing check as Wi-Fi](local-wifi-links.md#timing-and-resume) for
both local Bluetooth adapters and Home Assistant proxies.

When the check detects a discontinuity, the old aggregate, scanner
observations, RSSI chart and combined activity trend expire. The receiver
records the time it detected the change. It accepts only discoveries
strictly newer than that point. A report received between wake and
detection can therefore be missed. The boundary survives a cache clear or
a new cache instance in the same loaded module. No wall timestamp, address
or advertisement payload is required for this comparison.

For the first minute, complete Bluetooth checks include `window_reset: true`
and the sidebar labels the shorter period. When no eligible discovery has
arrived yet, the count is null and the advertiser sensor is unavailable.
A new eligible record restores the count immediately. The normal window
returns once the check is more than 60 seconds past the boundary. The
first complete check establishes a new signal history baseline. A
placeholder signal can count as a discovery but supplies no signal point.

This detects a break on the Core host. An independently sleeping proxy
can retain its own data. A new timestamp cannot prove when a remote radio
first heard the advertisement. Without a readable suspend-aware clock,
ordinary monotonic expiry still applies. Wall-clock edits alone do not
invalidate the selected discovery cache.

The [Home Assistant Bluetooth API](https://contributors.home-assistant.io/core/integrations/bluetooth/)
describes discovery and scanner inspection. The [adapter guide](https://www.home-assistant.io/integrations/bluetooth/)
covers local and proxy sources. The pinned Core implementation [1, 4]
delegates discovery to the manager and converts its timestamps using the
difference between wall and monotonic clocks. The verified Git blob IDs
were `6614ff5b1a51b7ad22ed02897c454643a8511422` and
`19500aef8a7c435a836c804af49450bd500e8313`.
[Python](https://docs.python.org/3/library/time.html#time.CLOCK_BOOTTIME)
and the [Linux manual](https://man7.org/linux/man-pages/man3/clock_gettime.3.html)
document suspend semantics. See [page receipts](evidence/bluetooth-clock/receipts.json).

The deterministic tests in `tests/test_bluetooth_resume.py` cover an
exact-boundary record, an unavailable cache, repeated suspend, cache
replacement and a wall-clock adjustment. The isolated Core fixture keeps
the selected proxy record in the actual Bluetooth manager through a
simulated clock change. It checks the entity, paths and charts before and
after a new synthetic advertisement. The hosted browser checks the
shortened window at 320 CSS pixels. No physical suspend is required.

This product includes software developed by UncleCode (https://x.com/unclecode) as part of the Crawl4AI project (https://github.com/unclecode/crawl4ai).

## Registered connection support

In **Sources → Bluetooth nearby**, administrators can see how many
scanners Home Assistant registers as able to connect. The count appears
only for a complete, current list with a boolean `connectable` flag on
every scanner. If one flag is unknown, the other scanners keep their
individual labels in **Source status**. A stale check hides the flags.
Older integrations can omit the field. The general advertiser count and
signal history continue to work without it.

| Scanner label | What Home Assistant reports |
| --- | --- |
| Supports connections | This registration supports connections. A particular device may still be unreachable or all connection slots occupied. |
| Advertisements only | This registration supplies advertisements without a connection path. It can still provide the selected record. |

[Scanning mode](https://www.home-assistant.io/integrations/bluetooth/)
and [connection support](https://contributors.home-assistant.io/core/integrations/bluetooth/#connectable-and-non-connectable)
are independent. For example, [ESPHome proxies](https://esphome.io/components/bluetooth_proxy/)
configure GATT connections separately from active scanning. Checking
connection support and slot counts requires no connection attempt,
mode change or additional pass through the discovery cache.

The [habluetooth 7.2.1 source distribution](https://pypi.org/project/habluetooth/7.2.1/)
matched SHA-256 `be759a6e968d847146ff0c1d0b1ec0fa121f41ebf70a84db53e0c750c40ae3f1`.
The [scanner constructor](https://github.com/Bluetooth-Devices/habluetooth/blob/v7.2.1/src/habluetooth/base_scanner.py#L82-L98)
stores the flag separately from the mode. The [manager registration](https://github.com/Bluetooth-Devices/habluetooth/blob/v7.2.1/src/habluetooth/manager.py#L2083-L2101)
uses it independently of slot allocation. See [page receipts](evidence/bleconnect/receipts.json).
The [isolated Core fixture](../tests/ha_smoke.py) uses two advertisement-only
scanners and a third connectable registration. [Dashboard tests](../tests/panel.test.mjs)
exercise mixed modes, incomplete lists, zero support and loss of admin access.
These checks do not qualify physical adapters or establish connection success.

## Bluetooth connection slots

In **Sources → Bluetooth nearby**, select **View connection slots**
to find a scanner that reported a free slot. The shortcut prefers a
matching scanner in your filtered results. If none reported a free slot,
it opens a scanner with a count. If the shortcut clears your search,
[restore the filter](receiver-paths.md#find-a-report) when you're done.
**Free slots at last check** shows how many connections that scanner
could still accept at the time of the check. For example, **0 of 3**
means all three slots were occupied. A scanner can still hear
advertisements while all slots are in use.

To compare scanners with room for another connection, open **Receiver
reports → Tips → Free slots**. With two matches, choose **Compare scanners**.
You can also [search for a minimum](receiver-paths.md#find-a-report).
For example, `≥ 2 slots` finds a scanner with two free slots out of four.
Two scanners with one free slot each won’t match.

Each adapter or proxy has its own limit. A free slot doesn't guarantee
that the scanner can reach your device. When only some scanners report
counts, the summary shows how many supplied them. With a complete list
but missing connection flags, look under **Scanners reporting**. A count
of **1 of 2** beside **Connection slots** means one scanner supplied
counts. Select **Connection slots** to open that scanner's
report. With an incomplete list, you can still open individual slot
reports. The panel leaves out the overall count.

During the existing bounded Bluetooth check the integration reads
[slot counts](https://contributors.home-assistant.io/core/integrations/bluetooth/)
only on connectable registrations. The optional
[synchronous method](https://github.com/Bluetooth-Devices/habluetooth/blob/v7.2.1/src/habluetooth/base_scanner.py#L202-L216)
can return no data. [Bleak scanners](https://github.com/Bluetooth-Devices/habluetooth/blob/v7.2.1/src/habluetooth/scanner_bleak.py#L300-L304)
use the slot manager. [Management scanners](https://github.com/Bluetooth-Devices/habluetooth/blob/v7.2.1/src/habluetooth/scanner_mgmt.py#L342-L356)
track their own connections. A [zero limit means unknown](https://github.com/Bluetooth-Devices/habluetooth/blob/v7.2.1/src/habluetooth/manager.py#L2402-L2415).

The admin scanner row keeps just two allocation fields, `connection_slots`
and `free_slots`. The total must be positive, and free slots must
fall between zero and the total. Both values expire with scanner
metadata after 40 seconds or a timing gap. The integration never reads
the allocation's device list or reserves a slot. These counts have
no effect on the signal chart, sensors or alarms.

## Connection attempts

In **Sources → Source status**, look for **Connection attempts
in progress**. A **2** means Home Assistant had two connection attempts
underway through that scanner at the last check. Both attempts could be
for the same device. **0** means the scanner reported no attempts in
progress. A dash in **Compare scanners** means the reading was missing.

Check **Activity** and **Free slots** separately. An attempt can be in
progress while a scanner reports scanning. A scanner can also pause
while this count is zero. [Hardware varies](https://bleak.readthedocs.io/en/latest/api/client.html)
in how it handles scanning and connections. The count cannot tell you
how many devices are connected or whether an attempt will succeed.

The optional administrator field `connection_attempts` comes from
[connections_in_progress()](https://github.com/Bluetooth-Devices/habluetooth/blob/v7.2.1/src/habluetooth/base_scanner.py#L253-L287).
The integration reads this synchronous count once per connectable
scanner in the current group, up to 16 per check. It accepts integers
from 0 through 4,294,967,295. Unsupported methods, errors and invalid
values leave the field out. The live reading expires with the scanner
check after 40 seconds or a timing gap. The comparison keeps the value
at capture. No target addresses or per-device histories enter the panel.

Home Assistant's [automatic scan scheduler](https://github.com/Bluetooth-Devices/habluetooth/blob/v7.2.1/src/habluetooth/auto_scheduler.py#L104-L119)
already considers pending connections when choosing a scanner. Spectrum
Observatory leaves that choice to Home Assistant and never requests a
connection, reserves a slot or changes the scan mode.

## Cached advertiser TX power

In **Sources → Source status**, **Received signal** is what the scanner
heard. **Device TX power** is the transmit power the other device reported
in a Bluetooth advertisement. **Report received** shows how long ago Home
Assistant received the selected report. The saved power may be older.
These values have different origins even though both use dBm. The
advertiser may report 0 dBm while the scanner receives −54 dBm. The
display makes no estimate of path loss, distance, interference or actual
radiated power. This field never supplies a signal chart, RF measurement,
alarm, entity or stored event.

Under **Bluetooth nearby**, **Device transmit power** shows the lowest
and highest saved values for the addresses in the count. If all values
match, you see one number. For example, 5 of 14 addresses can have power
levels even when 9 of 14 have signal readings. The two sets can differ.
A scanner can hear an advertisement without measuring its strength.

The summary works even if Home Assistant can't list the scanners or
several devices reported at the same time. To check a specific scanner,
choose **View transmit power**. If your search hides every match, the panel clears it
temporarily. Use **Restore previous filter** to return to your search. The link
disappears when the displayed group has no such report. A complete scanner
list can supply power readings even when only one group is on screen.
The panel still omits totals that require all groups.

The existing [Home Assistant cache](https://contributors.home-assistant.io/core/integrations/bluetooth/)
supplies an optional integer `tx_power`. [Bleak](https://bleak.readthedocs.io/en/stable/backends/index.html#bleak.backends.scanner.AdvertisementData.tx_power)
describes the advertiser field. In [habluetooth 7.2.1](https://github.com/Bluetooth-Devices/habluetooth/blob/v7.2.1/src/habluetooth/base_scanner.py#L560-L568)
a timestamp update can retain the prior TX value. The age shown belongs
to the selected cache record. The TX field's own update time is unknown.

- The optional administrator snapshot field `ble.advertiser_tx` has
  `count`, `min_dbm` and `max_dbm`. Each eligible address contributes at
  most once. The field disappears when no eligible values remain, a
  check expires or the discovery cache read is incomplete. A missing
  scanner list doesn't prevent counting addresses.
- The administrator row includes `cached_tx_dbm` only for a complete
  roster and complete attribution with one newest record for that scanner.
  Equal newest timestamps suppress TX even when their RSSI differs.
  A newer record without TX clears the previous value.
- The [Bluetooth data types specification, section 1.5](https://www.bluetooth.com/wp-content/uploads/Files/Specification/HTML/CSS_v14/out/en/core-supplementary-features/data-types-specification.html)
  defines −127 through +127 dBm. The integration conservatively omits both
  endpoints because [habluetooth can substitute a missing RSSI code](https://github.com/Bluetooth-Devices/habluetooth/blob/v7.2.1/src/habluetooth/models.py#L270)
  of −127 and [Linux uses 127 for invalid TX power](https://github.com/torvalds/linux/blob/v6.18/include/net/bluetooth/hci.h#L728).
  This can hide genuine endpoint values. Zero remains valid.
- The existing 60-second record window and 40-second check expiry apply.
  No additional Bluetooth calls, raw payloads or device identifiers are
  needed. Between checks the reader retains anonymous totals and ranges
  for expiry, plus one optional value per displayed scanner.

[Source receipts](evidence/bleactivity/tx-receipts.json) identify the
reference material. The isolated Core fixture checks zero and its removal
on a later advertisement. The hosted mobile fixture checks the separate
TX and RSSI labels. Physical accuracy remains unqualified.

## Inspect scanner activity

The administrator's Overview separates two questions. Which scanners
supplied the cached records Home Assistant selected? Which ones were
scanning at the last check? The answers can differ even when both counts
are the same. **View scanner activity** opens a scanner that
was not scanning. The signal shortcut still opens the scanner supplying
the displayed reading. Both use the same snapshot.

The Overview shortcut appears only when the roster and activity fields are complete
and at least one scanner was not scanning. Missing selections alone never
trigger it. After recovery, focus returns to the main inspection action
if the disappearing shortcut had focus. A single check cannot establish a
hardware fault. No action on this panel starts or restarts scanning.

If every scanner is listed but only some report activity, open
**Sources → Bluetooth nearby** and select **Activity** under
**Scanners reporting**. A count of **1 of 2** means one scanner reported
its state. It could be
scanning, paused while connecting or not scanning. The shortcut prefers
a scanner that paused or stopped. Home Assistant can [receive advertisements
without connection support](https://contributors.home-assistant.io/core/integrations/bluetooth/#connectable-and-non-connectable),
so the scanner with a [free slot](https://esphome.io/components/bluetooth_proxy/)
may be a different one.

The [hosted browser test](../tests/sidebar_browser.py) uses Enter at 320 CSS
pixels to inspect a USB scanner paused while connecting. A remote scanner
supplies the separate signal reading. [DOM tests](../tests/panel.test.mjs)
also exercise stale and partial checks, reordered rows, access changes and recovery.
See the [keyboard guidance](https://www.w3.org/WAI/ARIA/apg/patterns/button/)
and [source receipts](evidence/bleactivity/overview-receipts.json).

## Scanner activity at the last check

A recent advertisement can remain cached while the scanner pauses.
**Bluetooth nearby** shows how many scanners reported scanning at the last
check when all registrations and their states are available. When none
were scanning, Overview distinguishes recent cache entries from ongoing
scanning. The check neither changes the observation window nor starts
a scan. Scanning status alone does not establish reception.

The administrator's **Source status** rows have an optional `scan_state`.

| Code | Evidence at the last check |
| --- | --- |
| `scanning` | The manager reported scanning, with no known conflicting pause. |
| `connecting` | The scanner reported no scanning and a positive integer connection pause count. |
| `not_scanning` | The scanner reported no scanning. No specific cause was established. |

Missing or nonboolean scanning flags and conflicting positive pause counts
with scanning enabled omit the field. An incomplete selection can still
have valid individual scanner metadata. Partial checks suppress the
total. Expired checks remove the metadata. No pause count, device address
or connection target leaves the scanner reader.

The [Home Assistant diagnostic API](https://contributors.home-assistant.io/core/integrations/bluetooth/)
exposes changeable scanner objects. The reader copies simple properties
during the existing check and retains no references. [Scanning mode](https://www.home-assistant.io/connectivity/bluetooth/#scanning-modes)
and [proxy connection support](https://esphome.io/components/bluetooth_proxy/)
are independent of this status. In the verified 7.2.1 distribution above,
[the pause counter](https://github.com/Bluetooth-Devices/habluetooth/blob/v7.2.1/src/habluetooth/base_scanner.py#L278-L287)
is distinct from per-address attempts. The [watchdog and connection context](https://github.com/Bluetooth-Devices/habluetooth/blob/v7.2.1/src/habluetooth/base_scanner.py#L351-L377)
can both change the flag. See [review receipts](evidence/bleactivity/receipts.json).

The [Core fixture](../tests/ha_smoke.py) exercises the synthetic scanner's
bookkeeping context and recovery without contacting a device. [Cache tests](../tests/test_observations.py)
cover ambiguous flags, stale checks and retained records. [Panel tests](../tests/panel.test.mjs)
cover partial attribution, viewer changes and an idle roster with recent records.

## Selected reports per scanner

The optional administrator field `selected_count` covers the same
60-second window as the Bluetooth address count. A record exactly
60 seconds old still counts. Records sharing a timestamp count separately,
including those without usable RSSI. The reader counts matches during
the existing cache pass. It sorts anonymous expiry times once for the
current group and uses binary search between checks. There are at most
2,048 expiry entries across all visible scanners. Each entry belongs to
one of two lists depending on whether the report had usable RSSI.

Only complete checks with a complete scanner list can supply a count.
An unidentified source hides per-scanner counts and readings until its
report expires. A clock reset window or a stale check also hides counts.
Only a scanner with no match has a `selected_count` of zero. The counts in
a group can add up to less than the overall address count. Other groups and
records from scanners that have since left can account for the difference.
A held review keeps the values from the original snapshot.

The administrator snapshot adds `ble.unmatched_count` and
`ble.unmatched_signal_count` only when a complete check finds at least one
unmatched report. Both use the same expiry rules as the scanner rows.
The second counts usable signal readings within the first. Registration
checks cover all groups. When a scanner returns, reports from at or before
its last confirmed absence stay unmatched. The exact reconnect time
between checks is unknown. A missing or incomplete list, a
truncated read, a reset window or an expired check omits both fields.
Their absence alone cannot confirm that every report matched.

The optional `selected_signal_count` uses the same window and eligibility
rules. Zero means none of the chosen reports included usable RSSI.
An older snapshot without this field leaves the breakdown blank.
The [Bluetooth HCI specification](https://www.bluetooth.com/wp-content/uploads/Files/Specification/HTML/Core_v6.3/out/en/host-controller-interface/host-controller-interface-functional-specification.html)
reserves 127 for unavailable RSSI. [Zephyr](https://docs.zephyrproject.org/latest/doxygen/html/structbt__le__scan__recv__info.html)
documents a range of −127 to +20 dBm. Spectrum Observatory already treats
0 and −127 as possible placeholders when reading the Home Assistant cache.
This can exclude real readings at those values.

## Signal at the newest selected time

In **Source status**, an administrator can see the RSSI in dBm next to the
age of a scanner's newest eligible Home Assistant record. If multiple
selected records have that same timestamp, the strongest usable value
wins regardless of iteration order. If only placeholders (0, −127 or 127)
remain at that timestamp, **Received signal** stays empty. The panel also
withholds the value for incomplete attribution, a truncated cache pass,
a record older than 60 seconds or an expired check.

The optional `selected_dbm` field uses the same anonymous scanner alias
and `selected_age_s` as the existing diagnostic. It adds one value per
reporting scanner. No advertiser identity, raw advertisement or per-device
history is retained. The value can refer to a different advertiser at each
check. It cannot rank scanner sensitivity or estimate distance. When
there is no sensor or Wi-Fi signal to inspect, the Overview signal link
opens the first qualifying scanner row.

When `selected_dbm` is absent, a complete count with at least one measured
report can supply `earlier_signal_dbm` and `earlier_signal_age_s` together.
The age must exceed `selected_age_s` and be at most 60 seconds. Ties use
the strongest reading at the most recent measured time. The existing
cache pass keeps one extra timestamp per displayed scanner. It never
carries a signal over from a previous check. Clients that lack either
field can still display the counts. The earlier reading does not supply
the Overview signal shortcut or fill a gap in history.

The [Home Assistant API](https://contributors.home-assistant.io/core/integrations/bluetooth/)
supplies cached records across [adapters and proxies](https://www.home-assistant.io/connectivity/bluetooth/).
The integration does not start a [Bleak scanner](https://bleak.readthedocs.io/en/stable/api/scanner.html).
See [page receipts](evidence/blesignal/receipts.json),
[selection and tie tests](../tests/test_ble_signal_history.py),
[Core scanner replacement](../tests/ha_smoke.py) and the
[payload comparison](comparative-evidence.md).

## Expiry between checks

A check at 10:00:00 might include a record from 09:59:05. Five seconds
later that record is exactly 60 seconds old and still eligible. After
that instant the next snapshot excludes it from both the scanner row
and the advertiser count. The median and strongest RSSI also drop its
contribution. The check timestamp stays at 10:00:00. If no qualifying
records remain, the state becomes waiting with zero advertisers and
unknown signal values. At 40 seconds without a check, the entire reading
is stale and the count becomes unavailable.

This example assumes uninterrupted elapsed time. The implementation uses
[monotonic time](https://docs.python.org/3/library/time.html#time.monotonic)
and the existing suspend checks. A snapshot projects the last complete
[Home Assistant discovery cache](https://contributors.home-assistant.io/core/integrations/bluetooth/)
read. New advertisements enter only on a scheduled read. Historical points
stay at their original check times. The entity uses the same expiry groups.
Neither viewing the sidebar nor expiring a record queries a radio.

During a check, records sharing a timestamp expire together. Two
[heaps](https://docs.python.org/3/library/heapq.html) track the
[median](https://docs.python.org/3/library/statistics.html#statistics.median)
as groups are processed newest first. Only the time boundaries and
aggregate results survive in the expiry schedule. Records that outlive
the 40-second check need no individual boundary. Each snapshot uses a
[binary search](https://docs.python.org/3/library/bisect.html#bisect.bisect_left)
to select the right aggregate. The schedule has at most 2,048 entries
and is replaced on each check. A truncated pass publishes no schedule.

[Window tests](../tests/test_ble_signal_history.py) compare 640 snapshot
times with a direct calculation over 2,048 synthetic records. The
[isolated Core fixture](../tests/ha_smoke.py) checks entity publication,
scanner paths and the sidebar snapshot without another discovery read.
Run `python -B -m benchmarks.sidebar_load --mode expiry` for the
[distinct expiry workload](../benchmarks/sidebar_load.py). Each of 120
measured samples times one cache build and a separate batch of 2,049
snapshots. The batch time covers every count from 2,048 through zero.
See the [source receipts](evidence/bleexpiry/receipts.json).

## Requested and current scanning modes

In **Sources → Bluetooth nearby**, look under **Scanning at last
check**. Choose **Active** to see a scanner set to request extra
details, or **Passive** for one that was listening. The number beside
each link counts scanners. For example, **Active · 1** and **Passive · 2**
mean one scanner was in active mode and two were in passive mode.
A matching report already in your filtered list takes priority.

In **Source status**, search for `active scan` or `passive scan` to
see all matching scanners in the current group. Try `scanner 3 passive
scan` to check a particular one. Searching for `active` alone also finds
a requested mode, even when the adapter was paused or listening passively.

Search for `scanning` to see which scanners were running, including
those without a known mode. Use `not scanning` for scanners that reported
they had stopped, or `paused` for a connection pause. If a scanner gives
a mode without saying whether it was running, look for `activity unknown`.

The links appear when every scanner reported its activity and at least
one running scanner reported Active or Passive. **Mode unknown for 1**
means another scanner was running but its exact mode wasn’t available.
A scanner that paused while connecting stays out of both counts.
An incomplete list or a rotating group has no overall breakdown.
In **Review scanners**, each row can still show **Active scan** or
**Passive scan** for a running scanner in that group.

An [advertisement-only proxy](https://esphome.io/components/bluetooth_proxy/#platform-support)
can scan actively. Check **Connections** separately to see whether it
can connect to a device. Choosing a mode link only opens a report.

If **Requested mode** says **Auto** and **Mode at check** says **Active**,
the scanner may be working as expected. Home Assistant
[uses brief active windows](https://contributors.home-assistant.io/core/integrations/bluetooth/)
in Auto and can [fall back to Active](https://www.home-assistant.io/connectivity/bluetooth/#scanning-modes)
when the adapter lacks passive support. A single check cannot distinguish
these cases. The activity field tells you whether the scanner reported
scanning at that check. Connection support is a separate capability.

To investigate, open the adapter's [configuration options](https://www.home-assistant.io/integrations/bluetooth/).
For a remote scanner, check the integration providing it. For example,
[ESPHome](https://esphome.io/components/bluetooth_proxy/#passive-vs-active-scanning)
describes the extra data an active scan can request. Spectrum Observatory
does not request those scans or change the mode.

The existing administrator path reads the optional
[requested_mode and current_mode fields](https://github.com/Bluetooth-Devices/habluetooth/blob/v7.2.1/src/habluetooth/base_scanner.py#L88-L100)
independently. The snapshot keeps `mode` for current mode and adds
`requested_mode` when supplied. Both accept only active, passive or auto
and disappear when stale. A missing value leaves the other intact.

The [cache tests](../tests/test_observations.py) cover 36 combinations.
The [Core fixture](../tests/ha_smoke.py) changes a synthetic remote scanner
from passive to active and back under an unchanged Auto request. The
[phone check](../tests/sidebar_browser.py) verifies the selected scanner
and both modes at 320 CSS pixels. These tests cover software behavior.
Hardware and firmware behavior still need separate qualification.
See the [source receipts](evidence/blemodes/receipts.json).

## Bluetooth entity publication

The advertiser sensor keeps one cancellable deadline while the cache
supplies a count. Intermediate expirations within a second share the
next whole monotonic second. A snapshot can therefore show a lower count
for up to a second, plus event loop delay. The last advertiser remains
eligible at exactly 60 seconds. Its expiry schedules zero immediately
after that boundary. At 40 seconds without a new cache check the entity
becomes unavailable, even if an advertiser would otherwise still qualify.

A Bluetooth refresh updates the deadline before waiting for Wi-Fi.
The [entity lifecycle](https://contributors.home-assistant.io/core/entities/lifecycle/)
provides the first write. Later [state updates](https://contributors.home-assistant.io/core/entities/state-updates/)
occur only when the count or availability changes. Each
[scheduled callback](https://docs.python.org/3/library/asyncio-eventloop.html#asyncio.loop.call_later)
rechecks the window in case it runs early or late. The
[removal hooks](https://contributors.home-assistant.io/core/quality-scale/entity-event-setup/)
cancel the timer and detach the listener. See the
[source receipts](evidence/bleentity/receipts.json).

## Sources

[1] <https://github.com/home-assistant/core/blob/2026.12.2/homeassistant/components/bluetooth/api.py>
[2] <https://github.com/Bluetooth-Devices/habluetooth/blob/v7.2.1/src/habluetooth/manager.py>
[3] <https://github.com/Bluetooth-Devices/habluetooth/blob/v7.2.1/src/habluetooth/models.py>
[4] <https://github.com/home-assistant/core/blob/2026.12.2/homeassistant/components/bluetooth/websocket_api.py>
