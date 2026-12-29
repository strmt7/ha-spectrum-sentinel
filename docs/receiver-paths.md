# Source status

As an administrator, open **Sources → Source status** to see
what each source last reported. A receiver can appear more than once.
For example, one Wi-Fi adapter can report both connection statistics and
a channel survey. The Bluetooth summary combines saved reports from Home
Assistant. It can’t tell you how many adapters are plugged in.

The count above the table includes every matching entry, even when a
source is off, still starting or missing a reading. For recent readings
only, check the counts on **Overview**.

## Open a count from Overview

In **Sources**, counts with a chevron open more detail.

- **Wi-Fi** opens the channels for the interface that accounts for
  the total. If several interfaces contribute, choose **Compare**
  followed by the interface count. When the channel counts don’t add
  up, the total stays plain text. Expand **interfaces not shown** to
  see which four interfaces each affected source included.
- **Bluetooth** opens recent activity and scanner details.
- **Signal sensors** and **Mesh networks** open all reports in that
  group. Missing readings and setup problems appear alongside current
  readings, so you may see more rows than the count of current reports.

Select **← Overview** or press Escape on the report heading to go back.
Leaving a group brings back the search you had before opening it. If you
edit the search or choose a source type, the panel keeps your new filter.

## Find a report

Search by name, reading or status. For example, `ZHA failed` finds
reports with both words. Searching for `wifi` also finds “Wi-Fi”.
Press Enter in **Search sources** to move to the first match. Press
Escape while the table has focus to return to the search box.
The search skips help text and changing ages.

Use the full name of a numbered source, like `Controller 1` or `Matter server 1`.
You can add a channel, as in `Controller 1 channel 0`. A channel number
or device count on a different controller won’t match.

Type `HA signal 1` for exactly that sensor. The shorter search `signal 1`
also matches sensor numbers starting with 1, such as 10. Type `-62 dBm`
to find that exact power level. It skips −62.5 dBm and +62 dBm.
Use `dB` to find relative levels without
matching `dBm`. Sensor comparisons and their timestamps stay
out of the results when you search by value. For Bluetooth, search for
`earlier signal` to find scanners with a reading from an older report.
Searching for a dBm value skips that earlier reading.

Open **Tips** to try a limit. Choose **Below −70 dBm** and type
`-80` to replace just the number. You can also combine a name with
a limit, as in `Bluetooth < -80 dBm`. Use one of `<`, `<=`, `=`,
`>=` or `>` and include the unit. The search also accepts ≤ and ≥.

- **dBm** checks the latest sensor power, Bluetooth signal, external
  radio RSSI and the ends of Zigbee and Matter Wi-Fi signal ranges.
  A range of −80 to −60 dBm matches `< -70 dBm`. It doesn't establish
  that any device reported exactly −70 dBm.
- **dB** checks relative sensor readings and radio signal-to-noise
  ratios. For example, `>= 10 dB` includes 10 dB.

Limits skip earlier reports, changes, noise levels and the Bluetooth
scanner's separate transmit power field. A [Home Assistant sensor](ha-signal-strength.md)
can itself report transmit power. Check what it measures before comparing
devices. Searching uses the reports already in the panel and starts no scans.

On a narrow screen, a list of current sensors shows each sensor number,
reading, change and report age together. The time is when Home Assistant
received the report. A missing or stale reading keeps its own explanation.
When the list also includes other types of sources, each report has full labels.

To find **BLE scanner 1**, start with `scanner 1`. This skips scanner 17
even when it has one free slot. It also excludes relay names such as
`ble-scanner-17-usb`. Add another word, such as `scanner 1 USB`,
to narrow the results. The number refers to the current Home Assistant
session and can be reused after a scanner leaves.
If Home Assistant reports zero scanners and the number returns, the
panel warns you that it may belong to a different adapter. A missing
report alone doesn’t trigger this warning.

To find a scanner with room for a Bluetooth connection, choose **All** or
**Bluetooth**, then **Tips → Free slots**. The shortcuts reflect the latest
reports. Each replaces the search text. You can also type a filter and
leave it in place while the reports update.

