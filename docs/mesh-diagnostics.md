# Passive mesh diagnostics

Enable **Read existing Zigbee, Z-Wave, Matter and Thread diagnostics** in
Spectrum Observatory (on by default). The administrator's **Receiver paths**
table reads only integrations that Home Assistant has already loaded:

- **Zigbee (ZHA):** ranges of cached RSSI in dBm and LQI. The values can describe
  a hop rather than the path to the coordinator. Do not compare LQI across
  devices as a calibrated measure or use it alone to diagnose a fault.[1]
- **Z-Wave JS:** existing controller message and drop counters, and cached
  background RSSI when the driver provides it. Controller message counts are
  not over-the-air packet loss. RSSI is in dBm with the controller's channel
  indices; we do not guess frequencies from the indices.[2][3]
- **Matter:** recognized cached diagnostic attributes on available nodes.
  Thread contributes channels and ranges of cumulative clear-channel
  assessment (CCA) error counters. Wi-Fi can contribute RSSI; Ethernet
  report presence is wired evidence, not RF. These are facts about the
  reported diagnostic cluster, not proof of the current network route.[4]
- **Thread border routers (OTBR):** loaded Home Assistant integration entries,
  not a physical router count or a received signal. No Thread dataset,
  network credentials, or topology is read.[5]

Missing, unloaded, inaccessible, partial, and stale are distinct from an empty
channel. **Cache checked** is when Spectrum Sentinel read the cache, not when
an adapter or device made its measurement. The companion integrations may
hold their last value through a long quiet period. A stale check hides numeric
detail. These paths do not draw spectrum bins, generate RF alarms, or infer
who transmitted anything.

The reader runs at most once every 30 seconds and expires a check at 75
seconds. It processes up to four entries per integration, 256 devices per
cache, and 16 endpoints per Matter node. A Matter client may allocate its
node list before the reader bounds processing. Excess data is marked partial
rather than giving a truncated total. Z-Wave and Matter aliases are local to
the current check and not hardware identities. The admin response carries no
addresses, node IDs, network names, raw packets, or topology.

This works with a separately managed radio when its existing Home Assistant
integration exposes the documented cache. It does not start or configure a
companion, perform active reads, open the same serial port, ping nodes, run an
energy scan, or request a route rebuild. Zigbee2MQTT and any other radio
software can use the existing [radio telemetry input][radio-telemetry]
when it can provide a documented aggregate with its own measurement time and
units. A supported dedicated I/Q receiver is still needed to measure a
spectrum band directly.

[radio-telemetry]: ../README.md#passive-telemetry-from-other-radios

## Sources

[1] <https://raw.githubusercontent.com/home-assistant/home-assistant.io/current/source/_integrations/zha.markdown>

[2] <https://raw.githubusercontent.com/home-assistant/core/2026.12.2/homeassistant/components/zwave_js/api.py>

[3] <https://raw.githubusercontent.com/zwave-js/zwave-js/9ae94eb3a8332b71f10139199d3739c4fa0ad678/docs/api/controller.md>

[4] <https://pypi.org/pypi/matter-python-client/1.6.1/json>

[5] <https://raw.githubusercontent.com/home-assistant/core/2026.12.2/homeassistant/components/otbr/__init__.py>
