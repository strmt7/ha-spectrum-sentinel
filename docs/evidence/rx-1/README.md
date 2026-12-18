# RX-1 receiver conformance

The [software run](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/50240468183)
uses commit `755c9458416a1b39475a5360338249eeb9823e5f`.
No physical radio, customer recording or live Home Assistant installation
participated. The results describe these capabilities only.

## Native virtual module

The isolated image runs the Debian SoapySDR Python binding (API 0.8.0,
ABI 0.8) as a non-root user with no network or mapped receiver. The stock
software check lists installed modules without opening a stream. The
fixture selector matches zero receivers there. A separate read-only mount
adds the CI module. Missing consent prevents loading it.

All burst profiles use RX channel 0, center 100 MHz, 128,000 samples/s,
10 dB requested gain and two 128-point Hann FFTs. Accept exactly six reads
totaling 256 complex elements, MTU 61, at most 47 returned per call.
The synthetic sample clock gives rounded nanoseconds. Host monotonic time
bounds reads to two seconds and wall time marks completion. The retained
104 bins start at 99,948,000 Hz with 1 kHz spacing. Each base name also
runs with suffix `_reverse` and the opposite offset. Both must match the
exact bin and the independent linear mean and maximum power checks.

| Profile | Base offset (kHz) | Fixture scale | Unit | Mean / peak (dB) | Tolerance (dB) |
| --- | ---: | ---: | --- | ---: | ---: |
| cf32 | +13 | 1 | dBFS | -8.06 / -6.02 | 0.04 |
| cf64 | -27 | 2 | dB relative | -2.04 / 0.00 | 0.04 |
| cs8 | -16 | 64 | dB relative | -14.05 / -11.97 | 0.14 |
| cs16 | -19 | 16384 | dB relative | -14.08 / -12.04 | 0.04 |
| cs32 | +21 | 1073741824 | dB relative | -14.08 / -12.04 | 0.04 |

The table shows measured values. Tolerances apply to the analytic targets
before rounding or quantization. This binding lacks the typed full-scale
wrapper. Interleaved fallbacks use storage references. No profile measures
dBm. Each started stream must trace deactivation then close.

| Control | Required outcome |
| --- | --- |
| packed_only | Reject CS12 before setup |
| early_end | Stop after 47 elements with no frame |
| failed_stop | Close once despite deactivation error after 256 elements, no frame |
| continuous_recovery | CF32 at 65,536 samples/s, MTU 2,053, chunks up to 1,537. Overflow at element 16,497 and a clock jump at 32,960 discard two windows including completed FFTs. Only sequence 3 survives with 32,768 new samples, a 0.5 s window and peak 100,006,656 Hz. The abandoned −19 bin must not leak into either statistic. |

## Driver doubles and parsers

- The Python doubles check typed references, cancellation, invalid counts,
  MTU, timestamps, buffer layout and incomplete FFTs. Five consecutive
  incomplete bursts or continuous windows stop acquisition. Deactivation
  failure is immediately terminal. These bounds assume a returning driver.
- Continuous output permits one in-flight and one pending window. Newer
  windows replace pending ones. Pending age starts at offer on a monotonic
  clock and expires at the requested window duration. Sequence and capture
  time stay unchanged. Shutdown reports skipped output and waits up to
  five seconds. An in-flight external write cannot be recalled.
- Parser fixtures cover ath9k/ath10k length and geometry, SigMF byte order,
  duplicate keys, offsets and retunes, HackRF and rtl_power timestamps,
  repeated bins and duplicate ranges. Unknown capture time cannot become
  live data. See [recording limits](../../wifi-fft-recordings.md).
  The isolated Core smoke exercises CSV intake and confirms a strong
  survey alone leaves the live power alarm unavailable.

## Reproduction and identities

Use the [package workflow](../../../.github/workflows/soapy-package.yml)
on each native runner. The collector and virtual module have separate build
contexts. Compare the smoke JSON with the inventory artifact from that run.
Image IDs identify evaluated builds only. Rebuilds can differ.

| File | SHA-256 |
| --- | --- |
| tests/soapy_native/receiver.cpp | `7b461d270d88f45852c09161fa1692e65f3d3946176fd3123915d3acdbae77b4` |
| tests/soapy_native/Dockerfile | `41d9ae0d56d3b77b2f1a13b0fa4ddfe0988162abcbad5b195f780807034bb559` |
| tests/soapy_image_smoke.py | `a2b62b85fc47e5f73ea0a83788a48e5ed39687c6c0c573ba8c6e9686c3d69218` |

| Hosted runner | Image ID (SHA-256) | Mounted module (SHA-256) |
| --- | --- | --- |
| amd64 | `11a312a7e8031d45276f4671a9c15a13850e4bfe975f98df878459eabcc5f8c7` | `af9eb790ff7618bdc43f34b34d7ce008e7d31b76dc0e2b22f3c39c316d03736e` |
| arm64 | `012745eecc611053f697fa2ee14c0a591f1db32d933f9935846c48bd72b13494` | `4cce0a0539709d7b6a7698f667ade7a3ac759ec664be1b583f8486ac389e6464` |

Both images passed 18 packaged Python tests apiece. All ten tone results,
three rejection controls and the recovery report matched the independent
local amd64 run. A separate Windows run passed 299 Python tests with nine
platform skips and all 84 sidebar tests. No physical RF, calibrated power,
active discovery, non-returning driver recovery or sustained throughput
claim follows from this run.

[Verification](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/50240468225)
passed on both architectures with 307 Python passes and one platform skip
each, 84 sidebar passes each and the isolated Core jobs. The source candidate
matched the local build (SHA-256
`15435360add95f85b4b88109a764b49d9bb8c0fb03fa03721d569fdfb7ad79d3`).
[Marketplace validation](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/50240468309)
passed separately. This candidate has not been released.

## Multi-capture SigMF surveys

A receiver can tune down as well as up. The Core smoke writes a synthetic
102 MHz capture followed two seconds later by one at 100 MHz. The CLI
imports both with `--all-captures`. The two returned bands must preserve
the earlier 101.991 MHz tone at -12.04 dB relative and the later 100.011 MHz
tone at -6.02 dB relative. The live alarm remains unavailable. This extends
the software checks without qualifying any physical receiver.

The [SigMF schema](https://github.com/sigmf/SigMF/blob/main/sigmf-schema.json)
scopes capture metadata to a segment. The bridge reads tuning and UTC time
from each selected capture and uses the global sample offset and channel
count for positioning. See the [sample formats](https://github.com/sigmf/SigMF/blob/main/additional_content.md),
[reference reader](https://github.com/sigmf/sigmf-python/blob/main/sigmf/sigmffile.py)
and [research receipts](sigmf-retune-receipts.json). The FFT and survey
budgets are local limits. A multi-capture import never pads a short segment
or averages across a retune. The time limit applies to capture starts.

Run `python -B -m unittest discover -s tests -p test_sigmf_survey.py` for
a big-endian two-channel recording with a nonzero offset, partial blocks,
an out-of-budget tone, repeated tuning and missing or expired time. The
single-capture default remains independent of unselected tuning metadata.
