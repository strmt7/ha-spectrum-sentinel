# External radio reports in the overview

A receiver can already supply [passive telemetry](../../../README.md#passive-telemetry-from-other-radios)
without any new hardware access by Home Assistant. Before this change,
a telemetry-only snapshot led to an empty activity panel and a link to
general coverage. The detailed table omitted channel width. The shared
one-decimal formatter displayed 0.02% as 0%.

## Reading the display

The overview shows up to three current external reports when no activity
chart or Home Assistant signal sensor takes precedence. The external
radio link also works alongside a chart, live power or a Wi-Fi survey.
It leads to the first current report in the existing source table. A
stale row can be earlier in source order. The table covers at most eight
sources and drops channel, window and metric values on expiry.

A reported center and width describe what the sender supplied. The UI
does not estimate bandwidth from a medium label. The window ends at the
sender's measurement time. A timestamp later than the snapshot is marked
as ahead. Freshness still comes from the server's monotonic expiry check.
A channel report never supplies a spectrum trace, a Wi-Fi survey or a
power alarm.

[Zephyr's LoRa API](https://docs.zephyrproject.org/latest/doxygen/html/group__lora__interface.html)
is an example of a receiver interface with distinct RSSI and SNR fields.
The [Zigbee2MQTT FAQ](https://www.zigbee2mqtt.io/guide/faq/)
explains why comparing link quality across different implementations is
unreliable. The dashboard retains source-specific values and units. It
does not assign a combined quality grade. The examples do not qualify a
particular radio or implement a relay for it.

## Verification

- The isolated Home Assistant harness compares the administrator summary
  with the full snapshot for two synthetic media. A zero busy value and
  fractional retry value must survive without an RF alarm.
- DOM tests cover the source limit, invalid or missing windows, single-Hz
  widths, fractional rates close to both endpoints, a fast sender clock,
  expiry, permission changes and focus restoration. The event review
  shares the metric formatter with the table.
- The hosted phone fixture uses 320 CSS pixels and 125% root text. The
  table retains explicit header associations and exposes field labels
  when stacked. The checks exercise focus, visible labels, overflow and
  value wrapping. See W3C guidance on [tables](https://www.w3.org/WAI/tutorials/tables/)
  and [reflow](https://www.w3.org/WAI/WCAG22/Understanding/reflow.html).
  This does not establish screen reader compatibility or comprehension
  by first-time users.

[Research receipts](receipts.json) identify the isolated robots-checked
Crawl4AI reads and SHA-256 digests of the local provider records. Four
pages provided reviewable material. The Things Stack data formats page
returned HTTP 200 with a blocked response and no useful content. It was
excluded from the evidence.

This product includes software developed by UncleCode (https://x.com/unclecode)
as part of the Crawl4AI project (https://github.com/unclecode/crawl4ai).
