# Reading cached Z-Wave JS statistics

The [Home Assistant integration](https://www.home-assistant.io/integrations/zwave_js/)
uses a Z-Wave JS server. Sentinel reads the statistics and controller settings already
supplied to a loaded, connected client. A USB stick and a remote server can
share this interface. The reader neither opens a serial port nor asks
the controller to refresh RSSI. The upstream [controller request](https://github.com/zwave-js/zwave-js/blob/da478e863e59e8148daf8af6696ad05c9f5c2be2/packages/zwave-js/src/lib/controller/Controller.ts#L9262-L9328)
would send a message and may depend on recent transmissions. That request
belongs to the driver.

## Three different kinds of evidence

- **Cached background** is the driver's last per-channel RSSI in dBm.
  The [serial response](https://github.com/zwave-js/zwave-js/blob/da478e863e59e8148daf8af6696ad05c9f5c2be2/packages/serial/src/serialapi/misc/GetBackgroundRSSIMessages.ts)
  supplies two channels and can include two more. Indices are local
  to the driver. Do not assign frequencies or infer the active region.
- **Driver average** is an exponential moving estimate. The upstream
  [RSSI implementation](https://github.com/zwave-js/zwave-js/blob/da478e863e59e8148daf8af6696ad05c9f5c2be2/packages/core/src/definitions/RSSI.ts)
  can retain an earlier average or use a substitute for an error code.
  An initial unavailable value can even produce zero. Averages appear
  only alongside numeric current readings on the same channel. Prior
  substitutions may still affect the estimate. A driver update time
  uses the server clock in Unix milliseconds. The panel formats that
  time locally and accepts only 13-digit integers to reject seconds
  and implausible units. It is not the physical sample time or a
  guarantee of freshness. The HA cache check is timed separately.
- **Controller link** reports cumulative counts since driver start or
  reset. Rejections (NAK), collisions (CAN), missing acknowledgements,
  late responses and late callbacks concern communication with the
  controller. They cannot establish RF collisions, packet loss on a
  particular route or the cause of an outage. See the upstream
  [statistics definitions](https://github.com/zwave-js/zwave-js/blob/da478e863e59e8148daf8af6696ad05c9f5c2be2/packages/zwave-js/src/lib/controller/ControllerStatistics.ts).

| Signed code | Interpretation in the pinned driver |
| --- | --- |
| −128 through +124 | Numeric dBm. This is the parser domain, not a calibrated range for every adapter |
| 125 | No signal detected on this channel |
| 126 | Receiver saturated |
| 127 | Reading unavailable |

The driver source notes uncertainty around reserved positive values on
some controllers. Treat surprising readings as driver reports only.
None of these values controls the live power alarm. For context on physical
variation see the [placement guide](https://github.com/zwave-js/zwave-js/blob/da478e863e59e8148daf8af6696ad05c9f5c2be2/docs/troubleshooting/first-steps.md)
and [Home Assistant's adapter example](https://www.home-assistant.io/connect/zwa-2/).

## Long Range controller settings

A controller can support [both mesh and Long Range devices](https://www.home-assistant.io/connect/zwa-2/).
[Home Assistant](https://www.home-assistant.io/connectivity/z-wave/) describes
the direct connection used by Long Range. A cached capability does not
identify a device's network, current channel occupancy or effective range.
A transmit limit cannot establish actual radiated or received power.

The administrator can inspect controller settings on Receiver paths.
When no measurements exist, Overview can show these under Integration
status with **No readings reported**. A controller with statistics
shows settings separately from background RSSI. Missing support stays
unknown. Explicit false is a driver report, including on controllers
where [the driver determines support at startup](https://github.com/zwave-js/zwave-js/blob/da478e863e59e8148daf8af6696ad05c9f5c2be2/packages/zwave-js/src/lib/controller/Controller.ts#L1278-L1283).
Settings disappear on disconnect, expiry or replacement without the fields.

[Z-Wave JS Server 3.13.0](https://github.com/zwave-js/zwave-js-server/blob/92aaa8e84890fc93e822da23ece038383e4c42d3/src/lib/state.ts#L1056-L1080)
adds fields in stages. The [Python client 0.75.0](https://pypi.org/project/zwave-js-server-python/0.75.0/)
supports schema versions up to 52. Its controller retains the server
mapping on update. This is the source for optional `controller_info`
on version 1 receiver paths. Only the following fields are projected.

| Server schema | Cache fields | Display rule |
| --- | --- | --- |
| 35 | supportsLongRange | Exact boolean. Only true permits the other Long Range fields |
| 36 | longRangeChannel, supportsLongRangeAutoChannelSelection | [Code 0](https://github.com/zwave-js/zwave-js/blob/da478e863e59e8148daf8af6696ad05c9f5c2be2/packages/core/src/definitions/Protocol.ts#L114-L122) means unavailable in the configured region. Codes 1 and 2 mean A and B. Code 255 means Auto only with explicit [automatic selection support](https://github.com/zwave-js/zwave-js/blob/da478e863e59e8148daf8af6696ad05c9f5c2be2/packages/zwave-js/src/lib/controller/Controller.ts#L7811-L7822). No frequency mapping |
| 36 | maxLongRangePowerlevel | Cached LR transmit limit, in tenths of a dBm already converted to dBm by the driver |
| 47 | maxPayloadSize, maxPayloadSizeLR | Positive one-byte [Explorer and LR frame payload limits](https://github.com/zwave-js/zwave-js/blob/da478e863e59e8148daf8af6696ad05c9f5c2be2/packages/zwave-js/src/lib/controller/Controller.ts#L777-L787). These do not predict application throughput |

The [serial decoder](https://github.com/zwave-js/zwave-js/blob/da478e863e59e8148daf8af6696ad05c9f5c2be2/packages/serial/src/serialapi/capability/SerialAPISetupMessages.ts#L974-L1020)
reads signed 16-bit tenths. The driver setter accepts −10 to +20 dBm.
[Silicon Labs](https://docs.silabs.com/z-wave/7.24.3/z-wave-performance-report/overview)
also describes LR output up to +30 dBm in the US. The reader's conservative
display interval is −10 through +30 dBm. This is a validation choice,
not regulatory guidance or a statement that every controller can use it.
No command is sent to read, change or test these settings.

[Source receipts](long-range-receipts.json) cover five public pages.
The Python wheel SHA-256 was
`b91dcfdc0e4c71b8d686bef065fae1cb225dfb63b82b2d8de364e23cb53c66d0`.
The [native fixture](../../../tests/mesh_ha_smoke.py) checks all 256
channel codes and replacement with an older cache. The unit suite also
checks all 401 accepted power steps. The setup preview uses a synthetic
controller without statistics to verify the boundary with RF measurements.

## Reproduce the checks

Run `python -B -m unittest discover -s tests -p test_mesh_observations.py`
and `npm test` with the repository's test dependencies. The isolated Core
mesh job uses zwave-js-server-python 0.75.0. It exercises a four-channel
cache, a rejected replacement and two-channel statistics events across all
256 signed codes. It also checks the administrator snapshot and opt-out.
These synthetic inputs cover the software contract. They do not measure
an adapter or establish the availability of background RSSI on any model.

[Web receipts](receipts.json) identify the robots-checked isolated
Crawl4AI reads and SHA-256 digests of the local provider records. The
older troubleshooting URL returned HTTP 404. Its provider status was
null and the error has been shortened to remove local paths. The current
pinned guide succeeded. Source files came from GitHub's contents API
with Git blob verification. The Python model was inspected inside the
pinned, network-isolated Core container.

This product includes software developed by UncleCode (https://x.com/unclecode)
as part of the Crawl4AI project (https://github.com/unclecode/crawl4ai).
