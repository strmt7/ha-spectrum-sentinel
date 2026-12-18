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

## Clock corrections and cached bridge data

The feed compares measurement times per source. After 45 seconds a report
can disappear from the display and later lose its slot to another radio.
A backward clock correction could then make a duplicate acceptable again,
including for incident review. The feed now remembers only the alias and
last timestamp of up to eight evicted sources. As older aliases drop out,
the highest discarded timestamp becomes a minimum that new and returning
sources must exceed. Active sources keep their individual cutoffs. This
can delay a new source after a large backward clock correction. Reloading
the integration clears all in-memory cutoffs. Keep the original timestamps
at the relay and discard expired or duplicate samples there too.

### Can I forward Zigbee2MQTT state?

A normal state message alone cannot establish when each metric was measured.
The [settings reference](https://www.zigbee2mqtt.io/guide/configuration/all-settings.html)
documents combined attributes, persistent state and startup republication.
A new `last_seen` dates a Zigbee message. It does not show which fields
changed. For example, a battery report could arrive alongside an older
link-quality value. Skip that value unless the producer establishes that
the measurement and timestamp belong together. Keep the [broker retention
settings](https://www.zigbee2mqtt.io/guide/configuration/mqtt.html) needed
by Home Assistant. Disabling retention cannot establish measurement time.

[Topic names](https://www.zigbee2mqtt.io/guide/usage/mqtt_topics_and_messages.html)
can include hardware addresses or household labels. Assign a stable
anonymous alias locally. Never forward the topic or device payload.
Keep LQI in the sender's own scale and omit unknown channel or window
fields. A relay that invents a newer timestamp defeats duplicate checks.
These constraints rule out automatic ingestion of generic bridge state.

[Bridge research receipts](bridge-receipts.json) identify the four
robots-checked HTTP extractions and digests. The rotation tests in
`tests/test_radio_telemetry.py` exercise delayed arrivals, invalid updates,
clock rollback, incident review, bounded overflow and newer reports from
a returning source. They use synthetic inputs without a broker or radio.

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
