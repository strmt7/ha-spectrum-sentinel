# PKG-1 local archive and rollback rehearsal

On 18 December 2026 the [native package jobs](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/50242891917)
tested `c133e3e335a4df03e67776b78e0858967f422829` against a fresh build of
`e4d0b50b0a55eb80985f822891475b5b38571836`. Both ran on disposable
GitHub runners without a receiver. No image was pushed. Only the optional
receiver and verification tooling changed.

## Exact receipts

These are the original JSON bytes from the two inventory artifacts.
Each includes the configuration ID, local archive manifest, rollback
configuration ID, Dockerfile digest, platform, source revision, Debian
base index, native manifest, configuration, layer identity and BuildKit
material. The BuildKit material digest can differ from the native manifest.
The verifier fetched the pinned index and selected manifest by digest and
checked their bytes independently.

| File | SHA-256 |
| --- | --- |
| [amd64.json](amd64.json) | `ea4f4ea9deb79035c2f6a72b03216feb6852e52d5b4adb1a9f505b138a5bfe13` |
| [arm64.json](arm64.json) | `e2413401bd815533940c36285a4b0ec1eae8859fd92b41e778cb8d1b73d14eb5` |
| [software-check.json](software-check.json) | `6f7516e0adcfe233b80bfb3eefcc95206ce447e76121a02bb3256a5b4909c75e` |

Both jobs produced the same diagnostic bytes before the change, after
loading the candidate, and after returning to the earlier image. Each
reported 12 software modules, ABI 0.8 and library 0.8.1-5+b2. Each
reloaded candidate passed 20 packaged tests and the native virtual
receiver checks. The archived manifests describe Docker save output.
No registry manifest or historical image availability is implied.

## Controls and limits

- Before this change, duplicate module paths could keep the software
  check iterating indefinitely. A generator that refuses a 130th read
  and a path over 4,096 characters now exercise bounded failure. The
  report contains no path, device name, raw loader failure or partial
  list on overflow.
- The [archive tests](../../../tests/test_receiver_package.py) reject
  substituted registry bytes, a mismatched platform or image ID,
  duplicate archive names, broken layer references, duplicate package
  identities, incomplete notices and unexpected target architectures.
- Every installed package in each 155-row inventory mapped to a notice.
  The two sets each contained 105 distinct notice hashes. The CI artifact
  retains the exact distribution notice bytes for 14 days. The committed
  reports retain fingerprints and versions. Full notice texts must be
  collected again for any later distribution candidate.
- Runtime checks used a read-only root, no network, no added capabilities,
  no new privileges and the non-root user 65534. The Python smoke limits
  each container to 256 MiB, one CPU and 80 processes. The install check
  caps each invocation at 30 seconds. Package retrieval during the build
  and manifest verification require network access outside the runtime.
- Follow the [workflow instructions](../../soapy-collector-container.md#validate-the-package-and-rehearse-rollback)
  for a new receipt. The previous image is checked in the same run.
  This rehearsal replaces only an untagged candidate on a disposable
  runner. Shared Docker layers may remain cached.

## Decision

**Distribution remains on hold.** The Debian packages come from moving
repositories. Each CI build has a distinct attempt label. No reproducible
build, registry install, signed attestation, package advisory clearance,
license approval, live upgrade or physical RF compatibility is claimed.
Keep the exact staged candidate and findings for separate review before
any promotion. Continue UX-1 independently.

## Integration regression checks

The [verification run](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/50242891995)
on the recorded revision passed 325 Python tests per Linux platform with
one non-Linux path test skipped. Windows passed that path test, with 317
passes and nine Linux-only mount, sysfs and Netlink skips. All 84 sidebar
tests passed. The ten synthetic screenshots matched the previous baseline.
Both isolated Core jobs and [Marketplace validation](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/50242892077)
passed. The local and hosted integration ZIPs matched SHA-256
`7fc15dd37a22bea37bef009100ddac3ad877fc41827d120c9ff1ea3174eb6aae`.

The follow-up verifier also compares the embedded revision label with
the checkout and tests an incorrect user, revision and base layer.
Those additional checks postdate the recorded build. A revision label
alone cannot establish that an arbitrary working directory is clean.
