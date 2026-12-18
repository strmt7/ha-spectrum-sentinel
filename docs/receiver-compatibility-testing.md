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

## Stream lifecycle

The [SoapySDR interface](https://github.com/pothosware/SoapySDR/blob/soapy-sdr-0.8.1/include/SoapySDR/Device.hpp)
defines integer status for activation and deactivation. Closing a stream
returns void. Driver internals differ. [SoapyUHD](https://github.com/pothosware/SoapyUHD/blob/master/SoapyUHDDevice.cpp)
issues a stream command while [SoapyHackRF](https://github.com/pothosware/SoapyHackRF/blob/master/HackRF_Streaming.cpp)
tracks transceiver state. A successful call alone cannot verify physical
recovery. See the [Python wrapper](https://github.com/pothosware/SoapySDR/blob/master/swig/python/SoapySDR.in.i)
and [source receipts](evidence/rx-1/stream-receipts.json).

The optional collector requires a handle and integer zero for start and
stop. A rejected start ends capture immediately and closes the handle once.
Only a confirmed start leads to deactivation. A failed stop or close also
ends the run. The five-attempt limit for incomplete reads never authorizes
retrying a failed state transition. A driver that hangs inside a call still
needs external supervision.

For a single burst or one continuous window, output waits until the close
call returns normally. Long-running capture publishes during the session
and cannot retract previously delivered frames. The Python CLI tests check
both modes, including Boolean and floating-point zeros. The isolated native
fixture uses `failed_start` to reject activation before reading and
`failed_close` to throw after deactivation. Each must close once and leave
standard output empty. These profiles extend the historical RX-1 matrix.

## Native sample scale

A receiver can offer a stream through conversion. For example,
[SoapyRemote](https://github.com/pothosware/SoapyRemote/blob/master/client/Streaming.cpp)
can add CF32 to the available formats. The [default SoapySDR implementation](https://github.com/pothosware/SoapySDR/blob/master/lib/Device.cpp)
reports native CS16 with a scale of 32768, while
[Airspy HF](https://github.com/pothosware/SoapyAirspyHF/blob/master/Streaming.cpp)
reports native CF32 with scale 1. Applying the CS16 scale to converted CF32
would divide samples a second time.

The [Python wrapper](https://github.com/pothosware/SoapySDR/blob/master/swig/python/SoapySDR.in.i)
pairs the [transport format and scale](https://github.com/pothosware/SoapySDR/blob/master/include/SoapySDR/Device.hpp).
For an advertised, matching native CF32 stream with non-unit scale, the
collector reads interleaved float32 pairs and divides in float64 before
checking amplitude and computing the FFT. Scale 1 retains the direct complex
buffer. Converted CF32, older bindings and empty format lists retain the
unit-scale assumption. A receiver with undocumented scaling on those paths
can still report incorrect levels. See the [source receipts](evidence/rx-1/format-receipts.json).

The collector accepts up to 64 advertised names of 1–64 printable characters
each, excluding blank names. It checks the entire list before setup and
stops on the 65th entry. This limits Python iteration only. A driver can
still block or allocate memory inside its native call.

The Python doubles exercise a half-scale tone at scales 0.25 and 65536.
Both bursts must peak near −6.02 dBFS with distinct comparison IDs. The
continuous test also covers partial reads at 65536. These synthetic scales
test the conversion arithmetic. The packaged Debian binding lacks the typed
wrapper. Its compiled fixture tests rejection of a list containing CF32
followed by an empty name before stream setup.

## Burst power reference

The [SoapySDR interface](https://github.com/pothosware/SoapySDR/blob/master/include/SoapySDR/Device.hpp)
separates gain mode, gain setting and native sample scale. Drivers can
translate the requested value into stages, as in the
[HackRF implementation](https://github.com/pothosware/SoapyHackRF/blob/master/HackRF_Settings.cpp).
The collector asks for manual gain when the driver advertises control and
checks [gain mode](https://pothosware.github.io/SoapySDR/doxygen/latest/Device_8h.html)
after configuration. No extra radio discovery or acquisition occurs.
See the [source review](evidence/rx-1/gain-receipts.json).

Each Soapy burst carries the first 32 lowercase hexadecimal digits of SHA-256
over ASCII fields joined by a single `|` with no trailing newline. If no gain
stages are advertised, the five original fields remain unchanged.
They are `soapy-burst-v1`, decimal RX channel, requested gain in Python
`float.hex()` form with zero normalized to positive zero, stream format
and conversion scale in the same hexadecimal float form. Independent checks
already compare the grid, power unit, capture mode and duration.

When the driver lists named gain stages, the first field becomes
`soapy-burst-v2`. After the five fields, the collector appends one field per
stage in ascending Unicode name order. Each field contains the lowercase hex
of the UTF-8 name, an equals sign and the gain in the same hexadecimal float
format. Upgrading a named-stage receiver from v1 therefore restarts learning
once. Raw stage names and values stay on the receiver host.

The [API](https://github.com/pothosware/SoapySDR/blob/master/include/SoapySDR/Device.hpp)
allows a chain of gain elements. The [default implementation](https://github.com/pothosware/SoapySDR/blob/master/lib/Device.cpp)
can sum normalized stages and return zero for an empty list. A sum cannot
distinguish different allocations. [Airspy](https://github.com/pothosware/SoapyAirspy/blob/master/Settings.cpp)
reports stored stage settings and [UHD](https://github.com/pothosware/SoapyUHD/blob/master/SoapyUHDDevice.cpp)
delegates stage enumeration and reads to the underlying driver.
See the [stage research receipts](evidence/rx-1/gain-stage-receipts.json).

The burst collector reads each advertised stage once after configuration
and before stream setup. It makes no stage calls during streaming. It accepts
up to 16 distinct printable labels of 1–128 characters, excluding blank
labels. Invalid inventories, nonfinite values and failed stage reads stop
setup. The bound limits Python iteration and calls to the driver. It cannot
time out a blocked native call. A missing list API or an empty list leaves
the v1 comparison in place. Driver readback can be cached or incomplete.
Settings changed after startup remain outside this check.

The ID excludes device selectors, sample values and time.
It is a comparison key. It offers no authentication or secrecy, and a
driver's actual gain may differ from the request. Replacing an adapter or
antenna under the same settings still requires a deliberate baseline reset.
The integration uses the ID internally and leaves event and snapshot formats
unchanged. Legacy reports without an ID remain comparable to one another.

The image check derives the expected key independently for each native
fixture format. Two CS16 profiles swap 2 dB and 8 dB between LNA and VGA.
A third returns a nonfinite VGA reading and must never reach stream setup.
The Core exercise sends eight baseline frames then three
higher frames on the same grid with a new reference. It checks that only
the three new frames remain, learning has restarted, and no event was
recorded. Unit tests also cover legacy transitions, malformed IDs, gain
mode refusal and a simulated sustained rise after relearning.

This product includes software developed by UncleCode (https://x.com/unclecode)
as part of the Crawl4AI project (https://github.com/unclecode/crawl4ai).

## Unsigned I/Q

A CU8 receiver sends silence as a pair of 128s. Treating those bytes as
ordinary amplitudes creates a false signal at the tuned frequency. The
collector widens each component to float64 before subtracting the zero
code, preserving single-code changes near zero even for CU32.

| [Stream layout](https://github.com/pothosware/SoapySDR/blob/master/include/SoapySDR/Formats.h) | Bytes per I/Q pair | Zero code per component | Accepted matching native full scale |
| --- | ---: | ---: | --- |
| CU8 | 2 | 128 | 127 or 128 |
| CU16 | 4 | 32,768 | 32,767 or 32,768 |
| CU32 | 8 | 2,147,483,648 | 2,147,483,647 or 2,147,483,648 |

Zero codes follow the [SoapySDR primitives](https://github.com/pothosware/SoapySDR/blob/master/include/SoapySDR/ConverterPrimitives.hpp).
The full-scale restriction is a collector policy. A smaller native scale
alone cannot tell us how a driver aligns reduced-width samples. When no
matching typed scale is available, the collector divides by the zero code
and labels power relative. A nonstandard offset can still bias those readings.
Packed CU4 and CU12 remain unsupported.

Existing floating and signed streams take priority. [Default converters](https://github.com/pothosware/SoapySDR/blob/master/lib/DefaultConverters.cpp)
and [SoapyRemote](https://github.com/pothosware/SoapyRemote/blob/master/client/Streaming.cpp)
can supply converted samples. [SoapyRTLSDR](https://github.com/pothosware/SoapyRTLSDR/blob/master/Streaming.cpp)
also handles its own conversion. Only center the actual unsigned stream.
See the [source receipts](evidence/rx-1/unsigned-receipts.json).

The compiled fixture sends two tones per unsigned layout in separate
runs on opposite sides of center. The image test checks both power traces
at center stay at or below −50 dB for those synthetic inputs. This is a
fixture check only. Real receivers may have DC leakage.

## Native conformance profiles

- Burst reads through `CF32`, `CF64`, `CS8`, `CS16`, `CS32`, `CU8`, `CU16` and `CU32`
  exercise layout selection, short transfers, I/Q ordering, bin position, mean linear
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
