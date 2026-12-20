# Choosing a radio monitor

Reviewed 18 December 2026. Choose Spectrum Observatory when the first question
is what your existing Home Assistant installation can already observe. A
second reason is to review what was known at the time of a measured rise
and which reports arrived later. Neither requires guessing a cause from
device counts. See [incident review](../../incident-review.md) and
[coverage continuity](../../observation-continuity.md).

For example, one adapter can return zero busy time while another returns
cached access points. The overview keeps both answers and links to the
contributing adapter. A missing measurement stays missing. The panel
does not take control of either radio. A separate live receiver is still
needed for RF power alerts.

See the [interface review](interface-review.md) for specific menus,
settings and decisions about the wording on Overview.

## Which projects to consider

| If the priority is… | Documented capabilities | Implication for Spectrum Observatory |
| --- | --- | --- |
| Operating SDRs from Home Assistant | [ha-sdr](https://github.com/8408323/ha-sdr) combines a receiver pool, waterfall and decoding. [HASDR](https://github.com/gigabytegrove/hasdr) supports multiple receivers, detection and rtl_433. | These are the closest alternatives. Prefer them for integrated tuner operation. Our receiver lifecycle remains external. |
| Decoded devices | [rtl_433](https://github.com/merbanan/rtl_433) decodes device protocols. [rtl_433 for HA](https://github.com/rtl-433-hass/rtl_433) brings local updates to HA. [RTL-Pulse](https://github.com/brandontict/rtl-pulse) offers a dashboard and MQTT discovery. | Use a decoder for payloads. An increase in power alone cannot identify a device. |
| Bluetooth location and sensors | [Bermuda](https://github.com/agittins/bermuda) estimates presence using proxies. [BLE Monitor](https://github.com/custom-components/ble_monitor) interprets passive sensor broadcasts. [OpenMQTTGateway](https://github.com/1technophile/OpenMQTTGateway) bridges multiple technologies. | Use these for device-level context. Our overview summarizes activity and available readings. |
| Dedicated interference diagnostics | [Sniff-Sight](https://github.com/z2labs/Sniff-Sight) correlates packets and spectrum. [Zigbee Sniffer](https://github.com/micgresham/zigbee-sniffer) supports capture and spectrum modes. [ESP Wi-Fi Jam Detector](https://github.com/TheDigital1/ESP-WiFi-Jam-Detector) uses a separate ESP32-C5 and MQTT. | Prefer dedicated hardware for packet timing. A cache observation alone cannot establish interference or intent. |
| Signal analysis | [SigRift](https://github.com/SigRift/SigRift) learns frequency baselines. [RF Sentinel](https://github.com/rtg-engineering/rf-sentinel) uses dedicated SDRs for protocol analysis. | No comparative detection or classification advantage established. |
| Receiver ecosystem | [SoapySDR](https://github.com/pothosware/SoapySDR) abstracts vendor modules. [SDR++](https://github.com/AlexandreRouma/SDRPlusPlus) offers modular radio sources. | Prefer existing driver ecosystems in a separate receiver process. A module listing does not qualify a radio. |

**One measured tradeoff.** The [Core fixture](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/50244596565)
at 2,048 synthetic Bluetooth records gave the same four scanner answers
in 1,256 bytes versus 477,185 for full records (264 versus 14,247 gzip).
The [method](../../comparative-evidence.md) compares representations for
one question. It measures neither another project nor overall link traffic,
latency, memory or RF sensitivity.

## Hardware architecture and qualification

1. **Reuse observations first.** [Bluetooth](https://www.home-assistant.io/integrations/bluetooth/)
   can contribute through the existing scanner infrastructure.
   [ZHA](https://www.home-assistant.io/integrations/zha/) diagnostics and
   [Thread](https://www.home-assistant.io/integrations/thread/) border router
   discovery answer different questions. [Matter](https://www.home-assistant.io/integrations/matter/)
   can use Ethernet, Wi-Fi or Thread. Never infer a measured channel from
   a protocol name or count a border router as an RF measurement.
2. **Use host drivers through stable interfaces.** Linux
   [cfg80211](https://docs.kernel.org/driver-api/80211/cfg80211.html)
   exposes optional survey fields. [Channel survey guidance](https://wireless.docs.kernel.org/en/latest/en/users/documentation/acs.html)
   distinguishes busy time, active time and noise. Keep driver and firmware
   maintenance with the host. A bundled driver collection cannot create
   a missing hardware counter or resolve access conflicts.
3. **Isolate optional acquisition.** The [ath9k](https://wireless.docs.kernel.org/en/latest/en/users/drivers/ath9k/spectral_scan.html)
   FFT format and [ath10k](https://wireless.docs.kernel.org/en/latest/en/users/drivers/ath10k/spectral.html)
   sample-count caveat illustrate why a single timer is inadequate.
   Future [IIO](https://docs.kernel.org/driver-api/iio/buffers.html) adapters
   must honor scan layout. [V4L2 SDR](https://docs.kernel.org/userspace-api/media/v4l/dev-sdr.html)
   requires a capture capability and negotiated format. [SigMF](https://sigmf.org/)
   can preserve recording metadata for offline tests. These references
   confer no live driver support.
4. **Test each path.** Exercise partial replies, permissions, zero, expiry,
   cancellation and reconnect with fixtures. Then verify exclusive ownership,
   deadlines, bounded duty cycle, independent shutdown, cooldown and recovery
   with the exact hardware, firmware and driver on an isolated bench. If
   shutdown cannot be verified, block reuse. No model can waive these gates.
   See [RX-2](../../receiver-architecture.md) and [the plan](../../implementation-plan.md).

## Scope and reproducibility

The [capture ledger](receipts.json) covers 26 reviewed pages and 17 excluded
attempts. It records SHA-256 of each local JSON response envelope, provider
version, outcome and extracted character count. Source text stays outside the
repository. The isolated HTTP crawler checked robots rules and TLS, followed
no redirects and used 18-second request and 26-second outer limits with no
external model. All 15 commit-tree requests were denied by robots rules.
Project claims use accessible repository overviews and are time-sensitive.
An initial serialization error and a missing kernel page were excluded.
The survey compares published descriptions, without installing competitors
or inferring that an undocumented feature is absent.

Research tool attribution follows.

This product includes software developed by UncleCode (https://x.com/unclecode) as part of the Crawl4AI project (https://github.com/unclecode/crawl4ai).
