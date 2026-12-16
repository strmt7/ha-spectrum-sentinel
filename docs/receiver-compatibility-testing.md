# Receiver compatibility testing

Home Assistant developers test the integration against the interface it uses,
not against every device model on a bench. The Core test guidance uses a
mocked client and sample device responses. For example, Core's Hue tests
substitute the Hue API and a configured bridge rather than requiring a live
bridge for each test.[1][3] Real hardware still matters for what a fixture
cannot establish, such as firmware behavior, RF response, or sustained load.

Spectrum Sentinel applies the same approach at each boundary. A path is
selected by what the driver or producer reports, not a list of brands or
model names. Each verification result is scoped to what was exercised:

- **Adapter fixtures** verify Netlink responses, empty or denied paths, clock
  changes, receiver reports, and defined data formats. They do not verify RF
  reception, firmware effects, or adapter ownership.
- **The compiled virtual receiver** verifies the real SoapySDR loader, native
  receive buffers, Python bindings, and packaged collector on amd64 and arm64.
  It does not verify how any specific physical driver or model behaves.
- **Isolated Home Assistant** verifies the actual configuration flow,
  authenticated telemetry, sidebar data, alerts, and upgrades. It does not
  exercise a site's production settings, browser session, or RF conditions.
- **Read-only hardware validation** verifies metadata exposed to the host OS
  and Core, such as registered Wi-Fi channel centers. It does not establish
  actual RF activity, continuous I/Q capture, or whether an unseen device works.

The [native fixture](../tests/soapy_native/receiver.cpp) registers a synthetic,
receive-only SoapySDR device through the real library. Soapy's API defines
stream formats, buffer element counts, and read results; exercising that
boundary catches problems a Python mock cannot.[2][4] The fixture's data is
generated in memory. The production image contains neither this driver nor
a compiler.

## Native conformance profiles

- Burst reads through `CF32`, `CF64`, `CS8`, `CS16`, and `CS32` exercise
  layout selection, short transfers, signed I/Q, bin position, mean linear
  power, and peak hold. The tested Debian binding lacks the typed native-scale
  wrapper, so the non-`CF32` fixture readings are checked as relative power.
  Python tests separately exercise the typed full-scale contract.
- A receiver advertising only packed `CS12` must be rejected before opening a
  stream. An early end-of-burst must close the stream without a partial frame.
- The standalone continuous collector drops two windows after an overrun and
  a subsequent hardware timestamp break. Each had already accumulated a
  batch of FFTs. The successful window is sequence 3 with 32,768 fresh samples
  and no residual tone from the abandoned windows, followed by clean shutdown.
  This fixture does not enable continuous receive in the packaged sidecar or
  measure physical throughput.

## Adding coverage without taking over a radio

1. Record the documented source interface, units, timing, and failure modes.
   Do not infer raw samples from signal strength, driver inventory, or a
   marketing name. Keep unsupported, unavailable, and not yet tested distinct.
2. Add generated data or a bounded, shareable response fixture. Remove local
   addresses, network IDs, serials, and credentials. Exercise success, empty
   results, dropped samples, and failure before claiming a compatibility path.
3. Run the exact receiver fixture in the real library where available, then run
   [isolated Core verification](verification.md). Report the reference API,
   host architecture, and evidence level. Do not turn a green software check
   into a claim about a particular physical receiver.
4. On a working installation, limit checks to read-only interfaces already
   exposed by the OS. No scan, tune, device wake, driver or permission change,
   service restart, or test transmission is required for this stage.

## Sources

[1] <https://contributors.home-assistant.io/core/development/tests>

[2] <https://raw.githubusercontent.com/pothosware/SoapySDR/soapy-sdr-0.8.1/include/SoapySDR/Device.hpp>

[3] <https://raw.githubusercontent.com/home-assistant/core/2026.12.2/tests/components/hue/conftest.py>

[4] <https://raw.githubusercontent.com/pothosware/SoapySDR/soapy-sdr-0.8.1/include/SoapySDR/Formats.h>
