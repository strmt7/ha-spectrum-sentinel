# Local Wi-Fi link readings

**Local Wi-Fi links** is available when the optional local Wi-Fi observer is
on. It reports existing managed associations on Linux adapters visible to Home
Assistant Core. When a [Linux relay](#linux-relays) also supplies station
diagnostics, the table is called **Wi-Fi links**. It lists the source for
each radio independently of the selected cache adapter.

When several links appear, use **Show link** to follow one radio. Check
the source name as well as the radio number. Choose **All links** to see
the whole list again. This filters the table, traffic groups and guide.
The channel view, Overview and background checks keep working as before.

Select **Compare two links** when two or more links report readings
or when one link reports in a [rotating group](#more-than-four-managed-interfaces).
Your selected link appears under **Link A**. Choose either column to
change it. A dash means that reading is missing. Check the interval
before comparing counts. A link can have more retries simply because
its check covered more time. For example, two retries in 30 seconds
and one in 15 seconds work out to the same rate.

Select **Show radio details** when it’s available to see how each
adapter sent and received data. Look at the format before comparing
MCS numbers. Even with the same index, two links can use different
widths and numbers of streams.
If a driver reports the format alone, it stays visible even when the
extra rows are hidden.

Choose **Back to link list** for driver totals and details about each
reading. Leaving Sources closes the comparison.

If a source has more than four managed interfaces, its reports can rotate
through them. When your radio is missing from a partial report, the table
waits for it without showing old readings. If the radio disappears from
a complete report, the panel asks you to choose again when links are
available.

Linux can reuse a radio number. When the driver supplies enough information,
the panel also checks whether the number still belongs to the same interface.
You may need to choose again after a restart or a break in reporting. Older
relays and drivers without those details can only match by source and radio
number. They can miss a swap between checks.

If an Overview shortcut opens a different link, use **Back to** above the
table to restore your selection while it’s available.

If **Overview** has no activity chart yet, it can show one Wi-Fi link.
Check the source above the readings. **Home Assistant · radio-3** and
**Relay studio · radio-3** describe different connections.

- **View link signal** or **View relay signal** opens the connection
  behind the signal preview. It shows up to three signal readings on
  Overview. The driver may have measured them before the last check.
- **View Wi-Fi link** opens the row behind the counters. **Over 20 s**
  shows only changes with a valid comparison. **Driver totals** shows
  running counts when comparisons are unavailable. If the driver reports
  only connection or idle time, **At last check** shows those readings.

**Connected for** shows how long the driver said this link had been
connected to the access point when it was checked. **Idle time** tells
you how long it had been since the adapter sent or received data. A
link can be connected for hours while idle for just a few milliseconds.

The timer updates with each report. A shorter reading alone can’t tell
you why it restarted or whether internet access was interrupted.
[mac80211](https://github.com/torvalds/linux/blob/adc218676eef25575469234709c2d87185ca223a/net/mac80211/sta_info.c#L2600)
uses a [clock that pauses during suspend](https://docs.kernel.org/7.0/core-api/timekeeping.html#c.ktime_get).
Other drivers can [read the timer from firmware](https://github.com/torvalds/linux/blob/93204efc930bd7e1d6c4ac323e77b7d1bd856023/drivers/net/wireless/broadcom/brcm80211/brcmfmac/cfg80211.c#L3230-L3233).
The integration reads [station attribute 16](https://github.com/torvalds/linux/blob/adc218676eef25575469234709c2d87185ca223a/net/wireless/nl80211.c#L6719)
in seconds. It never uses this duration to identify a connection or
calculate a start timestamp.

**Failed frame checks** on Overview is the **FCS errors** row in the
detailed table. **Retries** counts repeat attempts to send data.
**Failed transmissions** counts failures after the radio ran out of
retries. A retry can still succeed.

When other readings take priority, look for **View Wi-Fi link** under
**Sources** on Overview. A link can have counters without a signal reading
or saved scan results. The counters don’t add points to Nearby activity.

Under **Transmit counts**, **Over 20 s** means the two checks were 20 seconds
apart. If you see **2 retries** there and **107 retries** under **Driver totals**,
the radio retried twice during those 20 seconds. The driver already includes
those two retries in its total. If only the total appears, there isn’t a
reliable comparison yet. Open **What do these Wi-Fi readings mean?** for
help with the measurements your adapters report.

The integration uses the registered `nl80211` family directly. It reads the
interface list and existing scan cache, then requests station information only
for the single associated BSS on a managed interface.[1][2] This is not a scan,
monitor-mode request, device connection, or channel change. A second cache
read must agree on the device scope, peer and primary frequency before metrics
are shown. Raw peer addresses are not retained between checks; a private
keyed fingerprint is used solely for comparing successive records. The link
snapshot returns no SSIDs, peer addresses, or association identifiers.
If the driver reports a multi-link connection, the row says **The driver
couldn’t identify a single link.** One set of counters may cover several
links. The panel still shows individual channel and transmit settings
where the driver supplies them.

The reader checks the interface list, associated access point and station
reply separately. A multi-link marker in the interface list saves the
station lookup and both cache reads for that row. A marker first seen in
the station reply ends that lookup before the second cache read. No older
signal fills the gap. After a return to one link, the first comparable
reading starts a new interval. The next can show a change of zero.
An adapter that supports multi-link operation can still report a normal
single-link connection.

In the [five reviewed Linux versions](evidence/wifi-airtime/device-selection.json),
`nl80211_send_iface` reports a link list when `valid_links` is set.
The [associated cache entry](https://github.com/gregkh/linux/blob/v7.3.9/net/wireless/nl80211.c#L12540-L12550)
has its own link attributes. Linux 7.3.9 can also
[combine station data](https://github.com/gregkh/linux/blob/v7.3.9/net/wireless/nl80211.c#L8784-L8792)
and [report a link ID](https://github.com/gregkh/linux/blob/v7.3.9/net/wireless/nl80211.c#L8279-L8288)
separately. The [synthetic replies](../tests/wifi_station_fixture.py)
exercise inconsistent reports. A driver that omits all markers leaves
no way to detect that ambiguity from these replies alone.

- **Received signal** is the last and/or average signal reported by the Wi-Fi
  driver, in dBm. The check time is not the time of the latest Wi-Fi frame.[1]
- **TX counters** are the driver's cumulative MPDU retries and failed packets,
  with a separate change between polls when comparable. They are not packet
  loss percentages: the station's transmitted-packet counter measures MSDUs
  and management frames, not the same unit.[1]

The observer checks at most four managed interfaces within a shared 3.5-second
query budget. It starts checks at least 20 seconds apart. An incomplete or
rejected query is not repeated with extra privileges. The sidebar hides readings
40 seconds after the check was requested. Deltas require two consecutive,
non-stale reads with matching interface, peer, cached primary frequency and
driver-reported association timestamp.[1] A gap, observed re-association or
retune, or decrease in either comparable counter suppresses the delta. The
cache checks cannot determine the channel at the instant a counter was
sampled or rule out intervening changes. The integration exposes no frequency
for these metrics and reports them as association counts, not per-channel
counts. When a driver omits identity or counters, it can still report signal
or cumulative values.
Zero is a valid counter result; absent data is not zero.

This path is separate from spectrum, external radio reports, historical RF
exports, and automation events. A retry increase is not proof of interference.
Verification covers the Linux wire contract with synthetic frames and the
admin snapshot in isolated Home Assistant. Actual metrics depend on the
connected adapter, driver and Core's permissions.

## More than four managed interfaces

If the link table shows four of seven interfaces, you are seeing one
group. Home Assistant checks that group twice before moving on. This gives
the second check a chance to show how the counters changed. The table shows
only the latest group. A row can leave the table even when its connection
is fine. The [saved Wi-Fi results](observation-continuity.md#sharing-the-four-interface-limit)
rotate through their own list. The two groups may differ.

To compare two links that never appear together, choose **Compare two
links**. Select the first one under **Link A** and check **Hold Link A**.
When the other group appears, select the second link under **Link B**.
If only one link has readings, you can still hold it and wait for the next
group. Nothing changes on the radios.

**Link A (held)** keeps its readings from the check shown above the table.
Link B keeps updating. Check both dates, times and intervals before comparing
counts. Clear **Hold Link A** to follow the latest reports again.

An adapter can reuse a radio number. When a group returns, the comparison
resumes if the source confirms it’s the same link. Otherwise, choose the
link again. If only Link B needs a new selection, Link A stays held.
The filter in the regular link list still follows the radio number.

The panel holds one reading in memory. It clears the reading when you
close the comparison, leave Sources, hide the page or lose access. A
failed refresh, expired report, reconnect, confirmed removal or detected
replacement also clears it. A link missing from a partial report may have
disconnected since the held check.

Each check uses the current inventory. [Device selection](observation-continuity.md#sharing-the-four-interface-limit)
puts distinct devices first. The reader passes over conflicting identities
and wraps around to fill the last group. With nine eligible interfaces in
a stable order the groups start at positions 1, 5, 9, then 4. Each group
uses the same four slots and the same deadline. A skipped refresh does
nothing. A failed inventory breaks the pair without advancing it. A change
in the list can change the next group. One check cannot cover every link.

A longer relay interval still moves through the list. Once the comparison
expires there is no delta, even for an interface that stayed in view.
The synthetic driver tests in `tests/test_wifi_station.py` check both
20-second and 45-second intervals, including the exact requests, as well
as equal selection across 32 inventory sizes. They do not measure radio
performance.

## Traffic and estimated throughput

Open **Sources** and find **Wi-Fi links**. Check the source and
radio number. The same radio number can appear on several hosts.

- **Estimated throughput** is how much data the adapter expects it can
  send to the access point each second. It includes Wi-Fi headers.
  The estimate can change even when no files are moving. It says
  nothing about how fast the internet connection is.
- **Bytes** counts data sent and received over this Wi-Fi connection,
  including Wi-Fi headers. Local traffic counts too. Overview rounds
  large amounts for readability. For example, 1.25 MB means about
  1,250,000 bytes. Open the link to see exact counts.
- **Packets** includes data and Wi-Fi management messages. A packet
  can span several frames. Retry counts and packet counts use different
  units, so dividing them won’t give a packet loss rate.

**Last 20 s** shows the change between two comparable checks 20 seconds
apart. **Total** shows the driver's counter. A zero change means the
counter stayed the same. A dash means a comparison was unavailable.
A 32-bit byte counter can wrap in less than 20 seconds on a busy network.
Look for **(32-bit)** beside the direction. Only the total appears
for that counter, even when the other direction has a comparison.

The reader uses [station attributes](https://github.com/torvalds/linux/blob/v6.12/include/uapi/linux/nl80211.h#L3831-L3848)
2 and 3 for 32-bit bytes, 23 and 24 for 64-bit bytes and 9 and 10
for packets. The kernel can also send the [low 32 bits](https://github.com/torvalds/linux/blob/v6.12/net/wireless/nl80211.c#L6723-L6736)
of a wide counter. If the two disagree, or a full value is ambiguous,
malformed or above 9,007,199,254,740,991, the reader omits that direction.
It never splices a short counter into a full one. A reset in packet counts
doesn’t erase valid byte comparisons.

[Linux station information](https://docs.kernel.org/driver-api/80211/cfg80211.html#c.station_info)
defines attribute 27 in kbit/s toward the peer. The driver or Linux rate
control can supply it. [mac80211](https://docs.kernel.org/driver-api/80211/mac80211.html#c.ieee80211_ops)
uses zero when it has no estimate. The integration omits zero and never
derives a throughput estimate from a link rate or traffic count.

With station reports enabled, the relay sends optional maps keyed by
the matching radio alias. The original station row stays readable by
older clients. Each map expires with the station check.

| Map | Contents |
| --- | --- |
| `station_connected_s` | Connection duration in whole seconds, unsigned 32-bit integer including zero |
| `station_expected_kbps` | Positive 32-bit unsigned integer |
| `station_traffic` | `rx_bytes`, `tx_bytes` and optional `rx_delta_bytes`, `tx_delta_bytes`. A direction with only a short total uses `rx_bytes32` or `tx_bytes32` instead. |
| `station_packets` | Unsigned 32-bit `rx_packets`, `tx_packets` and optional `rx_delta_packets`, `tx_delta_packets` |

A group may cover just one direction. Each delta requires its total
and a shared `window_s` greater than 0 and below 40. Without deltas,
include an `interval_reason`. Use `totals_only` only when all byte
counts are 32-bit. The admin snapshot exposes these maps on the matching
row as `connected_s`, `expected_kbps`, `traffic` and `packets`. No packets are captured.

## Traffic by ID

Open **Traffic by ID** below **Wi-Fi links** to see how the adapter
counts traffic on a connection. If several links have counts, choose
one by radio number and source. If the driver supplies no counts by ID,
the section stays hidden.

Press Enter or Space on **Traffic by ID** to open it. Tab to the link
picker if it appears, then to the counts. Press Escape from the table
to close it and return to the heading. If your link disappears or its
radio number gets reassigned, the table closes. Open it again to see
which links are available.

Each row counts Wi-Fi data units (MSDUs). A traffic ID groups data on
this link. It doesn’t identify a device or tell you which app sent the
data. **Non-QoS** covers data sent without a traffic ID.

| Column | What it counts |
| --- | --- |
| Received | Data units the adapter received |
| Attempted | Data units it tried to send, including attempts that failed |
| Retries | Additional attempts after the first |
| Failed | Data units the driver reports as failed |

A dash means no usable count was available. Zero is a reading. These
are running totals and can reset. One data unit can take several tries.
Keep these counts separate from link totals and packet counts. The
counters alone don’t establish packet loss or interference.

Linux may include [traffic groups](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/net/wireless/nl80211.c#L8611-L8651)
in the existing station reply. Both [older](https://github.com/torvalds/linux/blob/v6.1/net/wireless/nl80211.c#L6477-L6505)
and current nested attribute layouts use the slot number minus one.
Slots 1 through 16 map to IDs 0 through 15. The last slot is
[reserved for non-QoS data](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/include/net/cfg80211.h#L2364-L2366).
The integration reads only the four [MSDU counters](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/include/uapi/linux/nl80211.h#L4530-L4550).
They must be [native unsigned 64-bit values](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/include/net/netlink.h#L1524-L1530).
Counters with [incompatible flags](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/include/uapi/linux/netlink.h#L234-L246)
are ignored, along with queue details, padding and unknown fields.
No additional request goes to the adapter.

Relays can send `station_tid_stats`, a map from the matching radio alias
to a list of 1–17 objects. Each needs a unique integer `tid` from 0 to 16
(16 denotes non-QoS) and at least one of `rx_msdu`, `tx_msdu`, `retries`
or `failed`. Use integers from 0 through 9,007,199,254,740,991 so clients
can show exact counts. The admin snapshot attaches `tid_stats` to the
matching link. It expires with that link. No per-ID history is stored.

If an HTTP report exceeds 128 KiB, the Wi-Fi relay first omits labels
that Home Assistant rebuilds from the frequency and empty dBm fields on
relative readings. If the report still exceeds the limit, the relay warns
and leaves out the entire traffic ID list for that update. It never sends
a partial list. If the remaining report is still too large, the relay
reports a delivery error locally. JSON output to the terminal is unchanged.

## Wi-Fi link rates

Open **Sources** and find **Wi-Fi links** or **Local Wi-Fi links**.
The first column shows the adapter and any link rates it reported.
When a link is the main reading on **Overview**, its rates appear there
too. An adapter may report one direction, both or neither.

- **Receive rate** is the rate of the last data frame sent directly to
  the adapter by its access point.
- **Transmit rate** is the rate the driver reports for sending data to
  the access point.

For example, an adapter can show 866.7 Mbit/s for receiving and 1,201 Mbit/s
for sending. Both describe the Wi-Fi link. A file download also depends
on how much time the channel is available, other network links and the
server. This panel runs no speed test. An idle adapter can keep showing an
older rate. Check the source and time before comparing two radios.

Under each rate, look for details the driver supplied. In
**HE · MCS 11** and **2 streams · 80 MHz**, HE identifies the radio format.
The modulation and coding scheme (MCS) describes how the radio encodes
data. Two streams carried data in parallel. The 80 MHz width belongs to
this rate. The adapter may support other widths and more streams.

A format such as **HT · MCS 32** beside **Receive** or **Transmit**
means your adapter reported how it encodes data in that direction but
left out the speed. For example, a receive format on a 40 MHz channel can appear
alongside a numeric transmit rate. You can still compare formats and
widths. A missing rate doesn’t mean the connection has stopped.

### Driver and relay contract

The existing station query reads nested
[transmit and receive attributes](https://github.com/torvalds/linux/blob/v6.12/include/uapi/linux/nl80211.h#L3840-L3855)
8 and 14. The kernel reports [integer rates in 100 kbit/s units](https://github.com/torvalds/linux/blob/v6.12/include/uapi/linux/nl80211.h#L3704-L3719).
Read attribute 5 (u32), falling back to attribute 1 (u16) only when
5 is absent. If both appear they must agree. Zero, duplicates, malformed
payloads and contradictory rate values suppress that direction. A reply
with only an MCS index supplies no numeric rate.

[Linux can send MCS separately](https://github.com/torvalds/linux/blob/v6.12/net/wireless/nl80211.c#L6539-L6610).
For HT, the [numeric calculation](https://github.com/torvalds/linux/blob/93204efc930bd7e1d6c4ac323e77b7d1bd856023/net/wireless/util.c#L1420-L1426)
stops at index 31. Preserve [HT indices 32 through 76](https://github.com/wireshark/wireshark/blob/db333b9a65ab290400cabc366240c90adf3ca234/epan/dissectors/packet-ieee80211-radio.c#L200-L242)
as format details only. Require an explicit 40 MHz width for index 32.
Never derive a stream count from an index. [Unequal modulation starts
at 33](https://github.com/torvalds/linux/blob/93204efc930bd7e1d6c4ac323e77b7d1bd856023/include/linux/ieee80211-ht.h#L95-L106).

[Linux 6.12](https://github.com/torvalds/linux/blob/v6.12/net/wireless/nl80211.c#L6528-L6548)
and the [reviewed kernel revision](https://github.com/torvalds/linux/blob/93204efc930bd7e1d6c4ac323e77b7d1bd856023/net/wireless/nl80211.c#L8072-L8214)
emit the same two integer encodings. Missing width flags can mean a
20 MHz rate or a resource unit allocation. Leave width blank in either case.
Use explicit HT, VHT, HE, EHT, S1G or UHR fields when available.
The [kernel rate calculations](https://github.com/torvalds/linux/blob/93204efc930bd7e1d6c4ac323e77b7d1bd856023/net/wireless/util.c#L1420-L2020)
also cover extended VHT and HE indices. The panel never estimates a rate,
stream count, maximum speed or signal strength from those indices.

With station reports enabled, the optional `station_rates` map uses the
same radio aliases and 40-second expiry as other link readings. Each entry
contains `rx`, `tx` or both. Each direction requires a positive unsigned
32-bit `rate_100kbps`. Optional fields are an explicit `width_mhz`,
a paired `mode` and `mcs`, and `streams` when the format reports it.
Core validates the extension before accepting the frame and places
`rates` on the matching row. Rates have no delta or comparison window.
An older receiver still gets the original station fields. A rate-only
report appears as `no_metrics` there.

The optional `station_coding` map follows the same alias, direction and
expiry rules. It requires `mode` and `mcs`, allows `width_mhz` and
`streams` where applicable, and forbids `rate_100kbps`. A direction can
appear in only one map for a given radio. Core puts these fields under
`coding` on the same station row. Older receivers ignore the extra map.

### Resource units and guard intervals

Open **Wi-Fi links** to see how the radio used the channel. Look below
**Receive** and **Transmit**. Each direction can have different readings.

- **106 tones** means the radio used a group of 106 subcarriers, called a
  [resource unit](https://blogs.cisco.com/networking/wi-fi-6-ofdma-resource-unit-ru-allocations-and-mappings).
  [Several groups can be used together](https://www.cisco.com/c/en/us/products/collateral/networking/wireless/wifi7-future-of-wireless-dg.html#MultipleResourceUnitMRU).
  **3 × 996 + 484** spells out the sizes the driver reported. The numbers
  tell you neither where the groups sit in the channel nor how busy it is.
- **Guard 0.8 µs** is the [extra time added to each symbol](https://www.cisco.com/c/en/us/products/collateral/wireless/white-paper-c11-740788.html#351OFDMAandresourceunitallocation)
  to handle reflections. **Short guard** means the driver set a flag
  without giving a duration. A blank entry leaves the interval unknown.

[Linux 6.12](https://github.com/torvalds/linux/blob/v6.12/include/uapi/linux/nl80211.h#L3608-L3699)
and the [reviewed kernel revision](https://github.com/torvalds/linux/blob/93204efc930bd7e1d6c4ac323e77b7d1bd856023/include/uapi/linux/nl80211.h#L4053-L4161)
define different tables for HE and EHT. Index 2 means 106 tones in HE
and 52 + 26 in EHT. Use attributes 15 and 17 for HE, 21 and 22 for EHT
and [UHR](https://github.com/torvalds/linux/blob/93204efc930bd7e1d6c4ac323e77b7d1bd856023/net/mac80211/sta_info.c#L2624-L2644).
Attribute 4 carries the short guard flag for HT, VHT and S1G.
Require an explicit allocation without a width flag. Apply the
[kernel restrictions for MCS 14](https://github.com/torvalds/linux/blob/93204efc930bd7e1d6c4ac323e77b7d1bd856023/net/wireless/util.c#L1773-L1787).
An ambiguous option leaves other valid readings intact.

For relays, `station_modulation` uses the same aliases, directions and
40-second lifetime as `station_rates` and `station_coding`. Each direction
must match a format in the same frame. HT, VHT and S1G can carry
`short_gi: true`. HE, EHT and UHR can carry `guard_ns` (800, 1600 or 3200)
and an ordered `ru_tones` array of one to four integers. Core validates
the whole frame before storing it and exposes `modulation` on the matching
row. Older receivers ignore the separate map.

## Receive counts

In **Wi-Fi links**, look under **Link counters**. The first number for a
reading shows how much changed since the previous check. **Total** shows
the driver’s running count. When only totals are available, the panel
omits the comparison column. A dash means that counter has no comparison
yet. Zero means the counter stayed the same during that interval.

- **Frames** counts Wi-Fi frames (MPDUs) received from the access point.
  One transfer can use many frames.
- **FCS errors** counts frames that failed the frame check sequence test.
  If damage makes the sender’s address unreadable, the adapter may miss
  the error for this connection.
- **Drops** counts packets the driver discarded without specifying why.
  These may overlap with errors. Adding the two counts can double count
  a single problem.

For example, 52 frames and zero new FCS errors means the adapter counted
52 frames without recording a new check failure. This does not establish
a packet loss rate. Use the channel survey for a separate view of activity.

Linux exposes [per-station counters](https://docs.kernel.org/driver-api/80211/cfg80211.html#c.station_info)
separately from [interface statistics](https://docs.kernel.org/networking/statistics.html).
The [kernel](https://github.com/torvalds/linux/blob/93204efc930bd7e1d6c4ac323e77b7d1bd856023/net/wireless/nl80211.c#L8544-L8548)
encodes attribute 28 as a 64-bit count and 36 and 37 as 32-bit counts.
[Linux 6.12](https://github.com/torvalds/linux/blob/v6.12/net/wireless/nl80211.c#L6818-L6822)
uses the same widths. The [UAPI notes the attribution limit](https://github.com/torvalds/linux/blob/v6.12/include/uapi/linux/nl80211.h#L3887-L3892).
Drivers can populate different subsets. For example,
[brcmfmac](https://github.com/torvalds/linux/blob/93204efc930bd7e1d6c4ac323e77b7d1bd856023/drivers/net/wireless/broadcom/brcm80211/brcmfmac/cfg80211.c#L3168-L3175)
can report drops alongside a packet count. The panel only uses explicit
MPDU readings for **Frames**.

The existing association checks apply. Duplicate fields or values outside
the supported integer range are omitted individually. A decrease resets
the receive comparison without erasing independently valid retry or
airtime changes. The optional relay map `station_receive` uses the same
station aliases and expiry as `station_airtime`. Both extensions and retry
counts must agree on the elapsed time whenever they include changes.

## Wi-Fi beacons

An access point sends regular announcements called beacons. Open
**Sources** and find your Wi-Fi link. If the driver reports its
[beacon schedule](https://wireless.docs.kernel.org/en/latest/en/developers/documentation/ieee80211/power-savings.html),
you can compare two settings across links.

- **Beacon interval** is the scheduled time between announcements.
  A reading of 100 Wi-Fi time units (TU) means 102.4 ms.
- **DTIM period** tells you how often a beacon can announce buffered
  broadcasts and multicast traffic. With a period of 3, that happens
  every third beacon. Devices can follow their own wake schedules.

Either reading can appear on its own. Neither tells you how many
beacons arrived, when a device woke up or how much power it used.

**Received**
shows how many this adapter counted. With power saving on, the radio can
[filter announcements](https://docs.kernel.org/driver-api/80211/mac80211-advanced.html#c.ieee80211_beacon_loss)
before the driver sees them.

**Loss events** counts times the adapter stopped hearing those announcements.
One event can cover several missed beacons. If you see 196 received and
one loss event, you can’t tell how many beacons went missing or whether
the connection dropped. A driver may report either counter on its own.

Linux [station information](https://docs.kernel.org/driver-api/80211/cfg80211.html#c.station_info)
defines these separately. The existing station reply carries
[loss events](https://github.com/torvalds/linux/blob/v6.12/net/wireless/nl80211.c#L6784)
as attribute 18 (u32) and [received beacons](https://github.com/torvalds/linux/blob/v6.12/net/wireless/nl80211.c#L6819)
as attribute 29 (u64). The integration keeps exact JSON integers through
2⁵³ − 1. It reads only the station totals and never adds per-link copies.

The relay’s optional `station_beacons` map uses the same aliases, interval
and expiry checks as `station_receive`. Each alias can supply `received`
and `loss_events` with their respective `received_delta` and
`loss_events_delta` or a reason comparisons are unavailable. A drop in
either counter starts a new baseline for beacons alone. Core puts the
validated readings under `beacons` on the matching station row.

### Beacon settings on the wire

The [station reply](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/net/wireless/nl80211.c#L8568-L8584)
can contain [BSS parameters](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/include/uapi/linux/nl80211.h#L4362-L4382)
in station attribute 15. Read only the top-level station values.
Skip zero, a wrong width or a repeated field. A duplicate group or
broken nested layout suppresses both settings. Other metrics survive.

| Optional relay map | Station field | Nested attribute | Range |
| --- | --- | --- | --- |
| `station_beacon_interval_tu` | `beacon_interval_tu` | 5 (u16) | 1–65,535 TU |
| `station_dtim_period` | `dtim_period` | 4 (u8) | 1–255 beacon intervals |

Each map uses the station’s radio aliases and expires with the report.
An older reader sees `no_metrics` when the schedule is the only reading.
The schedule never establishes an association, starts a counter interval
or triggers a scan.

## Protection and timing

Look under **Wi-Fi links** to see which options the adapter reports
as enabled. Open the link explanations for the terms you see.

| Option | What it does |
| --- | --- |
| CTS protection | A clear-to-send message can ask other devices to leave the channel free during a transmission. |
| Short preamble | Some frames can use a shorter signal at the start to help the receiver get in sync. |
| Short slot time | Devices can count down in shorter steps before trying to send. |

These settings describe the connection. They can’t tell you which
frames used an option. A missing row or a dash in the comparison
means the option could be off or the driver might omit it. For example,
[brcmfmac](https://github.com/torvalds/linux/blob/93204efc930bd7e1d6c4ac323e77b7d1bd856023/drivers/net/wireless/broadcom/brcm80211/brcmfmac/cfg80211.c#L3116-L3125)
can report all three. [mwifiex](https://github.com/torvalds/linux/blob/93204efc930bd7e1d6c4ac323e77b7d1bd856023/drivers/net/wireless/marvell/mwifiex/cfg80211.c#L1534-L1547)
can return a beacon schedule and both timing options without saying
anything about CTS protection.

Linux [sends these flags](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/net/wireless/nl80211.c#L8568-L8584)
alongside the [beacon settings](#beacon-settings-on-the-wire). Each
enabled option is one empty attribute. Ignore the affected flag if
repeated or carrying a payload. A broken or repeated parameter group
invalidates the entire group. Unknown attributes stay out of the report.

An optional `station_bss_flags` relay map uses radio aliases as keys.
Each value lists one to three distinct strings from `cts_protection`,
`short_preamble` and `short_slot_time` (attributes 1, 2 and 3).
Omit the alias if none are reported. The receiver validates the full
list before accepting a frame. It returns `bss_flags` in attribute order
on the matching station and clears the options when the report expires.
An older reader still sees the original station row.

## Airtime weight

Under **Wi-Fi links**, an adapter may report **Airtime weight**. When
several links compete for time on the same adapter, a higher weight
can give one link more chances to send. A weight of 512 on one adapter
and 256 on another tells you nothing about their relative speeds.
For time spent sending or receiving, see [Station airtime](#station-airtime).

Linux can [include the weight](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/net/wireless/nl80211.c#L8515-L8517)
in a station reply when the adapter advertises airtime fairness.
[mac80211](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/net/mac80211/tx.c#L4418-L4429)
uses it to replenish the link’s scheduling allowance. The integration
reads [station attribute 40](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/include/uapi/linux/nl80211.h#L4509-L4516)
from the existing top-level station report. It accepts a single
[positive 16-bit value](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/net/wireless/nl80211.c#L1116).
An absent, malformed or repeated value leaves other readings intact.
A driver’s default weight is still a setting. It doesn’t establish
that the link competed with another link or that any traffic passed.

An optional `station_airtime_weight` relay map associates each radio
alias with an integer from 1 to 65,535. Home Assistant puts it under
`airtime_weight` on that station until the report expires. The base
station row remains `no_metrics` for older readers if the weight is
the only value. Changes to the weight never start a counter interval
or alter the adapter’s settings.

## Station airtime

Under **Wi-Fi links**, **Airtime over 20 s** describes traffic between
one adapter and its access point during those 20 seconds. **Received**
is time spent receiving frames from the access point. **Sent** is time
spent transmitting to it. **Total airtime** shows what the driver has
counted so far. For example, **Sent 0 μs** means the counter did not
increase. A missing direction means the driver gave no usable value.
A zero alone can’t confirm the link was idle. A driver can supply its
[own readings](https://github.com/torvalds/linux/blob/93204efc930bd7e1d6c4ac323e77b7d1bd856023/drivers/net/wireless/ath/ath11k/mac.c#L9432-L9436)
or [update Linux airtime accounting](https://github.com/torvalds/linux/blob/93204efc930bd7e1d6c4ac323e77b7d1bd856023/drivers/net/wireless/mediatek/mt76/mt7915/mac.c#L166-L178).
[mac80211 fills missing durations](https://github.com/torvalds/linux/blob/93204efc930bd7e1d6c4ac323e77b7d1bd856023/net/mac80211/sta_info.c#L3182-L3192)
from those counters, even if they haven’t advanced.

These readings can help distinguish a busy link from a busy channel.
Other devices can use the same channel, so use the channel survey to
check overall activity. The panel never turns link airtime into channel
utilization or an interference alarm.

Linux reports [aggregate PPDU durations](https://docs.kernel.org/driver-api/80211/cfg80211.html#c.station_info)
in microseconds. The [station attributes](https://github.com/torvalds/linux/blob/93204efc930bd7e1d6c4ac323e77b7d1bd856023/include/uapi/linux/nl80211.h#L4409-L4416)
32 and 39 use the [64-bit encoder](https://github.com/torvalds/linux/blob/93204efc930bd7e1d6c4ac323e77b7d1bd856023/net/wireless/nl80211.c#L8463-L8464),
also present in [Linux 6.12](https://github.com/torvalds/linux/blob/v6.12/net/wireless/nl80211.c#L6740-L6741).
The existing station query supplies both counters. Each direction is omitted if its value
is duplicated, malformed or larger than 2⁵³ − 1 μs. A decrease
in either duration restarts the airtime comparison independently of
retry counts. Both comparisons require the same verified association.

With station collection enabled, the optional top-level `station_airtime`
map uses the same radio aliases as `station.links`. Older receivers can
ignore it. A matching row is required and the readings expire together.
Physical availability and accuracy depend on the adapter and driver.

## Linux relays

When Core cannot see a Linux adapter directly, the optional Wi-Fi collector
can read managed connections on its own host. To inspect one frame locally
on a permitted test host, use
`python -m collectors.wifi_cache --source studio --station-links --stdout --once`.
This opt-in uses the same bounded station query and comparison logic as
Core. It does not install drivers or initiate scans. The station check runs
before cache collection. Its 3.5-second query budget adds potential latency.
Keep a single collector per host. Rate limiting is local to that process.

The default interval is 20 seconds with the flag and 15 without it.
Use 20–30 seconds for station collection. A failed station query leaves
cache collection available. A skipped check sends no previous readings.
The relay stamps the frame before reading either source. The receiver
deducts elapsed transit and collection time at admission and limits the
remaining life with a monotonic clock. Future skew grants no extra time.
After 40 seconds station readings disappear. At 45 seconds the entire
cache report expires. Removing the flag drops station data on the next
accepted frame. Older senders need no changes.

### Timing and resume

The collector waits until both its configured interval and the station
reader's cooldown have elapsed. It checks the monotonic deadline again
after waking. A busy executor may start later than requested. The station
reader measures its 20-second minimum from worker start. A request still
queued at 40 seconds skips the driver. If a running check reaches that
age, its results cannot establish a fresh counter baseline. The local
check time shown is completion time, while expiry starts at request.

Cache checks have a 40-second deadline from the initial request. A relay
shares that budget with its optional station check. Time in the executor
queue counts against it. Station queries and the association recheck use
whichever deadline comes first, the station limit or the relay deadline.
Each native dump uses the earliest of its own timeout, the native batch
limit and the cache deadline. The text fallback
checks before starting each command. A command already running can finish
after the deadline. Its result cannot establish an interval.

Core and the relay stage channel and whole-radio counters until the cache
check completes. Expiry, cancellation or detected suspend during collection
discards the pending counters. The first complete reading after a gap
starts a baseline. A second comparable reading can supply timing deltas.

A station comparison must finish before the preceding report expires.
For example, if the first request waits ten seconds and completes at
second 11, a second reading completed at second 40 shows a gap, even
though the completions are only 29 seconds apart. A discarded relay
frame also expires its station reading, including when the station
worker started after a wake that interrupted the frame.

If output fails, the relay drops both station and survey counter baselines.
The next delivered report can show fresh totals. Changes require another
comparable reading. The worker cooldown still applies and there is no
immediate retry. The receiver's 45-second relay expiry remains independent.

On hosts with a working Linux boot clock, Core and the collector each
compare boot time with monotonic time. The difference includes time
suspended. When the difference changes by more than 100 ms, Wi-Fi checks
from the preceding period become stale. We also break continuity if
clock availability changes or a sample takes over 100 ms. That tolerance
is a design choice to ignore small sampling differences. Very short
suspends can go undetected. Hosts without this clock retain ordinary
monotonic expiry.

Core invalidates both local and received Wi-Fi activity on detected
resume. A relay discards a frame's readings if collection spans the
transition. Survey and station comparisons restart. No boot time or
suspend marker leaves the host. A sleeping relay cannot notify a
separate Core host until it resumes, so the usual 40 and 45 second
limits still apply there. No wake lock or background alarm is required.

See Python's [event loop timing](https://docs.python.org/3/library/asyncio-eventloop.html#asyncio.loop.call_later)
and [boot clock](https://docs.python.org/3/library/time.html#time.CLOCK_BOOTTIME),
the [Linux clock reference](https://man7.org/linux/man-pages/man3/clock_gettime.3.html)
and the [research receipts](evidence/relay-clock/receipts.json).
`tests/test_wifi_clock.py` models queue delay, early wake, expiry,
resume and recovery. The isolated Core fixture checks local and relay
visibility across a simulated suspend. These tests do not suspend a host.

### Wire example

```json
{
  "station": {
    "state": "checked",
    "links": [
      {
        "id": "radio-3", "state": "reported", "ack_avg_dbm": -71,
        "tx_retries": 107, "retry_delta": 2, "window_s": 20
      }
    ]
  }
}
```

When the report lists four managed interfaces from a larger inventory, the
collector adds `station_interface_total` at the top level of the cache frame.
It counts managed candidates including unavailable entries. It is independent
of the cache's `interface_total`. Both totals accept integers from 5 through
2147483647 only alongside their own four rows. The station object on the
wire still contains just `state` and `links`. Core displays the optional total
inside the station summary as `interface_total` until the link check expires.

The optional `station_link_revision` map pairs each unambiguous radio alias
with a distinct integer from 1 through 9007199254740991. Core places it
on the matching row as `link_revision`. This value is local to the link
reader. It cannot be compared with the channel view’s `interface_revision`
or used to identify a physical adapter. A revision alone adds no readings.

The reader compares the interface index, wireless device ID and PHY from
each managed interface inventory before rotating the four queries. It
keeps those selectors private. A missing or conflicting identity, failed
inventory, expired check, suspend or discarded relay delivery breaks
continuity. A roam on the same interface can keep the selection even when
the counter comparison restarts.

Add the station member to a Wi-Fi cache frame. Only `checked` includes rows
(one to four unique aliases). Other states are `unavailable`, `unsupported`
and `no_interface`, with an empty list. A radio alias uses the positive
Linux interface index on that host. It can be reused after device removal.
A radio can report `no_association`, `ambiguous`, `unavailable` or
`no_metrics` without any readings. For a reported link the receiver accepts
the following optional fields.

| Field | Meaning and limits |
| --- | --- |
| `signal_dbm`, `signal_avg_dbm`, `beacon_avg_dbm`, `ack_dbm`, `ack_avg_dbm` | Signed byte values in dBm |
| `chains` | Up to four distinct indexes 0–3 with last or average signal or both |
| `inactive_ms`, `tx_retries`, `tx_failed` | Unsigned 32-bit integers |
| `retry_delta`, `failed_delta` | Nonnegative changes bounded by their respective totals, with a shared `window_s` strictly between 0 and 40 seconds |
| `interval_reason` | Required without deltas. Use `no_counters` when neither total exists. Otherwise use `baseline`, `reset`, `changed`, `gap` or `unknown_identity` |

The receiver rejects the entire frame on malformed station data before
advancing the source timestamp or evicting any source. It cannot verify
a sender's private association comparisons. The sidebar distinguishes
local and relay checks even when the aliases match. Relay check start
times do not date the underlying signal samples. The cache path and counts
still refer to cache data alone. Station diagnostics add no power alarm.

### Evidence and limits

[Linux station fields](https://docs.kernel.org/driver-api/80211/cfg80211.html#c.station_info)
and [iw station queries](https://wireless.docs.kernel.org/en/latest/en/users/documentation/iw.html)
describe the driver boundary. Python documents the
[monotonic clock](https://docs.python.org/3/library/time.html#time.monotonic)
and [worker thread](https://docs.python.org/3/library/asyncio-task.html#asyncio.to_thread).
See the [crawl receipts](evidence/remote-links/receipts.json).
`tests/test_relay_station.py` exercises the collector with synthetic driver
replies through admission and expiry. `tests/ha_smoke.py` checks the HTTP
and admin snapshot path. The browser fixture checks a relayed signal
shortcut with a local alias collision at 320 CSS pixels. These checks
cannot establish adapter or firmware support.

This product includes software developed by UncleCode (https://x.com/unclecode) as part of the Crawl4AI project (https://github.com/unclecode/crawl4ai).

## Station activity and frame signals

**Inactive at check** is the number of milliseconds the driver reported
since the last transmit or receive activity. For example, 824 ms describes
the link when checked. A recent transmission could reset that counter
without refreshing any of the signal readings. The dashboard leaves the
sample time unknown and does not advance the counter between checks.

| Optional field | Meaning |
| --- | --- |
| `inactive_ms` | Driver inactivity at the check, including zero |
| `beacon_avg_dbm` | Average received signal for beacons |
| `ack_dbm` | Received signal of the last acknowledgement |
| `ack_avg_dbm` | Average received acknowledgement signal |

These are separate from overall link and per-chain readings. The
[Linux station API](https://docs.kernel.org/driver-api/80211/cfg80211.html#c.station_info)
defines each quantity. [Beacon and listen intervals](https://wireless.docs.kernel.org/en/latest/en/developers/documentation/ieee80211/power-savings.html)
can differ. Do not infer dropped packets, a transmit power setting or
the age of a particular frame from inactivity or an average.
An inactivity-only report does not enable the signal shortcut. Any
one valid signal can. Unreported fields disappear on the next check.

The [existing station lookup](https://wireless.docs.kernel.org/en/latest/en/users/documentation/iw.html)
returns these optional fields within the same query budget. The
[UAPI enum](https://github.com/torvalds/linux/blob/93204efc930bd7e1d6c4ac323e77b7d1bd856023/include/uapi/linux/nl80211.h#L4376-L4412)
assigns 1, 30, 34 and 35 respectively. The
[kernel serializer](https://github.com/torvalds/linux/blob/93204efc930bd7e1d6c4ac323e77b7d1bd856023/net/wireless/nl80211.c#L8446-L8553)
uses a 32-bit unsigned inactivity value and single-byte signals.
We checked signed interpretation against `station.c` in the
[verified iw 6.17 archive](observation-continuity.md#linux-frequency-offsets).
See the [source byte receipts](evidence/wifi-chains/receipts.json)
and [page extraction receipts](evidence/station-signals/receipts.json).

Tests exercise all 256 byte encodings, both inactivity bounds,
duplicate fields, malformed widths, disappearance and stale checks.
The isolated Core harness includes all four fields in one snapshot.
The phone fixture checks their labels alongside sparse receive chains.
These are software checks. Driver averaging periods and physical signal
accuracy remain unknown.

This product includes software developed by UncleCode (https://x.com/unclecode)
as part of the Crawl4AI project (https://github.com/unclecode/crawl4ai).

## Saved access point

Under **Sources → Wi-Fi links**, look for **Saved access point**.
A radio can have a saved reading for the access point you’re connected
to even if the driver leaves out **Last packet**. In a comparison, the
saved readings have their own [table and caption](https://www.w3.org/WAI/tutorials/tables/caption-summary/).
Look for the [units in the row labels](https://analysisfunction.civilservice.gov.uk/policy-store/data-visualisation-tables/).
Both columns show entry age in seconds, so **850 ms** appears as **0.85**.

For example, **Entry age 16.25 s** and **Signal −60.17 dBm** mean the
cache entry was 16.25 seconds old when checked. The signal may be older.
Linux can [update the entry but keep its previous signal](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/net/wireless/scan.c#L2015-L2026)
if the radio heard the beacon on a neighboring channel. Compare an
**Adapter score** only on the same adapter. A score of 72 out of 100
has no general conversion to dBm. **Chain 3** means receive path 3
on this adapter, even when it’s the only path shown.

### What the driver supplied

The reader uses the second [scan cache lookup](https://wireless.docs.kernel.org/en/latest/en/users/documentation/iw.html)
for the managed link. Both lookups must agree on interface scope, peer
and exact primary frequency. Any returned station record must match
the request. Only a single associated entry in the second lookup can
supply a sample. Other networks, multi-link associations and saved
entries without an age are excluded. The panel never substitutes this
sample for station signal or measured RF power.

The [Linux attributes](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/include/uapi/linux/nl80211.h#L5810-L5875)
map to `cached_ap` on that link. The optional relay map
`station_cached_ap` uses the radio alias as its key, like `station_airtime_weight`.

| Field | Accepted reading |
| --- | --- |
| `age_ms` | Required entry age at check, 0 to 120,000 ms inclusive, following the Wi-Fi cache limit |
| `signal_mbm` | Signed integer −12,700 to −1, divided by 100 for display in dBm |
| `score` | Driver value from 0 to 100, mutually exclusive with `signal_mbm` |
| `chains` | One to four distinct receive paths, each with `index` from 0 to 3 and signed byte `signal_dbm` |

The [kernel serializer](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/net/wireless/nl80211.c#L13014-L13050)
can include [per-chain levels](https://docs.kernel.org/driver-api/80211/cfg80211.html#c.cfg80211_bss)
without an overall value. Keep the driver’s [sparse chain indices](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/net/wireless/nl80211.c#L8266-L8286).
Omit an overall zero mBm because [mac80211 can use it for an absent signal](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/net/mac80211/scan.c#L195-L202).
A raw zero score carries no calibrated power claim. At least one level
or score is required. The sample expires with the station check and
disappears on the next report if the adapter stops supplying it.

A synthetic frame replayed through receiver `4eb6aae` retained the
packet signal and retry count on one link. The older receiver showed
`no_metrics` on the second link, which had only a saved score. See the
[wire tests](../tests/test_wifi_station.py), [relay checks](../tests/test_relay_station.py)
and [source receipts](evidence/wifi-saved-ap/receipts.json). These
checks cover software behavior. An adapter may omit any of these fields.

### When the driver lacks station statistics

You may see **Saved access point** on its own. If Linux says the station
operation is unsupported, the observer can still show the saved signal
or score. It checks the cache again only if the first read had a usable
sample and the interface had a wireless device ID. It shows only the
second sample. The next station report starts a new counter history.

This adds one passive cache read on that error path. Each managed interface
still gets at most two cache reads and one station request within the
shared deadline. A denial, timeout, malformed station reply or missing
peer stops the check. The observer never retries the station request.

The [Linux 6.1](https://github.com/torvalds/linux/blob/830b3c68c1fb1e9176028d02ef86f3cf76aa2476/net/wireless/nl80211.c#L6605-L6611)
and [later](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/net/wireless/nl80211.c#L9216-L9222)
handlers return `EOPNOTSUPP` when `get_station` is absent. Drivers
register [operations](https://docs.kernel.org/6.18/driver-api/80211/cfg80211.html#c.cfg80211_ops)
individually. For example, [Orinoco in Linux 6.1](https://github.com/torvalds/linux/blob/830b3c68c1fb1e9176028d02ef86f3cf76aa2476/drivers/net/wireless/intersil/orinoco/cfg.c#L286-L291)
registered `scan` and omitted `get_station`. [brcmfmac](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/drivers/net/wireless/broadcom/brcm80211/brcmfmac/cfg80211.c#L6094-L6100)
registers both. Neither example establishes which associated entries
a particular installation will expose.

The [station matrix](../tests/test_wifi_station.py) crosses seven initial
cache states with twelve recheck states and twelve station outcomes.
Replaying all 1,008 combinations against `1ea7d83` changed nine reports.
Each gained only a saved sample and changed from unavailable to reported.
There were 36 additional passive cache reads. The other 27 rechecks
found no usable match. Each case uses synthetic replies.

## Per-chain signal

For example, one adapter might report its last signal and average on
chain 0, and only an average on chain 3. The panel keeps those numbers
and leaves chains 1 and 2 out. A chain is a receive path within the
adapter. Its number alone does not establish a physical antenna location,
a spatial stream count, a second device or a separate channel.
The overall link reading stays independent. The panel never fills it
by averaging the chains.

On a system with only a local link reading, use **Inspect local link**
on the overview. **Sources** shows the first signal-bearing row
even when an earlier adapter is unassociated. **Last** and **Avg** are
driver reports in dBm. The average period and sample time are unknown.
At 40 seconds without a refreshed check, the table clears.

### Driver contract and verification

The [Linux station API](https://docs.kernel.org/driver-api/80211/cfg80211.html#c.station_info)
defines the last received signal and its average per chain. The existing
[station query](https://wireless.docs.kernel.org/en/latest/en/users/documentation/iw.html)
already returns the optional groups. The reader decodes
[nested Netlink attributes](https://docs.kernel.org/userspace-api/netlink/intro.html)
from the same response. No extra query or change in cadence is needed.

- [Station attributes 25 and 26](https://github.com/torvalds/linux/blob/93204efc930bd7e1d6c4ac323e77b7d1bd856023/include/uapi/linux/nl80211.h#L4376-L4403)
  identify the two groups. The [kernel encoder](https://github.com/torvalds/linux/blob/93204efc930bd7e1d6c4ac323e77b7d1bd856023/net/wireless/nl80211.c#L8217-L8239)
  writes each populated mask bit as the child index and emits its signed
  value as one byte. The outer attribute may lack the nested flag.
- The [reviewed kernel limit](https://github.com/torvalds/linux/blob/93204efc930bd7e1d6c4ac323e77b7d1bd856023/include/net/cfg80211.h#L2210)
  is four. Each group is bounded to 32 bytes. A repeated or out-of-range
  index, malformed length or wrong scalar width drops that group.
  Duplicate station identity or metric attributes invalidate the reply.
- The optional `chains` list contains `index`, `signal_dbm` and
  `signal_avg_dbm` in ascending index order. Unknown values are null.
  An empty list is omitted. No peer identifier or raw station response
  is sent to the panel.
- Synthetic tests cover all 16 last-signal masks and complementary average
  masks, malformed groups, an association change and unchanged query count.
  The Core harness checks both metrics together on chain 0 and a lone
  average on chain 3. The phone fixture checks table labels, focus and
  fit at 320 CSS pixels and 125% root text. These checks do not establish
  physical receiver accuracy.

[Research receipts](evidence/wifi-chains/receipts.json) identify the
robots-checked HTTP extractions and the GitHub API source bytes checked
against their Git blob IDs.
This product includes software developed by UncleCode (https://x.com/unclecode)
as part of the Crawl4AI project (https://github.com/unclecode/crawl4ai).

## Sources

[1] <https://github.com/torvalds/linux/blob/v6.12/include/uapi/linux/nl80211.h>

[2] <https://github.com/torvalds/linux/blob/v6.12/net/wireless/nl80211.c>
