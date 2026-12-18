# Local Wi-Fi link readings

**Local Wi-Fi links** is available when the optional local Wi-Fi observer is
on. It reports existing managed associations on Linux adapters visible to Home
Assistant Core. It does not describe a selected remote Wi-Fi relay, nearby
access points, or spectrum coverage.

The integration uses the registered `nl80211` family directly. It reads the
interface list and existing scan cache, then requests station information only
for the single associated BSS on a managed interface.[1][2] This is not a scan,
monitor-mode request, device connection, or channel change. A second cache
read must agree on the device scope, peer and primary frequency before metrics
are shown. Raw peer addresses are not retained between checks; a private
keyed fingerprint is used solely for comparing successive records. The link
snapshot returns no SSIDs, peer addresses, or association identifiers.
Multi-link or ambiguous associations are omitted rather than attributing
aggregated counters to a single frequency.

- **Received signal** is the last and/or average signal reported by the Wi-Fi
  driver, in dBm. The check time is not the time of the latest Wi-Fi frame.[1]
- **TX counters** are the driver's cumulative MPDU retries and failed packets,
  with a separate change between polls when comparable. They are not packet
  loss percentages: the station's transmitted-packet counter measures MSDUs
  and management frames, not the same unit.[1]

The observer checks at most four managed interfaces within a shared 3.5-second
query budget. It starts checks at least 20 seconds apart. An incomplete or
rejected query is not repeated with extra privileges. The sidebar hides readings
40 seconds after the last completed check. Deltas require two consecutive,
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

## Per-chain signal

For example, one adapter might report its last signal and average on
chain 0, and only an average on chain 3. The panel keeps those numbers
and leaves chains 1 and 2 out. A chain is a receive path within the
adapter. Its number alone does not establish a physical antenna location,
a spatial stream count, a second device or a separate channel.
The overall link reading stays independent. The panel never fills it
by averaging the chains.

On a system with only a local link reading, use **Inspect local link**
on the overview. **Radio sources** shows the first signal-bearing row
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
