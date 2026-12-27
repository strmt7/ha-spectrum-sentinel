# Comparative evidence for receiver diagnostics

## What similar tools actually do

- **SigRift** detects RF anomalies and classifies modulation. Its documented
  classifier was trained on synthetic signals.[1]
- **Sniff-Sight** links packets to an RF timeline using dedicated ESP32-S3
  capture hardware.[2]
- **ESP Wi-Fi Jam Detector** uses a dedicated ESP32-C5 with an MQTT bridge for
  Home Assistant.[3]
- **RF Sentinel** analyzes multiple protocols with receivers such as bladeRF
  and HackRF.[4]
- **Zigbee Sniffer** pauses Zigbee capture when the same radio is used for its
  spectrum view.[5]

This is a comparison of documented capabilities, not a ranking. Spectrum
Sentinel's peer workloads are read-only Home Assistant integration, honest
reporting of unattended coverage, and a small diagnostic payload. It does not
claim to outperform a dedicated analyzer in sensitivity, occupied bandwidth,
packet decoding, modulation classification, or detection accuracy.

## Measured: bytes to answer a Bluetooth receiver question

For each registered scanner, how many recent cache records did Home
Assistant select? How many included signal strength? How old is the
newest match and what is the strongest usable RSSI at that timestamp?

Both paths got the same synthetic cache with four registered scanners. Three
scanners had selected records, the fourth did not. Some records were too old
for either answer. The reference serialized full per-advertiser records using
Home Assistant Core 2026.12.2's own serializer.[6] A reference consumer decoded
those records and computed the same scanner answers. Its scanner inventory
was supplied separately and does not count toward the reference bytes. The
candidate serialized its entire receiver-path response, not just Bluetooth
rows, and included no synthetic device or scanner addresses.

| Records | Core JSON | Path JSON | JSON ratio | Core gzip | Path gzip |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 32 | 7,457 | 1,499 | 4.97× | 489 | 299 |
| 128 | 29,825 | 1,499 | 19.90× | 1,262 | 300 |
| 512 | 119,297 | 1,499 | 79.58× | 3,921 | 300 |
| 1,024 | 238,593 | 1,505 | 158.53× | 7,377 | 299 |
| 2,048 | 477,185 | 1,505 | 317.07× | 14,247 | 308 |

All sizes are bytes. JSON is compact UTF-8 with no message framing. Only
the two largest fixtures cleared 100×, and only before compression. An
application sending counts, ages and signals in a shared scanner order
could send the matched answer in 65 to 71 bytes. Ages alone take 18 bytes.
These hypothetical arrays have no stock Core endpoint. These measurements do not rank whole projects, the full
polling snapshot, CPU cost, field coverage, or capture quality.

The [original recency comparison](../benchmarks/results/bluetooth_payload_core_2026_12_2_recency.json)
used 1,256 bytes for the path response and 264 bytes compressed. Adding
three signals costs 57 bytes raw and 14 bytes compressed in these fixtures.
The [previous signal results](../benchmarks/results/bluetooth_payload_core_2026_12_2_signals.json)
used 1,313 bytes raw and 278 bytes compressed. Adding four counts costs
79 to 82 bytes raw and 10 to 15 bytes compressed. Adding the number with
signal strength to those [previous counts](../benchmarks/results/bluetooth_payload_core_2026_12_2_counts.json)
costs another 107 to 110 bytes raw and 10 to 15 bytes compressed.
The reference decoder independently checks both counts, ages and RSSI,
including records sharing a timestamp. Every selected record in these
fixtures had usable RSSI. The fourth scanner had no selected record.
The [cache tests](../tests/test_observations.py) exercise missing signals
and expiration separately.

The script fails if the scanner answers differ, a synthetic scanner or
advertiser address appears, the fixture exceeds 1,600 bytes of path JSON,
or the dense workloads fall below 100× in raw bytes. Run
`python3 -B -m benchmarks.bluetooth_payload` in the read-only, device-free
pinned Core image from the [verification workflow][workflow]. CI compares
the output with the [recorded JSON][results].

[workflow]: ../.github/workflows/verification.yml
[results]: ../benchmarks/results/bluetooth_payload_core_2026_12_2.json

## Other release gates and remaining comparisons

- **Non-interference:** The shared path uses existing metadata, with no radio
  control calls. Per-hardware throughput and power impact remain unmeasured.
- **Diagnostic honesty:** Tests separate stale checks, missing receivers,
  missing Bluetooth selections, and elevated measured power. Comparable
  field false-alarm and detection rates are not established.
- **Delivery:** Core and Marketplace lifecycle tests include bad archive
  rollback on amd64 and arm64. They do not establish catalog approval or
  exercise browser GitHub sign-in on a working installation.
- **Forecast quality:** The public-data pilot failed the promotion gate
  against persistence and single-source baselines. It stays offline, and
  no advantage is established for held-out homes or receiver families.

## Sources

[1] <https://github.com/SigRift/SigRift/blob/d1bd0405b4dc3cc6aed90e1b67b3fb9d39b24327/docs/detection-coverage.md>
[2] <https://github.com/z2labs/Sniff-Sight/blob/f9d64cba0ad6876d7daac2a378a30b964e30d538/README.md>
[3] <https://github.com/TheDigital1/ESP-WiFi-Jam-Detector/blob/0f259af3e42f5f8ae6e20409cfb9b2f8a4839db8/README.md>
[4] <https://github.com/rtg-engineering/rf-sentinel/blob/def9c2f197d2a2fcbc2b187eb39cf7e081b59451/README.md>
[5] <https://github.com/micgresham/zigbee-sniffer/blob/6ca8ed9c706c1464e5937d3005247bb03ab93473/docs/user-guide.md>
[6] <https://github.com/home-assistant/core/blob/2026.12.2/homeassistant/components/bluetooth/websocket_api.py>