| Search | Matches at the last check |
| --- | --- |
| `free slots` | At least one free slot on that scanner |
| `USB ≥ 2 slots` | A USB adapter with at least two free slots |
| `slots full` | A scanner that reported zero free slots |
| `no slot count` | A scanner that supports connections but supplied no usable count |
| `advertisements only` | A scanner registered without connection support |

Use one numeric limit per search. For example, `free slots < -70 dBm`
also checks the selected report’s signal. A [slot count](bluetooth-scanner-paths.md#bluetooth-connection-slots)
says nothing about whether a particular device is in range. A missing
connection flag leaves a scanner out of all five searches.

When [scanner groups](bluetooth-scanner-paths.md#scanner-groups) rotate,
leave your search in place. It runs again on each update. An empty result
in one group doesn’t tell you whether the scanner is online. If a number
is missing across a full cycle, clear the filter to check the latest list.

If you have several types of sources, choose one to narrow the list.
The numbers beside the names show how many reports match your search
in each group. Choose **All** to see matches across sources without
retyping your search.

Reports update while you search. If the last report in your group
disappears, the group stays selected and shows zero until a report
returns or you change the filter. If the list is empty, you can keep
typing. The panel checks new reports against your search as they arrive.
If no reports match, try fewer words. In the search box, press Escape
or select **Clear filter** to start over.
If **Tips** is open, the first Escape closes it and keeps your search.

For an external radio, search for a value like `-89 dBm` or combine a
source name with a reading, such as `garden -89`. Select the underlined
name to open the full report. Select **Back to results** or press Escape
to return to that source. If a new reading no longer matches, the cursor
returns to the search field with your words intact.

A plain source name means the panel couldn’t match that entry to a
current report with the same source, radio label and measurement time.

An empty list describes this table only. Other sections can still show
readings. If the panel can’t read the list, select **Refresh** to request
a new snapshot from Home Assistant.

If a shortcut clears your filter to show a report, select **Restore
previous filter** or press Escape while the table itself has focus.
When a sensor row or its Back button has focus, Escape returns to
Overview instead. Restoring a filter brings back your source type and
search terms and puts the cursor in the search box.
The results reflect the latest readings. For example, a Bluetooth
proxy you unplugged might no longer appear.

Editing your search or receiving an empty list removes the shortcut’s
saved filter. If the panel loses access, disconnects or can’t read the
list, it also clears your current search. Search terms stay in the panel
and never go to Home Assistant.

**Type** tells you what the source reports. **Status** tells you whether a
report is available. The note under the source explains what the reading
means or where to check next. Showing these notes sends no requests.
A current Wi-Fi cache row can carry `has_survey` for that same source.
False means that check contained neither channel noise nor busy time.
An absent field leaves survey availability unknown. A local interface and
a relay can describe the same adapter. Even different aliases do not
establish independent reception or corroboration.

Mesh coverage counts refer to enabled configuration entries, not radios.
Ignored and intentionally disabled entries are excluded. The lookup
examines at most eight returned entries and opens at most four loaded
companions per family. Above either limit the family reports a partial
check without counts. When only some eligible entries loaded, each usable
row carries the same family counts. Never add those counts across Matter
transport rows. Stale rows drop counts and measurements.

## Read the state together with the evidence type

- **Wi-Fi driver inventory:** Checked frequency metadata, including the bands
  in the Wi-Fi sheet. A driver reporting centers does not mean the integration
  observed traffic or measured power there.
- **Wi-Fi interface state:** Counts Linux Wi-Fi interfaces as administratively
  up, down, or unreadable. Linux exposes the flags in sysfs.[1] The `IFF_UP`
  bit means the interface is administratively up.[2] It does not establish
  radio power, association, reception, or RF coverage. A partial check does
  not count interfaces beyond the read limit or those it could not identify.
- **Wi-Fi cache, channel survey and link counters:** Different readings.
  The cache can have no recent AP records while a channel survey or link
  reports counters. These paths do not observe the full spectrum.
- **Bluetooth advertisement cache:** Recent records as of the last HA cache
  check. No scanner, no recent records, Bluetooth not set up, and a disabled
  integration option mean different things. If no completed check renews the
  summary for 40 seconds, the snapshot reports stale and hides the counts
  and RSSI. This does not start discovery, count physical adapters, or verify
  radio coverage.
- **Bluetooth scanner:** An anonymous existing HA scanner with optional mode,
  type, and age of a record selected by HA. A registered scanner without a
  selected record may still have heard advertisements. See the
  [Bluetooth scanner diagnostics](bluetooth-scanner-paths.md).
- **Fixed-band RF power:** Fresh bin reports for the stated grid, regardless
  of whether a baseline has been learned. An expected source that has never
  reported is separate from one whose data expired. A stale row keeps its
  last time but no longer shows its previous span as covered.
- **Measured RF survey:** An imported recording or receiver sweep. Its
  measured megahertz never includes gaps. It cannot drive the live RF alert.
- **Radio readings:** A relay's reported protocol or medium and observation
  time. An unfamiliar medium is accepted through the same existing schema.
  A reported metric does not establish RF coverage or a diagnosis.
- **Signal strength and relative level** come from existing Home Assistant
  sensors. Check the [unit](ha-signal-strength.md#whats-the-difference-between-db-and-dbm)
  before comparing reports. The age refers to the Home Assistant report.
  The panel doesn’t infer a frequency or medium. For a
  [missing reading](ha-signal-strength.md#why-did-a-reading-disappear),
  the age refers to the last valid report. Search for a status such as
  `Value unknown` or combine it with a label such as `HA signal 3 unknown`.

**Time** distinguishes a local cache/driver check, a reported relay check,
measurement time, and the end of a survey. These times are not interchangeable.
For example, **Checked just now** and **Report received 47 s ago**
can both be true. Home Assistant just checked the cache. The Bluetooth report
was already there. Times are relative to the last panel update. If a timestamp
is ahead of Home Assistant, check the clocks before comparing readings.

An unavailable, disabled, stale, or unlisted path does not mean the airwaves
are clear. The separate receiver watch and sustained-power alert are unchanged.

## Runtime boundary

`receiver_paths` is an additive, versioned field in the existing admin-only
`spectrum_observatory/snapshot` response. Version 1 describes bounded rows
from existing in-memory summaries, without adding another poll or network
endpoint. Selecting a live or survey receiver changes the displayed trace,
not the set of paths. The view carries
input aliases and times but does not copy interfaces, peer addresses, packet
contents or raw samples. As with other collector views, source aliases and
reported media are sender-supplied labels, not proof of hardware identity.

With local Wi-Fi observation enabled, the existing driver inventory task also
checks up to 64 entries in the HA runtime's `/sys/class/net` once per minute.
It reads only `flags` on interfaces marked by the kernel's `phy80211` link.[3]
Reading `flags` returns cached kernel state.[4] The check needs no additional
permissions, binaries, or driver requests. When the check is inaccessible,
unsupported, or older than two minutes it shows no counts. No visible interface
means none was identified in that sysfs view, not that the host lacks Wi-Fi.
The check runs separately from the cache and link polls and does not affect
the receiver watch or RF alerts.

The [projection](../custom_components/spectrum_observatory/receiver_paths.py)
never opens, wakes, takes ownership of or configures a radio. This is not the
[proposed host control broker](receiver-architecture.md). No driver support
or physical coverage is implied for untested hardware.

## Sources

[1] <https://github.com/torvalds/linux/blob/v6.12/Documentation/ABI/testing/sysfs-class-net>
[2] <https://github.com/torvalds/linux/blob/v6.12/Documentation/networking/operstates.rst>
[3] <https://github.com/torvalds/linux/blob/v6.12/net/wireless/core.c>
[4] <https://github.com/torvalds/linux/blob/v6.12/net/core/net-sysfs.c>
