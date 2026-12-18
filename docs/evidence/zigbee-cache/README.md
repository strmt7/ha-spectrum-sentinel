# Zigbee packet types and coordinator settings

A synthetic native packet carrying −68 dBm and LQI 100 reproduced a false
`no_data` result on the previous reader. Both values survived the packet
and ZHA cache. Both failed the exact Python integer check because zigpy
uses signed and unsigned subclasses of `int`.

## Where the values come from

[Home Assistant](https://www.home-assistant.io/connectivity/zigbee/) supports
multiple coordinator families through [zigpy](https://github.com/zigpy/zigpy).
The [packet definition](https://github.com/zigpy/zigpy/blob/77107ead91820b568fd8a39e1825c2d5e5735eee/zigpy/types/named.py#L620-L670)
declares signed 8-bit RSSI and unsigned 8-bit LQI.
[Device.packet_received](https://github.com/zigpy/zigpy/blob/77107ead91820b568fd8a39e1825c2d5e5735eee/zigpy/device.py#L1641-L1655)
updates them independently before duplicate filtering. If a later packet
omits one field, the previous value can remain in the cache.
[ZHA's device properties](https://github.com/zigpy/zha/blob/da12a4382fb202dd79d8ece67921dbf60ba06fac/zha/zigbee/device.py#L575-L590)
forward these values. The last two values can come from different packets.

| Library in the isolated Core image | Evidence used |
| --- | --- |
| [zigpy-znp 1.1.2](https://github.com/zigpy/zigpy-znp/blob/c91e7a55ca1d44f9059e1889886e22be5831b29f/zigpy_znp/zigbee/application.py#L552-L568) | The incoming message can supply LQI without RSSI. The test decodes using the callback schema's LQI type |
| [zigpy-deconz 1.1.2](https://github.com/zigpy/zigpy-deconz/blob/1062c1cdd555eb33969ebeb3ab0942e67649a87f/zigpy_deconz/api.py#L755-L774) | The driver forwards LQI and RSSI. The test decodes the signed and unsigned types from the same synthetic byte |
| [bellows 1.3.0](https://github.com/zigpy/bellows/blob/5293dcb158676dc456ce6d716de263c2d440ba93/bellows/zigbee/application.py#L428-L447) | The driver can populate the coordinator channel and transmit setting. The test constructs native network parameters and packet fields |

The reader accepts plain integers and only the expected zigpy classes.
RSSI retains the existing −128 through 0 dBm display policy. LQI accepts
0 through 255. Each range has its own count of cached device entries.
Neither count establishes how many devices are reachable. The
[ZHA interpretation guide](https://www.home-assistant.io/integrations/zha/#how-to-interpret-rssi-and-lqi-values)
explains stack differences. For example, [Silicon Labs](https://docs.silabs.com/zigbee/6.9/zigbee-stack-api/message-h)
describes last-hop RSSI. Avoid mapping LQI to a universal signal percentage.

## Configuration and measurement

The optional [gateway state](https://github.com/zigpy/zha/blob/da12a4382fb202dd79d8ece67921dbf60ba06fac/zha/application/gateway.py#L758-L760)
exposes [cached network information](https://github.com/zigpy/zigpy/blob/77107ead91820b568fd8a39e1825c2d5e5735eee/zigpy/state.py#L100-L120).
Show only a channel in 11–26 and a transmit setting within the pinned
[zigpy configuration range](https://github.com/zigpy/zigpy/blob/77107ead91820b568fd8a39e1825c2d5e5735eee/zigpy/config/__init__.py#L185-L207)
of −10 through 20 dBm. The reader accepts a nonnegative typed unsigned
setting within that range. It never wraps a byte such as 255 to −1.
A missing or incompatible setting stays absent. No channel mask, network
identifier, key or topology is projected.

Settings can appear in Receiver paths with **No readings reported**.
They cannot activate a report, demonstrate actual radiated power, assign a
channel to an older device reading, or trigger a live alarm. Cache expiry
hides both settings and measurements.

## Devices with readings

The administrator preview and Receiver paths count distinct ZHA cache
entries that supply RSSI, LQI or both. For example, three RSSI entries
and seven LQI entries with two in common give **eight devices with
readings**. Each contributes once. A [router or end device](https://www.home-assistant.io/connectivity/zigbee/)
can have a cached reading even if it is currently unreachable. The
[logical type](https://docs.silabs.com/zigbee/8.2.2/zigbee-fundamentals/03-network-node-types)
does not establish which device forwarded a packet.

The optional `device_roles` field groups these entries into routers,
end devices and unclassified entries. An absent or reserved descriptor
does not discard a valid reading. The summary appears only when at least
one contributing entry has a known non-coordinator role. Its total must
be at least the larger field count and at most their sum or 256, whichever
is lower. A device map yielding more or fewer values than its declared
size invalidates the check. No address, route or descriptor is exported.

The old reader touched [ZHA's cached coordinator flag](https://github.com/zigpy/zha/blob/da12a4382fb202dd79d8ece67921dbf60ba06fac/zha/zigbee/device.py#L1405-L1411).
Python's [cached_property](https://docs.python.org/3/library/functools.html#functools.cached_property)
writes its result onto the instance, even when the descriptor is absent.
ZHA [invalidates the flag on replacement](https://github.com/zigpy/zha/blob/da12a4382fb202dd79d8ece67921dbf60ba06fac/zha/zigbee/device.py#L390-L416).
An in-place descriptor change can occur in a fixture without replacement.
The reader now follows [the public device getter](https://github.com/zigpy/zha/blob/da12a4382fb202dd79d8ece67921dbf60ba06fac/zha/zigbee/device.py#L485-L488)
to the [current node descriptor](https://github.com/zigpy/zigpy/blob/77107ead91820b568fd8a39e1825c2d5e5735eee/zigpy/device.py#L806)
on each check. It excludes known coordinators. The [three-bit type](https://github.com/zigpy/zigpy/blob/77107ead91820b568fd8a39e1825c2d5e5735eee/zigpy/zdo/types.py#L62-L65)
defines coordinator, router and end device as 0, 1 and 2. Codes 3–7
remain unclassified. See the [research receipts](role-receipts.json).

## Reproduction and limits

The [isolated Core job](../../../tests/mesh_ha_smoke.py) pins ZHA and
zigpy 2.5.2. It passes 256 LQI-only and 256 paired synthetic inputs through
the native packet and device cache. It stops before payload processing.
It checks wrong signedness, later omissions, administrator output, opt-out
and recovery. It also decodes all eight logical type codes and checks that
reading the native device leaves its coordinator flag untouched. The [unit suite](../../../tests/test_mesh_observations.py)
also checks built-in integers, invalid types, coordinator exclusion and
missing configuration. The browser fixture checks a 320 CSS pixel viewport
at 125% root text.

These are software boundary tests. They do not emulate the complete
serial protocol or qualify any adapter. The paired cases cover each byte
code once per field, not every combination of two bytes.

[Research receipts](receipts.json) record isolated robots-checked Crawl4AI
reads with SHA-256 digests of the local provider records. Pinned source
files came from GitHub's contents API with Git blob verification.
The ZNP release uses the tag `v1.1.2`, including the prefix.
This product includes software developed by UncleCode (https://x.com/unclecode)
as part of the Crawl4AI project (https://github.com/unclecode/crawl4ai).
