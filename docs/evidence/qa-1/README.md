# Core lifecycle and sidebar verification

Development checkpoint on 17 December 2026, from `124417e` through
[00e041a](https://github.com/strmt7/ha-spectrum-sentinel/commit/00e041aeff9397190185e2118f4961ed5a737682).
No device, production installation or catalog change is required.

[Verification](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/50159227958)
passed on both native architectures with 281 Python passes, one non-Linux
guard skipped and 80 DOM passes each. Both ran the isolated Core,
Marketplace and workload checks. The non-Linux guard passed on Windows.
[Marketplace validation](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/50159227900)
passed all ten HACS checks and hassfest reported zero invalid integrations.
The local and native source ZIP SHA-256 for the linked implementation is
`aa8f1eabaeb542c6cd0be90799dc61b3fe1d649aa4690c14888def675132161a`.
Rebuild at that literal commit. The documentation commit changes archive bytes.

## CORE-1

The latest full Core release returned by the GitHub releases API was
2026.12.2, also the minimum supported version. The registry tag resolved
to the pinned index below. A second stable version remains untested.

| Core image | SHA-256 |
| --- | --- |
| Index | `03c0f60f78b6957be16883a996aca11ba3b8bb9cdde4110e6f926a85cdcb2c6d` |
| Linux amd64 | `43ce996bc9aa97a742da4b48b864875d2c8254cf2ff5836abbcb091ed9e629ac` |
| Linux arm64 | `4003b64579a9a0a585f141ae49a4213d92fa808af47813c8ea7f40bffeba824f` |

| Scenario | Check in the isolated Core jobs |
| --- | --- |
| Setup and late failure | Marketplace installation, failure after first tick, singleton and panel cleanup, successful retry |
| Independent tasks | Hold both driver reads, complete two ordinary polls, release inventory while link remains pending and tick again |
| Two rapid options edits | Delay Core reload, return a late cache read, verify no changed Wi-Fi object, trend or notification and reject snapshot and export |
| Repeated reload and unload | Verify old subscriptions, timer and tasks are retired, current entry owns the runtime and panel |
| Administration and installers | Verify denial, rotation, feed disablement, install, upgrade recovery and cold restart |

The ordinary reload completed too quickly to reproduce the race. With
reload deliberately held, the pre-fix cache completion changed the old
runtime after options were committed. Commit `057bc54` checks readiness,
options identity and ownership together. The same test passed afterward.
The integration does not rely on the relative scheduling of the listener
and the late task.

Companion cache adapters depend on ZHA gateway access, the Z-Wave JS
driver controller, Matter adapter and cached node attributes, and OTBR
entry state. The native mesh harness seeds synthetic registry entries.
Those interfaces require a new check on each supported Core line. A new
release should retain the floor job and qualify the new image separately.

## QA-1

Four jsdom cases reproduced lost keyboard focus on disappearing controls.
Commit `3b984aa` returns focus to the selected workspace tab if a visible
control becomes hidden and no other control has received focus.

The first hosted phone run revealed broken words at 125% root text.
The narrow layout now stacks fields, retains header associations and
tests actual word rectangles under reduced motion. The original seven
paint cases remain intact. These are synthetic browser and keyboard
checks. No manual screen-reader study was conducted.

| [Before](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/50158870512) | [After](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/50159227958) |
| --- | --- |
| ![Status and time broken across lines](coverage-50158870512.png) | ![Stacked labels and legible status](coverage-50159227958.png) |

### Reproduction and limits

Use the [verification workflow](../../../.github/workflows/verification.yml)
with a full clone. Run the synthetic workloads sequentially in the pinned
Core image with one CPU, 768 MiB, no network and a read-only source mount.
The three modes of `python -B -m benchmarks.sidebar_load` are
`--mode bluetooth`, `--mode repeated` and `--mode fixtures`.
Redirect the fixtures JSON outside the checkout and pass it on stdin to
`node --max-old-space-size=384 benchmarks/sidebar_load.mjs` after the
locked install. Node uses jsdom. No local browser is launched.

For the three Bluetooth pairs, mount both revisions read-only, set the
working directory to the measured tree and invoke the same candidate
script via Python's `runpy.run_path` with `run_name="__main__"`.
Use separate containers in baseline/candidate, candidate/baseline,
baseline/candidate order. The initial preflight series during harness
development is kept separately in the [measurement record](measurements.json).

| Pair | Baseline p95 ms | Candidate p95 ms | Baseline peak KiB | Candidate peak KiB |
| --- | ---: | ---: | ---: | ---: |
| 1 | 0.7864 | 0.8552 | 25404 | 25588 |
| 2 | 0.8042 | 0.7856 | 25332 | 25228 |
| 3 | 0.8054 | 0.8241 | 25296 | 25376 |

Each pass used 2,048 synthetic records. The 120 retained rows occupied
8,401 compact bytes. The repeated timestamp control retained only gaps
(2,161 bytes). No pair crossed the 20% investigation threshold. The
cache code was unchanged and timing variation does not establish a speedup.

The independent ARM64 host ran the cache controls and 42 synthetic tests
as an unprivileged process with an in-memory copy, 160,000,000 bytes
address space, 10 CPU seconds and a 25-second wall limit. It retained the
same rows and compact sizes. One run gave 7.8936 ms and 4.958 ms p95
for fresh and repeated timestamps respectively. This did not measure
the host's live HA instance or any radio.

### Combined workload

The [full results](measurements.json) cover six inputs and three views.
Fixture construction took 25.17 ms for the combined case. The first
projection and initial mount are separate from 40 steady repetitions.

| View | Projection + JSON p50 / p95 ms | jsdom refresh p50 / p95 ms | Compact / zlib bytes |
| --- | ---: | ---: | ---: |
| Summary | 0.1193 / 0.1790 | 6.938 / 10.180 | 14454 / 1453 |
| Power | 1.6950 / 1.7800 | 14.477 / 20.376 | 170907 / 2323 |
| Survey | 0.4586 / 0.5578 | 8.747 / 11.855 | 39379 / 1689 |

Refresh time spans click through the next event-loop turn with an
in-memory reply. Idle tick measures a separate immediate callback.
These timings exclude wire transfer and browser paint. Whole-process
peak RSS was 29,720 KiB for the Linux projection process and 251,660 KiB
for Windows Node across all cases. Neither measures incremental HA memory.
The stalled transport issued two calls in 240 simulated seconds and
ignored completions after removal.

Rollback can revert the compact layout independently. Preserve the
regressions for stale publications and lost focus when changing either
runtime. No settings or data migrations are involved.
