# Companion integration status

**Check setup** leads to the first relevant Receiver reports entry when
no Wi-Fi, Bluetooth, signal sensor or mesh report takes priority. The
overview shows four integration status rows per page when there is no
activity chart, sensor preview or mesh reading. The separate diagnostics
list remains empty for setup information alone.

A [Thread border router](https://openthread.io/guides/border-router)
connects a Thread network to other IP networks. Home Assistant's
[OpenThread Border Router integration](https://www.home-assistant.io/integrations/otbr/)
can communicate with a router using its REST API. Sentinel reads only the
Home Assistant entry state for this integration. It never calls the router,
enumerates its devices, or reads [Thread network credentials](https://www.home-assistant.io/integrations/thread/).
A loaded entry establishes neither the number of physical routers nor
radio reception.

## Checking later reports

The [provider list](../../../custom_components/spectrum_observatory/mesh_observations.py)
checks ZHA, Z-Wave JS, Matter and OpenThread Border Router. Four disconnected
Z-Wave controllers can fill the first page before any Matter or Thread rows
appear. Paging uses the current summary. It never requests another check.
The [entry state](https://developers.home-assistant.io/docs/config_entries_index/)
determines which failures to count. Multiple servers can repeat one error.
Only a confirmed setup, migration or unload failure prompts **Check** with
the integration name or a count of affected integrations. Home Assistant
handles [automatic retries](https://developers.home-assistant.io/docs/integration_setup_failures/).

In the hosted [keyboard check](../../../tests/sidebar_browser.py), open
the second page with Enter. The `setup-pages-phone.png` capture should show
reports 5–6 of 6, the Matter server whose cache was skipped, and the Thread
setup failure. Tab must reach **View Matter**, then **View OpenThread
Border Router**. The
[panel tests](../../../tests/panel.test.mjs) also move a focused report
across a page boundary. Follow the numbered server while its link is focused
and return to the Overview shortcut if the controls disappear. This keeps
[focus order](https://www.w3.org/WAI/WCAG22/Understanding/focus-order.html)
predictable without storing a permanent device identity.

## What to do next

| Display | Home Assistant state | Interpretation |
| --- | --- | --- |
| Retry scheduled | `setup_retry` | Home Assistant handles the next attempt. The panel does not initiate a retry |
| Setup failed | `setup_error` | Check the failed entry in Settings → Devices & services |
| Migration failed | `migration_error` | Inspect the integration's migration failure before relying on its data |
| Unload failed | `failed_unload` | The unload did not complete successfully. Do not assume a service has stopped |
| Starting or unloading | `setup_in_progress`, `unload_in_progress` | Wait for the next cache check |
| Not loaded | `not_loaded` | No specific failure can be inferred |
| Unknown state | Unrecognized value | No underlying state string is shown |

See Home Assistant's [entry lifecycle](https://contributors.home-assistant.io/core/integrations/config-entries/),
[setup failure handling](https://contributors.home-assistant.io/core/integrations/setup-failures/)
and [unload transitions](https://contributors.home-assistant.io/blog/2025/02/19/new-config-entry-states/).
Where failure and retry coexist, guidance prioritizes the failed entry.
The counts describe the last check. They are not a live countdown.

The [Core 2026.12.3 enum](https://github.com/home-assistant/core/blob/2026.12.3/homeassistant/config_entries.py#L156-L170)
defines eight states. In the [verified source archive](../device-compatibility/signal-units.md#reproduce-the-source-review),
1,576 files match `homeassistant/components/<domain>/__init__.py`. A
case-sensitive literal search in those files found `ConfigEntryNotReady`
in 439 files and `ConfigEntryError` in 213. These searches include imports
and miss logic in other modules. Use the actual entry state to distinguish
a scheduled retry from a failure. The [Core exercise](../../../tests/mesh_ha_smoke.py)
checks all eight states on a synthetic OpenThread Border Router entry.

## When a cache is unavailable

Each [warning](../../mesh-diagnostics.md#find-the-report-behind-a-warning)
opens the row for that source and symptom. A working server can still
contribute several diagnostic reports.
If a second server has no connection, Overview shows partial coverage
alongside those reports. If a reader skips an oversized cache as well,
the separate limit shortcut remains available.

The [isolated Core exercise](../../../tests/mesh_ha_smoke.py) uses three
loaded Matter entries and a fourth that failed setup. One supplies three
transports, one has an unreadable cache and one has a closed connection.
The admin snapshot must keep all five rows distinct. The single setup
error applies to the integration and is repeated on each row. After the
two clients recover and the failed entry is removed, all nine transport
reports must be current, with no residual errors. This tests the client
models and Home Assistant projection without opening a device connection.

- **No server connection** means the Home Assistant client reported no
  open WebSocket at the last cache check. Review the integration in
  Settings → Devices & services. The radio and individual devices may
  still be working.
- **Cache unavailable** means the reader could not use the cache and has
  no explicit evidence of a closed connection. This includes an unexpected
  client model. An accessible cache with no usable values can instead
  report no readings.
- The next successful check replaces the notice. This is a periodic
  observation, so the connection can change before the panel updates.

[Home Assistant's Matter integration](https://www.home-assistant.io/integrations/matter/)
and [Z-Wave integration](https://www.home-assistant.io/integrations/zwave_js/)
use separate server processes. See also the [Z-Wave JS server](https://github.com/zwave-js/zwave-js-server),
the [availability rule](https://contributors.home-assistant.io/core/quality-scale/entity-unavailable/)
and the [glossary](https://contributors.home-assistant.io/glossary/unavailable/).
The panel describes the reader's access to diagnostics. It never changes
the availability of entities owned by another integration.

The version 1 administrator projection adds `server_connected: false`
only for a current unavailable Matter or Z-Wave row with a valid local
alias and an explicit false client flag. The field is absent on unknown
status, expiry and recovery. No address or server error is copied.
No new connection is made. The history still stores only family states.

### When a number is reused

[Core’s domain list](https://github.com/home-assistant/core/blob/2026.12.3/homeassistant/config_entries.py#L2353-L2375)
can include entries at different stages of setup. The reader numbers only
loaded entries. Removing the second of three loaded entries makes the third
one number 2. A [reload](https://www.home-assistant.io/actions/homeassistant.reload_config_entry/)
can also replace a client under the same entry. See the runtime assignments
in [Matter](https://github.com/home-assistant/core/blob/2026.12.3/homeassistant/components/matter/__init__.py#L231)
and [Z-Wave JS](https://github.com/home-assistant/core/blob/2026.12.3/homeassistant/components/zwave_js/__init__.py#L284-L289).
Of the 1,576 integration files reviewed above, 889 contain the literal
`.runtime_data` and 1,047 contain `async_unload_entry(`. These counts
describe code patterns. Only the two named clients were exercised here.

The optional `outage_revision` on a numbered, unavailable Matter or
Z-Wave row is 16 random hexadecimal characters. Consecutive checks reuse
the marker only for the same number, symptom, entry object and client
object. Up to eight pairs of [weak references](https://docs.python.org/3/library/weakref.html)
keep this comparison local without retaining a client after unload.
Missing clients and objects that cannot be weakly referenced get a new
marker at the next check. Expiry, recovery, a clock discontinuity or a
fresh cache breaks the comparison. A disconnect and reconnect between
checks can still go unseen. No marker is derived from a device or entry ID.
It stays out of the history, rendered HTML and search text.

The [Core exercise](../../../tests/mesh_ha_smoke.py) compares full,
summary, power and survey snapshots with two disconnected Matter servers
and an independent disconnected Z-Wave client. Removing the earlier
Matter entry must change the marker for its number while preserving the
Z-Wave marker. The [browser check](../../../tests/sidebar_browser.py)
replaces just the marker behind the selected report at 320 and 1360 CSS
pixels. The highlight must clear and Tab must reach the current reports.
Older snapshots without markers retain the prior number and symptom match.

### Connection checks

Both pinned clients check whether the socket exists and is open. We
verified these wheel contents against the SHA-256 values from PyPI.

| Client | Property location | Wheel SHA-256 |
| --- | --- | --- |
| [matter-python-client 1.6.1](https://pypi.org/project/matter-python-client/1.6.1/) | `matter_server/client/connection.py` | `d7d82da4be17dc1c6c100cdf4bdb2a379e0f6df6d3846a61ddae42ca94f4ffe8` |
| [zwave-js-server-python 0.75.0](https://pypi.org/project/zwave-js-server-python/0.75.0/) | `zwave_js_server/client.py` | `b91dcfdc0e4c71b8d686bef065fae1cb225dfb63b82b2d8de364e23cb53c66d0` |

The isolated Core test switches synthetic sockets between closed and open
while retaining the client models. The phone fixture combines two synthetic
Matter servers and checks the shortcut at 320 CSS pixels and 125% text.
Neither test establishes physical device reachability. [Research receipts](connection-receipts.json)
include the old developer URL that returned HTTP 301 with null provider
status. The current contributor rule was read separately. The crawler
attribution below applies.

## When a cache check is skipped

Choose **See what was skipped** under **Mesh networks** to jump to the first
affected row in **Receiver reports**. Other rows can still report diagnostics.
A limit describes what Observatory can read in one check. It says nothing
about whether a device is online. Open the integration from that row or
from **Settings → Devices & services**.

The [panel tests](../../../tests/panel.test.mjs) exercise the four fixed
integration links, including a Matter server that reached the endpoint
limit and another with a closed connection. The connection warning gets
the link while both rows are visible. Filtering to the first server moves
the link to that row. Recovery, stale checks and loss of administrator
access remove the shortcut. Unrecognized limit codes never create links.

| Optional `cache_limit` on a partial row | What exceeded the reader's budget |
| --- | --- |
| `registry` | Eight entries for one integration, counting disabled entries and excluding ignored entries |
| `enabled_entries` | Four enabled entries for one integration |
| `gateways` | One loaded ZHA gateway |
| `nodes` | 256 devices in ZHA or 256 nodes on one Matter server |
| `endpoints` | [4,096 endpoints](../matter-replay/README.md#large-bridges) across available nodes on one Matter server |

The administrator receives a fixed reason code. No device roster, observed
size or exception text is added. A setup retry can coexist with a limit.
The two explanations remain separate. The reason expires with the current
check and is omitted from history. Older clients still see a partial check.

The [GOV.UK guidance on errors](https://design-system.service.gov.uk/components/error-message/)
informs the decision to describe reader capacity without asking users to
correct their devices. The overview keeps the [status visible](https://www.w3.org/WAI/WCAG2/supplemental/patterns/o4p10-status-feedback/)
and uses a [status region](https://www.w3.org/WAI/WCAG22/Understanding/status-messages.html)
with [explicit atomic updates](https://www.w3.org/WAI/WCAG22/Techniques/aria/ARIA22.html).
The text changes only when the summary changes. Activating the shortcut
focuses the table. If the shortcut itself has focus when the limit clears,
focus returns to the main source action.

The [browser exercise](../../../tests/sidebar_browser.py) uses two synthetic
Matter servers with 125% text at 320 CSS pixels. The [Core exercise](../../../tests/mesh_ha_smoke.py)
checks an oversized node map through the administrator summary. Neither
exercise measures screen reader announcements or physical radio behavior.
[Limit research receipts](limit-receipts.json) and [browser startup
receipts](driver-receipts.json) use the same crawler and attribution as
the other sources below. An MDN New Session URL returned HTTP 404 and
was excluded. The [startup check](../../verification.md) uses the W3C
specification and Python documentation.

## Compatibility and privacy

The existing version 1 receiver paths keep their top-level state.
A provider with zero loaded entries still reports `not_loaded`. A mixed
provider retains usable readings and its existing partial coverage counts.
The optional `entry_states` list contains pairs of fixed state codes and
positive integer counts for **non-loaded** entries only. These counts
belong to the integration. For example, a single Matter server can
produce several transport rows with the same breakdown. Do not add them
together. The availability chart stores only the earlier family summary.

The existing four-entry processing limit, disabled and ignored entry
filters, freshness check, administrator access and opt-out still apply.
No titles, entry IDs, error messages, retry reasons or endpoints appear
in the breakdown. A stale check loses the breakdown. If an entry count
cannot be established within the limits, no breakdown is invented.

The isolated [Core harness](../../../tests/mesh_ha_smoke.py) uses the real
2026.12.2 registry with synthetic entries in all eight lifecycle states.
It checks partial coverage and recovery for ZHA, Z-Wave JS, Matter and
OTBR through the administrator WebSocket. The browser fixture checks a
320 CSS pixel viewport at 125% root text, including the shortcut target.
This does not test a live Thread network or establish user comprehension.

[Research receipts](receipts.json) identify the isolated robots-checked
Crawl4AI reads and SHA-256 digests of local result records. The old
developer URL returned HTTP 301 with null provider status. The error was
shortened to remove local paths. The current contributor pages were
retrieved and reviewed independently.

This product includes software developed by UncleCode (https://x.com/unclecode)
as part of the Crawl4AI project (https://github.com/unclecode/crawl4ai).
