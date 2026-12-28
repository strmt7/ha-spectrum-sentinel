# Linux wireless driver inventory

The integration reads versioned Linux and Home Assistant interfaces. A
device's brand, bus, computer model and Linux distribution do not select
which measurements to accept. An external driver can provide the same
fields as an in-tree driver. A private interface that never exports them
needs a documented adapter and separate qualification.

## Linux 7.4 and 7.3.9 source review

These counts describe distinct function names in literal callback
initializers under each wireless vendor directory. They help prioritize
test cases. A zero means the search found no matching initializer.
Shared implementations, macros, dynamic assignments, configuration
options and external modules can all change the result at runtime.
Multiple initializers can serve the same chipset or hundreds of devices.
No row establishes model coverage or physical qualification.

| Linux directory | get_survey | dump_survey | get_antenna | get_station | sta_statistics |
| --- | ---: | ---: | ---: | ---: | ---: |
| admtek | 0 | 0 | 0 | 0 | 0 |
| ath | 7 | 0 | 7 | 2 | 4 |
| atmel | 0 | 0 | 0 | 0 | 0 |
| broadcom | 2 | 0 | 0 | 1 | 0 |
| intel | 2 | 0 | 2 | 0 | 2 |
| intersil | 1 | 0 | 0 | 0 | 0 |
| marvell | 2 | 1 | 1 | 2 | 0 |
| mediatek | 1 | 0 | 1 | 0 | 3 |
| microchip | 0 | 0 | 0 | 1 | 0 |
| morsemicro | 0 | 0 | 0 | 0 | 1 |
| nxp | 0 | 1 | 1 | 1 | 0 |
| purelifi | 0 | 0 | 0 | 0 | 0 |
| quantenna | 0 | 1 | 0 | 1 | 0 |
| ralink | 1 | 0 | 1 | 0 | 0 |
| realtek | 1 | 0 | 3 | 0 | 3 |
| rsi | 0 | 0 | 1 | 0 | 0 |
| silabs | 0 | 0 | 0 | 0 | 0 |
| st | 0 | 0 | 0 | 0 | 0 |
| ti | 2 | 0 | 0 | 0 | 1 |
| zydas | 0 | 0 | 0 | 0 | 0 |

