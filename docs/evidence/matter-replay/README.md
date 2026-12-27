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
| 53/1 | Cached Thread routing role, accepted with a valid channel on the same endpoint |
| 53/36, 53/38, 53/54 | Unsigned 32-bit CCA, busy channel and frame check sequence error counts |
| 54/2 | Nullable Wi-Fi version enum, accepted only with valid 54/3 on the same endpoint |
| 54/3 | Positive channel number excluding the nullable 16-bit sentinel. No band inference |
| 54/4 | RSSI from −120 through 0 dBm |
| 54/5, 54/6 | Lost and received beacon counters excluding the nullable 32-bit sentinel |
| 55/2 | Unsigned 64-bit RX packet counter, presence only |

The public examples include only one numeric lost beacon count (zero)
and no numeric received beacon counts. Synthetic cases exercise both
counters, malformed values, extreme integers and channel truncation.

## Reported Wi-Fi versions

[profiles-with-version.json](profiles-with-version.json) is a second
modified projection of the same 137 Home Assistant Core inputs under the
[Apache License 2.0](LICENSE.txt). It adds endpoint-zero Wi-Fi version
to the original nine paths, splitting one group for 53 distinct profiles.

In 34 available examples, the version code is 3 (802.11n). Eight of those
have null channel and RSSI fields. The reader therefore requires a valid
channel on the same endpoint before including a version. This conservative
choice leaves 26 contributing examples. The fields can have different
sample times. A version alone never creates a diagnostic report, and
missing or unknown versions never suppress channel or RSSI readings.

