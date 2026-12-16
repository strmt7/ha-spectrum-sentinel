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

## Sources

[1] <https://github.com/torvalds/linux/blob/v6.12/include/uapi/linux/nl80211.h>

[2] <https://github.com/torvalds/linux/blob/v6.12/net/wireless/nl80211.c>
