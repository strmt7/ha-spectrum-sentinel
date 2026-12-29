# Wi-Fi and Bluetooth continuity

OBS-1 development record for 17 December 2026. Compare
[803e3db to 11292b6](https://github.com/strmt7/ha-spectrum-sentinel/compare/803e3db...11292b6).
The observation maintainer can reproduce this with the [repository checks](../AGENTS.md).
The fixtures use synthetic local records and an in-memory relay.

## Wi-Fi count expiry

The Wi-Fi cache observations sensor counts observations across the local
cache and all current relays. A local reading expires 40 seconds after its
request. A relay has up to 45 seconds from measurement, including time
spent in transit. A source with no channel counts contributes nothing.
When the last count expires, Home Assistant shows **unavailable**. An
expired cache cannot establish that the area is empty.

The entity schedules one callback for the earliest contributing expiry.
A new report can move that deadline even if its count stays the same.
The callback checks the clock again, so an [early timer](https://docs.python.org/3/library/asyncio-eventloop.html#asyncio.loop.call_later)
cannot remove a fresh reading. If Core is busy, the callback recalculates
all contributions when the event loop resumes. It writes only a changed
count or availability. It never requests another scan or advances history.
The timer follows the [entity lifecycle](https://contributors.home-assistant.io/core/entities/lifecycle/)
and is cancelled on removal.

In `tests/ha_smoke.py`, three local observations expire before two relayed
observations. With routine broadcasts paused, the sensor goes from five
to two to unavailable. The test checks timer replacement, reuse and unload.
`tests/test_wifi_clock.py` checks multiple relays, a refresh with unchanged
count, a noncontributing source, deadline equality and suspend.

## Activity check times

The chart pins a check by its Unix timestamp. The
[wall clock](https://docs.python.org/3/library/time.html#time.time)
can go backward. If a snapshot predates the last check, all four views
withhold the activity window. Reading a snapshot leaves the cache intact.
If the next check repeats or precedes the previous timestamp, it starts
a new in-memory window with a fresh set of Wi-Fi contributors. This
doesn't affect Recorder history or the monotonic expiry of radio reports.

- `tests/test_snapshot_views.py` projects a snapshot one second before
  the last of 120 checks and then at the exact time of the last check.
- `check_iw_identity` in `tests/ha_smoke.py` runs the real collector with
  a fixture clock. A repeated time starts a window of one check, a later
  time extends it to two, and a backward step starts another. Expired
  local and relayed counts stay absent.
- `tests/panel.test.mjs` checks a reused selection, two times in one
  second, a repeated local hour and a profile change. An offset change
  alone preserves the selection. The chart and snapshot clocks use
  the same date and offset rules. An update time gives no guarantee
  about when a device took a measurement.

## What changed

The first Wi-Fi check used to wait for an executor job to import
Bluetooth, even if Home Assistant had already loaded it. The integration
now checks whether Core has set up Bluetooth before looking in the
[Python module cache](https://contributors.home-assistant.io/core/internals/blocking-operations/#import_module).
Core [loads the component](https://github.com/home-assistant/core/blob/2026.12.4/homeassistant/setup.py#L478)
before [marking it ready for entry setup](https://github.com/home-assistant/core/blob/2026.12.4/homeassistant/setup.py#L602).
A module can appear in the cache while its import is still running.
Its presence alone does not establish readiness.

The [startup fixture](../tests/ha_lifecycle.py) delays that executor
job and checks the Wi-Fi trend and Bluetooth entity together. If the
API disappears, the advertiser count becomes unavailable. If Core
removes the component, the next check clears its history. A replacement
can report on the following tick, even during a pending Wi-Fi read.
Turning observation off skips the lookup entirely.

The Core harness held one Wi-Fi read open. Before the fix only the first of
two ticks read Bluetooth. Now each of four ticks reads the selected cache
once while one Wi-Fi read remains pending. A fifth tick sees the component
removed and a sixth reads its replacement. Later ticks publish Bluetooth
without starting more Wi-Fi work. Completion cannot append a duplicate
trend point. The local Wi-Fi age starts at request time and expires at 40 s.
The existing mesh, link, inventory and receiver tasks stay independent.

The manager test registers two synthetic proxies seeing the same advertiser,
removes the selected proxy, then supplies a new reading through the survivor.
Only one selected reading contributes. Missing RSSI leaves a gap. A partial
scanner roster is visible separately from the aggregate. No scanner clears
the history. Tests cover a 20 s interval, a longer gap, exactly 40 s of
staleness and clock drift at and beyond 2 s. A selected record is neither
a packet count nor evidence that a specific path heard every advertisement.
Snapshots are checked for synthetic address, name and scanner leaks.

A scanner in the same room as a beacon may receive a stronger signal
than a scanner upstairs. To avoid drawing a jump between those readings, the median and
strongest signal lines break when the set of scanners supplying new signal
values changes. Both points remain selectable. The one-minute address
count still uses the full set of recent discoveries.

The comparison uses the [Home Assistant Bluetooth cache and current scanner
list](https://contributors.home-assistant.io/core/integrations/bluetooth/)
in the existing pass. Only the previous interval's set of private scanner
keys is needed. A reused display number cannot hide a new source. If
Home Assistant cannot list all scanners, the selected record's source
can still distinguish two intervals. It cannot establish that a scanner
is registered. Source status still shows the missing or partial list.

A missing or unreadable source leaves the signal and address count intact.
A complete list takes precedence over unmatched records. Unknown sources
share one entry. With a complete list, the set can include all 128
registered sources and one unknown. The 16 detailed scanner rows can
rotate without changing that comparison. With an incomplete or unavailable
list, more than 16 distinct entries make the whole set unknown. No arbitrary
prefix represents the set. A change between two unknown sets can go unseen.
Gaining or losing attribution can also break the line. An empty interval
resets the comparison.

History exposes the optional `scanner_changed` flag and an optional
`contributing_scanners` count. The latter requires a complete list and a
registered source for every new usable signal in the interval. History
contains no scanner identifiers or comparison keys.

| Wi-Fi evidence | Continuity rule |
| --- | --- |
| Access-point cache | Each observer reports its own cached counts. The total counts reports and can include the same AP more than once. |
| Operating-channel survey | Keep `survey` for one in-use channel. Several can supply [noise](#noise-by-channel), [busy time](#busy-time-by-channel) and [airtime](#airtime-by-channel) separately. A denied AP dump can still leave usable survey data. Noise in dBm stands alone. Busy percentage requires consecutive valid counter pairs less than 40 s apart. |
| Interface identity | Compare the existing iw listing's name, ifindex and wdev, or the native index and wdev. Never export the comparison key. Missing identity suppresses busy time. |
| Managed station | Keep one shared 3.5 s budget. Duplicate managed identities stop before a peer query. The optional interval_reason explains missing comparisons without exporting peer or association data. |
| PHY and administrative flags | Independent inventory snapshots. Removal must drop old frequencies and counts. |

Before the change both backends selected the first of two operating
channels. A reused interface name could give a false 0% busy result.
The shared matrix now exercises denied cache access, genuine zero, reset,
retune, impossible totals, stale intervals, disappearance and recovery
through both readers and RemoteWifiFeed. Association and multi-link cases
belong to the native station reader. The iw cache path does not query stations.
A [relay can now opt into the native station reader](local-wifi-links.md#linux-relays).
[Resume handling](local-wifi-links.md#timing-and-resume) breaks continuity
for both station and survey comparisons.
Changes between polls can go undetected. A channel survey cannot establish
wideband RF power or trigger an alarm.

## Verification at 11292b6

[Native verification](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/50165521898)
passed on Linux amd64 and arm64 with 290 Python passes, one non-Linux
guard skipped and 81 DOM passes each. Both ran the isolated Core 2026.12.2
smoke, workload and Marketplace installer checks. Windows passed the guard
with 282 Python passes overall, nine Linux-only skips and 81 DOM passes.
The [first native run](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/50165347070)
caught a missing sysfs newline in the new fixture. The parser remained strict.
[Marketplace validation](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/50165521875)
passed ten checks with zero invalid integrations.

The local and downloaded implementation ZIP SHA-256 was
`6031828c98a8f029204991eea7b5ee5d116580ac4c16aba7e9238581da42e06e`.
Use the [archive procedure](release-readiness.md) at the literal
`11292b6b797d236da35db7aa08355362ca8e59e6` commit.
The documentation commit has different bytes. Seven hosted PNGs matched
the prior captures. The [updated Wi-Fi screen](evidence/obs-1/wifi-desktop.png)
shows the operating channel alongside the cache and Bluetooth history.
The screenshot is synthetic. No live home or radio was exercised.

## Cost and limits

Three local pairs used the [QA workload](evidence/qa-1/README.md) in the
pinned Core image, one CPU and 768 MiB. Each pass used 2,048 selected
records and retained 120 rows, 8,401 compact bytes and 393 compressed bytes.
Times exclude setup and the initial pass. RSS covers the whole process.

| Order | Baseline p95 ms | Updated p95 ms | Baseline peak KiB | Updated peak KiB |
| --- | ---: | ---: | ---: | ---: |
| Baseline first | 0.7919 | 0.7922 | 25276 | 25044 |
| Updated first | 0.7691 | 0.7584 | 25176 | 25276 |
| Baseline first | 0.7763 | 0.7511 | 25176 | 25320 |

No pair crossed the 20% investigation threshold. These measure the cache
operation alone. They establish no speedup or hardware compatibility.
No scan, connection, scanner subscription, external request or model
inference was added. Existing observer options disable the respective local
reads. Unload retires the runtime and clears Bluetooth. To roll back the
display, omit interval explanations and retain the invalid-interval guards.
No migration is required.

## Relative Wi-Fi signal

On 18 December 2026, paired fixtures exposed missing access-point reports
when Linux supplied relative strength. With one dBm report and two valid
relative reports on channel 1, the native reader previously counted one.
Both readers now count three. The dBm median remains −53 dBm. The two
relative readings of 0 and 100 have a median of 50 on that adapter's scale.
Do not compare this scale across adapters or interpret it as a probability,
airtime, calibrated power or a wideband spectrum.

The [Linux hardware contract](https://docs.kernel.org/driver-api/80211/mac80211.html)
distinguishes device-dependent values from dBm. The
[cfg80211 contract](https://docs.kernel.org/driver-api/80211/cfg80211.html)
defines the increasing 0 through 100 scale. The
[nl80211 overview](https://wireless.docs.kernel.org/en/latest/en/developers/documentation/nl80211.html)
identifies the userspace interface. See the [page capture ledger](evidence/competitive-review/wifi-units.json)
and [research method and attribution](evidence/competitive-review/README.md#scope-and-reproducibility).

Verified against the Linux [UAPI enum](https://github.com/torvalds/linux/blob/93204efc930bd7e1d6c4ac323e77b7d1bd856023/include/uapi/linux/nl80211.h#L5716)
and [kernel producer](https://github.com/torvalds/linux/blob/93204efc930bd7e1d6c4ac323e77b7d1bd856023/net/wireless/nl80211.c)
via GitHub's file API. Attribute 8 carries an unsigned byte. Attribute 7
carries hundredths of a dBm. The [iw-ct formatter](https://github.com/greearb/iw-ct/blob/a32e82ee975a09e210fe1d7ba50a426b0b2ec5d7/scan.c)
shows the text form `signal: 72/100`. Other text formats remain unqualified.

Run the [standard checks](../AGENTS.md). The relative-unit case in
`tests/test_nl80211.py` exercises both parsers, malformed data, expiry
and relay validation. The Core harness sends a relative-only channel
through authenticated ingest and checks the WebSocket reply. The dashboard
tests cover zero, mixed units, navigation and stale removal. The hosted
Wi-Fi fixture checks labels in the rendered table. No additional device
queries, scans, identifiers or changes to RF alarms are required.

## Linux frequency offsets

The [kernel channel definition](https://docs.kernel.org/driver-api/80211/cfg80211.html)
represents a center as MHz plus an integer kHz offset. Linux emits the
offset in [BSS attribute 20](https://github.com/torvalds/linux/blob/93204efc930bd7e1d6c4ac323e77b7d1bd856023/net/wireless/nl80211.c#L12974)
and, for nonzero survey offsets, [survey attribute 12](https://github.com/torvalds/linux/blob/93204efc930bd7e1d6c4ac323e77b7d1bd856023/net/wireless/nl80211.c#L13150).
Changing either field resets the busy-time baseline. A fractional center
is shown by frequency without guessing a standard channel number.

The [iw manual](https://wireless.docs.kernel.org/en/latest/en/users/documentation/iw.html)
points to the [release directory](https://www.kernel.org/pub/software/network/iw/).
On 18 December 2026 we checked [iw 6.17](https://www.kernel.org/pub/software/network/iw/iw-6.17.tar.xz)
(SHA-256 `7d182e498289ab39b257da6780d562e415377107f50358ee5b55b8cfe40b1e33`).
See the [page receipts](evidence/competitive-review/wifi-centers.json)
and [research method and attribution](evidence/competitive-review/README.md#scope-and-reproducibility).

- In `scan.c` lines 2691–2695 the suffix is the raw offset. Thus the
  text `2412.0` means 2412 MHz and `2412.5` means 2412.005 MHz.
  This interpretation applies only to that tool's unlabelled cache field.
  JSON relays use decimal MHz directly.
- At line 2714, signed quotient and remainder can yield `-53.-05` for
  −5305 mBm. Both that form and conventional −53.05 dBm are supported.
- In `survey.c` line 45 the output only gives whole MHz. A matching
  fractional center in the fresh cache suppresses the ambiguous survey and
  clears its baseline. This includes entries without a usable signal and
  centers beyond the 256 displayed channel groups. An entry needs one
  frequency and one age in milliseconds. Boot time is a separate field.
  Only the affected interface loses its survey, including any group of
  in-use channels. If the cache lacks that evidence, the text reader
  cannot detect a hidden offset. Native nl80211 preserves reported offsets.

For a relay declaring `iw`, use whole MHz in both single and grouped
surveys. If a cached fractional center could match, omit the survey and
send `survey_issue: imprecise_frequency`. Home Assistant rejects a report
that includes the conflicting survey. The text format also omits local
BSS receive time, so leave that field out. A reported extension busy
time of zero is valid.

The earlier decoder discarded the dotted text form and merged native
centers within a single MHz. Run the [standard checks](../AGENTS.md).
The fixtures in `tests/test_observations.py` check 5,000 center round trips
and 12,701 signed signal values. `tests/test_nl80211.py` covers malformed
attributes, distinct channels, interval resets and relay validation.
The Core and browser fixtures preserve 915.005 MHz. These are synthetic
cases. No physical driver, frequency assignment or regulatory domain was
qualified.

## Noise by channel

One Wi-Fi interface can return several survey records marked in use.
[mt76](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/drivers/net/wireless/mediatek/mt76/mac80211.c#L1228-L1285)
walks the radios sharing its hardware and checks each radio’s main channel.
[ath12k](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/drivers/net/wireless/ath/ath12k/mac.c#L13885-L13940)
checks the receive channel of the radio it resolves for each band entry.
Linux sends [the in-use flag and noise separately](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/net/wireless/nl80211.c#L13185-L13202).
For example, [rtw89](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/drivers/net/wireless/realtek/rtw89/mac80211.c#L2021-L2051)
can return a default noise value without the flag. Keep unmarked entries
out of the current readings. These are source examples. Hardware behavior
still depends on the driver and firmware installed.

**By channel** opens the full list from Measurements. Overview previews
up to three frequencies per interface. Each line in the [detail list](https://design-system.service.gov.uk/components/summary-list/)
pairs the exact frequency with its own noise floor. A missing value stays
visible as **No reading**. Two entries don’t establish how many radios,
networks or links are active. Noise alone cannot tell you the channel load.

An interface with several in-use channels can send this fragment.

```json
{
  "survey": [],
  "noise_by_channel": [
    {"frequency_mhz": 2412, "noise_dbm": -91},
    {"frequency_mhz": 5180, "noise_dbm": null},
    {"frequency_mhz": 5955, "noise_dbm": -97}
  ]
}
```

- Send 2–16 distinct centers between 100 and 100000 MHz inclusive, with
  at least one valid level from −127 to 0 dBm. The limit bounds one
  snapshot. Reject duplicates and oversized sets without choosing a subset.
- Use `nl80211` for kHz precision. The `iw` fallback supplies whole MHz.
  Discard an ambiguous group if the cache reveals a hidden offset.
- Omit `survey_issue` and leave `survey` empty or absent. Older readers
  can ignore the extra field. The next single-channel report starts a
  new counter baseline. Whole-radio timing stays independent.

The reader reuses the bounded survey dump and requests no scan. Missing
or stale readings cannot start an RF alarm.

## Busy time by channel

A driver can supply both counters for each frequency.
For example, [mt76](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/drivers/net/wireless/mediatek/mt76/mac80211.c#L1261-L1285)
converts the active and busy counters to milliseconds. The same
[Linux fields](https://docs.kernel.org/driver-api/80211/cfg80211.html#c.survey_info)
work across drivers. The reader never infers a radio or link ID.

Both readers compare consecutive surveys less than 40 seconds apart.
They match the interface identity and the complete set of 2–16 in-use
frequencies before comparing individual counters. Order can change.
A new set starts a new baseline, even on a frequency that stayed in use.
If one counter resets, other channels can still have a valid interval.
Timing on just one channel still uses the original `survey` format.

A relay can add this field to the interface above or send it on its own.

```json
{
  "busy_by_channel": [
    {"frequency_mhz": 2412, "active_ms": 2500, "busy_ms": 0},
    {"frequency_mhz": 5180, "busy_issue": "baseline"},
    {"frequency_mhz": 5955, "active_ms": 500, "busy_ms": 350}
  ]
}
```

The example shows 0% on 2412 MHz and 70% on 5955 MHz. The adapter needs
another reading on 5180 MHz. Each [meter](https://www.w3.org/WAI/ARIA/apg/patterns/meter/)
names its frequency and gives the percentage and both durations. A
status alone gets no meter. Open **By channel** to see every frequency.

- Apply the same frequency, precision and conflict rules as for noise.
  If both lists are present, their sets of frequencies must match exactly.
- Send only the two integer differences described below or one
  `busy_issue` per frequency. Leave out percentages and cumulative counts.
- Use `no_reading` when the driver supplies no usable counter pair.
  Omit the list if that applies to every frequency. Other statuses are
  `baseline`, `unknown_identity`, `gap`, `channel_changed`,
  `counters_decreased`, `no_active_time` and `invalid_interval`.

## Wi-Fi busy time

The [kernel survey API](https://docs.kernel.org/driver-api/80211/cfg80211.html#c.survey_info)
separates time on channel, primary-channel busy time and extension-channel
busy time. Driver support for each field varies. We use primary busy time
divided by active time over two comparable checks. The denominator is time
on the channel, which can differ from elapsed wall time. This ratio alone
cannot identify a transmitter or recommend a channel. Linux wireless
[automatic channel selection](https://wireless.docs.kernel.org/en/latest/en/users/documentation/acs.html)
uses additional inputs such as transmit time and noise.

Both Linux readers keep the cumulative counters private and subtract
before converting to a percentage. A valid survey includes the integer
differences `busy_ms` and `active_ms` with
`0 <= busy_ms <= active_ms < 2**32` and positive active time. The 32-bit
limit is a wire-format bound on a short interval. The native cumulative
counters remain 64-bit. This keeps the numerator exact in JavaScript.
Invalid local intervals omit both durations and leave the rate unknown.
Noise is independent. A relay supplying just one duration, invalid
durations or a contradictory percentage fails validation before replacing
its last accepted report. Send both durations without a percentage to let
the receiver calculate it. Older receivers need the percentage field.

The previous one-decimal calculation reported 0% for 1 busy millisecond
in 10,000 and 100% for 9,999. Both cases now retain the duration pair.
The sidebar rounds only the label to three decimal places and shows
`<0.001%` or `>99.999%` for smaller differences from the endpoints.
The [native meter](https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Elements/meter)
uses the unrounded value from 0 to 100. Its
[accessible value text](https://developer.mozilla.org/en-US/docs/Web/Accessibility/ARIA/Reference/Roles/meter_role)
includes the durations when present.

The synthetic observation tests compare both backends and relay output.
The Core harness posts a pair without a rate and verifies 0.01% through
the administrator snapshot. The hosted phone fixture follows the busy
time shortcut at 320 CSS pixels and 125% root text. These checks do not
establish hardware accuracy or screen reader behavior.

[Research receipts](evidence/wifi-busy/receipts.json) identify the
robots-checked HTTP extractions and local record digests.
This product includes software developed by UncleCode (https://x.com/unclecode)
as part of the Crawl4AI project (https://github.com/unclecode/crawl4ai).

## Collector clocks and slot reuse

A home server can correct its wall clock while relays keep sending data.
At admission we subtract the original sample age from the allowed
lifetime. A slightly fast producer cannot extend it. After admission the
deadline uses [elapsed time](https://docs.python.org/3/library/time.html#time.monotonic)
so a clock correction cannot extend a displayed sample. As
[PEP 418](https://peps.python.org/pep-0418/) explains, behavior across
system suspend depends on the platform.

| Feed | Expires at | Ordering and eviction timestamp |
| --- | --- | --- |
| Relayed Wi-Fi | 45 seconds | Report measurement |
| Radio telemetry | 45 seconds for display | Report measurement |
| Measured sweep | 120 seconds from oldest segment | Newest segment |
| Power | 35 seconds by default, shorter for declared cadence | Frame measurement |

A reading at its deadline is already stale. A slot can be reused only
when stale and outside the permitted wall-time window, including the
longest accepted power cadence. Radio incident context has its own
[review window](incident-review.md).

Previously, after slot reuse, a wall clock correction could make an
old Wi-Fi report, sweep or power frame admissible again. All four feeds
now use the same bounded timestamp rule. Each has an independent history
of up to eight retired aliases and their last measurement times. It keeps
no retired samples. When [the oldest entry](https://docs.python.org/3/library/collections.html#collections.OrderedDict.popitem)
leaves that history, its timestamp raises a shared lower bound for
untracked sources in that feed. After a clock step this conservative
rule can delay admission until timestamps advance. Active sources and
reserved power receivers keep their own ordering. Returning power sources
start learning again. Sequence gaps apply only within a retained session.

History ends on reload. It cannot recognize a sender that relabels old
data with a new time or source. Maintain stable aliases and discard old
samples at the relay. The checks in `tests/test_feed_rotation.py` cover
repeated slot turnover, rollback, exact deadlines and reserved capacity.
The isolated Core harness checks both Wi-Fi and survey deadlines during
a simulated wall clock correction. No running home or receiver is needed.

[Research receipts](evidence/collector-clocks/receipts.json) identify the
robots-checked HTTP extractions and local record digests.
This product includes software developed by UncleCode (https://x.com/unclecode)
as part of the Crawl4AI project (https://github.com/unclecode/crawl4ai).

## Adapter airtime

**Sources → Wi-Fi channels** shows receive and transmit
time when reported by the selected adapter. Each bar uses the same
driver-reported active time on the operating channel. An interval can
include 0 ms of reception. An absent direction has no bar. When there
are no channel counts or busy measurement, the overview can preview
these durations and link to the reporting observer.

The [Linux survey API](https://docs.kernel.org/driver-api/80211/cfg80211.html#c.survey_info)
defines separate counters for time receiving, transmitting and sensing
a busy primary channel. Their presence depends on the driver. Do not sum
these values or infer interference, throughput or a new channel choice.
[Linux wireless channel selection](https://wireless.docs.kernel.org/en/latest/en/users/documentation/acs.html)
uses a different calculation. The integration requests no new operation.

We checked the [iw 6.17 source archive](https://www.kernel.org/pub/software/network/iw/iw-6.17.tar.xz)
with SHA-256 `7d182e498289ab39b257da6780d562e415377107f50358ee5b55b8cfe40b1e33`.
Its `survey.c` prints channel receive and transmit times in milliseconds.
The bundled `nl80211.h` assigns attributes 7 and 8 to RX and TX. The
readers use these counters from the existing survey response. The
[additional channel times](#additional-channel-times) stay separate.

Both paths compare consecutive checks of the same interface and channel
less than 40 seconds apart. Each direction requires two usable unsigned
64-bit totals. A missing counter, decrease or delta above active time
suppresses that direction. A change of channel, interface identity or an
invalid active interval breaks the comparison for both directions.
Hidden resets between checks cannot always be detected.

The optional relay field `airtime_ms` holds positive integer `active`
below 2^32 and at least one of `rx` and `tx`. Each must be an integer
from 0 through `active`. Additional keys are rejected. When a busy-time
pair is present, `active` must equal `active_ms`. Keeping this group
separate preserves percentage-only relays and lets older readers ignore
the new field. Missing busy time stays unknown.

The synthetic Netlink and iw fixtures compare both directions across a
reset, absent fields, zero and impossible deltas. The Core harness verifies
the relay snapshot, and the hosted phone fixture checks the overview and
source chart at 320 CSS pixels and 125% root text. These checks do not
qualify physical radios or the accuracy of firmware counters.

[Research receipts](evidence/wifi-airtime/receipts.json) identify the
robots-checked HTTP extractions and local record digests.
This product includes software developed by UncleCode (https://x.com/unclecode)
as part of the Crawl4AI project (https://github.com/unclecode/crawl4ai).

## Airtime by channel

Open **Sources → Wi-Fi channels**. Under **Airtime by channel**,
choose a frequency to see the activities the driver timed. The first
view uses the lowest frequency with an interval. Choosing a frequency
also selects its adapter, even if it was the only one listed. A missing
reading clears the bars. If that frequency drops out of the list, you
can choose another one or wait for it to return. The panel keeps the
[selection and keyboard focus](https://www.w3.org/WAI/WCAG22/Understanding/on-input.html)
when the adapters or frequencies change order. If a partial list leaves
out the adapter, the bars disappear until the same adapter returns.
A complete list without that adapter, a stale report, a replacement
adapter or a change of viewer resets the frequency.

If only one other channel still reports airtime, select it under
**Frequency** to see its readings. The chart then shows the frequency
next to the active time. You can also follow **View airtime at …**
from Overview. If the frequency changes while you press that shortcut,
[release it](https://www.w3.org/WAI/WCAG22/Understanding/pointer-cancellation.html)
and select the new reading.

[Linux sends each timer separately](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/net/wireless/nl80211.c#L13203-L13229).
For example, [mt76](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/drivers/net/wireless/mediatek/mt76/mac80211.c#L1266-L1285)
can supply receive, transmit and local network receive time. Support
depends on the fields the driver marks as present. The native reader
can also report extension channel and scan time. The reviewed `iw`
versions expose receive, transmit and extension channel time.

A relay can send this interface fragment.

```json
{
  "survey": [],
  "airtime_by_channel": [
    {"frequency_mhz": 2412, "airtime_ms": {"active": 500, "rx": 0, "tx": 125}},
    {"frequency_mhz": 5180},
    {"frequency_mhz": 5955, "channel_times_ms": {"active": 200, "ext_busy": 30},
     "channel_scan_ms": {"active": 200, "scan": 5}}
  ]
}
```

Here, 2412 MHz has 0 ms of reception. The adapter has no comparable
timers for 5180 MHz. On 5955 MHz the driver spent 5 ms scanning
during 200 ms on channel. The integration requested no scan.

- Use the [same set of frequencies and comparison rules](#busy-time-by-channel)
  as for busy time. Send at least one valid interval in the list.
  A frequency alone marks an unavailable comparison.
- Use the existing millisecond fields for each frequency. All timers
  there must share the same active duration, including any busy interval.
  A reset in one counter leaves other valid comparisons intact.
- Keep whole-radio times separate. Never add bars together or infer a
  percentage of busy time from other activities.

## Additional channel times

**Local network receive** counts milliseconds spent receiving frames for
the local Wi-Fi network (the basic service set, or BSS). **Extension
channel busy** counts milliseconds the driver sensed a busy extension
channel. These bars can overlap with receive, transmit or primary busy
time. Do not add them. Neither establishes packet counts, the source of
interference or received power. The integration does not identify a
network, infer an extension frequency or start a scan.

Home Assistant reads these fields locally when Wi-Fi observation is enabled
and the runtime can access them. No separate program needs to upload data.
The isolated Core test follows two synthetic local reads through the admin
WebSocket, then replaces and removes the interface. Opening the panel
causes no extra read. Hardware visible only outside the runtime may remain
unavailable.

Both bars use the existing operating-channel survey and comparison rules.
A driver must mark the channel in use. A second reading must match the
interface and center frequency within 40 seconds. A missing, reset or
implausible counter cannot produce a delta. Zero is valid. Losing one
counter does not invalidate another usable counter. An extension-only
reading leaves the primary busy percentage unknown.

The optional survey object `channel_times_ms` has an integer `active`
from 1 through 4,294,967,295 and at least one of `bss_rx` and `ext_busy`.
Each integer duration must be between zero and `active` inclusive. Any
other keys are invalid. The active duration must match `airtime_ms.active`
and `active_ms` when present. Keeping this group separate lets earlier
relays retain their existing field sets.

[Linux 6.1](https://docs.kernel.org/6.1/driver-api/80211/cfg80211.html#c.survey_info)
and [Linux 7.3](https://docs.kernel.org/7.3/driver-api/80211/cfg80211.html#c.survey_info)
document independent flags. In five source releases the nl80211 encoder
writes extension busy time as attribute 6 and local BSS receive time as
attribute 11. Both are unsigned 64-bit millisecond counts. In Linux 7.3.9,
`drivers/net/wireless/mediatek/mt76/mac80211.c` illustrates optional
local BSS time, and `ralink/rt2x00/rt2800lib.c` under the same wireless
tree illustrates extension busy time. The [iw source archives](https://www.kernel.org/pub/software/network/iw/)
for 6.7, 6.9 and 6.17 print extension busy time in `survey.c`. They omit
local BSS time. The text reader does not estimate it from total receive
time. See the [source checks](evidence/wifi-airtime/channel-times.json).
Source and synthetic tests cannot establish the accuracy of firmware
counters on a physical radio.

## Wi-Fi operating channels

In **Sources → Wi-Fi channels**, select an interface to see its
control frequency and channel width when the driver supplies them.
For example, a control frequency of 5180 MHz can belong to a wider channel
centered at 5210 MHz. A width of 80 + 80 MHz means two separate segments.
These settings do not measure how busy the channel is. The saved results
and operating-channel survey are separate reads and can differ.

For widths from 40 to 320 MHz, the panel shows the channel's frequency
range when the driver supplies its center. For 80 + 80 MHz, it lists the
block containing the control frequency first. For example, with control
at 5745 MHz and centers at 5775 and 5210 MHz, the two ranges are
5735–5815 MHz and 5170–5250 MHz. The gap belongs to neither block.

The optional interface list `channel_centers` uses the same link IDs as
`operating_channels`. Each entry has a `centers_mhz` array with one integer
for 40, 80, 160 or 320 MHz, or two for 80 + 80 MHz. Linux [reports both
centers](https://github.com/torvalds/linux/blob/v6.17/include/uapi/linux/nl80211.h#L1651-L1655).
The parser checks [control placement](https://github.com/torvalds/linux/blob/v6.17/net/wireless/chan.c#L389-L453)
and rejects touching or overlapping blocks. A link with a `puncturing`
entry already carries its center and must omit the `channel_centers` entry.
Both lists are optional so older reports keep their original detail.

When a radio disables part of a wide channel, the striped blocks show
which 20 MHz segments it skips, from low to high frequency. The text
below gives the same ranges. The width still describes the full channel.
If the radio doesn't report a usable pattern, the panel leaves out the
diagram. You can't tell from this setting why a segment was disabled.

The optional interface list `puncturing` pairs each `center_mhz` and
`bitmap` with an operating channel by `link` (omit it for a single
interface). For example, 5180 MHz on an 80 MHz channel centered at 5210
with bitmap 8 skips 5230–5250 MHz. Linux [numbers bits from the lowest
frequency](https://github.com/torvalds/linux/blob/v6.17/include/uapi/linux/nl80211.h#L2838-L2841).
The parser checks [80, 160 and 320 MHz patterns](https://github.com/torvalds/linux/blob/v6.17/net/wireless/chan.c#L108-L166)
and requires an enabled control segment. Invalid local patterns leave
the other readings intact. Invalid relay uploads are rejected as a unit.

Linux [reports the control frequency and kHz offset](https://github.com/torvalds/linux/blob/v6.17/net/wireless/nl80211.c#L4023-L4056)
in attributes 38 and 290. Attribute 159 selects the [width](https://github.com/torvalds/linux/blob/v6.17/include/uapi/linux/nl80211.h#L5162-L5177).
The [driver's channel definition](https://docs.kernel.org/6.17/driver-api/80211/cfg80211.html#c.ieee80211_channel)
distinguishes the MHz and kHz fields. The fallback reads the MHz value in
parentheses from `iw dev`. The [iw 6.17 printer](https://www.kernel.org/pub/software/network/iw/iw-6.17.tar.xz)
omits fractional offsets and can print an unknown width. The panel marks
whole-MHz precision and omits unavailable widths. Neither path substitutes
a center frequency, a survey result or a scan entry.

The optional interface field `operating_channels` accepts one to 15
records. Each carries `frequency_mhz` at 100–100000 MHz, to the nearest
kHz for native readings and whole MHz for iw. Optional `width_mhz` is
1, 2, 4, 5, 8, 10, 16, 20, 40, 80, 160, 320 or the string `"80+80"`.
A single interface record has no link ID. Multi-link records use unique
`link` numbers 0–14. Transmit and channel lists use the same scope but
can cover different links. The panel joins them by number and clears
both when the source expires. Older reports without these fields still work.

### Sub-1 GHz Wi-Fi

A radio can use a 4 MHz channel centered at 915.5 MHz while its control
frequency is 914 MHz. The panel shows the full 913.5–917.5 MHz range.
When the driver identifies a 2 MHz primary channel within that range,
the panel lists its width separately. These are nominal settings. They
don't measure how much of the channel a transmission occupies.

[Linux 6.17](https://github.com/torvalds/linux/blob/v6.17/net/wireless/nl80211.c#L4023-L4056)
reports the control offset but can omit the operating center offset.
The [newer encoder](https://github.com/torvalds/linux/blob/64d0b2eb8742862beb59c400a33fafcf924f1165/net/wireless/nl80211.c#L4748-L4787)
reports a nonzero center offset (291) and the [2 MHz primary flag](https://github.com/torvalds/linux/blob/64d0b2eb8742862beb59c400a33fafcf924f1165/include/uapi/linux/nl80211.h#L3103-L3105)
(345). Without either field the integration leaves out the S1G range.
It also leaves it out for whole-MHz `iw` listings.

The optional native `s1g_channels` list pairs each integer `center_khz`
with an operating channel by link ID, or omits `link` for an interface
reading. Each entry needs a width of 1, 2, 4, 8 or 16 MHz and a control
frequency at the center of a 1 MHz segment inside the range. The optional
`primary_2mhz` flag can only be true and requires at least 2 MHz of
operating width. Each link can have only one layout across
`s1g_channels`, `channel_centers` and `puncturing`.

## Wi-Fi transmit queues

In **Sources → Wi-Fi channels**, select an interface. When the
driver supplies queue statistics, **At last check** shows how many
packets or bytes were waiting to leave the queue. **Between checks**
shows changes over the displayed interval. A queue can be empty now
even if it dropped packets earlier.

A packet leaving the queue may still fail to reach the receiver.
Open **More queue counters** for overflow drops, congestion marks and
flow statistics when available. Overflow drops and other drop counters
can overlap, so don't add them.
Congestion marks indicate that packets were marked to signal congestion.
Flow hash collisions happen when the queue assigns traffic flows to the
same bucket. They tell you nothing about signals colliding over the air.

The existing [Linux interface reply](https://github.com/torvalds/linux/blob/64d0b2eb8742862beb59c400a33fafcf924f1165/net/wireless/nl80211.c#L4882-L4891)
can include [these unsigned counters](https://github.com/torvalds/linux/blob/64d0b2eb8742862beb59c400a33fafcf924f1165/include/uapi/linux/nl80211.h#L4464-L4491).
The driver decides [whether an interface has a queue to report](https://github.com/torvalds/linux/blob/64d0b2eb8742862beb59c400a33fafcf924f1165/net/mac80211/cfg.c#L5656-L5722).
This view covers that queue only. It doesn't aggregate whole-adapter,
peer or individual traffic class statistics. No extra reads are needed.

The optional interface field `tx_queue` carries current `backlog_packets`
and `backlog_bytes` independently. Changes in `dequeued_packets`,
`dequeued_bytes`, `drops`, `overlimit`, `ecn_marks`, `flows` and
`collisions` require `elapsed_ms` from 1 through 39999. Only counters
present on both checks are compared. A missing wireless device ID,
a different adapter or interface, a gap or a decreasing counter prevents
comparison. A reset or full wrap between checks can still go undetected.
The raw cumulative counters stay on the collecting host. Relayed queue
reports require the native Linux reader. The local `iw` fallback also
reads the interface queue from the existing `iw dev` reply. It keeps
empty columns distinct from zero and skips duplicate, unfamiliar or
possibly truncated tables. Switching readers starts a new interval.
The [five-radio guest](evidence/device-compatibility/hwsim.md) exercises
both paths with the same Linux driver.
A missing queue report has no effect on channel readings or RF alarms.

### Adapter queue limits

In **Local Wi-Fi adapters**, open **Adapter transmit queues**. Choose an
adapter to see its figures across all interfaces. Don't add these values
to the interface counts. The two checks can run at different times.

The [Linux adapter report](https://github.com/torvalds/linux/blob/64d0b2eb8742862beb59c400a33fafcf924f1165/net/wireless/nl80211.c#L3752-L3772)
can supply [limits and scheduling settings](https://github.com/torvalds/linux/blob/64d0b2eb8742862beb59c400a33fafcf924f1165/include/uapi/linux/nl80211.h#L2770-L2779)
even when the driver omits queue statistics. The first limit reached
applies. The meter needs both a packet count and a positive limit at
least as large as that count. Otherwise the panel shows the available
numbers separately. Queued bytes can include [memory overhead](https://github.com/torvalds/linux/blob/64d0b2eb8742862beb59c400a33fafcf924f1165/net/mac80211/cfg.c#L5723-L5735),
so the panel doesn't estimate memory usage from them. Flow buckets
group traffic for scheduling. They don't count active connections.

The optional local admin field `wifi_hardware.tx_queues` groups readings
by `phy`. Each row includes any reported `backlog_packets`, `backlog_bytes`,
`packet_limit`, `memory_limit_bytes`, `quantum_bytes` (bytes per flow per
round) and `flow_buckets`. Conflicting values in split replies stay
unknown. Zero is preserved. These readings expire with the inventory and
never change the adapter settings or trigger a scan.

## Wi-Fi transmit power

Open **Sources → Wi-Fi channels** and choose a source. If the driver
reports transmit power, the panel shows its setting in dBm. Multi-link
devices can have different settings for each link. A zero is a reading.
A missing value leaves the setting out. The driver setting cannot tell
you the radiated power, the received signal, a frequency's regulatory
limit or the cause of a power rise. It never feeds alerts or counts.

If the driver lists a link but gives neither its channel nor its transmit
power, the panel shows “No settings reported” below the link number.
The link appeared in the driver’s list. That doesn’t tell you
whether that link is carrying traffic.

The optional interface field `reported_links` lists one to 15 unique
integers from 0 to 14. It follows the [driver's link list](https://docs.kernel.org/6.17/driver-api/80211/cfg80211.html#c.wireless_dev)
and keeps no link addresses. When present, it must include every link
in `operating_channels` and `tx_levels`. Older reports without the list
still show their settings. The panel never fills gaps in link numbering.

The existing GET_INTERFACE dump carries [signed mBm](https://github.com/torvalds/linux/blob/v6.17/include/uapi/linux/nl80211.h#L1981-L1983).
Linux emits [one interface value](https://github.com/torvalds/linux/blob/v6.17/net/wireless/nl80211.c#L4104-L4112)
or [separate link values](https://github.com/torvalds/linux/blob/v6.17/net/wireless/nl80211.c#L4150-L4190)
when the [driver](https://docs.kernel.org/6.17/driver-api/80211/cfg80211.html)
supplies them. The reader uses attributes 98, 312 and 313. It keeps
[link numbers 0 through 14](https://github.com/torvalds/linux/blob/v6.17/include/linux/ieee80211.h#L5091)
and discards addresses. The fallback reads `txpower` from the existing
`iw dev` listing. The [iw 6.17 archive](https://www.kernel.org/pub/software/network/iw/iw-6.17.tar.xz)
prints signed hundredths separately in `interface.c`. Both paths skip
ambiguous identities. Neither issues a new request or changes a setting.

Each interface may include `"tx_levels": [{"mbm": 1800}]` or a list
such as `[{"link": 0, "mbm": 0}, {"link": 14, "mbm": 1775}]`.
Use one scope per list, unique link numbers and integer values between
−10000 and 10000 mBm inclusive. This is a validation bound. Divide by
100 for display. Relays must name their backend (`iw` or `nl80211`).
The levels expire with the interface report, independently of whether
the driver provided a saved access point list or a channel survey.

## Operating-channel scan time

Linux defines `NL80211_SURVEY_INFO_TIME_SCAN` (attribute 9) for either
a channel or a whole radio. **Scan time** covers only the selected in-use
frequency under **Channel activity** or **Airtime by channel**. The native reader compares
unsigned 64-bit
millisecond counts under the same identity, frequency and freshness rules
as the other channel timers. It does not initiate a scan. A missing, reset
or implausible scan delta leaves independent receive and transmit times
intact. A scan duration of zero is a reading.

The optional native survey field `"channel_scan_ms": {"active": 10000,
"scan": 185}` uses channel active time as its denominator. Both values
are integers. Active time must be positive, below 2³² ms and match every
other channel interval. Scan time must be between zero and active time.
The separate field preserves the existing relay groups and lets older
readers ignore it. A frequency-free scan counter stays in
`radio_times_ms` and uses elapsed time between checks. Never combine
the two or infer a busy percentage from either.

The [Linux sources](evidence/wifi-airtime/device-selection.json) encode
both scopes in the same survey response. In Linux 7.3.9,
`drivers/net/wireless/quantenna/qtnfmac/cfg80211.c` marks the operating
channel and `commands.c` copies scan time only when the firmware supplies
it. This is a source example, not physical qualification. The three
[reviewed iw versions](evidence/wifi-airtime/channel-times.json) omit
scan time in `survey.c`. The text reader does not estimate it.

## iw interface labels

The fallback reads the interface name when [iw prints it in a scan result](https://android.googlesource.com/platform/external/iw/+/refs/tags/android-17.0.0_r2/scan.c).
If any result names another interface, the cache for that request is unavailable.
A valid survey can still supply noise and busy time. Conversely, a mismatched
[survey header](https://android.googlesource.com/platform/external/iw/+/refs/tags/android-17.0.0_r2/survey.c)
clears only that survey and its comparison point. The next valid report starts
a new interval. Neither path retries or exports the unexpected name.

The three-interface fixture in `tests/test_observations.py` previously counted
eight results where only four belonged to trustworthy dumps. It now checks
each adapter through recovery. Output without interface labels still works.
A matching name alone cannot prove continuity across device replacement.
The existing index and wireless device checks still govern counter comparisons.

Each survey header ends the previous record. A frequency-free record cannot
supply counters to the preceding channel. This is a defensive parser check.
The fallback does not request global statistics.

## Whole-radio timing

Core adds `NL80211_ATTR_SURVEY_RADIO_STATS` to the existing native
`GET_SURVEY` dump. Linux otherwise skips entries without a channel.
The [five kernel sources](evidence/wifi-airtime/device-selection.json)
each implement that filter and encode scan time in `nl80211_send_survey`.
See [cfg80211](https://docs.kernel.org/driver-api/80211/cfg80211.html),
[netlink](https://docs.kernel.org/netlink/specs/nl80211.html) and the
[read receipts](evidence/wifi-airtime/radio-receipts.json). The text
reader does not request radio statistics. No extra request or active scan runs.

One frequency-free record with matching interface index and no channel
markers can supply independent millisecond counters. Consecutive readings
need the same interface index and wireless device identity. A gap, replacement,
decreasing active counter or invalid elapsed interval breaks continuity.
Missing, decreasing or oversized individual counters drop out independently.

The optional native interface field `radio_times_ms` can contain
`{"elapsed":10000,"rx":4213,"tx":0,"scan":185}`. The relay accepts
`elapsed` (rounded monotonic milliseconds, 1–39999) and at least one of
`active`, `rx`, `tx` or `scan`, each an integer from zero through elapsed.
A missing channel reading can coexist with these times. Each bar uses the
elapsed interval. Times may overlap and shared radios can appear under
multiple interfaces. Do not sum them or infer channel occupancy, interference,
power or who initiated a scan.

Overview and Sources use the same [chart labels](https://service-manual.ons.gov.uk/data-visualisation/guidance/chart-text).
Durations of at least one second use [seconds](https://learn.microsoft.com/en-us/style-guide/a-z-word-list-term-collections/term-collections/date-time-terms)
with millisecond precision. For example, 4,213 ms appears as 4.213 s in
English. A positive scan duration means the driver recorded time spent
scanning during the interval. It says nothing about whether a scan is
running now.

## Wi-Fi reader selection

Core checks the [Python socket API](https://docs.python.org/3/library/socket.html)
before reading Wi-Fi data on Linux. With Generic Netlink and message
truncation support it uses [nl80211](https://wireless.docs.kernel.org/en/latest/en/developers/documentation/nl80211.html)
directly. The [kernel commands](https://docs.kernel.org/netlink/specs/nl80211.html)
for reading interfaces, cached results and surveys are separate from
triggering a scan. Installing `iw` cannot hide local BSS time or survey
frequency offsets from this reader. The dashboard may now show
`radio-<index>` in place of an operating system interface name.

Only a missing Python socket feature selects the bounded `iw` reader.
A timeout or access denial ends the affected read without a second
transport. A missing executable in that fallback leaves the cache
unavailable. The integration does not install software, elevate privileges
or change the container's device visibility. See the
[documentation receipts](evidence/wifi-airtime/transport-receipts.json).

## Interface replacement during a read

Linux can reuse a network interface index while Core is refreshing. The
native reader selects the wireless device by its complete 64-bit WDEV
when available for both the cached access points and channel survey.
It also uses this selector on both sides of an associated station read.
The targeted station request still uses the interface index and associated
peer. Returned identifiers must agree with the inventory when present.

The [five Linux source archives](evidence/wifi-airtime/device-selection.json)
show why sending both selectors can be misleading. In
`net/wireless/nl80211.c`, both dump handlers call
`nl80211_prepare_wdev_dump`. Its initial lookup calls
`__cfg80211_wdev_from_attrs`, which can accept an index match on the same
physical radio before checking the wireless device identifier. Survey
replies include the index and omit WDEV. Selecting by WDEV alone avoids
accepting that index match. This adds no queries or retries.

A missing WDEV leaves the index-only path available without cross-sample
survey deltas. Losing the device during a survey clears its counter
baseline. These reads cannot
guarantee an atomic snapshot or detect reuse of both identifiers.
`tests/test_nl80211.py` checks the wire bytes and simulates device loss.
`tests/ha_smoke.py` checks the same transition through Core's WebSocket
snapshot, including the absence of stale survey evidence.

## Invalid radio numbers

The [Linux interface reply](https://codebrowser.dev/linux/linux/net/wireless/nl80211.c.html#4212)
reports the physical radio number as one unsigned 32-bit WIPHY value.
The [iw listing](https://android.googlesource.com/platform/external/iw/+/refs/tags/android-17.0.0_r2/interface.c)
groups interfaces under a `phy#` heading. The reader accepts zero.
An omitted number still allows a comparison when the remaining device
identifiers match and the number was absent on both checks.

A repeated or incorrectly sized WIPHY, or an unreadable or out-of-range
`phy#` number, breaks the comparison. The native reader still uses the
wireless device ID to select the current cache and validate replies.
It withholds the comparison key for that interface. In the text listing
the break applies to every interface under that heading until the next
valid heading. Each affected interface needs two comparable checks to
show changes again. Unaffected interfaces keep their own intervals.

The [station](../tests/test_wifi_station.py), [survey](../tests/test_nl80211.py)
and [relay](../tests/test_observations.py) cases use synthetic data.
They retain real zeroes, current noise and signal readings, and the same
number of read requests. They do not establish how often drivers return
incomplete data.

## Sharing the four-interface limit

One [Linux wireless device](https://docs.kernel.org/7.3/driver-api/80211/cfg80211.html)
can have [several virtual interfaces](https://wireless.docs.kernel.org/en/latest/en/users/documentation/iw/vif.html).
A bridge host might list four interfaces on its first adapter before listing
the next two adapters. Taking the first four would miss both.

The native reader uses the WIPHY attribute. The fallback uses the
[phy heading](https://android.googlesource.com/platform/external/iw/+/refs/tags/android-17.0.0_r2/interface.c)
in the existing listing. Each selects one valid interface per known device
first. Interfaces with unknown grouping come next, then a second interface
per device before a third. Conflicting identities have lowest priority and
never trigger queries. Selected rows retain their original listing order
for iw and index order for native reads. The managed link reader applies
the same rule within its own station list. The four-slot cap still applies
to each reader. With more than four eligible interfaces, Home Assistant
and the optional collector each check a group twice, then move ahead four
places and wrap around. [Managed links](local-wifi-links.md#more-than-four-managed-interfaces)
rotate independently. A cancelled or late cache check breaks the pair.
An interface returning after a gap needs a fresh survey baseline.

The Wi-Fi sensor counts saved results from the interfaces contributing to
the current reports. If you use it in an automation, a different group
can change the total even when the nearby networks stay the same. In Nearby
activity, the Wi-Fi line breaks when a source, reader or interface name
contributing results changes, even if the total stays the same. The chart
keeps both readings and leaves Bluetooth alone. History stores only an
optional `wifi_changed` flag for this comparison.

On Home Assistant's own host, both readers also compare the interface
index and wireless device ID when available. This catches a replacement
even if Linux reuses the name and index. These are temporary identifiers
from the [wireless subsystem](https://docs.kernel.org/driver-api/80211/cfg80211.html).
They stay in memory and never enter the chart or relay report. The check
works even if the driver provides no survey. Reused identifiers or
incomplete driver data can still hide a swap.

When a cache report contains four interfaces and more were listed, its
optional `interface_total` counts all distinct candidate names or indices,
including unavailable entries. It says nothing about how many radios exist,
which interfaces are active or how many station links were checked. Relays
accept an integer from 5 through 2147483647 only alongside four entries.
Expiry clears the total. Older reports without it give no evidence of omitted
interfaces. The overview adds the known omissions across current sources.
The Wi-Fi view gives the selected source's figures.

Expand the total under **Sources** to check each affected host. The
four rows name only interfaces in the current report. An unavailable
row is still one of those four. A host that reports no recent results
can still show which interfaces it checked. The list excludes ambiguous
host or interface names within a report. Two different hosts can use
the same interface name. The panel shows result counts only when the
channel totals agree with the source reports.

**Nearby activity** uses only the reports that supplied saved results at
the selected time. The optional `wifi_omitted` number sums each of those
reports' known omissions (`interface_total` minus four). A waiting host,
an expired report and a managed link total contribute nothing. A missing
field leaves coverage unknown. Never fill it in from today's interface
list. The number can change without a break in the line if the same
interfaces kept supplying results. Only the count goes into history,
with no interface names, host IDs or new hardware queries.

The synthetic six-interface tests use device groups of four, one and one.
Both paths start with interfaces 1, 2, 5 and 6. The native test also checks the
separate managed link selection. The Core test verifies the summary and
expiry. No extra reads, active scans or physical qualification are involved.

### When an interface name is reused

When [Linux reuses an interface name](https://docs.kernel.org/7.1/driver-api/80211/cfg80211.html),
a shortcut can look identical after a device change. Home Assistant now
compares the local radio number as well as the available interface and
wireless device identifiers. A different radio breaks the Wi-Fi count
line if that interface contributed results. The relay uses the same
comparison to update `cache_since`, even without a wireless device ID.

[Linux survey times and station retry counts](https://docs.kernel.org/6.4/driver-api/80211/cfg80211.html)
accumulate over time. Subtracting readings from different radios can
give a plausible but incorrect result. If the reported radio number
changes, appears or disappears, the first reading starts a new interval
for channel busy time, whole-radio activity and station retry and failure
counts. Current measurements such as noise and signal remain available.
If neither report has a radio number, the existing interface and
association checks still apply. A radio number alone cannot establish
that two readings came from the same interface.

Local interfaces with a radio number carry an optional
`interface_revision` in the panel snapshot. A change of reader,
identity or radio, or a gap in interface reports, starts a new revision.
If a focused shortcut changes target, [focus returns to the section
heading](https://www.w3.org/WAI/ARIA/apg/practices/keyboard-interface/).
An empty channel list alone leaves that shortcut in place. The interface
may still report power or survey readings. The revision is local to this
integration run and stays out of relay reports and history.

The [Overview noise list](evidence/ux-1/README.md#operating-channel-noise)
uses the interface markers and the full set of operating frequencies.
Returning to Overview follows that reading through a reorder. A new
reading under the same name does not inherit keyboard focus when these
markers change. The inspector still follows the selected name. Saved
result shortcuts also check the channel list revision.

A channel search or [expanded row](https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Elements/details)
can hide results after a replacement. Home Assistant assigns a local
`channel_revision` number to each nonempty channel list. The panel
[resets that view](https://react.dev/learn/preserving-and-resetting-state#option-2-resetting-state-with-a-key)
when the revision or reader changes. The selected interface name stays
in place. Ordinary count changes and reordering preserve the search.

The number is meaningful only within one running integration. Local
checks compare the previous interface index and wireless device ID when
available. A relay's cache start applies to its entire group. If that
changes, all of its channel lists start over. Expiry and missing lists
also break continuity. Home Assistant ignores revision numbers supplied
by senders. The panel never receives the private comparison keys.
Older snapshots still work by name and reader. A swap without a change
in any available marker can go undetected.

### When a remote collector changes adapters

A continuously running Wi-Fi collector makes the same comparison on its
own host. It repeats the first report time for the current group in
`cache_since`. If a replacement keeps the same name and the first report
after the swap is lost, the next report still tells Home Assistant to
start a new line. A restart, suspend, failed delivery, expired check or
empty cache can also start a new line. A break alone cannot prove a swap.

Only fresh results can carry this optional field. It must be a finite
Unix time between zero and `measured_at`, inclusive. Home Assistant uses
it only for comparison. It never sets the age, expiry or order of a
report and stays out of panel snapshots. One-shot and older collectors
omit it, so their same-name swaps may go unseen. The v0.16.0 receiver
ignores this extra top-level field.

The [OpenTelemetry data model](https://opentelemetry.io/docs/specs/otel/metrics/data-model/)
explains how a lost first sample can obscure a reset. Here the Wi-Fi
count is a reading for a single report. No rate or value is inferred
across a gap.

## Multiple Wi-Fi interfaces

The native cache and station readers check the entire interface list
before choosing up to four entries each. A repeated interface index,
malformed wireless device ID or ID claimed by two devices prevents
queries to the affected entries. This includes conflicts with other
interface roles and devices without a network interface. An adapter
with no ID can still use its index. An unreadable message boundary
invalidates the dump because the remaining attributes cannot be trusted.

Valid interfaces take priority within the limit. If room remains, Core
shows affected entries as unavailable for surveys or ambiguous for
station readings. An interrupted survey history starts a new baseline
when the conflict disappears. No identity fields are added to the panel.
Duplicate fields in a cached association cannot select a peer for lookup.

The `iw` fallback checks the complete bounded `dev` listing in a worker.
The [older](https://android.googlesource.com/platform/external/iw/+/refs/tags/android-14.0.0_r54/interface.c)
and [newer](https://android.googlesource.com/platform/external/iw/+/refs/tags/android-17.0.0_r2/interface.c)
interface printers both identify unnamed devices and print wireless IDs in
hexadecimal. The parser compares all 64 bits, so `0x07` and `0x7` agree
while `0x100000007` is distinct. Unnamed devices and names that cannot be
queried still count when checking for conflicts.

A repeated name, conflicting index or wireless ID, or malformed identity
field stops both cache and survey reads for the affected interface. If the
driver omits a field, current readings remain available but busy time needs
a complete identity across two checks. At most four interfaces appear, in
listing order, with healthy adapters getting priority for those places.
The relay test and Core summary test follow a conflict through recovery.
Neither uses a live radio.

The Linux [interface specification](https://docs.kernel.org/netlink/specs/nl80211.html#get-interface)
and [wireless device structure](https://docs.kernel.org/driver-api/80211/cfg80211.html#c.wireless_dev)
describe the interface and wireless device. In the
[five archived kernel sources](evidence/wifi-airtime/device-selection.json),
`nl80211_send_iface` emits the interface index only for a network device.
It emits one wireless device ID and one role for each interface.
See the [documentation receipts](evidence/wifi-airtime/interface-docs.json).
Synthetic Core checks cover a malformed neighbor beside a working
adapter. They do not establish how often conflicts occur on hardware.

## Wi-Fi driver restrictions

A radio can list 24 centers, mark six disabled and require radar detection
on twelve. The bar still shows 18 centers without a disabled flag. You
cannot subtract twelve again to infer which channels are usable. The
sets can overlap, and other restrictions may apply.

On Sources, each local band reports two additional counts from the
existing Linux inventory. Each physical center contributes at most once
to each count, even across split replies or different driver band IDs.

- `no_ir` counts centers where initiating transmissions such as probes or
  beacons is prohibited.
- `radar_required` counts centers requiring radar detection. This measures
  neither radar events nor current occupancy.

Zero means the flag was absent on all listed centers. A dash means the
count itself is missing or invalid. Stale reports clear the counts.
The first twelve groups have bars. The list below covers all reported groups.
This adds no driver requests, scans, or changes to radio settings. No
combination of counts establishes transmission permission or RF coverage.

Linux exposes a common [nl80211 interface](https://wireless.docs.kernel.org/en/latest/en/developers/documentation/nl80211.html).
See [channel flags](https://docs.kernel.org/driver-api/80211/cfg80211.html)
and [regulatory processing](https://wireless.docs.kernel.org/en/latest/en/developers/regulatory/processing_rules.html)
for why restrictions can change. The pinned
[header](https://github.com/torvalds/linux/blob/93204efc930bd7e1d6c4ac323e77b7d1bd856023/include/uapi/linux/nl80211.h#L4839-L4845)
and [producer](https://github.com/torvalds/linux/blob/93204efc930bd7e1d6c4ac323e77b7d1bd856023/net/wireless/nl80211.c#L1504-L1515)
define flags 2, 3 and 5. The obsolete alias at 4 adds no second restriction.
[Research receipts](evidence/phyflags/receipts.json) identify the reviewed pages.
Synthetic replies verify parsing and aggregation. A physical adapter can
omit metadata or report different restrictions with another firmware build.

### Physical radios inside an adapter

In **Sources**, open **Local Wi-Fi adapters**. If the driver
describes the radios separately, **Radios by adapter** shows each one
with its frequency ranges and connected antenna count when available.
For example, Adapter 8 might have a 2.4 GHz radio and a second radio
covering two separate ranges. Radio 0 on Adapter 8 and Radio 0 on
Adapter 3 are different radios. A Wi-Fi link number is separate again.

These are hardware limits. A range can include disabled frequencies.
It doesn't identify the active radio or establish which ranges work
at the same time. Without a breakdown we leave the list out. We cannot
infer a radio count from the number of bands, interfaces or links.

The existing split inventory reads
[the Linux radio list](https://github.com/torvalds/linux/blob/64d0b2eb8742862beb59c400a33fafcf924f1165/net/wireless/nl80211.c#L2974-L3054).
The optional admin field `wifi_hardware.physical_radios` keeps each
adapter and radio index together. It preserves [separate ranges in kHz](https://github.com/torvalds/linux/blob/64d0b2eb8742862beb59c400a33fafcf924f1165/include/uapi/linux/nl80211.h#L9043-L9087)
and counts the bits in a nonzero antenna mask. It never adds antenna
counts across radios. Each adapter accepts up to 32 slots with 16
distinct ranges per radio. A broken list or conflicting fragments
omit that adapter's breakdown. Above 128 radios or 256 ranges overall,
the optional breakdown is omitted. Independent channel lists and
adapter antenna counts remain available.

### Which radios an interface can use

Under **Local interfaces**, “Allowed on Radio 1” means the driver lets
that interface use Radio 1 on this adapter. “All radios allowed” means
the interface has no radio restriction. Neither label identifies an
active radio. Select the interface to see its channel readings.

Linux includes [the allowed radio mask](https://github.com/torvalds/linux/blob/64d0b2eb8742862beb59c400a33fafcf924f1165/net/wireless/nl80211.c#L4824-L4835)
in some interface reports. Each set bit identifies a radio on the
same adapter. [Zero explicitly allows all radios](https://github.com/torvalds/linux/blob/64d0b2eb8742862beb59c400a33fafcf924f1165/include/uapi/linux/nl80211.h#L3040-L3041).
Home Assistant keeps this optional value in `local_radio_mask` on
local native reports only. It adds no requests and changes no settings.

The interface and hardware reports refresh independently. The panel
omits the label if either report is stale, if no radios are listed for
the adapter, or if any set bit refers to a missing radio. A missing,
malformed or duplicate mask leaves other readings available. The panel
never infers permission from a link number or frequency range.

### From a Wi-Fi interface to its adapter

In **Sources**, choose a local source under **Wi-Fi channels**.
Use **View Adapter** to see its bands and antennas. For example, an
interface called `radio-17` can belong to **Adapter 8**. The first
number is an interface index. The second identifies the Linux
wireless device (wiphy). Several interfaces can share one adapter.

Under **Local interfaces**, choose an interface to see its channel
readings. The adapter filter narrows this list. The band filter only
changes the frequency comparison. If Home Assistant checks four of
six interfaces in one update, the count refers to the whole host.
Another interface on this adapter may appear in the next update.
Opening a reading uses the current report without querying the driver.
If the focused interface disappears or moves to another adapter, focus
returns to the adapter heading.

Home Assistant adds the optional `local_phy` number to a local interface
when [Linux reports it](https://github.com/torvalds/linux/blob/64d0b2eb8742862beb59c400a33fafcf924f1165/net/wireless/nl80211.c#L4802-L4836)
or the existing `iw dev` listing supplies a valid `phy#` header.
The panel shows the shortcut only when the current local inventory
also lists bands, roles, radios, antennas or queues for that number. The two reports refresh
independently. A number can be reused after a hardware change, so it
isn't a permanent device ID.

**Source** [groups related choices](https://www.w3.org/WAI/tutorials/forms/grouping/)
by confirmed adapter number. If the hardware report lists no adapters,
it can still group interfaces from the same local listing, including
`iw dev`. Relays keep their source names. A menu group alone never
supplies limits, permissions or links to a separate hardware report.

When only some adapters report hardware details, **Local interfaces**
keeps confirmed interfaces from the others under **All adapters**.
Select one marked **No adapter details** to open its own readings. The
adapter filter only offers adapters with hardware details. Choosing a
specific adapter hides interfaces from every other adapter. If details
return for the same interface, its button [keeps keyboard focus](https://www.w3.org/WAI/ARIA/apg/practices/keyboard-interface/).

The shortcut clears old filters without making a hardware request.
It disappears for stale, ambiguous or unmatched reports. Relay reports
omit the local number, and the receiver discards it if supplied.

### Browse Wi-Fi bands on Overview

When **Wi-Fi bands** appears, each row shows one band on one adapter.
An adapter can appear on several rows. The number of adapters includes
those that supplied only roles, antenna counts, radio details or queue settings.

Use the arrows above the bars to see three rows at a time. The scale
stays the same as you move through the list. When several bands are
listed, select a band name to compare it across adapters in **Radio
sources**. You can also open **View Wi-Fi bands** for the full list.
These controls use the latest report without asking the radio to scan.

### Filter by adapter

Open **Sources** and choose an **Adapter** to see its frequencies,
stream counts, power limits and antennas together. The selector appears
when Home Assistant lists two or more local Wi-Fi adapters or you've
selected one. An adapter can appear even if all it reports is a list of
roles. Its number comes from
the Linux driver and may change after a restart.

Choose **All adapters** and **Compare by band** to compare adapters.
The bars use the same scale as Overview. Shared frequency counts still
include other adapters when you narrow the list. Selecting a band from
Overview restores **All adapters** for that comparison.

If you unplug another adapter, your chosen adapter and band stay selected
as long as the driver still reports them. Choose **All adapters** or
**All bands** to include new arrivals.

If the driver stops listing the selected band, the panel names it and
shows the remaining bands. For example, if only another adapter lists
2.4 GHz, choose **Show 2.4 GHz across adapters** to find it. For an
unmapped frequency, the driver band number and exact center must both
match. A missing band doesn't prove that the hardware lacks support.
The panel won't reapply the filter if the band returns.

If the selected adapter disappears, the panel closes its role and queue details
and returns to **All adapters** and **All bands**. It won't select that
number again automatically. The filters use the current report and
never trigger a scan or change a radio setting.

### Reading stream counts during a refresh

You can leave a stream table open while the counts update. If another
adapter appears or the list changes order, the table stays with its
radio and band. When a table disappears, keyboard focus moves to the
radio heading. The panel closes tables for missing or duplicate radio
and band pairs. It never uses the position in the list to match a radio.

### Wi-Fi 4 and 5 spatial streams

Open **Sources** and expand **Streams by mode** under a
band. If Wi-Fi 4 shows **2** under **Receive** and a dash under **Send**,
the driver lists two receive streams and leaves the send limit unknown.
These counts can vary with channel width. The driver reports them for
the band without specifying a role.

The optional `band_streams` map has `ht` and `vht` entries. Wi-Fi 4 uses
the [HT receive mask and transmit flags](https://github.com/torvalds/linux/blob/64d0b2eb8742862beb59c400a33fafcf924f1165/include/linux/ieee80211-ht.h#L66-L104).
The reader includes [unequal modulation and index 32](https://github.com/wireshark/wireshark/blob/1facbfc869934c69a06f07ed9a7316d0c1a7ba40/epan/dissectors/packet-ieee80211-radio.c#L207-L246).
Only a defined, shared transmit set can reuse the receive count.
Wi-Fi 5 uses [two little-endian rate maps](https://github.com/torvalds/linux/blob/64d0b2eb8742862beb59c400a33fafcf924f1165/include/linux/ieee80211-vht.h#L67-L116).
The reader skips the highest-rate fields and leaves gaps in the supported
stream counts unresolved. If repeated complete reports disagree about
one direction, the other direction can still appear. Neither a role
nor a particular channel width is inferred.

### Wi-Fi 7 spatial streams

In **Sources**, expand **Wi-Fi 7 spatial streams** for a band.
A radio can support four streams at 80 MHz and two at 320 MHz.
Each column shows the highest count the driver reports across data
rates for that width. The two peaks can occur at different rates.
Your connection may use fewer streams. A missing row means there
is no usable report for that width.

The optional `eht_streams` map has the same role, width and direction
keys as `he_streams`. Linux packs [receive and transmit counts](https://github.com/torvalds/linux/blob/64d0b2eb8742862beb59c400a33fafcf924f1165/include/linux/ieee80211-eht.h#L47-L112)
into one byte per rate group. A 20 MHz client uses four groups.
An access point uses three. For wider channels the reader checks the
[width slots](https://github.com/torvalds/linux/blob/64d0b2eb8742862beb59c400a33fafcf924f1165/include/net/cfg80211.h#L396-L416)
and only shows 320 MHz on 6 GHz. A missing base slot makes later
offsets ambiguous. The reader skips those limits.

Each direction is independent. A zero maximum or a value above
[eight streams](https://github.com/nsnam/ns-3-dev-git/blob/d747b263d64ebbb6be230ca63d34b4337d3db858/src/wifi/model/eht/eht-capabilities.cc#L494-L548)
leaves that direction unknown. The panel never fills gaps with Wi-Fi 6
values. It uses the same inventory read for both generations.

### Wi-Fi 6 spatial streams

In **Sources**, find a Wi-Fi band and expand **Wi-Fi 6 spatial
streams**. A client with **2** under **Receive** and **1** under **Send**
can receive two streams at once but send only one. A wider channel can
have a different limit. **80+80 MHz** uses two separate 80 MHz blocks.
These limits don't tell you the speed of a connection or how many
[antennas the adapter has](https://wireless.docs.kernel.org/en/latest/en/developers/documentation/ieee80211/802.11n.html).

The optional `he_streams` map groups limits by role and width in MHz.
The first pair covers the widths the driver advertises up to 20, 40 or
80 MHz. Linux [reports fixed receive and transmit maps](https://github.com/torvalds/linux/blob/64d0b2eb8742862beb59c400a33fafcf924f1165/include/linux/ieee80211-he.h#L80-L126).
The reader checks the [width flags](https://github.com/torvalds/linux/blob/64d0b2eb8742862beb59c400a33fafcf924f1165/net/mac80211/he.c#L170-L201)
before reading either wide pair. Each direction (`rx` or `tx`) has
a limit from 1 to 8. An empty or discontinuous set of supported stream
counts gives `null`, shown as a dash. If neither direction has a limit,
the row disappears. This uses the existing inventory read.

### Supported Wi-Fi roles

Open **Sources → Local Wi-Fi adapters → Supported Wi-Fi roles**.
Choose an adapter to see whether Linux lists it as a client, an access
point, a mesh node or another type of interface. **Software** means
Linux manages that role in software. A missing label leaves that detail
unknown. If roles are the only adapter details available, **View Wi-Fi
roles** opens the list from Overview.

The list covers the whole adapter. Choosing a band changes the frequency
list below it. A role can require another interface, and two listed roles
may be unable to run at the same time. This view doesn't identify active
roles, start a scan or change the adapter.

The optional admin field `wifi_hardware.interface_roles` contains one
`phy` number and a `roles` list per reporting adapter. The optional
`software` list must be a subset. [Linux can send these lists in separate
messages](evidence/device-compatibility/linux-wireless.md#interface-roles).
The reader ignores unknown role numbers. Conflicting or malformed lists
lose only the affected detail. An invalid software list leaves the
supported roles visible. The lists expire with the adapter inventory.

### Wi-Fi modes by role

Open **Sources** and choose a band under **Local Wi-Fi adapters**.
A radio might list Wi-Fi 6 and Wi-Fi 7 as a client but only Wi-Fi 6 as
an access point. The table shows what the driver reports for each role.
It can't tell you which mode your connection uses or whether two roles
can run together. Older drivers may omit the table entirely.

**No role listed** means the driver reported a mode for the band without
saying which roles can use it. This lets you check older adapters that have
no client or access point rows. Wi-Fi 4 (802.11n) and Wi-Fi 5 (802.11ac)
appear here only when Linux supplies the corresponding HT or VHT fields.

The optional `band_modes` list uses `ht` and `vht`. Linux sends each
[capability word and rate map together](https://github.com/torvalds/linux/blob/64d0b2eb8742862beb59c400a33fafcf924f1165/net/wireless/nl80211.c#L2346-L2366).
An incomplete pair hides just that mode. The reader never combines halves
from different messages or infers earlier modes from newer ones.

The optional `modes_by_role` map contains mode names for a single physical
radio and band. It uses `he` for Wi-Fi 6, `eht` for Wi-Fi 7 and `uhr` for
ultra-high reliability. The reader keeps separate entries for client,
access point, mesh, Wi-Fi Direct client and group owner, ad hoc, Wi-Fi
Aware and its data interface. It drops raw capability bytes and vendor data.

Linux [groups interface types by band](https://docs.kernel.org/driver-api/80211/cfg80211.html#c.ieee80211_supported_band).
The reader checks the [kernel fields](https://github.com/torvalds/linux/blob/64d0b2eb8742862beb59c400a33fafcf924f1165/net/wireless/nl80211.c#L2266-L2324)
and [variable EHT data length](https://github.com/torvalds/linux/blob/64d0b2eb8742862beb59c400a33fafcf924f1165/include/linux/ieee80211-eht.h#L284-L311)
before reporting a mode. A role repeated in multiple entries is ambiguous.
Conflicting reports for one radio and band suppress its role table while
preserving frequencies, power limits and other radios. No extra reads,
scans or interface changes are needed.

### Wi-Fi HaLow

Open **Sources** and choose **Sub-1 GHz** under **Compare by band**.
With a single band, scroll to the adapter’s frequencies. **Wi-Fi HaLow
(802.11ah)** appears only when the driver supplies the matching capability
report. A frequency below 1 GHz alone cannot identify the radio mode.

The maximum width is the driver's reported ceiling. The width counts below
it describe individual frequencies. Neither tells you which width a live
connection uses. **Short guard interval** lists widths where the adapter
supports a shorter pause between symbols. **Target wake time** describes
whether the adapter can request or respond to a wake schedule. It gives
no indication of current sleep times or power draw.

Linux sends [both fields together](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/net/wireless/nl80211.c#L2452-L2459).
The reader requires the [10-byte capability and 5-byte stream fields](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/include/net/cfg80211.h#L551-L560)
from one band fragment. It discards conflicting pairs and never joins
partial reports. Repeated frequency lists in the same band all contribute
to the existing channel merge, which retains disabled and restricted flags.

The optional admin field `bands[].s1g` contains `short_gi_mhz`,
`twt_request`, `twt_respond`, `max_width_mhz`, `rx` and `tx`.
The [width field](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/include/linux/ieee80211-s1g.h#L201-L214)
uses bits 6 and 7. A [driver example](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/drivers/net/wireless/morsemicro/mm81x/mac.c#L353-L367)
writes width constants directly into the first byte. When short guard
intervals or enabled frequency flags exceed the reported maximum,
`max_width_mhz` is null. The panel flags the disagreement. It never
substitutes a guessed value based on the driver name.

The [receive and transmit maps](https://github.com/wireshark/wireshark/blob/ba49224d99ae34fb57e4dccbb674e94061f39af5/epan/dissectors/packet-ieee80211.c#L53629-L53645)
start at bits 0 and 17. Each lists up to four spatial streams. An empty
or discontinuous map leaves that direction null. The other direction
remains available. No raw capability bytes enter the snapshot.

### 60 GHz Wi-Fi

Under **Sources**, select **60 GHz** to see a radio’s 802.11ay
options when available. A single 4.32 GHz block spans adjacent channels.
Two 2.16 GHz blocks can be separate. The driver reports these options
for the whole band. Its channel map can include disabled frequencies.
The list doesn’t tell you which combination is in use, what is allowed
at your location or how fast a connection will be.

The optional `edmg` object contains `channel_mask` and `bw_config`.
[Linux reports both bytes together](https://github.com/torvalds/linux/blob/64d0b2eb8742862beb59c400a33fafcf924f1165/net/wireless/nl80211.c#L2395-L2401)
in [band attributes 10 and 11](https://github.com/torvalds/linux/blob/64d0b2eb8742862beb59c400a33fafcf924f1165/include/uapi/linux/nl80211.h#L4625-L4656).
The low six bits identify channels 1 through 6. The [width codes](https://github.com/torvalds/linux/blob/64d0b2eb8742862beb59c400a33fafcf924f1165/include/net/cfg80211.h#L495-L544)
run from 4 to 15. The panel lists the single-block and paired options
separately. A [driver example](https://github.com/torvalds/linux/blob/64d0b2eb8742862beb59c400a33fafcf924f1165/drivers/net/wireless/ath/wil6210/cfg80211.c#L18-L32)
reports channels 1–4 with code 5, which lists 2.16 and 4.32 GHz.

The [band report and frequency list can arrive separately](https://github.com/torvalds/linux/blob/64d0b2eb8742862beb59c400a33fafcf924f1165/net/wireless/nl80211.c#L3326-L3344).
The integration matches them by physical radio and 60 GHz band in a
single inventory. Invalid or conflicting capability reports leave the
frequency list intact. No additional device request is needed.

### Radar checks (DFS)

In **Sources**, choose a band under **Local Wi-Fi adapters**.
When the driver reports dynamic frequency selection (DFS) data, you can
see how many frequencies need a check, are unavailable or have passed
a check. These counts exclude disabled frequencies. “Status unknown”
covers any remaining frequencies in that group when only some have a
reported state. A radio may give only the check duration.

Open **Check times by frequency** to see each frequency’s last status
and required listening time. If the driver includes a timer, look under
**Status**. For example, “Unavailable” with “2 min 5 s” means the
frequency had been unavailable for that long when the adapter was
checked. **Check** shows how long the radio must listen for radar.
Neither value tells you when the frequency will be available.

When no status timers are available, the listening time appears under
**Time**. An unknown status can still have a listening time. If two
reports disagree about the listening time, the panel keeps the status
and shows **Unknown** for the check length. The list updates while open
using the existing inventory.

For example, “60 s to 600 s” means the required listening time varies
across the reported frequencies. It doesn't tell you when a check started
or when one will finish. The panel reads the last driver report. It
doesn't listen for radar, initiate checks or authorize transmissions.

The optional `dfs` object records `total` for non-disabled centers with
the radar flag. The [Linux state values](https://github.com/torvalds/linux/blob/v6.17/include/uapi/linux/nl80211.h#L6944-L6954)
map to `needs_check`, `unavailable` and `checked` counts respectively.
The optional `centers` list contains one ordered triple per included
frequency, with the center in kHz, the Linux state number and the required
duration in milliseconds. Either of the last two fields can be null.
The panel verifies the list against the counts and duration range.
An older summary without this list still works.
The optional `check_duration` gives `count`, `low_ms` and `high_ms` for
positive durations. The [kernel encoder](https://github.com/torvalds/linux/blob/64d0b2eb8742862beb59c400a33fafcf924f1165/net/wireless/nl80211.c#L1514-L1532)
sends state (7), elapsed time in that state (8) and required check time
(13) separately. The [Netlink specification](https://docs.kernel.org/netlink/specs/nl80211.html#dfs-time-binary)
lists the timer as binary. Both the [older encoder](https://github.com/torvalds/linux/blob/adc218676eef25575469234709c2d87185ca223a/net/wireless/nl80211.c#L1131-L1148)
and the [newer encoder](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/net/wireless/nl80211.c#L1537-L1553)
send an unsigned 32-bit value in [milliseconds](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/include/uapi/linux/nl80211.h#L4838-L4841).

The optional `dfs.state_elapsed_ms` list contains ordered triples of
frequency in kHz, state number and elapsed milliseconds. Zero is valid.
The parser requires the state and timer in the same frequency record.
A conflicting timer leaves the status and check length intact. The
panel matches each triple to a known center and state, and drops the
timer list if it disagrees. At one minute and above the panel displays
whole seconds. The counter has a finite range and can restart during
[regulatory updates](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/net/wireless/reg.c#L1789-L1793).
The panel never extrapolates the timer or infers a radar event.

### Narrow channel widths

In **Sources**, open the local Wi-Fi band list. Under **Channel
widths reported by the driver**, “2 MHz · 12 of 24” means the driver
listed 2 MHz on twelve of the 24 frequencies it didn't disable. One
frequency can list several widths. Open **Widths by frequency** to see
which ones the driver lists at each frequency. For the width in use, check
**Wi-Fi channels**. A missing row doesn't rule out a width.

The existing Linux adapter query can include positive flags for 1, 2,
4, 8 and 16 MHz. See the [6.12 encoder](https://github.com/torvalds/linux/blob/adc218676eef25575469234709c2d87185ca223a/net/wireless/nl80211.c#L1180-L1194)
and [6.17 encoder](https://github.com/torvalds/linux/blob/e5f0a698b34ed76002dc5cff3804a61c80233a7a/net/wireless/nl80211.c#L1222-L1236).
The [6.18 encoder](https://github.com/torvalds/linux/blob/7d0a66e4bb9081d75c82ec4957c50034cb0ea449/net/wireless/nl80211.c#L1308-L1316)
reports explicit restrictions for 4, 8 and 16 MHz instead. Spectrum
Sentinel reads the flags it receives without checking the kernel
version or vendor.

The optional band field `width_counts_mhz` maps each reported width
to a count of distinct centers. The reader accepts empty flags 21–25
and merges split reports by adapter and exact frequency in kHz.
A matching restriction takes precedence at that center. See the
[Linux 6.12 width flags](https://docs.kernel.org/6.12/driver-api/80211/cfg80211.html#c.ieee80211_channel_flags)
and [Linux 7.1 restrictions](https://docs.kernel.org/7.1/driver-api/80211/cfg80211.html#c.ieee80211_channel_flags).
The numbers
don't establish permission to transmit or measure occupied bandwidth.

### Other restrictions

“Indoor use only · 4 of 18” means the driver marked four frequencies for
indoor use among the 18 it didn't disable. That same radio might rule
out 160 MHz on twelve of those frequencies. Each count stands alone.
Open **Restrictions by frequency** to see where those limits apply.
A missing row says nothing about which modes the radio supports.

The optional `frequency_rules` field groups exact centers in `centers_khz`
when their `widths_mhz` and `restrictions` lists match. It excludes
disabled centers and centers with neither kind of flag. The panel checks
the groups against the band totals before showing either table. Older
snapshots with counts alone still show the totals.

The optional `restrictions` map records positive counts of explicit
restrictions on centers without a disabled flag. This denominator matches
the power limits. The older `no_ir` and `radar_required` counts still
include disabled centers. The reader combines split replies before
counting. It accepts empty flags and ignores unknown attributes.

- Widths include 4, 8, 10, 16, 20, 80, 160 and 320 MHz. For 40 MHz,
  Linux distinguishes extension channels above and below the primary.
  The contiguous 160 MHz restriction doesn't cover 80 + 80 MHz.
- Mode restrictions include HE, EHT and UHR. Below 1 GHz, a frequency
  barred as the primary can still be part of a wider channel.
- Indoor use and 6 GHz restrictions on joining very low power (VLP) or
  automated frequency coordination (AFC) access points have separate rows.

The [Linux 6.17 interface](https://github.com/torvalds/linux/blob/v6.17/include/uapi/linux/nl80211.h#L4299-L4418)
includes positive narrow-width flags. Their absence cannot establish
a restriction. The [newer interface](https://github.com/torvalds/linux/blob/64d0b2eb8742862beb59c400a33fafcf924f1165/include/uapi/linux/nl80211.h#L4746-L4882)
and [kernel encoder](https://github.com/torvalds/linux/blob/64d0b2eb8742862beb59c400a33fafcf924f1165/net/wireless/nl80211.c#L1520-L1602)
define additional explicit restrictions. See the [channel flag reference](https://docs.kernel.org/driver-api/80211/cfg80211.html#c.ieee80211_channel_flags)
for their scope.

## Wi-Fi power spectral density limits

**Sources** shows a regulatory power spectral density limit when
the Linux driver inventory provides it. A range of −5 to 0 dBm for 4 of
18 frequencies means four non-disabled centers supplied consistent limits.
The comparison covers only those four centers. A missing value leaves
the row's other information intact. This is a regulatory constraint.
It cannot establish received spectrum power, transmitter output or noise.

In the [Linux 7.3.9 source review](evidence/device-compatibility/linux-wireless.md),
`include/uapi/linux/nl80211.h` assigns frequency attribute 28 to PSD.
`include/net/cfg80211.h` documents dBm and the encoder writes a signed
byte. The panel preserves the reported unit without assuming a bandwidth
or applying the separate mBm conversion for transmit power. An optional
`psd_limits` object gives `count`, `low_dbm` and `high_dbm`. Repeated
attributes in one record, conflicting values across records or malformed
widths invalidate only that center's density. Disabled centers are excluded
after merging all fragments. A missing field in another fragment is valid.
No additional request, scan or change to RF alarms is involved.

## Wi-Fi transmit limits

Under **Wi-Fi channels**, a local adapter can show transmit and power
spectral density limits beside its channel readings. With several
frequencies in use, compare the rows under **Adapter power limits**.
**Checked** tells you when Home Assistant read the limits. The
[survey](https://docs.kernel.org/6.6/driver-api/80211/cfg80211.html#c.survey_info)
and the adapter inventory update independently. A limit describes
what the driver reports for that frequency. It doesn’t measure how
much power the radio is transmitting.

The panel matches the selected local interface to one adapter. It checks
each frequency against one non-disabled center in kHz on that adapter. Only the native Linux reader preserves
the [survey offset](#linux-frequency-offsets) for this comparison.
A missing or ambiguous match leaves the survey visible on its own.
The first survey after installation or an adapter change may arrive
before the next inventory check. Home Assistant keeps showing the survey
and waits to add limits until the same interface appears on both sides
of that check. No extra radio request is made.

A driver can [report a control frequency](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/net/wireless/nl80211.c#L4863-L4870)
even when [surveys are unsupported](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/net/wireless/nl80211.c#L13270-L13274).
When the survey is empty, the panel uses the same adapter check for
[each link’s settings](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/net/wireless/nl80211.c#L4934-L4949).
Only the exact control frequency can supply a limit. A wide channel’s
center and its other segments don’t qualify. A link with just a transmit
setting keeps that setting on its own. When a survey returns, the panel
shows limits beside matching readings again. A survey with an unmatched
frequency never falls back to the settings.

A valid [noise](#noise-by-channel), [busy time](#busy-time-by-channel) or
[airtime](#airtime-by-channel) list can supply the in-use frequencies.
The table shows only columns with at least one confirmed value.
**Unknown** means there’s no confirmed limit for that cell. For example,
an adapter might report 0 dBm for one frequency and leave the next one
blank. Only the first has a known limit. Missing or conflicting values
never inherit the band maximum. If no limit can be confirmed, the table
disappears and the channel readings remain.

Linux carries the [frequency offset and signed density](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/net/wireless/nl80211.c#L1521-L1526)
separately from the [transmit limit in mBm](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/net/wireless/nl80211.c#L1634-L1636).
The table converts only the transmit column by dividing by 100. It keeps
the [driver’s dBm unit](https://docs.kernel.org/driver-api/80211/cfg80211.html#c.ieee80211_channel)
for density. The panel never estimates total output from density.

Core compares the interface index, wireless device identifier and adapter
number from the existing [Linux interface list](https://docs.kernel.org/netlink/specs/nl80211.html).
It tracks the complete listing before choosing the four interfaces to read.
A [virtual interface](https://wireless.docs.kernel.org/en/latest/en/users/documentation/iw/vif.html)
can rotate out of that group without losing its match. A missing or
ambiguous identity, a gap in observations or a replacement breaks the
match. The panel receives an `inventory_matched` boolean without the
private identifier. Native and `iw` reports include it for each local adapter number,
even when the driver supplies no survey. Until the match is confirmed,
the interface stays visible without links to or from the adapter, radio
permissions or linked power limits. A driver that omits the wireless
device identifier cannot confirm a match. When a local interface reports
an adapter number but omits [the wireless device ID](https://docs.kernel.org/netlink/specs/nl80211.html#wdev-u64),
Core adds `inventory_issue: missing_wdev` so the panel can explain the
gap. The `iw` fallback uses `incomplete_identity` when the listing lacks
either the interface index or the wireless device ID. It checks all names
before rotation, including conflicts outside the four selected rows.
Switching readers starts a fresh comparison. If the interface has no
usable adapter number, Core reports
`inventory_issue: unknown_phy` instead. A missing, conflicting or malformed
number leaves the adapter unknown even when only one adapter is listed.
Core can still compare successive readings for a stable interface and
wireless device ID while the number stays absent. A change in the number,
including its return, starts a new comparison.

A single [physical adapter](https://docs.kernel.org/driver-api/80211/cfg80211.html)
can have several interfaces. The unmatched count covers the current local
report across all adapters. Filtering never assigns those interfaces to
the selected adapter. Older snapshots without this field keep their
number-based shortcuts. A rounded `iw` survey still cannot identify an
exact frequency for a power limit.
Reuse of all three identifiers between checks can go undetected.

For a band with just one listed frequency, the panel accepts a single
validated limit. It never substitutes a band range for a missing reading.

On Sources, a range of 17 to 23 dBm for 16 of 18 frequencies means
that 16 centers supplied consistent limits. The range describes the lowest
and highest of those limits. The other two have no usable limit in this
report. The denominator excludes disabled centers. Other restrictions
still apply. No value grants permission to transmit.

The [Linux channel structure](https://docs.kernel.org/driver-api/80211/cfg80211.html)
distinguishes the channel maximum from a separate regulatory maximum.
[Regulatory processing](https://wireless.docs.kernel.org/en/latest/en/developers/regulatory/processing_rules.html)
can change the constraints. The transmit limit uses only the channel maximum
in the existing driver inventory. The actual configured power, emitted
power, received signal and noise floor remain separate questions. This
field never feeds RF alerts, activity history or the receiver scheduler.

At the pinned Linux revision, the [encoder](https://github.com/torvalds/linux/blob/93204efc930bd7e1d6c4ac323e77b7d1bd856023/net/wireless/nl80211.c#L1611-L1613)
writes the [signed channel maximum](https://github.com/torvalds/linux/blob/93204efc930bd7e1d6c4ac323e77b7d1bd856023/include/net/cfg80211.h#L205)
as a 32-bit pattern in [attribute 6](https://github.com/torvalds/linux/blob/93204efc930bd7e1d6c4ac323e77b7d1bd856023/include/uapi/linux/nl80211.h#L4839-L4846).
Each band exposes `tx_limits` with `count`, `low_mbm` and `high_mbm`,
or null when none qualify. The panel divides by 100 for
[dBm display](https://wireless.docs.kernel.org/en/latest/en/users/documentation/iw.html).
Older snapshots can omit the field. Zero is a reported value.

When limits vary, **Lowest at** and **Highest at** identify the frequencies
at either end of the range. If several share a limit, the panel shows how
many. For both transmit and density limits, the optional `lowest` and
`highest` objects carry either one exact center in `khz` or a tied `count`.
Each adapter and band is compared separately. A uniform limit needs no
extra labels. The inventory never fills in frequencies between centers.

Open **Power limits by frequency** to compare limits. Each row covers
one frequency in MHz. A driver may supply a transmit limit, a power
spectral density limit, both or neither. **Unknown** marks a missing or conflicting value.
Zero is a valid limit. The list excludes disabled frequencies.

For bands with multiple listed centers and at least one valid limit,
`power_centers` contains ordered triples of center frequency in kHz,
transmit limit in mBm and density limit in dBm. Either limit can be null.
The panel checks each column against its own summary and builds the list
only when opened. No new driver request is needed.

The parser accepts four-byte values from -10000 to 10000 mBm as a
defensive implementation bound. This is no statement of legal limits.
Malformed or duplicate power attributes and contradictory fragments
exclude just that center's power for this inventory pass. Missing fragments
cannot erase valid evidence. Conflicting center identifiers or duplicate
restriction fields invalidate the inventory because attribution is ambiguous.

[Research receipts](evidence/phytx/receipts.json) identify the reviewed pages.
[Wire fixtures](../tests/test_wifi_phy.py) cover signed values, ambiguity
and request count. [Aggregation tests](../tests/test_wifi_hardware.py)
exercise repeated centers and disabled entries in both orders. These
synthetic cases cannot establish a particular adapter's calibration.

## Wi-Fi inventory after suspend

A host can sleep through a radio change while its monotonic clock advances
only a few seconds. After a detected resume, Sources clears the old
frequency groups, transmit limits, restrictions and interface counts.
Both inventory paths become stale. The last completed check time remains
available. A failed or interrupted refresh cannot give old values a new
timestamp. A page refresh never schedules a hardware read.

[Linux timekeeping](https://docs.kernel.org/core-api/timekeeping.html)
and [Python clocks](https://docs.python.org/3/library/time.html#time.CLOCK_BOOTTIME)
explain why the shared suspend check compares boot time with monotonic
time. The check runs on the event loop before collection, after each
[worker read](https://docs.python.org/3/library/asyncio-task.html#asyncio.to_thread)
and when projecting a completed inventory. An epoch change during Netlink
collection skips the follow-up interface check. An epoch change during
the interface check discards both results. A denied Netlink query alone
still permits an independent interface check.

- A worker delayed by at least 60 monotonic seconds skips its kernel read.
  The same deadline applies across split Netlink dumps and interface
  reads. Expiry stops further requests and discards partial counts. An
  in-flight system call can finish late. Its result is discarded and
  open descriptors are closed.
- The next scheduled check may start at least 60 monotonic seconds after
  the last worker started. There are no catch-up passes on wake.
- A completed snapshot ages out after 120 monotonic seconds. A detected
  suspend invalidates it sooner. Without a usable boot clock the monotonic
  age limit remains, so sleep detection cannot be guaranteed.

[Worker tests](../tests/test_wifi_hardware.py) simulate queue delays,
interrupted reads, wall-clock changes, rate limits and recovery.
[Isolated Core](../tests/ha_smoke.py) checks the authenticated snapshot and
both path summaries with a simulated suspend boundary. These tests do not
exercise firmware suspend or physical hotplug.
[Research receipts](evidence/phyresume/receipts.json) identify the source pages.

## Comparing Wi-Fi radios

When at least two Linux radios report center frequencies, open **Sources**
and read the band table. **Shared** counts exact centers also
listed by another radio. **Only on this adapter** counts the rest. Both
counts exclude disabled entries. For example, if one radio lists 13
non-disabled centers and another lists 11 of those, the first adds two
centers and the second adds none. Either could still provide another
observation of the same frequency. A third radio listing a shared center
does not count that center twice in a row.

Open **All listed frequencies** to see the individual entries. “Also on
adapter 8” means adapter 8 lists that exact center too, even if you
filtered the view to a different adapter. Disabled entries remain visible
without peer names. “Listed” alone makes no claim about which transmissions
are allowed. Linux can restrict how a radio starts transmissions
([`NO_IR`](https://docs.kernel.org/6.18/driver-api/80211/cfg80211.html#c.ieee80211_channel_flags)).
[Exceptions](https://wireless.docs.kernel.org/en/latest/en/developers/regulatory/processing_rules.html)
can depend on the driver and operating conditions.

The local band snapshot includes `channel_map` rows in ascending order.
Each row holds the center in kHz followed by three booleans for disabled,
`no_ir` and radar required. The panel checks the endpoints, counts and
ordering before showing the list. Peer names and shared counts require
complete maps across adapters and matching totals when any map is present.
Opening the list makes no request to the radio.

When a map is available, the panel matches frequencies to the exact kHz.
A center inside the band’s range can still be absent or disabled. In
either case the panel hides a power or width table that refers to it.
The same check applies to restrictions. Radar times must match the
non-disabled centers that require detection, following the
[Linux channel fields](https://docs.kernel.org/6.12/driver-api/80211/cfg80211.html#c.ieee80211_channel).
Transmit and density limits are checked separately, so a bad transmit
limit can leave the density column intact.

An inconsistent channel list hides per-frequency details for that band.
You can still read the independent band totals. Older reports without
channel maps retain their original checks and tables.

The comparison uses the [kernel frequency and offset fields](https://github.com/torvalds/linux/blob/master/include/uapi/linux/nl80211.h)
in [driver reports](https://github.com/torvalds/linux/blob/master/net/wireless/nl80211.c).
It merges duplicate entries within each PHY before counting. Different
driver band numbers can describe the same center, while the same rounded
MHz value can hide different kHz offsets. The [channel flags](https://docs.kernel.org/driver-api/80211/cfg80211.html)
still apply. These numbers say nothing about bandwidth overlap, simultaneous
operation, received power or legal permission to transmit.

The comparison uses only the current inventory. A radio that reports only
antennas cannot participate. A missing comparison in an older snapshot
leaves the existing counts visible. The tests include 128 synthetic PHYs
with 4,096 entries, a separate set-based calculation and an isolated Core
snapshot. See the [source receipts](evidence/device-compatibility/overlap-receipts.json).

## Wi-Fi adapter changes

The driver may return a radio list in several messages. Plugging in a USB
adapter or removing one between messages can change that list. Linux
[defines a generation number](https://github.com/torvalds/linux/blob/master/include/uapi/linux/nl80211.h)
for consistent dumps. Both [Linux 6.1](https://github.com/torvalds/linux/blob/v6.1/net/wireless/nl80211.c)
and the [current source](https://github.com/torvalds/linux/blob/master/net/wireless/nl80211.c)
put the radio list generation in each new PHY message. The
[registration code](https://github.com/torvalds/linux/blob/master/net/wireless/core.c)
increments it when radios join or leave. See the [source receipts](evidence/device-compatibility/generation-receipts.json).

Spectrum Observatory compares this number across the entire Wi-Fi hardware
read, including fragments with only antenna data. Zero is valid. A change,
malformed value, duplicate or partially tagged dump makes that inventory
unavailable until the next scheduled check. A consistently untagged source
remains readable with no generation guarantee. The comparison starts over
on the next read. It does not identify a device across checks or guarantee
that all settings stayed constant.

The independent interface counts and Home Assistant Bluetooth observations
remain available. A USB controller visible to Linux may lack firmware or
a registered Bluetooth scanner. The panel reports only the scanners Home
Assistant exposes. It cannot infer a missing controller's signal from a
different scanner. A synthetic test exercises a dual-band radio, a second
2.4 GHz radio and independently changing UART and USB scanner rosters.
It checks that a failed inventory clears old bands and antenna data without
triggering another read or hiding the registered scanners.

## Wi-Fi antenna configuration

On Sources, **2 of 3** under Receive means the driver allows two
of the three antennas it lists for receive configuration. **2 listed**
means only the available count is reliable. A dash means that direction
has no usable availability count. Receive and transmit can differ.
A driver can supply this information even when it omits its frequency
list. In that case the overview offers **View antennas**.

An antenna can be available for configuration without being physically
attached. Antenna diversity can associate multiple antennas with one
signal chain. The counts cannot establish a spatial stream count, identify
which antenna was used for a packet or explain missing chain levels.
The link table retains its own chain indices and measured signal units.
See [cfg80211 antenna and station fields](https://docs.kernel.org/driver-api/80211/cfg80211.html)
and [mac80211 receive status](https://docs.kernel.org/driver-api/80211/mac80211.html).

The existing [nl80211](https://wireless.docs.kernel.org/en/latest/en/developers/documentation/nl80211.html)
inventory reads the [kernel antenna fields](https://github.com/torvalds/linux/blob/93204efc930bd7e1d6c4ac323e77b7d1bd856023/include/uapi/linux/nl80211.h#L2136-L2162).
The [kernel producer](https://github.com/torvalds/linux/blob/93204efc930bd7e1d6c4ac323e77b7d1bd856023/net/wireless/nl80211.c#L3263-L3289)
can supply availability without returning a selection. The parser merges
attributes 105, 106, 113 and 114 across fragments by radio. It counts
set bits, including sparse high bits, and accepts a selection only when
it is a nonempty subset of the available mask. Empty, malformed,
duplicate or conflicting fields cannot establish a count. An ambiguous
selection leaves independent availability intact.

Only counts and the existing adapter index reach the optional
`wifi_hardware.antennas` list. At most 128 adapters are accepted per dump.
Expiry and detected suspend clear the list. There are no new kernel
requests, antenna changes, scans or effects on RF alarms.

[Wire fixtures](../tests/test_wifi_phy.py) cover split replies, high bits,
conflicts and bounds. [Isolated Core](../tests/ha_smoke.py) checks the
admin response. [Panel tests](../tests/panel.test.mjs) cover missing bands
and stale counts. [Research receipts](evidence/phyant/receipts.json)
identify the source pages. Physical antenna wiring remains unverified.

## Missing operating-channel surveys

On Sources, choose a Wi-Fi observer to see why its current check
has no channel survey. A working access-point cache can coexist with
any of these results. The next valid survey replaces the explanation.
The first counter observation after a gap establishes a new baseline.

| Optional interface field `survey_issue` | What the check established |
| --- | --- |
| `not_supported` | The native Linux survey request returned EOPNOTSUPP. The outcome applies to this request on this interface. |
| `denied` | The native request returned EACCES or EPERM. The capability remains unknown. |
| `timeout` | The operation or its shared time budget expired. |
| `unavailable` | The read failed. A generic iw failure cannot establish the kernel error. |
| `no_reading` | No usable operating-channel measurement or counter baseline could be extracted. |
| `imprecise_frequency` | A whole-MHz iw result could refer to a fractional center in the cache. The observer discarded the ambiguous reading. |

Older reports can omit the field. The relay accepts it only with an empty
or absent survey and a matching backend. Only fixed codes travel through
the snapshot. No raw error messages are exposed. These outcomes neither
establish a quiet channel nor qualify a device for spectrum capture.
The reader adds no query, retry or scan.

The [Linux survey handler](https://github.com/torvalds/linux/blob/93204efc930bd7e1d6c4ac323e77b7d1bd856023/net/wireless/nl80211.c#L13220-L13246)
returns EOPNOTSUPP when the driver has no survey callback and can also
propagate a driver error. The [advertised command list](https://github.com/torvalds/linux/blob/93204efc930bd7e1d6c4ac323e77b7d1bd856023/net/wireless/nl80211.c#L3394-L3421)
does not establish which counters the driver will supply.
See [nl80211](https://wireless.docs.kernel.org/en/latest/en/developers/documentation/nl80211.html),
[optional survey fields](https://docs.kernel.org/driver-api/80211/cfg80211.html#c.survey_info),
[channel timing](https://wireless.docs.kernel.org/en/latest/en/users/documentation/acs.html#survey-based-algorithm)
and [Python error codes](https://docs.python.org/3/library/errno.html).
[Review receipts](evidence/surveyreason/receipts.json) identify the source pages.

[Wire and relay tests](../tests/test_nl80211.py) exercise failure,
recovery and legacy frames. [Core fixtures](../tests/ha_smoke.py) pair
one adapter's missing survey with another adapter's valid durations.
These are simulated outcomes, independent of physical driver qualification.

## Busy counter continuity

A driver can supply a survey before an adapter has two comparable readings.
The optional `survey[0].busy_issue` explains a missing percentage when
the latest reading contains usable active and busy totals. A noise-only
reading carries no such explanation. Older relays may omit it.

| Code | Interpretation |
| --- | --- |
| `baseline` | First usable busy counter for this interface or first after a missing counter. |
| `unknown_identity` | No stable interface identity. Repeated reads cannot establish continuity. |
| `channel_changed` | Operating frequency changed between readings. |
| `gap` | Elapsed time was nonpositive or at least 40 seconds. |
| `counters_decreased` | Active or busy total fell. A wrap and a reset can look alike. |
| `no_active_time` | Neither counter advanced. |
| `invalid_interval` | Busy time advanced faster than active time or the duration exceeded the accepted range. |

The next ordinary cache read can establish a percentage. A zero busy
delta with positive valid active time means 0% busy. A missing percentage
does not. The relay rejects a reason alongside any busy measurement.
RX and TX can still be valid when only the busy counter loses continuity.
The panel never requests another sample to fill the gap.

Linux [survey fields](https://docs.kernel.org/driver-api/80211/cfg80211.html#c.survey_info)
are individually optional. [Channel timing](https://wireless.docs.kernel.org/en/latest/en/users/documentation/acs.html#survey-based-algorithm)
distinguishes time on channel from busy time. The observer uses its own
freshness window and accounts for [suspend](https://docs.kernel.org/core-api/timekeeping.html).
See [source receipts](evidence/busyreason/receipts.json),
[synthetic counter sequences](../tests/test_observations.py),
[relay validation](../tests/test_nl80211.py) and [panel tests](../tests/panel.test.mjs).
These fixtures test software behavior without qualifying a physical adapter.