The pinned Wi-Fi schema above has Git blob
`c09c011c486582de84feff32e57017efcd0185c5`. Codes 0 through 6 map in order
to 802.11a, b, g, n, ac, ax and ah. See the [generated enum](https://docs.rs/matter-kit/latest/src/matter_kit/clusters/generated/wi_fi_network_diagnostics.rs.html#263-278),
[attribute definition](https://pkg.go.dev/thingfabric.dev/go-fabric/cluster/spec/wifinetworkdiagnostics)
and [cluster guide](https://matter-learn.flyooo.uk/en/clusters/wifi-network-diagnostics/).
The [ESP32 provider](https://github.com/project-chip/connectedhomeip/blob/bcf4ac1745391d9aef781578934908097cca1ce4/src/platform/ESP32/DiagnosticDataProviderImpl.cpp#L77-L88)
selects among flags in an access point record. A reported version cannot
establish actual throughput, active route, band or hardware limits.

The optional administrator field `wifi_versions` holds up to seven
ordered pairs of version code and reporting node count. A node contributes
once per version and can contribute several versions through different
endpoints. Counts cover all valid channels before display truncation.
The reader exports no version-to-channel pairing or node identity.
Tests cover all 256 byte values, malformed types, missing channels,
multiple endpoints, unavailable nodes and stale rows. Only the n code
has a numeric example in this public corpus.

## Cached Thread roles

A sleepy end device can normally sleep between checks with its parent.
A router-eligible end device can become a router. A cached role cannot
establish current connectivity, the active route or which device provides
[border routing](https://www.home-assistant.io/integrations/thread/).
[OpenThread explains the distinction](https://openthread.io/guides/thread-primer/node-roles-and-types)
between the role within a partition and connectivity to another network.

[profiles-with-roles.json](profiles-with-roles.json) is a third modified
projection of the same 137 Home Assistant Core inputs under the
[Apache License 2.0](LICENSE.txt). Adding endpoint-zero `53/1` to the version
projection yields 58 distinct profiles. The following counts are weighted
by the number of inputs in each profile.

| Cached role | Code | Available inputs with a valid channel |
| --- | ---: | ---: |
| Unassigned | 1 | 0 |
| Sleepy end device | 2 | 18 |
| End device | 3 | 1 |
| Router-eligible end device | 4 | 7 |
| Router | 5 | 16 |
| Leader | 6 | 0 |

Six available inputs have a null role and 88 omit the field. One more input
is unavailable. The [pinned Thread schema](https://github.com/project-chip/connectedhomeip/blob/bcf4ac1745391d9aef781578934908097cca1ce4/src/app/zap-templates/zcl/data-model/chip/thread-network-diagnostics-cluster.xml#L31-L40)
has blob `51e8542b6cc6e370e75a264d24574eadb8ad33c4`. See also the
[generated enum](https://docs.rs/matter-kit/latest/matter_kit/clusters/generated/thread_network_diagnostics/enum.RoutingRoleEnum.html),
[role definitions](https://matter-learn.flyooo.uk/en/clusters/thread-network-diagnostics/)
and [research receipts](role-receipts.json). Code 0 means unspecified
and contributes no role. Unknown codes leave other diagnostics intact.

The administrator snapshot adds optional `thread_roles` pairs of role code
and reporting node count. A node counts once per distinct role per server.
A bridge can contribute more than one role, so adding counts can overstate
the number of nodes. Roles and channels can have different measurement
times. Only a cached channel from 11 through 26 on that same endpoint
allows the additional role lookup. The integration sends no request,
reads no network credentials or topology tables, and exports no node IDs
or association between a role and a particular channel. Stale reports
and history omit the role counts.

### Thread retry counters considered

Thirty available examples contain numeric values at 53/33 through 53/35.
[OpenThread](https://openthread.io/reference/struct/ot-mac-counters)
and [Silicon Labs](https://docs.silabs.com/openthread/2.4.2/openthread-api/ot-mac-counters)
distinguish retry attempts from packets reaching a retry limit. Direct
and indirect limits [can be configured](https://openthread.io/reference/config/group/config-mac)
and have [separate accessors](https://openthread.io/reference/group/api-link-link).
The aggregate cache lacks per-counter timing, identity continuity and
reset evidence required by [OBS-2](../../implementation-plan.md#obs-2-zigbee-z-wave-thread-and-matter).
This change leaves those counters out. [Research receipts](version-receipts.json)
record the eight page reads. The crawler attribution below applies.

## Which nodes contributed

In Overview and Receiver paths, a number beside a Matter reading counts
available nodes on that server that supplied a usable value for that field.
For example, four nodes may supply a Wi-Fi channel while only two supply
signal strength. A range can also come from two endpoints on a single node.
Do not add counts across fields or use one field's count as a denominator
for another. Even equal counts can describe different groups.

[Google's data model](https://developers.home.google.com/matter/primer/device-data-model)
and [Silicon Labs' description](https://docs.silabs.com/matter/2.5.2/matter-api-reference/sld288-matter-fundamentals-data-model-index)
explain how endpoints belong to nodes. [Home Assistant](https://www.home-assistant.io/integrations/matter/#using-a-matter-bridge)
can expose several devices through a [single bridge](https://docs.silabs.com/matter/2.3.0/matter-bridge/readme-overview).
The counts describe the cache at check time. They cannot establish
the number of physical radios, sample times or the active transport.

The [replay](../../../tests/matter_replay.py) checks all three sets of profiles
individually and expands each set into one synthetic server
with 137 nodes, one per pinned input. The following expected counts come
from the available inputs with a numeric value at the corresponding path.

| Transport | Field | Receiver path key | Nodes |
| --- | --- | --- | ---: |
| Thread | Channel | `channel_reports` | 42 |
| Thread | CCA errors | `cca_reports` | 30 |
| Thread | Busy channel errors | `busy_reports` | 30 |
| Thread | FCS errors | `fcs_reports` | 30 |
| Wi-Fi | Channel | `channel_reports` | 26 |
| Wi-Fi | RSSI | `rssi_reports` | 26 |
| Wi-Fi | Lost beacons | `beacons_lost_reports` | 1 |
| Wi-Fi | Received beacons | `beacons_received_reports` | 0 |
| Ethernet | RX counter present | `wired_reports` | 14 |

Each valid endpoint can extend the range. Each node increments a field
at most once. A numeric zero contributes. A missing, invalid or null
value does not. Channel counts cover the full set before the Wi-Fi
display limit. A count of zero in this table means no usable value.
New fields are optional on version 1 rows and absent without a reading.
The existing Thread `cca_reports` can still be zero. No node identifier
or new history field is transmitted.

[Tests](../../../tests/test_mesh_observations.py) include a two-endpoint
bridge among 256 nodes and reverse the input order. The [Core harness](../../../tests/mesh_ha_smoke.py)
also checks counts through the administrator summary. The phone fixture
uses deliberately different counts and synthesized beacon values.
[Research receipts](node-receipts.json) use the crawler credited below.

## Nodes by channel

A [Matter node](https://developers.home.google.com/matter/primer/device-data-model)
can have [multiple endpoints](https://docs.silabs.com/matter/2.3.0/matter-bridge/readme-overview).
For each available node, collect distinct channel numbers separately for
Thread and Wi-Fi. Each number gains one count per node. A bridge can
contribute to several bars. A channel number alone cannot identify a
network, a frequency band or a source of interference.

The [replay](../../../tests/matter_replay.py) checks all three projections
of the same 137 examples. Counts describe the pinned files only.

| Transport | Nodes reporting a channel | Channel → node count |
| --- | ---: | --- |
| Thread | 42 | 11 → 2, 15 → 8, 20 → 1, 25 → 31 |
| Wi-Fi | 26 | 1 → 5, 3 → 1, 6 → 11, 10 → 1, 11 → 8 |

With multiple channels the optional `channel_nodes` pairs follow the
order of `channels` on a current administrator row. Each bar starts at
[zero](https://service-manual.ons.gov.uk/data-visualisation/chart-types/bar-charts)
and ends at the server's `channel_reports` total for that transport,
even when only the lowest 16 Wi-Fi channels fit. Each
[meter](https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Elements/meter)
gives the count and total in words for screen readers. Older reports
keep their channel list. No additional attribute reads are required.

## Wi-Fi signal by channel

The [Matter Wi-Fi Diagnostics schema](https://github.com/project-chip/connectedhomeip/blob/8f6d27359df5de799ecdf4ff287028dd1c7a59af/src/app/zap-templates/zcl/data-model/chip/wifi-network-diagnostics-cluster.xml#L81-L82)
allows both channel and RSSI to be null. [Attributes can update independently](https://developers.home.google.com/matter/primer/interaction-model-reading).
The reader pairs `54/3` and `54/4` only within the same endpoint during one
cache check. That gives the channel context of a cached reading, without
establishing the channel at the instant the signal was measured.

The [Core 2026.12.3 fixture directory](https://github.com/home-assistant/core/tree/88cf139e2cae5a6b00e7c4ee747b0cf28178b572/tests/components/matter/fixtures/nodes)
has the same Git tree as the pinned inputs above. All three projections
give the following results for the same 26 available inputs with a pair.

| Wi-Fi channel | Inputs with a pair | RSSI in dBm |
| ---: | ---: | ---: |
| 1 | 5 | −73 to −36 |
| 3 | 1 | −56 |
| 6 | 11 | −88 to −45 |
| 10 | 1 | −85 |
| 11 | 8 | −66 to −41 |

On a current administrator row, `channel_rssi_dbm` contains ordered groups
of channel number, contributing nodes, minimum dBm and maximum dBm.
A bridge can extend a range several times but adds one node per channel.
Only the lowest 16 displayed channels qualify. With both fields present,
an empty list means no pairs on those channels. An absent list supplies
no pairing evidence, including on older servers. The overall range still
includes signals without a channel. Neither history nor the administrator
row receives endpoint identifiers.

The [UniFi Environment view](https://help.ui.com/hc/en-us/articles/32064585817495-WiFi-Troubleshooting-Guide)
also keeps channels and signals together. We keep the original dBm values
because [percentage conversions vary](https://www.intuitibits.com/2016/03/23/dbm-to-percent-conversion/).
We left out [CurrentMaxRate](https://github.com/project-chip/connectedhomeip/blob/8f6d27359df5de799ecdf4ff287028dd1c7a59af/src/app/zap-templates/zcl/data-model/chip/wifi-network-diagnostics-cluster.xml#L122).
Of the 136 available inputs, 118 omit `0/54/11` and 18 have null there.
Those inputs give no numeric rate to validate.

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
three projections. The second runs offline. Both the unit suite and the
isolated Core mesh job check the three file digests and compare all sets
of profiles against exact expected rows and weighted totals. The
native model receives a synthetic root descriptor. A separate synthetic
cache exercises administrator WebSocket output and opt-out. Revisit the
tree, field domains, projection and expected results together on updates.

[Research receipts](receipts.json) record four successful isolated
Crawl4AI HTTP reads with robots checks and SHA-256 digests of the provider
records. Git objects and schema files used native GitHub API responses.
This product includes software developed by UncleCode (https://x.com/unclecode)
as part of the Crawl4AI project (https://github.com/unclecode/crawl4ai).
