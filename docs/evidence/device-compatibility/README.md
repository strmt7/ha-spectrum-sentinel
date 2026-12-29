# How to support hardware you do not own

18 December 2026 · Spectrum Observatory engineering review

A developer can implement a protocol once, validate its public interface
against hundreds of inputs and ask owners to verify the remaining physical
assumptions. **The reusable unit is a behavior under a specific interface
and version.** A retail name is a poor substitute. A firmware change can
matter more than a different enclosure.

Consider two Home Assistant installations. A local Bluetooth USB adapter
and a remote proxy may both provide selected advertisements. They can share
the same cache reader. Only one may offer an attributable current reading.
Neither observation proves that a channel power measurement is available.
The dashboard should show the reading, the missing field and how recently
each was checked. An adapter list alone cannot answer those questions.

The [Home Assistant signal unit review](signal-units.md) shows how a
single entity class can represent both a power level and a ratio.
The [five-radio test](hwsim.md) compares both Wi-Fi readers against
an isolated Linux driver, including a transmit setting on a disabled
interface and an empty network cache.

## What established projects actually do

| Method | Primary evidence | What to borrow and where the evidence stops |
| --- | --- | --- |
| Delegate device support | [SoapySDR modules](https://github.com/pothosware/SoapySDR/wiki) and [Home Assistant adapters and proxies](https://www.home-assistant.io/integrations/bluetooth/) | Put vendor differences behind the host API. Use a separate receiver process for acquisition. A module that loads may still lack a particular rate, frequency range or safe stop operation. |
| Separate transport from device behavior | [Zigbee2MQTT adapters](https://www.zigbee2mqtt.io/guide/adapters/), [message converters](https://www.zigbee2mqtt.io/advanced/more/external_converters.html) and [ZHA quirks](https://github.com/zigpy/zha-device-handlers) | Coordinator firmware, a supported transport and correct interpretation of device attributes are separate requirements. Prefer upstream fixes. Match exceptions to a specific signature and keep a negative case for a similar device. |
| Test through the real application | [HA integration testing](https://contributors.home-assistant.io/core/development/tests/) and [Bluetooth inspection APIs](https://contributors.home-assistant.io/core/integrations/bluetooth/) | Isolate the external dependency. Check public snapshots, lifecycle, authorization and entity state through real Core. A mock may agree with the code while disagreeing with a future HA release. |
| Replay a device conversation | [umockdev](https://github.com/martinpitt/umockdev) and [python-dbusmock](https://github.com/martinpitt/python-dbusmock) | Recreate selected device files, USB operations or service replies in an isolated test. Script disconnects, unsupported properties and delayed replies. A fixed replay cannot explore every timing or firmware state. |
| Model a radio or controller | [Linux mac80211_hwsim](https://wireless.docs.kernel.org/en/latest/en/users/drivers/mac80211_hwsim.html), [BlueZ btvirt](https://hadess.github.io/bluez/btvirt.html) and [Zephyr BabbleSim](https://docs.zephyrproject.org/latest/services/connectivity/bluetooth/bluetooth-ctlr-bsim-lll.html) | Virtual Wi-Fi radios, Bluetooth controllers and packet-level models exercise different layers. Use a disposable VM for kernel-level emulation. None establishes antenna gain, real packet loss or coexistence with a busy physical coordinator. |
| Simulate a network | [OpenThread POSIX](https://openthread.io/codelabs/openthread-simulation-posix), [OTNS](https://github.com/openthread/ot-ns) and [simulator walkthrough](https://openthread.io/codelabs/openthread-network-simulator) | Vary topology, disappearance and recovery without owning a house full of nodes. Verify how the integration degrades. Simulated RF conditions depend on the model. |
| Simulate an application endpoint | [Matter all-devices-app](https://project-chip.github.io/connectedhomeip-doc/examples/all-devices-app/docs/testing.html), [Python tests](https://project-chip.github.io/connectedhomeip-doc/testing/python.html) and [YAML tests](https://project-chip.github.io/connectedhomeip-doc/testing/yaml.html) | Exercise cluster and attribute behavior on the host. A particularly useful warning is that the emulated Wi-Fi driver can report a successful connection to a configured network without touching a real interface. A passing test here cannot qualify Wi-Fi reception. |
| Share evidence | [rtl_433 sample repository](https://github.com/merbanan/rtl_433_tests), [SigMF](https://sigmf.org/) and [Z-Wave JS contributions](https://github.com/zwave-js/zwave-js) | Owners can provide a small reproducer, known answer or configuration. SigMF documents sample metadata. The rtl_433 repository accepts recordings and describes its regression system as unfinished. Z-Wave JS explicitly values actual devices when logs fail to explain an issue. |
| Select meaningful combinations | [NIST combinatorial testing](https://csrc.nist.gov/projects/automated-combinatorial-testing-for-software/faqs) and [Zephyr Twister](https://docs.zephyrproject.org/latest/develop/twister/index.html) | Run all combinations when small. For a large valid space, measure pairwise or higher-order coverage and add explicit high-risk sequences. Twister distinguishes building, emulation and matching physical fixtures. Always identify unexecuted tests. |
| Borrow a bench | [KernelCI architecture](https://docs.kernelci.org/intro/architecture/) and [labgrid](https://labgrid.readthedocs.io/en/stable/overview.html) | Independently operated labs can run shared jobs. Match a test to an available target, reserve it, collect results and verify recovery. These projects illustrate infrastructure. They do not promise our team free access to specific radios. |
| Separate conformance from interoperability | [Bluetooth PTS](https://www.bluetooth.com/develop-with-bluetooth/qualify/qualification-test-tools/profile-tuning-suite/), [Bluetooth UnPlugFests](https://www.bluetooth.com/blog/getting-ready-for-interoperability-testing-at-upf/), [Android VTS](https://source.android.com/docs/core/tests/vts) and [Windows HLK](https://learn.microsoft.com/en-us/windows-hardware/test/hlk/) | Profile conformance, cross-vendor interaction and hardware-specific tests answer different questions. These are engineering examples. No certification or endorsement of this integration follows. |

## Development sequence for Spectrum Observatory

1. **Define what is being claimed.** Record the source, operation, units,
   time basis, optional fields, version bounds, privacy rule and failure
   behavior. Separate receipt of a reading from the ability to initiate it.
2. **Choose the narrowest stable interface that supplies that observation.**
   Start with existing HA data. Use a documented OS cache when needed. Keep
   SDR acquisition outside Core. Let the host maintain its installed drivers.
   Bundling every kernel driver would introduce unrelated dependencies while
   leaving firmware, permissions and exclusive access unresolved.
3. **Reproduce the behavior without a physical radio.** Start with an
   independently specified expected result. Include valid zero, missing
   value, unknown unit, old record, duplicate identity, malformed reply,
   interrupted lifecycle and restoration. Check outputs at both the parser
   and public application boundary. Preserve a minimal regression fixture.
4. **Exercise different failure mechanisms.** A protocol simulator catches
   state transitions. A replay catches vendor-specific formatting. A real
   Core test catches integration mistakes. A second architecture can catch
   platform assumptions. Repeating the same mocked input on multiple CPUs
   cannot replace an independent physical observation.
5. **Escalate only the unresolved physical questions.** Use representative
   devices per chipset, driver, firmware and operation. Test exact units,
   calibration against an independent reference, missing samples, resource
   use, contention and cleanup. Publish only the profile actually verified.
   Keep external testing behind [RX-3](../../implementation-plan.md#rx-3-gate-physical-support-by-an-approved-profile).
   No active operation is enabled by this review. A scheduler or model must
   never grant device access or relax deterministic limits.

### How to classify evidence

| Evidence | Claim that can be made | A counterexample still worth testing |
| --- | --- | --- |
| Specification | A field or operation is defined | Firmware omits it |
| Synthetic fixture | The software handles the stated input | A driver uses a different representation |
| Reviewed replay | The captured case is reproduced | A different firmware changes the response |
| Emulated stack | Specific transitions work in the model | Radio timing differs under load |
| Isolated Core | The HA path works at the stated version and architecture | The user lacks device permissions |
| Owner observation | The owner observed a result under the recorded conditions | The reference or sampling conditions may be unknown |
| Approved physical validation | A bounded operation passed its acceptance criteria for one profile | Another mode, hardware revision or operating environment remains unverified |

These labels are independent. There is no single percentage that converts
software tests into the fraction of all hardware supported.

## What changed in this repository

**Bluetooth case study.** A partial list previously let an arriving proxy
borrow an absent scanner's number, even though its removal was unconfirmed.
Duplicate registrations could also claim a selected record. The cache now
reserves missing aliases until a complete list confirms removal, omits
ambiguous identities and keeps the advertiser count independent. If the
16-slot budget is full, an incomplete list cannot evict an existing alias.
An optional type lookup can fail without hiding the other scanners.

The [matrix](../../../tests/test_receiver_paths.py) crosses four modes
(active, passive, automatic and missing), four reported types (USB, UART,
remote and unknown), four roster cases (complete, omitted, duplicate and
unavailable), four selections (target, other, unattributed and empty) and two
initial orderings. That is **512 synthetic scenarios**. Each runs through
registration, a second check, reversed complete recovery and stale expiry.
Assertions cover record ownership, aggregate signal, redaction, absence of
a duplicate chart sample and stale metadata. Explicit [transition tests](../../../tests/test_observations.py)
cover slot exhaustion and metadata failure. The [Core harness](../../../tests/ha_smoke.py)
registers simulated proxies with the actual Bluetooth manager, temporarily
shortens the diagnostic list, and checks recovery through the WebSocket API.
The [hosted browser test](../../../tests/sidebar_browser.py) checks the summary.
The matrix does not assert that every synthetic combination is sold as hardware.

Reproduce the matrix from the repository root with the test dependencies installed.

```sh
python -B -m unittest discover -s tests -p test_receiver_paths.py -k compatibility_matrix -v
```

**Wi-Fi case study.** [The parser fixtures](../../observation-continuity.md#linux-frequency-offsets)
test the real upstream text and binary field conventions. An integer kHz
offset after a dot in one tool's text output has a different meaning from
the same digits in a JSON MHz number. A single generic mock with rounded
frequencies would miss that defect.

### Priorities by interface

| Interface | Reuse today | Next independent evidence |
| --- | --- | --- |
| Bluetooth | HA selected records and bounded scanner summaries | Owner-reviewed synthetic reproducer of a proxy firmware transition, then isolated controller emulation |
| Wi-Fi | Linux cache, operating channel, PHY and station summaries | Review an independent adapter trace and run synthetic interfaces in a disposable guest |
| Zigbee and Z-Wave | HA integration caches and upstream device handling | Reproduce missing attributes on a similar model with a different signature |
| Matter and Thread | HA diagnostic attributes and border router context | Test application reports and topology changes independently using Matter and OTNS |
| SDR and FFT | Separate collector, sample fixtures and offline lifecycle tests | Validate timing, calibrated amplitude, shutdown and contention on an approved isolated bench |

The emulators and remote labs in the comparison are research findings.
They were not installed, contacted for testing or used to certify hardware.

### Minimal owner contribution

A useful issue reports the integration commit, HA version, OS and CPU,
non-identifying adapter family, chipset if known, driver, firmware,
interface and operation. Include expected and actual units, whether each
field was absent or zero, the event order and how recovery was observed.
State which observations are synthetic and which were physically observed.
Prefer a minimal reconstructed example. Avoid addresses, serial numbers,
network names, keys, tokens, raw radio traffic and unreviewed debug logs.
No hardware action is required to provide a report. A maintainer can turn
the example into a failing fixture, fix the narrowest shared layer, add a
neighboring negative case and ask for independent confirmation when available.

## Research record

The [capture ledger](receipts.json) records 38 page attempts on 18 December
2026. Twenty-nine provided topical evidence and three supplied project
background. Five failed or moved and one Matter CI page was only a placeholder.
The old Zephyr URL returned a short move notice flagged by the crawler.
The current Twister guide was verified separately. A Zigbee2MQTT how-to,
an HA testing path and a proposed Z-Wave database URL returned 404. The
old Z-Wave JS repository URL returned 301. The linked converter, HA tests
and canonical Z-Wave JS pages were read independently. None of the six
excluded responses supports a technical claim.

The isolated HTTP crawler checked robots rules and TLS, followed no automatic
redirects, used 18-second request and 26-second outer limits, and used no
external model. The ledger contains SHA-256 hashes of the retained local
JSON envelopes, not immutable revisions of the websites. The implementation
also checked the [Core 2026.12.2 manifest](https://github.com/home-assistant/core/blob/2026.12.2/homeassistant/components/bluetooth/manifest.json)
through the GitHub file API and the [habluetooth 7.2.1 source distribution](https://pypi.org/project/habluetooth/7.2.1/)
through the package API. The source archive matched PyPI SHA-256
`be759a6e968d847146ff0c1d0b1ec0fa121f41ebf70a84db53e0c750c40ae3f1`.
The manager counts scanner objects separately from the map keyed by source.
The two can disagree, so the check treats a mismatch as incomplete.

This product includes software developed by UncleCode (https://x.com/unclecode) as part of the Crawl4AI project (https://github.com/unclecode/crawl4ai).
