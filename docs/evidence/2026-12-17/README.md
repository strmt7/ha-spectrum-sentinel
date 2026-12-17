# Verification archive · 17 December 2026

These are historical results for **two different commits**, not a badge for
whatever is on `main` today. Start with the [implementation plan](../../implementation-plan.md)
or the [catalog checklist](../../hacs-readiness.md). Nothing here is loaded by
the integration. No account data, site configuration, radio dumps or tokens
are needed for the offline checks.

## What to trust

- [Stable v0.16.0](v0.16.0/verification.json) records the release, digests,
  native jobs, upgrade from v0.15.0 and an actual custom-link GitHub download
  into disposable Core using existing authorization. Not fresh consent or a
  default-catalog installation.
- [Unreleased 0.17.0](v0.17.0-candidate/verification.json) records the
  pre-documentation commit, both native suites, isolated upgrade, synthetic
  Bluetooth load, hosted browser and virtual SoapySDR runs. The `tag` field
  is the packer's expected version, **not** evidence of a published release.
  The two reports have different formats; use their common `candidate` block
  to reconstruct either input. Check `commit` before reusing any measurement.
- [Repository inventory](source-manifest.json) covers the 132 original paths, not
  the new documentation. `ast` means parsed Python; `json` means decoded;
  `text` means UTF-8 checked; `image` means parsed PNG. The hashes describe
  file contents, not Git object IDs. The probes below explain the extra data.
- [Catalog snapshot](catalog.json) separates the latest visible PR checks
  from superseded jobs and records the validation-to-release timeline.
  Re-query upstream before making a decision. A closed or merged PR changes
  the next step. Do not copy a prior checklist into a new submission.
- [amd64 packages](v0.17.0-candidate/debian-packages-amd64.tsv) and
  [arm64 packages](v0.17.0-candidate/debian-packages-arm64.tsv) preserve
  the inventories from the two unpromoted receiver image jobs. Compare
  each file's SHA-256 with `soapy_software_only[arch].inventory_sha256`
  in the candidate report. Fields in order: install status, binary package,
  architecture, source package, source version, binary version. These
  describe the isolated test images only, not a deployed system or a
  guarantee that today's rebuild will resolve the same packages.
- [Capture index](screens.json) maps the 13 original screenshot entries to
  nine distinct PNGs. Identical images share one file. The Actions wrapper,
  local screenshot ZIP, individual files and deterministic source archive are
  different checksum domains. The rendered PNGs, not ephemeral ZIP wrappers,
  are the review artifacts. No source ZIP needs to be nested in this repo.

## Hosted Chrome captures

All scenarios use synthetic data, not a customer's Home Assistant screen.
The labels below link to the original hosted PNGs. Duplicate links are
intentional and mean the bytes match across versions.

### v0.16.0

- [overview-desktop.png](v0.16.0/overview-desktop.png)
- [overview-empty-phone.png](v0.16.0/overview-empty-phone.png)
- [overview-phone.png](v0.16.0/overview-phone.png)
- [spectrum-desktop.png](v0.16.0/spectrum-desktop.png)
- [wifi-desktop.png](v0.16.0/wifi-desktop.png)
- [wifi-no-cache-phone.png](v0.16.0/wifi-no-cache-phone.png)

### v0.17.0-candidate

- [bluetooth-phone.png](v0.17.0-candidate/bluetooth-phone.png)
- [overview-desktop.png](v0.16.0/overview-desktop.png)
- [overview-empty-phone.png](v0.16.0/overview-empty-phone.png)
- [overview-phone.png](v0.17.0-candidate/overview-phone.png)
- [spectrum-desktop.png](v0.16.0/spectrum-desktop.png)
- [wifi-desktop.png](v0.17.0-candidate/wifi-desktop.png)
- [wifi-no-cache-phone.png](v0.16.0/wifi-no-cache-phone.png)

## Rebuild both receipts and validate every image

Run this Python block from the root of a full clone with Git and Python
available. Use a clean, disposable workspace. No network, hardware or live
Home Assistant is involved. If a later packer changes, run the block from
this documentation revision. A digest mismatch must be investigated, not
fixed by overwriting the receipt. The source archive includes documentation;
a later documentation commit will naturally have a different hash.

