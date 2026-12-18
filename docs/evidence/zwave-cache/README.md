# Reading cached Z-Wave JS statistics

The [Home Assistant integration](https://www.home-assistant.io/integrations/zwave_js/)
uses a Z-Wave JS server. Sentinel reads only the statistics object already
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
