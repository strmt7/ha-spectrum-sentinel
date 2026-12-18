# Companion integration status

**Inspect setup** leads to the first relevant Receiver paths entry when
no Wi-Fi, Bluetooth, signal sensor or mesh report takes priority. The
overview can show up to four integration status rows when there is no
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
