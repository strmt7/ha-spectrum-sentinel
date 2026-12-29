# Passive mesh diagnostics

**Mesh and Matter diagnostics** is on by default. If **Overview** says
**Diagnostics are off**, open **Settings → Devices & services → Spectrum
Observatory → Configure** to turn it back on.

If **Overview** says **ZHA is disabled**, go to **Sources → Receiver
reports** and select **View ZHA**. Z-Wave JS, Matter and OpenThread Border
Router have their own links when disabled. Opening a link leaves the
integration disabled until you choose to enable it in Home Assistant.

Administrators can see the following cached readings from loaded integrations.

- **Zigbee (ZHA)** shows cached RSSI in dBm and link quality (LQI).
  Each range counts the devices that contributed that field. Values can
  describe a single hop and come from different packets. LQI varies by
  radio stack. The network channel and transmit setting describe cached
  coordinator configuration. They can appear without device readings.
  See [Zigbee cache behavior](evidence/zigbee-cache/README.md).[1]
- **Z-Wave JS** uses the [registered controller](https://github.com/home-assistant/core/blob/2026.12.4/homeassistant/components/zwave_js/helpers.py#L414-L463).
  Keep that device enabled. You can leave the individual statistics sensors
  disabled. The report shows controller messages, drops, rejections, collisions
  and timeouts. These describe the controller link. They cannot determine
  over-the-air packet loss. Where available, each driver channel shows
  cached background RSSI in dBm, a separate driver estimate or an explicit
  status. The driver update time can differ from both the cache check and
  the radio sample. See [Z-Wave reading limits](evidence/zwave-cache/README.md).[2][3]
- **Matter** reads saved diagnostics from available nodes on the
  [first loaded server](https://github.com/home-assistant/core/blob/2026.12.4/homeassistant/components/matter/helpers.py#L61-L67).
  If several servers are loaded, the report marks coverage as partial.
  A connection failure on the first server won't switch the report to another.
  Thread contributes channels and cumulative clear-channel assessment
  (CCA), busy channel and frame check sequence (FCS) error counters.
  Wi-Fi can contribute channel numbers, RSSI in dBm and beacon counts
  (lost and received). The table shows up to 16 distinct Wi-Fi channels
  in ascending order and flags omitted channels. A channel number alone
  cannot establish the band. [Reported Wi-Fi versions](evidence/matter-replay/README.md#reported-wi-fi-versions)
  require a channel on the same endpoint. A version describes the cached
  report and cannot identify the fastest mode the hardware supports.
  Each range summarizes its own available
  values across nodes and endpoints. The [count beside each field](evidence/matter-replay/README.md#which-nodes-contributed)
  tells you how many available nodes supplied it. One bridge can provide
  several endpoint values but counts once for that field. Counts can
  overlap across fields and transports. Avoid dividing the counters to infer
  loss because they can come from different devices or reset times.
  Ethernet contributes only a count of nodes reporting a wired counter.
  A diagnostic cluster does not establish the current network route.[4]
  See [field limits and replay coverage](evidence/matter-replay/README.md).
- **Thread border routers (OTBR):** loaded Home Assistant integration entries,
  not a physical router count or a received signal. No Thread dataset,
  network credentials, or topology is read.[5]

In **How to read Zigbee reports**, **Signal** is the received signal strength
(RSSI) and **Link quality** is the link quality indicator (LQI). If three
devices report signal strength and seven report link quality, you may see
eight devices in the chart. Two devices in this example supplied both
readings. The chart counts each one once. Compare readings from the same
radio because [Zigbee implementations calculate link quality differently](https://www.home-assistant.io/integrations/zha/#how-to-interpret-rssi-and-lqi-values).

For Z-Wave, **Saved background signal** groups the reading and the driver's
estimated average by channel. For example, if Channel 0 shows −89 dBm and
an estimated average of −94 dBm, the saved reading was 5 dB above the
estimate. Those numbers alone can't tell you why. **Driver update** is
when the driver updated these values. The radio may have measured them
earlier. **No acknowledgement** counts messages the controller didn't
acknowledge in time.

**Device diagnostics** on Overview shows up to three reports at a time.
Use the arrows above the list to see more. Check the source above each
reading. Two networks can report the same channel. **View diagnostics**
opens Receiver reports at the first report on the current page. If that
report was hidden by a search, press Escape in the table to restore the search.

Open **How to read Matter reports** for help with the fields on screen.
For example, four nodes might report a Wi-Fi channel while only two report
signal strength. You can't tell which two from the counts alone.

If nodes report several channels, **By channel** shows how many reported
each one. A bridge on channels 1 and 6 counts once on each bar and once
in the total. The longest bar shows where the most nodes reported.
You can't tell how busy a channel is from the number of nodes on it.
For Wi-Fi, the panel lists up to 16 channel numbers in ascending order.

Look below a Wi-Fi channel for its signal range. **3 of 6 nodes** means
six nodes reported that channel and three also supplied a signal on the
same endpoint. The two readings can update at different times. **Signal**
includes all readings, even those without a matching channel.

In **Receiver reports**, search for `channel 1` to find that channel.
Channel 11 and a server named Matter server 1 won’t match on their own.
This works for displayed Matter channels, Zigbee network settings and
numbered Z-Wave background readings. Add a name like `Thread` to narrow
the results. A channel number can mean different things on each network.

The report keeps the other channels in view. In a channel chart, the
matching label appears in bold. Older Wi-Fi reports may show only an
overall signal. Look above the search results for that notice or
below a channel for a missing reading.

For Matter Wi-Fi, try `channel 6 < -70 dBm` to find reports with a signal
below −70 dBm on channel 6. Only a signal paired with that channel can
match. Typing `channel 6 -65 dBm` works like `channel 6 = -65 dBm`.
Both check the ends of the range. A range can’t tell you whether
a node reported a value in between. Remove the signal value to see
reports for that channel, including ones without a signal reading.

A failed channel check means a Thread radio found the channel busy before
sending. The radio may try again. A busy channel error means it couldn't
send. A frame check failure happens at the receiving end when a frame
fails its error check. See [OpenThread's radio counters](https://openthread.io/reference/struct/ot-mac-counters).

Missing, unloaded, inaccessible, partial, and stale are distinct from an empty
channel. **Cache checked** is when Spectrum Sentinel read the cache, not when
an adapter or device made its measurement. The companion integrations may
hold their last value through a long quiet period. A stale check hides numeric
detail. These paths do not draw spectrum bins, generate RF alarms, or infer
who transmitted anything.

### Checking setup

When no device readings are available, look for **Integration status** on
Overview. Use the arrows above the list to see more than four reports.
**Matter server 1** identifies the first loaded server for this check.
After a reload, a different server may load first.

**Check setup** opens **Receiver reports** at a setup, migration or unload
failure, even if the failure is on another page. Otherwise it opens the
first report on the current page. For a shorter list it prefers a report
that matches your search. **Check integration errors** under Mesh networks
also takes you to a failed entry.

**Evidence** shows the readings that are still available. **State** tells
you how many entries loaded and what happened to the rest. Home Assistant
handles a scheduled retry automatically. An unload failure means the
integration may still be running. When several Matter reports describe
the same setup failure, Overview shows the affected entry count once.

### Find the report behind a warning

In **Overview → Sources → Mesh networks**, select the source with the
warning. For example, **Matter server 1** might show **No server
connection** while **Z-Wave JS · Controller 1** shows **Cache unavailable**.
The first means Home Assistant reported a closed connection. The second
means Spectrum Observatory couldn’t read the saved diagnostics. Neither
warning tells you whether a physical device has stopped working.

**Driver not ready** means Home Assistant is waiting for the Z-Wave driver.
Spectrum Observatory tries again at the next 30-second check. If the warning
stays on screen, select **View Z-Wave JS** to check the integration. Other
controllers keep their own reports. When several controllers need attention,
the link appears in the report you select from Overview.

**Device list unavailable** means the Matter server was connected, but
Spectrum Observatory couldn't verify the list of devices. Readings from
that server stay hidden until a complete list is available. Use **View
Matter** to check your devices. A verified empty list is a separate result.

The panel highlights the matching row in **Receiver reports**. If your
search hid it, **Restore previous filter** brings your search back.
Select **← Overview** to return to the same warning. If it has cleared,
focus returns to the main Overview shortcut. Numbers refer to the current
list of loaded entries and can change after a reload.

If you see **Matter server 1 may have changed**, select **View current
report** to see what’s happening now. The panel clears the highlight when
the warning changes between updates or a different server could be using
that number. A Z-Wave controller can also change while its driver is
unavailable. The panel can’t confirm its identity until the driver is
ready. Searching by number still finds the current report for that slot.

If setup fails, a server disconnects or a check is skipped, select
**View ZHA**, **View Z-Wave JS**, **View Matter** or **View OpenThread
Border Router** next to the report. You can also find the integration
under **Settings → Devices & services**. Matter reports share one link.
It appears beside a failure or disconnection first. When a filter hides
those rows, look for the link beside the first skipped check.

When several transports share the same
integration, their setup counts describe the same entries. Do not sum
them. See [entry states and guidance](evidence/mesh-setup/README.md).

### Reading the availability chart

Choose **View mesh history** on Overview to jump to the time slider.
Under **Sources**, **Mesh history** appears after two checks
when at least one family was configured or had a check failure. Select a mark
on any row to see how all networks looked at that check. The oldest check
comes first. Use the arrow keys to move one check at a time.

**Previous change** and **Next change** skip checks where every row stayed
the same. If two networks changed at once, the chart counts one change
and shows a before-and-after arrow on both rows. The first check has no
earlier state to compare. When the only change is at the newest check,
choose **Before change** to see how things looked one check earlier.

An older selection stays at the same time until it leaves the chart.
Choose **Show latest** or move the slider to the end to follow new checks
as they arrive. Each column represents one
check, so spacing does not measure elapsed time. The labels show the
state at the selected time. A hollow **Loaded only** mark means Home
Assistant loaded the integration. It tells you nothing about radio health.
The time beside **Receiver reports** shows when the current reports were
updated while you browse earlier checks.

Multiple transports from one Matter server share a single history row.
Mixed bridge results and incomplete entry coverage show as partial.
Use **Receiver reports** for the latest per-bridge detail. History stores
only check times and family states. It holds up to 40 checks over 20
minutes in memory. A 75-second gap, a backward elapsed clock or a wall
clock change exceeding two seconds relative to elapsed time starts a new
window. Disabling mesh diagnostics clears the chart on reload.

### When observation is interrupted

After a detected host suspend, the Receiver reports table shows one stale row each
for Zigbee, Z-Wave, Matter and the Thread router. The previous values,
server aliases and transport breakdown disappear along with the chart.
The panel leaves the check age blank because a paused clock cannot
establish how long the host slept.

The next scheduled check starts a new chart. If suspend interrupts a
check, the reader drops the whole pass and skips the remaining providers.
The attempt still counts toward the 30-second interval. A dashboard
refresh cannot trigger a replacement check.

[Linux timekeeping](https://docs.kernel.org/core-api/timekeeping.html)
and [Python's boot clock](https://docs.python.org/3/library/time.html#time.CLOCK_BOOTTIME)
explain how the shared clock detects sleep. Without a usable boot clock,
the ordinary 75-second monotonic limit still applies and sleep detection
cannot be guaranteed.

The new check describes what Home Assistant can see in its existing
[ZHA](https://www.home-assistant.io/integrations/zha/),
[Z-Wave JS](https://www.home-assistant.io/integrations/zwave_js/),
[Matter](https://www.home-assistant.io/integrations/matter/) and
[OpenThread Border Router](https://www.home-assistant.io/integrations/otbr/)
integrations. A companion may retain a value across sleep. A new check
cannot establish that the radio sampled it again.

[Unit tests](../tests/test_mesh_observations.py) interrupt each provider
in turn. [Isolated Core tests](../tests/mesh_ha_smoke.py) exercise full
and summary WebSocket responses with simulated suspend and native cache
models. [Panel tests](../tests/panel.test.mjs) check that old values and
the chart cursor disappear together. [Source receipts](evidence/meshresume/receipts.json)
record the reviewed documentation.

### Limits

The reader runs at most once every 30 seconds and expires a check at 75
seconds. It processes up to four enabled entries per integration. For each
Z-Wave JS entry, Home Assistant supplies the registered devices for that
entry. The reader examines at most 256 of them. A device can point to
its controller even when the controller comes later in the list. The reader
follows one link at most, checks each candidate once and ignores disabled
devices and links to other entries. If it reaches the limit without finding
the controller and more devices remain, the report marks the check as partial.

The first loaded Matter server can contribute up to 256 nodes and 4,096
endpoints across available nodes. The client's public `get_nodes()` copies
the whole list. Until it offers a public count, the reader checks the size
of its private `_nodes` mapping before requesting that list. It skips
properties and checks the count again before reading any endpoints.
If either limit is exceeded, the report marks the check as partial and
omits readings.
See [large bridge checks](evidence/matter-replay/README.md#large-bridges). A client
without the expected cache shape is unavailable. Z-Wave and Matter aliases are local to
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

See the [OBS-2 verification record](evidence/obs-2/README.md) for the tested versions and private cache dependencies.

[radio-telemetry]: ../README.md#passive-telemetry-from-other-radios

## Sources

[1] <https://raw.githubusercontent.com/home-assistant/home-assistant.io/current/source/_integrations/zha.markdown>

[2] <https://raw.githubusercontent.com/home-assistant/core/2026.12.2/homeassistant/components/zwave_js/api.py>

[3] <https://raw.githubusercontent.com/zwave-js/zwave-js/9ae94eb3a8332b71f10139199d3739c4fa0ad678/docs/api/controller.md>

[4] <https://pypi.org/pypi/matter-python-client/1.6.1/json>

[5] <https://raw.githubusercontent.com/home-assistant/core/2026.12.2/homeassistant/components/otbr/__init__.py>

This product includes software developed by UncleCode (https://x.com/unclecode) as part of the Crawl4AI project (https://github.com/unclecode/crawl4ai).
