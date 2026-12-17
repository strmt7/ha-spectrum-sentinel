# Bluetooth scanner diagnostics

The administrator's **Receiver paths** table distinguishes a scanner that
Home Assistant has registered from one that supplied an eligible recent entry
in Home Assistant's Bluetooth cache. Home Assistant exposes both connectable
and non-connectable registered scanners through its read-only inspection
API.[1] The check works with existing local adapters and remote proxies; it
does not set up Bluetooth or start, stop, connect, or change a scanner.

- **Reported:** Home Assistant selected a cached advertisement from this
  scanner with a valid timestamp and RSSI. The row shows the age of the newest
  matching record checked, not when the cache was read.
- **No selected cache record:** The scanner is registered, but the eligible
  cache records did not include it. Home Assistant selects a record per
  advertiser, so another scanner can have heard the same advertiser without
  owning that record.[2] This is not proof the scanner is quiet or broken.
- **Partial check**, **Not accessible**, and **Unsupported here:** Incomplete
  or unavailable information. Missing record attribution is not a negative
  match. An unavailable scanner list does not erase a valid aggregate; a
  capped cache read does not show a numeric cache total.
- **Stale:** The cache check was not renewed within 40 seconds. The row keeps
  its alias and check age, but hides the mode, type, and record age.

When available, the row shows Home Assistant's reported active or passive mode
and USB, UART, or remote type.[3] Mode is configuration and scanner metadata,
not an RF reading. The newest record must be at most 60 seconds old. Both ages
use elapsed monotonic time, consistent with the timestamp Home Assistant
converts to wall time for its own Bluetooth WebSocket.[4]

The existing Bluetooth poll processes up to 16 scanners and 2,048 cached
records, with one extra item from each iterator to recognize truncation. That
bounds our work, not Home Assistant's allocation for its scanner list. It
does not traverse individual scanner device caches or subscribe to
advertisements. The integration keeps bounded, runtime-only aliases. It exports
no scanner or advertiser addresses, names, payloads, or private identifiers.
A complete roster check can confirm removal. An incomplete roster hides
omitted rows without treating them as removals. A retained cache entry from
before the last complete roster check does not count for a newly listed
scanner. Aliases can be reused and do not identify hardware across sessions.
The aggregate Bluetooth chart, RF receiver
watch, power alarm and RF event exports remain separate. Bluetooth cache data
cannot provide channel power, I/Q samples, or interference attribution.

## Sources

[1] <https://github.com/home-assistant/core/blob/2026.12.2/homeassistant/components/bluetooth/api.py>
[2] <https://github.com/Bluetooth-Devices/habluetooth/blob/v7.2.1/src/habluetooth/manager.py>
[3] <https://github.com/Bluetooth-Devices/habluetooth/blob/v7.2.1/src/habluetooth/models.py>
[4] <https://github.com/home-assistant/core/blob/2026.12.2/homeassistant/components/bluetooth/websocket_api.py>
