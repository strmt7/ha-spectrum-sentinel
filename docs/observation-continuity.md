# Wi-Fi and Bluetooth continuity

OBS-1 development record for 17 December 2026. Compare
[803e3db to 11292b6](https://github.com/strmt7/ha-spectrum-sentinel/compare/803e3db...11292b6).
The observation maintainer can reproduce this with the [repository checks](../AGENTS.md).
The fixtures use synthetic local records and an in-memory relay.

## What changed

The Core harness held one Wi-Fi read open. Before the fix only the first of
two ticks read Bluetooth. Now each of four ticks reads the selected cache
once while one Wi-Fi read remains pending. Later ticks publish Bluetooth
without starting more Wi-Fi work. Completion cannot append a duplicate
trend point. The local Wi-Fi age starts at request time and expires at 40 s.
The existing mesh, link, inventory and receiver tasks stay independent.

The manager test registers two synthetic proxies seeing the same advertiser,
removes the selected proxy, then supplies a new reading through the survivor.
Only one selected reading contributes. Missing RSSI leaves a gap. A partial
scanner roster is visible separately from the aggregate. No scanner clears
the history. Tests cover a 20 s interval, a longer gap, exactly 40 s of
staleness and clock drift at and beyond 2 s. A selected record is neither
a packet count nor evidence that a specific path heard every advertisement.
Snapshots are checked for synthetic address, name and scanner leaks.

| Wi-Fi evidence | Continuity rule |
| --- | --- |
| Access-point cache | Each observer reports its own cached counts. The total counts reports and can include the same AP more than once. |
| Operating-channel survey | Require one in-use channel. A denied AP dump can still leave usable survey data. Noise in dBm stands alone. Busy percentage requires consecutive valid counter pairs less than 40 s apart. |
| Interface identity | Compare the existing iw listing's name, ifindex and wdev, or the native index and wdev. Never export the comparison key. Missing identity suppresses busy time. |
| Managed station | Keep one shared 3.5 s budget. Duplicate managed identities stop before a peer query. The optional interval_reason explains missing comparisons without exporting peer or association data. |
| PHY and administrative flags | Independent inventory snapshots. Removal must drop old frequencies and counts. |

Before the change both backends selected the first of two operating
channels. A reused interface name could give a false 0% busy result.
The shared matrix now exercises denied cache access, genuine zero, reset,
retune, impossible totals, stale intervals, disappearance and recovery
through both readers and RemoteWifiFeed. Association and multi-link cases
belong to the native station reader. The iw cache and relay have no
station query. [Local link semantics](local-wifi-links.md) still apply.
Changes between polls can go undetected. A channel survey cannot establish
wideband RF power or trigger an alarm.

## Verification at 11292b6

[Native verification](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/50165521898)
passed on Linux amd64 and arm64 with 290 Python passes, one non-Linux
guard skipped and 81 DOM passes each. Both ran the isolated Core 2026.12.2
smoke, workload and Marketplace installer checks. Windows passed the guard
with 282 Python passes overall, nine Linux-only skips and 81 DOM passes.
The [first native run](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/50165347070)
caught a missing sysfs newline in the new fixture. The parser remained strict.
[Marketplace validation](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/50165521875)
passed ten checks with zero invalid integrations.

The local and downloaded implementation ZIP SHA-256 was
`6031828c98a8f029204991eea7b5ee5d116580ac4c16aba7e9238581da42e06e`.
Use the [archive procedure](release-readiness.md) at the literal
`11292b6b797d236da35db7aa08355362ca8e59e6` commit.
The documentation commit has different bytes. Seven hosted PNGs matched
the prior captures. The [updated Wi-Fi screen](evidence/obs-1/wifi-desktop.png)
shows the operating channel alongside the cache and Bluetooth history.
The screenshot is synthetic. No live home or radio was exercised.

## Cost and limits

Three local pairs used the [QA workload](evidence/qa-1/README.md) in the
pinned Core image, one CPU and 768 MiB. Each pass used 2,048 selected
records and retained 120 rows, 8,401 compact bytes and 393 compressed bytes.
Times exclude setup and the initial pass. RSS covers the whole process.

| Order | Baseline p95 ms | Updated p95 ms | Baseline peak KiB | Updated peak KiB |
| --- | ---: | ---: | ---: | ---: |
| Baseline first | 0.7919 | 0.7922 | 25276 | 25044 |
| Updated first | 0.7691 | 0.7584 | 25176 | 25276 |
| Baseline first | 0.7763 | 0.7511 | 25176 | 25320 |

No pair crossed the 20% investigation threshold. These measure the cache
operation alone. They establish no speedup or hardware compatibility.
No scan, connection, scanner subscription, external request or model
inference was added. Existing observer options disable the respective local
reads. Unload retires the runtime and clears Bluetooth. To roll back the
display, omit interval explanations and retain the invalid-interval guards.
No migration is required.
