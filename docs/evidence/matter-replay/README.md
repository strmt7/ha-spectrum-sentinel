# Matter cache replay

Developers can test a hardware integration at several boundaries. Home Assistant
[recommends exercising Core with the device library mocked](https://contributors.home-assistant.io/core/development/tests/).
Here we also run the installed Matter library against reduced public caches.
A [simulated Matter application](https://project-chip.github.io/connectedhomeip-doc/examples/all-devices-app/docs/testing.html)
can exercise interactions separately. [Device tests](https://project-chip.github.io/connectedhomeip-doc/testing/yaml.html)
still need a device under test. This replay covers cache interpretation only.
It establishes no hardware, radio timing, interoperability or certification result.

## What was replayed

[Home Assistant Core 2026.12.2, pinned nodes directory](https://github.com/home-assistant/core/tree/9bb855bb1b7c3ac0427c71e3f6a77af9b6a27dcd/tests/components/matter/fixtures/nodes)
contains 137 JSON examples including mocks. We checked each Git blob and
reconstructed directory tree `5e465cda25bcc78c1ab705e561f1becdffa08580`.
[profiles.json](profiles.json) is a modified projection of that work by the
Home Assistant Core contributors under the [Apache License 2.0](LICENSE.txt).
Only availability and nine endpoint-zero diagnostic fields survive. Identical
inputs share a record and a count. Absent keys remain absent, explicit nulls
remain null, and zero is a value. The projection omits names, IDs, topology,
timestamps and other attributes. It cannot reproduce the full device.

| Observations per input | Inputs |
| --- | ---: |
| No usable fields | 61 |
| Thread only | 41 |
| Wi-Fi only | 21 |
| Ethernet only | 3 |
| Thread and Ethernet | 6 |
| Wi-Fi and Ethernet | 5 |

These counts describe the source files, including one unavailable node.
They are neither a success rate nor an estimate of the installed base.
[Home Assistant describes multiple Matter transports](https://www.home-assistant.io/integrations/matter/).
Clusters can coexist. A counter cannot establish the active route.

## Field contracts

Paths below omit the endpoint prefix. See the pinned Connected Home over IP
definitions for [Thread](https://github.com/project-chip/connectedhomeip/blob/bcf4ac1745391d9aef781578934908097cca1ce4/src/app/zap-templates/zcl/data-model/chip/thread-network-diagnostics-cluster.xml),
[Wi-Fi](https://github.com/project-chip/connectedhomeip/blob/bcf4ac1745391d9aef781578934908097cca1ce4/src/app/zap-templates/zcl/data-model/chip/wifi-network-diagnostics-cluster.xml)
and [Ethernet](https://github.com/project-chip/connectedhomeip/blob/bcf4ac1745391d9aef781578934908097cca1ce4/src/app/zap-templates/zcl/data-model/chip/ethernet-network-diagnostics-cluster.xml).
The reader checks exact integer types and retains independent ranges.

| Attribute paths | Reader policy |
| --- | --- |
| 53/0 | Thread channels 11 through 26 |
| 53/36, 53/38, 53/54 | Unsigned 32-bit CCA, busy channel and frame check sequence error counts |
| 54/3 | Positive channel number excluding the nullable 16-bit sentinel. No band inference |
| 54/4 | RSSI from −120 through 0 dBm |
| 54/5, 54/6 | Lost and received beacon counters excluding the nullable 32-bit sentinel |
| 55/2 | Unsigned 64-bit RX packet counter, presence only |

The public examples include only one numeric lost beacon count (zero)
and no numeric received beacon counts. Synthetic cases exercise both
counters, malformed values, extreme integers and channel truncation.

## Large bridges

[Home Assistant](https://www.home-assistant.io/integrations/matter/#using-a-matter-bridge)
can see multiple devices through one bridge. [Silicon Labs](https://docs.silabs.com/matter/2.3.0/matter-bridge/readme-overview)
describes the endpoint mapping. The [ESP32 example](https://github.com/project-chip/connectedhomeip/blob/master/examples/bridge-app/esp32/README.md)
supports adding and removing endpoints, and [Canonical's example](https://github.com/canonical/matter-mqtt-bridge)
makes the count configurable. None of these examples establishes a typical
installation size.

Previously a single node with 17 endpoints suppressed every reading from
its server. The reader now pools the same maximum of 256 × 16 endpoint
visits per server. It checks sizes before walking any endpoint map.
A node can use spare capacity. Unavailable nodes count toward the node
limit but consume no endpoint allowance. Retained endpoint objects on an
available node count toward the limit even if their attributes have gone.
Only current attributes contribute readings. A changing map that yields
more or fewer keys than declared makes the server unavailable.

The pinned public inputs have at most 13 distinct endpoints with a Device
Type List (paths ending in `/29/0`) per file. We therefore also use
synthetic inputs.

- [Unit tests](../../../tests/test_mesh_observations.py) combine a large
  node and a small one in both orders. At 4,096 endpoints both contribute.
  At 4,097 the result is partial with no measurements. Shrinking the map
  restores coverage. Multiple CCA values on a node still count as one report.
- [Isolated Core tests](../../../tests/mesh_ha_smoke.py) construct a
  33-endpoint node with the real client and check administrator WebSocket
  output alongside Thread and Ethernet reports. A separate node loses
  and regains an RSSI value while the client retains the endpoint objects.
  These tests model the cache shape without commissioning a bridge.

We reviewed `matter_server/client/models/node.py` in the
[1.6.1 wheel](https://pypi.org/project/matter-python-client/1.6.1/)
with SHA-256 `d7d82da4be17dc1c6c100cdf4bdb2a379e0f6df6d3846a61ddae42ca94f4ffe8`.
[Bridge research receipts](bridge-receipts.json) record the four
Crawl4AI reads and their digests. The attribution below applies.

## Reproduce

With an unmodified LF checkout of the linked Core commit, run from this
repository with the last argument pointing at the complete directory.

```sh
python -B tests/matter_replay.py /path/to/core/tests/components/matter/fixtures/nodes
python -B -m unittest discover -s tests -p test_mesh_observations.py
```

The first command verifies the directory before parsing and compares the
projection. The second runs offline. Both the unit suite and the existing
isolated Core mesh job check the frozen file digest and compare all 52
distinct profiles against exact expected rows and weighted totals. The
native model receives a synthetic root descriptor. A separate synthetic
cache exercises administrator WebSocket output and opt-out. Revisit the
tree, field domains, projection and expected results together on updates.

[Research receipts](receipts.json) record four successful isolated
Crawl4AI HTTP reads with robots checks and SHA-256 digests of the provider
records. Git objects and schema files used native GitHub API responses.
This product includes software developed by UncleCode (https://x.com/unclecode)
as part of the Crawl4AI project (https://github.com/unclecode/crawl4ai).