The 7.4 review reproduced all five counts in each of the 20 directories.
Reproduce the table from [7.4](https://cdn.kernel.org/pub/linux/kernel/v7.x/linux-7.4.tar.xz)
or [7.3.9](https://cdn.kernel.org/pub/linux/kernel/v7.x/linux-7.3.9.tar.xz)
using the SHA-256 from the [kernel.org manifest](https://cdn.kernel.org/pub/linux/kernel/v7.x/sha256sums.asc).
The offline [reader](linux_inventory.py) verifies the supplied digest,
streams the archive without extraction and discovers the vendor directories
from their Kconfig declarations. Run it outside Home Assistant with
Python 3.13 or later. The table goes to standard output and the source
counts go to standard error.

```sh
python -B docs/evidence/device-compatibility/linux_inventory.py linux-7.4.tar.xz 59e4a4492710120c2bbbb4308a230137d40e5c3addfda656ef443153f02c5db6
python -B docs/evidence/device-compatibility/linux_inventory.py linux-7.3.9.tar.xz 0b4e36affa68dcfe85fee4575e1760060fbf5d47b1794d63f9509c1a5dcc34ae
```

A separate development tree review at
`6320ee84a35854bb5d2af67975857ffad33b4b23` reached the top-level wireless
configuration and 16 vendor configuration files. HTTP 429 prevented review
of microchip, nxp, ralink and realtek at that revision. Those partial
results do not enter the table.

## Traffic by ID

The Linux 7.4 archive contained 2,233 C files and headers below the
subdirectories of `drivers/net/wireless`. None mentioned the word
`pertid` or the prefix `NL80211_TID_STATS_`. That search misses the
shared [mac80211 accounting](https://github.com/torvalds/linux/blob/v7.4/net/mac80211/sta_info.c#L2699-L2734)
and [station statistics](https://github.com/torvalds/linux/blob/v7.4/net/mac80211/sta_info.c#L2804-L2832)
outside the vendor directories. A vendor search alone would miss this
route to a reading.

The kernel can include groups on an [individual link](https://github.com/torvalds/linux/blob/v7.4/net/wireless/nl80211.c#L8368-L8398)
and on the [station](https://github.com/torvalds/linux/blob/v7.4/net/wireless/nl80211.c#L8558-L8588).
The [panel](../../local-wifi-links.md#traffic-by-id) uses reported
station counts. Adding link copies risks counting the same traffic
twice. A driver can omit a counter or the entire group. The source
review cannot establish whether a particular adapter returns it.

## Interface roles

The Linux v4.19, v5.4, v5.10, v5.15, v6.1, v6.6, v6.12 and v6.18 headers
and [a later revision](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/include/uapi/linux/nl80211.h#L4055-L4074)
use attributes 32 and 121 for supported and software-managed interface
types. Compare the [v4.19 header](https://github.com/torvalds/linux/blob/v4.19/include/uapi/linux/nl80211.h)
with the later [flag encoder](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/net/wireless/nl80211.c#L2046-L2063).
In a split dump, [supported roles](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/net/wireless/nl80211.c#L3319-L3326)
and [software roles](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/net/wireless/nl80211.c#L3479-L3484)
can arrive separately. The [wire tests](../../../tests/test_wifi_phy.py)
reverse that order and exercise repeated flags, conflicts and future IDs.

Role support can change within one driver family.
[brcmfmac](https://github.com/torvalds/linux/blob/93204efc930bd7e1d6c4ac323e77b7d1bd856023/drivers/net/wireless/broadcom/brcm80211/brcmfmac/cfg80211.c#L7710-L7718)
conditionally adds Monitor and Wi-Fi Direct.
[mwifiex](https://github.com/torvalds/linux/blob/93204efc930bd7e1d6c4ac323e77b7d1bd856023/drivers/net/wireless/marvell/mwifiex/cfg80211.c#L4771-L4779)
checks firmware support for ad hoc operation.
[ath12k](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/drivers/net/wireless/ath/ath12k/mac.c#L14641-L14651)
can intersect role masks across radios. The panel therefore uses the
current adapter report. [Concurrency requires separate evidence](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/include/uapi/linux/nl80211.h#L128-L144).

## What changes the application can safely make

- **Operating surveys.** In the archive, `net/mac80211/cfg.c` forwards
  survey requests to `drv_get_survey`. The wrapper in
  `net/mac80211/driver-ops.h` starts with EOPNOTSUPP. The presence of
  mac80211 alone establishes no noise or airtime capability.
- **Missing provenance.** In `drivers/net/wireless/realtek/rtw89/mac80211.c`,
  the first survey can contain a default noise value. Other records can
  describe different channels. In `mediatek/mt76/mac80211.c`, survey time,
  busy time, noise and the in-use flag have distinct conditions.
  `nxp/nxpwifi/cfg80211.c` includes both noise-only and counter-bearing
  responses. The receiver accepts only a single unambiguous in-use record.
  It never borrows noise from a different record, even at the same center.
  See [the synthetic wire tests](../../../tests/test_nl80211.py).
- **Power limits.** Regulatory processing in `net/wireless/reg.c` assigns
  a channel density limit independently of a driver's survey callback.
  The generic encoder in `net/wireless/nl80211.c` sends it only when
  `IEEE80211_CHAN_PSD` is set. Presence of an antenna count or transmit
  limit cannot substitute for that field. See [power density](../../observation-continuity.md#wi-fi-power-spectral-density-limits).

For a new driver, record the operation, kernel and driver revision,
firmware family and expected fields. Reproduce the response with synthetic
identifiers. Check absent fields, zero, duplicates, incompatible widths,
conflicts, stale records and restoration through the user-facing interface.
Require independent hardware evidence before claiming accuracy, safe
concurrency or physical support. Never enable a scan from these counts.