```python
from hashlib import sha256
from pathlib import Path
import json, subprocess, sys, tempfile

if not __debug__:
    raise SystemExit("Run with assertions enabled")
root = Path("docs/evidence/2026-12-17")
expected = {
    "v0.16.0": ("c7cfe54354ce7ba5005a74ff866dab6e676af640", 6),
    "v0.17.0-candidate": ("f42a98635504deceba9b4b808af879b863180221", 7),
}
screens = json.loads((root / "screens.json").read_text("utf-8"))
assert set(screens) == set(expected)
seen = set()
for label, group in screens.items():
    report = json.loads((root / label / "verification.json").read_text("utf-8"))
    c = report["candidate"]
    assert (c["commit"], len(group["captures"])) == expected[label]
    native_reports = report.get("soapy_software_only", {})
    if label == "v0.17.0-candidate":
        assert set(native_reports) == {"amd64", "arm64"}
        image_names = report["visual_proof"]["screens"]
    else:
        image_names = report["visual_proof"]["screen_sizes"]
    assert set(group["captures"]) == set(image_names)
    for shot in group["captures"].values():
        seen.add(shot["sha256"])
        data = (root / shot["path"]).read_bytes()
        assert len(data) == shot["bytes"] and sha256(data).hexdigest() == shot["sha256"]
    for arch, native in native_reports.items():
        packages = root / label / ("debian-packages-" + arch + ".tsv")
        assert sha256(packages.read_bytes()).hexdigest() == native["inventory_sha256"]
    with tempfile.TemporaryDirectory() as work:
        out = Path(work) / "bundle"
        subprocess.run(
            [
                sys.executable,
                "-B",
                "-m",
                "release_tools.candidate",
                "--commit",
                c["commit"],
                "--tag",
                c["tag"],
                "--output",
                str(out),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
        )
        built = json.loads((out / "candidate.json").read_text("utf-8"))
        assert built == c
        data = (out / c["archive"]["name"]).read_bytes()
        assert sha256(data).hexdigest() == c["archive"]["sha256"]
    print(label, c["commit"], len(group["captures"]), "captures OK")

source = json.loads((root / "source-manifest.json").read_text("utf-8"))
assert len(seen) == 9
assert source["base_commit"] == expected["v0.17.0-candidate"][0]
manifest = source["git_blob_manifest"]
assert len(manifest) == source["tracked_files"] == 132
with tempfile.TemporaryDirectory() as work:
    import zipfile

    out = Path(work) / "bundle"
    subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            "release_tools.candidate",
            "--commit",
            source["base_commit"],
            "--output",
            str(out),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
    )
    with zipfile.ZipFile(next(out.glob("*.zip"))) as archive:
        files = {
            f.filename.split("/", 1)[1]: f for f in archive.infolist() if not f.is_dir()
        }
        assert set(files) == set(manifest)
        for path, meta in manifest.items():
            data = archive.read(files[path])
            assert len(data) == meta["bytes"]
            assert sha256(data).hexdigest() == meta["sha256"]
print(len(manifest), "baseline source files OK")
```

## Reproduce the three findings

Use a disposable full checkout of the `base_commit` in `source-manifest.json`.
The probes use the real parsers, cache and custom element. They do **not**
start Home Assistant, access devices, launch Chrome or contact external
services. The expected observations describe the baseline, not desired
behavior after implementation. Run the blocks from that checkout's root.

### Mixed Thread router states and selected RF detail

Run with `python -B`. One loaded router and one loaded plus one retrying
router produced identical rows with `routers: 1`. The count is accurate for
loaded entries; the missing information is the other entry's state. The
second probe produced **156,452 bytes** for one selected detail object with
48 rows of 512 identical values. That is compact JSON before compression,
not a complete snapshot, measured wire transfer or worst-case bound.

```python
import json
from types import SimpleNamespace as Stub
from custom_components.spectrum_observatory.mesh_observations import MeshCache
from custom_components.spectrum_observatory.power import PowerFeed, SpectrumFrame

entries = [Stub(state=Stub(value="loaded"))]


def lookup(domain, **kwargs):
    return entries if domain == "otbr" else []


def read(when):
    mesh = MeshCache(Stub(config_entries=Stub(async_entries=lookup)))
    mesh.refresh(at=1800000000, steady=when)
    return [r for r in mesh.rows(when) if r["family"] == "thread_router"]


one = read(100)
entries.append(Stub(state=Stub(value="setup_retry")))
mixed = read(100)
print("one", one, "mixed", mixed, "equal", one == mixed)

feed = PowerFeed()
for i in range(48):
    now = 1800000000 + i
    frame = SpectrumFrame.from_json(
        {
            "source": "fixture",
            "measured_at": now,
            "start_hz": 2400000000,
            "step_hz": 20000,
            "unit": "dBFS",
            "values_db": [-70.0] * 512,
        },
        now,
    )
    feed.accept(frame, now, steady_now=100 + i)
detail = feed.detail("fixture", 147)
print(
    "rows",
    len(detail["waterfall"]),
    "bytes",
    len(json.dumps(detail, separators=(",", ":")).encode()),
)
```

