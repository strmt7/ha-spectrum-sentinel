# Mesh availability and cache contracts

OBS-2 development record, 18 December 2026. Compare
[the baseline and implementation](https://github.com/strmt7/ha-spectrum-sentinel/compare/c28dd46...102627f).
The companion maintainer can rerun the [development checks](../../../AGENTS.md)
and [isolated Core fixtures](../../../tests/mesh_ha_smoke.py).
No companion setup, production data, radio, device command or new
subscription is needed. The test image has no external network.

## Verification at 102627f

[Native verification](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/50235591247)
passed on Linux amd64 and arm64. Each ran 293 Python tests successfully,
skipped one non-Linux guard and passed 83 DOM tests. Both exercised
isolated Core, native mesh models, Marketplace installation, upgrade and
cold restart. Windows passed 285 Python tests including that guard, skipped
nine Linux-only tests and passed 83 DOM tests. Ruff and panel syntax passed.
[Marketplace validation](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/50235591187)
passed all ten checks and hassfest reported zero invalid integrations.

The local and downloaded source ZIPs matched SHA-256
`78f8a9893181008b78392755bcfabaddb2832fa319a3449da98e71ada4ef07ee`
at `102627fce97de823b6df04a77bfa12714ded3c1c`. Use the
[archive procedure](../../release-readiness.md) at that commit.
The subsequent documentation update changes the ZIP.

## What the tests establish

| Pinned model in Core 2026.12.2 | Exercise and fallback |
| --- | --- |
| ZHA 2.5.2 | Native gateway and Zigbee getters over synthetic packet metadata. Missing RSSI and LQI leave no reading. Zero LQI is retained. |
| zwave-js-server-python 0.75.0 | A malformed replacement raised KeyError after the raw mapping changed. The previous typed counters still appeared before the fix. The adapter now requires the model and current mapping to agree by identity. Missing or incompatible statistics give no data. Explicit zero survives a reset. |
| matter-python-client 1.6.1 | The public get_nodes method materializes the full collection. Check the private _nodes mapping before copying anything. A 257-node fixture fails if values are visited. Missing mapping gives unavailable. Thread CCA zero, missing, invalid and restored values stay distinct. No deltas or route guesses. |
| Core OTBR entries | Read only loaded entry state. Test a retrying sibling and recovery per family. No dataset or physical count. |
| Managed HA signals | Older outage writes previously hid newer values. Preserve the newer report and advance the retired write cutoff on a replacement owner's outage. Require a later write before reuse. |

These model versions are test pins, not new runtime requirements. The
private Matter map and Z-Wave model identity must be rechecked on future
Core images. Arbitrary future versions and live hardware remain unqualified.
Mixed coverage, replacement and recovery tests preserve the independent
RF alarm path. The diagnostics have no authority over receivers.

## Sidebar contract

The optional admin snapshot field `mesh_history` contains an `at` array
of wall-clock check times and a change list per visible family. Each pair
is a zero-based check index and state. Each list starts at zero and the
reader rebases changes on eviction. All timestamps are cache checks.
No readings, controller aliases or node identifiers enter the history.
The monotonic clock governs expiry. See the [limits and controls](../../mesh-diagnostics.md).
Rollback can omit this field and its view while keeping the bounded
readers and current rows. The mesh option releases the runtime on reload
without changing companion configuration.

All nine hosted images matched between the original and compact history
implementations. This synthetic phone check exercises the slider at 125%
root text in dark mode with reduced motion. No manual screen-reader test
or physical phone was used.

![Four mesh availability tracks with a selected partial Zigbee check](mesh-large-text-phone.png)

## Paired cost investigation

Use [mesh_availability.py](../../../benchmarks/mesh_availability.py) from
102627f on stdin to Python with -B and the target tree as working directory.
Use the QA workload container in the [workflow](../../../.github/workflows/verification.yml)
with stdin enabled, one CPU, 768 MiB and read-only mounts. Alternate the
baseline and implementation on the same host. After 39 warm-up checks,
measure 200 refreshes and first summary projections including compact JSON
encoding. Fixture setup, network and browser rendering are excluded.
The configured case uses 256 synthetic Matter nodes and one OTBR entry.

| Order | Check p95 µs, before / after | First projection p95 µs, before / after | Process peak KiB, before / after |
| --- | ---: | ---: | ---: |
| Baseline first | 254.8 / 239.4 | 88.1 / 113.6 | 24256 / 24528 |
| Updated first | 265.3 / 244.8 | 101.9 / 108.3 | 24324 / 24440 |
| Baseline first | 261.7 / 240.0 | 86.3 / 109.5 | 24236 / 24280 |

The [first version](https://github.com/strmt7/ha-spectrum-sentinel/commit/2e900b6)
increased unconfigured summary bytes from 6,401 to 11,538. Omitting empty
history restored 6,401 bytes. With companions the first version used
11,235 bytes. Change lists reduced this to 7,179 versus 6,658 baseline
(1,063 versus 918 compressed).

Two first-projection pairs crossed the 20% investigation threshold.
To isolate packing cost, add one untimed build_snapshot with the same
arguments immediately before recording mid, then compare projection only.
The three configured repeat-read p95 pairs in µs were 92.2 / 103.6,
78.5 / 89.9 and 86.5 / 96.7. Reusing the packed result keeps these
increases below 20%. The first read after a check still pays up to 25.5 µs
extra in these pairs. The unconfigured median check grew from 1.8 to
2.7–2.9 µs. One unconfigured repeat control was noisy (74.5 / 190.5 µs
p95). These measurements establish neither a speedup nor a host guarantee.