### Hidden tab

Install the locked development dependencies as described in
[the handoff](../../../AGENTS.md). Pipe this JavaScript block to
`node --input-type=module`. Observed in jsdom: one request on mount and
one more during the hidden interval. This exercises the component timer,
not a browser's throttling policy. A regression test should use controlled
timers instead of waiting for wall time. jsdom defaults to a nonvisual
document; the initial visible state below is intentional.

```javascript
import { JSDOM } from 'jsdom';
const d = new JSDOM('<!doctype html>', { pretendToBeVisual: true });
for (const k of ['document', 'HTMLElement', 'customElements', 'Blob', 'URL']) {
  globalThis[k] = d.window[k];
}
await import('./custom_components/spectrum_observatory/panel.js');
const p = document.createElement('spectrum-observatory-panel');
let calls = 0;
p.hass = { user: {id: 'demo', is_admin: true}, connected: true,
  connection: {}, callWS: async () => {
    calls++;
    return { at: 1800000000, alarm: null, feed_enabled: false,
      power_sources: [], wifi_sources: [], ble: {state: 'no_scanner'},
      trends: [], power: null };
  } };
document.body.append(p);
await new Promise(r => setImmediate(r));
const atMount = calls;
Object.defineProperties(document, {
  visibilityState: {value: 'hidden'}, hidden: {value: true}
});
document.dispatchEvent(new d.window.Event('visibilitychange'));
await new Promise(r => setTimeout(r, 4300));
p.remove();
console.log({ atMount, hiddenPolls: calls - atMount });
d.window.close();
```

## Reproduce the Bluetooth history workload

This measures the **cache update**, not the separate scanner-path payload
benchmark. Run the Python block from the root of a clean checkout of
`f42a98635504deceba9b4b808af879b863180221` with `python -B`. Use the
[pinned Linux Core image](../../../.github/workflows/verification.yml)
for the original environment: read-only source, no network or device
mounts, one CPU and 768 MiB memory. The block also runs on a development
interpreter, reporting Linux peak RSS only where available.

The first pass establishes a baseline. Each of the next 120 checks is ten
seconds later. All 2,048 records in each pass share a new timestamp 0.1
seconds before that check. Construct the records outside the timer. Measure
`record` only, discard the baseline timing and use cut 19 of the default
exclusive `statistics.quantiles(..., n=20)` for p95. Expect 120 rows,
8,401 compact UTF-8 bytes and expiry at 40 seconds. Timing and whole-process
peak RSS are observations, not equality tests or incremental HA costs.

```python
import json
import statistics
import sys
import time
from types import SimpleNamespace
from custom_components.spectrum_observatory.observations import (
    BLE_HISTORY_ROWS,
    MAX_BLE_RECORDS,
    BluetoothCache,
)

if not __debug__:
    raise SystemExit("Run with assertions enabled")
assert (BLE_HISTORY_ROWS, MAX_BLE_RECORDS) == (120, 2048)
cache = BluetoothCache(enabled=True)
timing = []
for i in range(BLE_HISTORY_ROWS + 1):
    t = 1000 + i * 10
    records = [
        SimpleNamespace(time=t - 0.1, rssi=-50 - j % 40) for j in range(MAX_BLE_RECORDS)
    ]
    start = time.perf_counter_ns()
    cache.record(records, scanners=1, at=1800000000 + t, steady=t)
    timing.append((time.perf_counter_ns() - start) / 1e6)
rows = cache.signal_history(t)
assert len(rows) == BLE_HISTORY_ROWS
assert all(
    row["count"] == MAX_BLE_RECORDS
    and set(row) == {"count", "at", "strongest_dbm", "median_dbm"}
    for row in rows
)
assert cache.signal_history(t + 40) == []
size = len(json.dumps(rows, separators=(",", ":")).encode("utf-8"))
assert size == 8401
result = dict(
    records=MAX_BLE_RECORDS,
    rows=len(rows),
    median_ms=round(statistics.median(timing[1:]), 3),
    p95_ms=round(statistics.quantiles(timing[1:], n=20)[18], 3),
    history_compact_json_bytes=size,
)
if sys.platform.startswith("linux"):
    import resource

    usage = resource.getrusage(resource.RUSAGE_SELF)
    result["peak_process_rss_kib"] = usage.ru_maxrss
print(json.dumps(result))
```
