# Spectrum Sentinel implementation plan

**29 December 2026 · v0.16.0 remains stable. v0.17.0 is on hold.**
The passive Home Assistant integration has passed automated installation,
upgrade, recovery and browser tests. Testing the native settings form
also exposed missing selections. We still need to see whether a new
user can tell a quiet channel from a missing reading. We also lack a
reviewed support profile for a physical spectrum receiver.

**Next engineering change · installation to the first useful reading**

Follow a fresh install and an upgrade from v0.16.0 through setup,
Overview, a source report, a settings change and recovery. Start without
an external receiver. This is the path every installation shares. Prioritize
blocked setup, lost history, misleading coverage and inaccessible controls
over additional device fields, isolated layout tweaks and refactoring.
Start the [first-use study](#ux-1-first-use-and-accessibility) as soon as
a consenting new user is available. Keep the software checks moving
independently.

This page sets priorities. The [engineering record through 92571e2](implementation-history.md)
preserves the original task specifications, failed experiments, screenshots
and earlier decisions.
Keep new measurements in their subject documents and update the status
and next action here.

## What has been verified

The latest verified baseline here is [80cc2f2](https://github.com/strmt7/ha-spectrum-sentinel/commit/80cc2f2dd27e35c40f6ea972bb50280b52f644f1).
It differs from [v0.16.0](https://github.com/strmt7/ha-spectrum-sentinel/releases/tag/v0.16.0)
by 623 commits and 311 paths, including 26 integration files. Review the
[whole change](https://github.com/strmt7/ha-spectrum-sentinel/compare/v0.16.0...80cc2f2),
including installation instructions and changed defaults. This is a much
larger release than the Bluetooth chart proposed on 17 December.

| Evidence at 80cc2f2 | Result | What it leaves open |
| --- | --- | --- |
| [Verification](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52586203446) | Core 2026.12.2 and 2026.12.4 on native Linux AMD64 and ARM64 passed setup, lifecycle, mesh and Marketplace rehearsals. | Physical HA OS, USB passthrough, host permissions and a real store download of the future tag. |
| [Python and panel checks](verification.md) | 795 Python cases. Windows skipped 12 that ran on both Linux architectures. Each Linux run skipped the non-Linux guard covered on Windows. All 769 panel tests passed. | Test count alone cannot show untested branches or user comprehension. |
| [Hosted Chrome](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52586203446/job/162715641769) | 364 layout cases, 263 captures and [94 install and upgrade screens](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52586203446/job/162715642419). Reviewed empty, single-sensor, Bluetooth, Wi-Fi, mesh and settings screens at 360 and 1360 CSS pixels. | Review of every changed journey, screen reader behavior and embedded clients. |
| [Source and recovery](release-readiness.md) | The four native digests agreed. Local and hosted bundles matched. All 344 source members matched GitHub and all 29 runtime files matched Git. The failed update restored the prior installation. | Every commit, including this plan, changes the archive. Rebuild at freeze. |
| [Marketplace](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52586203338) | All ten HACS checks and hassfest passed. Fourteen separate catalog PR checks passed. | [The reviewer](https://github.com/hacs/default/pull/16607#pullrequestreview-6538109495) requested changes. No v0.17.0 tag, approval or default listing. |

## Where the work lives

The review indexed all 343 tracked paths at the baseline. Counts describe
that tree. Follow the links into the source for behavior and into tests
for limits. A file inventory cannot stand in for a line-by-line audit.

| Scope | Path through the system | Most important check |
| --- | --- | --- |
| [Core](../custom_components/spectrum_observatory/) · 29 files | Config flow → runtime → independent observers → snapshots → WebSocket and panel. Three sensors and two binary sensors publish without a browser. | A disabled, missing or delayed source must never keep another reading alive. |
| [Tests](../tests/) · 88 | Unit cases, native Core, installer, browser, offline replay and virtual receiver. | Distinguish synthetic input, a real library and a physical observation. |
| [Benchmarks](../benchmarks/) · 27 | Projection, report refresh, Bluetooth payload, FFT and offline prediction. | Keep inputs, baselines, counterexamples and measurement scope together. |
| [Collectors](../collectors/) · 8, [broker](../receiver_broker/) · 7, [deployment](../deploy/soapy/) · 2 | Optional readers and uploads, simulated scheduling and packaging. | No collector import, radio ownership or container requirement in Core. |
| [Release tools](../release_tools/) · 3, [workflows](../.github/workflows/) · 4 | Candidate builder, optional image verification, native and browser jobs, validation and comparisons. | Tie each result to its inputs, revision and architecture. |
| [Docs](./) · 159, root · 15, [example](../examples/corroborated_rf_advisory.yaml) · 1 | User guidance, policies, dependencies, receipts and an optional automation. | Load the shipped example in Core. Require independent contact evidence. RF alone must not trigger it. |

## Work order

**Scope for v0.17.0.** Review the passive integration and the features
already in the package. Resolve misleading readings, lost access controls,
broken upgrades and blocked user tasks before freezing. Confirm what
happens to event history and baseline learning on restart. Document any
remaining untested configurations. A new receiver, a support download
and live prediction are outside this scope. The existing catalog review
can resume only after the release containing the requested changes.

| Order | Work and owner | Finish when |
| --- | --- | --- |
| 1 | Integration and panel maintainers · UX-1 and CORE-1 | Prove the first-use and upgrade paths below. Verify access, history and all five entities during recovery. Run independent observation alongside development. |
| 2 | Integration maintainer · OBS-1 to OBS-3 | Resolve gaps that affect several sources, automation decisions or confidence in the displayed evidence first. Narrow unsupported claims. |
| 3 | Release maintainer · CAT-1 and QA-1 | Confirm the reviewer’s helper paths, installer behavior and resource costs on both architectures. Repeat on the proposed release commit. |
| 4 | Panel and integration maintainers · UI-3 and SUPPORT-1 | Keep the completed extractions covered. Defer cosmetic changes, additional metrics and optional support features unless they unblock a task above. |
| 5 | Release maintainer · REL-1 | Freeze one reviewed revision after the applicable checks and unresolved findings are reconciled. |
| 6 | Maintainer · REL-2 and CAT-1 | Only after release conditions are satisfied, verify the published install. Handle upstream review separately. |
| Separate | Receiver and research maintainers · RX, PKG, EVAL | Qualify each new claim independently. Leave unsupported functions unavailable. |

## Quality review

### CORE-1: Lifecycle and privacy

**Failed shutdown.** A direct unload refusal left the entry loaded in
the original test. Through Core’s entry manager a refusal instead left
the observers running after disablement or removal. Both failures were
reproduced on isolated Core 2026.12.2. The [new cases](verification.md#failed-shutdown)
passed locally with three pending reads and a partial platform unload.
The existing refusal case and ordinary reloads still passed. Keep the
restart requirement when Core cannot finish unloading a platform.
The [four native jobs at 265951f](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52563054442)
passed both cases. The source bundle contained 338 matching files,
including 29 matching runtime files. [Marketplace validation](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52563054410)
passed on the same revision.

Keep the existing [lifecycle cases](../tests/ha_lifecycle.py) and
[Core harness](../tests/ha_smoke.py). Follow a no-op settings save, a
sensor reorder, a feed key change, an opt-out during a delayed read, an
unload refusal, successful unload and cold restart. Use synthetic data.

- Check all five entities with the panel closed. Compare timer expiry
  against the reported deadlines. Keep a measured zero distinct from
  unavailable. Reject late results from an old runtime. Verify no remaining
  tasks, timers, subscriptions or duplicate routes on reload.
- Exercise administrative and ordinary users, disconnection, reconnect,
  account changes during export and key replacement during intake. Verify
  the old key stops working, the new one resumes and revoked users lose
  pending downloads and retained views. Check logs, responses and artifacts
  for fixture identifiers. Follow [private reporting](../SECURITY.md).
- Preserve UI-1, API-1 and UI-2. A hidden panel issues no polls, a stalled
  connection stays bounded, and the [three scoped replies](scoped-snapshots.md)
  coexist with older full snapshots. No panel action triggers collection.
  If a lifecycle change fails, revert it and keep the failing fixture.

### UI-3: Source status

At baseline [panel.js](../custom_components/spectrum_observatory/panel.js)
has 15,379 lines. `SpectrumPanel` starts 5,386 lines from the end. The main
[panel test file](../tests/panel.test.mjs) has 16,407 lines even after
the [focused suites](../tests/panel/) were introduced. This raises the
cost of reviewing one interaction. It does not measure browser speed.

**Warning extraction in development.** `MeshWarnings` now owns shortcut
identity, replacement notices, current report lookup and settings link
placement. The panel still decides when to refresh, which rows a viewer
can see and how to navigate. Check revisions before replacing any rows.
Otherwise a new controller in the same slot can inherit the old focus.

The [focused suite](../tests/panel/mesh-warnings.mjs) preserves the 19
original cases unchanged. All 19 and a new search restoration case passed
on both sides of the extraction. The new case opens a hidden Matter report,
replaces it, follows the notice and uses Escape to restore the previous
Z-Wave search. At [6582472](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52538857304)
all 752 original test names and the new case passed. Chrome checked the
notice and keyboard return at 320 and 1360 CSS pixels. In the
[paired simulation](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52538857219)
against 92571e2, warning refresh p95 changed by −1.0% on AMD64 and
+3.5% on ARM64. Peak RSS changed by less than 1% in both workloads.

**Report filters.** `ReportFilters` owns the search field, group counts,
tips, scanner identity warnings and displaced searches. A valid empty
reply can retain a search. Lost access clears it. The
[refresh tests](../tests/panel/report-refresh.mjs) follow a sensor
through a reorder, a threshold crossing and a return. On unchanged input,
the original scanner and sensor fixture produced 13 redundant attribute
writes in the filter controls. The new observer test requires zero, then
checks the report count and scanner action when the scanner disappears.
All 53 focused filter, refresh and warning cases passed after extraction.

**Row updates.** The filter change is isolated at
[1111910](https://github.com/strmt7/ha-spectrum-sentinel/commit/1111910d76037b53d826b429764f57f57021ba4e).
[4bcbaeb](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52542209531)
moved row creation, keys, ordering and expanded times to `ReportRows`.
All 753 earlier panel tests and both new cases passed. All 66 later
rows and the open sensor times survived scanner removal and return
on both architectures. The search and settings captures matched the
previous revision. Of 263 captures, four others differed by seven or
eight pixels each. The [paired workloads](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52542209575)
showed search edit p95 down 8.3% on AMD64 and 6.9% on ARM64 against
6582472. Reopening warnings took 0.48 and 0.27 ms longer at p95,
respectively. Peak RSS stayed within 1% of that control. This closes
the extraction checks below. First-use observation remains open.

1. Capture the current warning behavior. Move the related tests to a
   focused mesh suite imported by the existing entry point. Compare test
   names and counts before and after the move. Keep the existing harness.
2. Extract the warning list, change notice, revision comparison and settings
   link selection from `SpectrumPanel`. Give the extracted code the current
   rows and callbacks for navigation. Keep polling, access changes and page
   ownership in the panel. Keep one installed JS file and the hashed URL.
3. Exercise two controllers, an unseen Matter symptom change, a replaced
   client, a hidden result, a pending search, a focused link, changed access
   and a stale row. Require one visible settings link per integration, on the
   selected warning when available. Preserve the search, keyboard return
   and live announcement. Never carry a selection to an unverified owner.
4. Only after parity, move report filtering and row reconciliation in a
   separate change. Keep keyed rows mounted and verify the scanner removal
   case. Revert each extraction independently if behavior or cost regresses.

### QA-1: Cost and reliability

Use the [paired comparison](verification.md#comparing-hosted-runners)
and [combined workload](evidence/qa-1/README.md#combined-workload).
The [29 December comparison](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52534733669)
alternated two revisions on each runner. The 89-row report test retained
88 rows per poll. Median process p95 refresh fell from 65.1 to 50.6 ms
on AMD64 and 98.2 to 75.3 ms on ARM64 between 7a26acf and 92571e2.
These are jsdom results. They exclude browser layout and paint.

For UI-3, the workflow compares against **92571e2** and **6582472** as
well as the historical control. Use the same fixture, Node version,
lockfile and runner for both sides. Alternate the order for at least
three pairs. Keep all samples, including failures.
Investigate any repeatable p95 or peak memory increase over 20% before
accepting the change. Never trade away an assertion for speed.

**Source order.** At d76e634, replacing a selected controller
took longer in all 16 paired jsdom runs against the two UI-3 baselines.
The [source order experiment](verification.md#controller-changes-in-the-browser)
isolated the cost of walking a longer shadow tree. At d69f9cb the
increase repeated in jsdom. Across 336 replacements and reopens in
Chrome, no median p95 increased by 20% at either width. Keep the requested
report first. Retain the browser check alongside both Node comparisons.

Record first load separately from steady refresh, search edits, response
size, heap, peak RSS and event loop lag. Cover 2,048 Bluetooth records,
full histories, empty sources, simultaneous reports and repeated disconnects.
The 92571e2 combined fixture produced 16,389 bytes for summary, 172,842
for power and 41,314 for survey. Its simulated 240-second stall peaked at
two outstanding calls. Preserve those limits on that fixture unless a
reviewed schema change explains a difference. Measure browser rendering
and live host cost independently before making claims about either.

### UX-1: First use and accessibility

Both the v0.16.0 and development manifests open the repository README.
At e459e58 installation began at line 350 and the introduction named
unreleased controls. The [quick start](../README.md) now separates the
two sets of labels. The [panel guide](panel-guide.md) covers daily use.
The [receiver guide](receiver-guide.md) contains optional sender setup.
Before a release, check the instructions against the installed version.

The [custom-link fixture](../tests/marketplace_custom_smoke.py) now
accepts setup defaults before exercising the all-off case. The
[panel replay](../tests/installed_panel.mjs) follows the resulting Core
responses from Overview into the sensor report, through a gap and back.
Both steps passed in [all four jobs at a3e74e6](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52554087150).
This covers one existing signal sensor in a simulated shell.

The [v0.16.0 rehearsal](scoped-snapshots.md#across-a-marketplace-update)
on isolated Core 2026.12.2 exposed a real compatibility failure before
restart. The new panel now retries the old API and renegotiates after
restart. On the local rerun, both opt-outs and all five entity identities
survived, including one edited ID. The old event cleared. A fresh rise
reached the automation entities without the sidebar. The running module
remained available through a simulated second file replacement. All four
[native jobs at 1f82aba](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52558908529)
passed. The hosted source bundle matched the local build and all 337
files matched the GitHub archive. [Marketplace validation](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52558908687)
passed on the same revision.

The [next check](verification.md#first-use-screens) adds a home with
no adapters and both directions of the restart. In the local Core
2026.12.2 rehearsal a waiting sensor row had no source, time or value.
The installed panel offered setup help. The released panel read the
new server’s full responses, dropped the old event and showed the next
rise. These local checks used a simulated DOM. The [hosted replay at
552775b](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52561183719/job/162628542104)
passed at 360 and 1360 CSS pixels with 32 captures. Review showed
that a home without readings still counted 11 “reports”. A single
signal sensor appeared twice on desktop, with unused space below
the main reading.

The [first-use review](evidence/competitive-review/interface-review.md#first-use-without-a-receiver)
led to **Source status**, a count of entries and a direct route to
signal sensors. A lone reading uses the full width. Its second
shortcut is in **About these readings**. Both local Core replays
passed with the new layout in a simulated DOM, including the return
to Overview. The [first hosted check](verification.md#first-use-screens)
stopped at the single-sensor screen. With the same panel bytes,
[ddd95da](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52567364300/job/162650079375)
passed the revised visibility checks, touch and keyboard journeys, and
saved 40 captures. Review confirmed a single reading on the initial
screen and working links in both layouts.

**Bluetooth only.** On isolated Core 2026.12.2 the entity counted zero
but Overview said “No fresh observations” with no link to the count.
The [installed panel replay](verification.md#bluetooth-on-first-use)
now follows zero, one report, a pause, scanner removal and recovery.
The local rerun passed, including distinct received and advertised
power values. The [first change](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52569341639)
also required scanner details for a fresh zero. The full panel suite
caught a regression when only the total and Wi-Fi inventory were
available. Accept complete totals independently. Require a scanner
for a zero in a waiting window. Keep a live sensor ahead of an empty
Bluetooth count. [581e19b](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52570240603/job/162660119928)
passed the replay at both widths. The screenshots distinguish a quiet
scanner from a disconnected one and show the replacement’s new values.

**Wi-Fi without saved networks.** Both readers passed the [AMD64 guest test](evidence/device-compatibility/hwsim.md).
The portable replay passed [on both architectures](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52574678869).
[4be7d17](https://github.com/strmt7/ha-spectrum-sentinel/commit/4be7d173d31c0f453cddfd863f9aa93342e5fb7f)
had 795 Python and 765 panel cases, with matching 342-file archives.
The [installed Core rehearsal](verification.md#wi-fi-on-first-use)
then exposed conflicting first actions. The headline described a queue,
the chart showed adapter bands and the shortcut offered transmit power.
The local rerun now starts with the adapters, labels power as a setting
and keeps current readings ahead of settings. Seven updates covered
0%, 24%, a gap and 37% after recovery. At 614d5ce the [installed
screens](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52577343462/job/162684911736)
passed at 360 and 1360 CSS pixels. The separate [320 px
check](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52577343462/job/162684911015)
caught an overlong picker label. Keep the compact **Settings** label
and show **Transmit power setting** in the option details and the
reading itself. This passed at [bf87edc](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52580178288/job/162694765599).
The next failure involved live Bluetooth alongside a Wi-Fi adapter
with settings but no channel survey. The test followed the main
Bluetooth action expecting Wi-Fi. Follow both routes and keep the
original checks on frequency, units and visible limits at 125% text.

**Partial mesh coverage.** The [installed Core rehearsal](verification.md#mesh-networks-on-first-use)
exposed a first screen that said only that diagnostics were available
when a controller was missing. The panel now names the affected
integration and opens its report. Five reports remained during the
Z-Wave JS failure, three during a Matter device list failure, and six
after recovery. The isolated Core 2026.12.2 and DOM checks passed.
[Hosted Chrome](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52580178288/job/162694766147)
passed both widths. The recovery image put “No current readings”
next to a saved −68 dBm reading. Keep the saved reading and its age
caveat. Hide the empty measurements section while those reports are
shown and restore it as soon as a measurement arrives, including 0%.
The [next browser run](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52581866781/job/162700567130)
passed the narrow Wi-Fi checks. [All 80 install and upgrade captures](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52581866781/job/162700566951)
passed, including mesh recovery.

**Settings and Events.** The [native form check](verification.md#options-as-home-assistant-displays-them)
reproduced an empty receiver section even though Home Assistant had
saved an active receiver. Removing the section defaults restored the
receiver and selected sensor in the actual frontend initializer. The
isolated HTTP and panel replays kept a prepared review on an unchanged
save. A real edit caused one reload. A new event arrived after the old
one expired. A refusal hid both settings and readings and retired the
download. The [desktop and phone replays](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52586203446/job/162715642419)
returned to Events after access was restored. The [next test](verification.md#home-assistant-sidebar-and-dialog)
uses Home Assistant’s packaged shell. Check its sidebar, actual options
dialog, expanded sensor and receiver fields and return from Settings.
Inspect the saved values in Core independently of the visible form.
The [first attempt](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52589203993/job/162725967456)
reached the installed panel but Home Assistant asked to confirm the
test home's loopback address. After confirming that exact change, the
[next run](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52591129770/job/162732641517)
showed an **Add hub** button that could never succeed. The integration
now declares its single entry to Home Assistant. Fresh install and
upgrade tests check Core refuses a second entry without replacing the
running one. At [5c036a3](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52594011602/job/162742552239)
the desktop run found the gear, verified both saved sections, submitted
unchanged settings and returned through the sidebar. The next check
stopped at the switch to 360 px. Require the viewport, drawer button and
panel bounds together before using the touch controls. The
[phone run](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52595420920/job/162747387402)
then opened the drawer but stayed on the current page. Go to Home
Assistant Settings and return to the panel through the drawer before
testing a change to the sensor switch. At
[c4f46a6](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52597379459/job/162754120857)
the phone completed that change. Core confirmed the reset, but browser
Back immediately after **Finish** left the integration page open.
Check the visible Home Assistant Back button after the dialog closes.
Before saving, open the latest rise from Overview at both widths. Verify
the focused row matches the event, unchanged settings keep it, and
disabling the sensor removes both the reading and the old event.

**Opening a source.** The 80cc2f2 phone capture showed Bluetooth setup
above the requested signal. Its desktop counterpart put a working
Bluetooth scanner in the narrow column beside an empty Wi-Fi report.
The [source navigation tests](../tests/panel/navigation.mjs) now require
the chosen section first until the reader leaves Sources. Refreshes and
scanner loss must preserve the order. Recheck the [hosted replay](verification.md#first-use-screens)
without scrolling the requested signal into view from the test.

1. Follow the [custom link](marketplace-install.md) in isolated Core.
   Record the offered version, first setup title and sidebar registration.
   On upgrade preserve disabled sources and the existing entry. Check
   the same actions after a cold restart. Keep the catalog review separate.
2. Connect the isolated Core snapshot to the hosted panel exercise using
   synthetic inputs only. Compare the actual setup defaults and response
   fields with what each view needs. Cover no adapters, Bluetooth only,
   an empty Wi-Fi cache with live counters, a sensor only and partial mesh
   coverage. Verify the first action leads to evidence or a useful setting.
3. Follow that action at phone and desktop widths with keyboard and touch.
   Change source availability while the view is open. Verify the previous
   value expires, unrelated sources keep updating and focus stays usable.
   Check for a clear distinction between zero, unavailable and sample data.
4. Compare a settings save with and without changes. Show the consequence
   for event history before a destructive change. Verify the panel resumes
   and that access loss clears previous readings. Record which steps used
   real Core, a simulated shell or human observation. Fix failures before
   polishing secondary views.

The [six exercises](evidence/ux-1/README.md) are ready. No participant
outcome is recorded. Use a reviewed, isolated build with synthetic data,
informed consent and anonymous notes. Give one prompt at a time. Use B or
F for first exposure to sensors and mark the other as follow-up. Record
first action, result, help needed, misinterpretations and how the person
recovers. The frozen exercises cannot test live settings.

| Journey | What to verify |
| --- | --- |
| Setup and Overview | Start with no extra receiver. Identify the next useful action and explain why missing data cannot establish a quiet band. |
| Sources | Find a working source alongside an unavailable one, distinguish cache age from sample time, change a filter, then return to the same selection. |
| Spectrum and Surveys | Tell sample data from live power and recorded bins. Read a marker with units, change source and recover from expiry without an invented value. |
| Events | Inspect one event and its evidence. Distinguish overlap from causation. Check download, cancel, expiry and permission loss with synthetic data. |

Walk all five workspaces, submenus and configuration errors with keyboard,
touch and a screen reader. Test [reflow](https://www.w3.org/WAI/WCAG22/Understanding/reflow.html),
enlarged text, short windows, reduced motion and focus after updates in both
Home Assistant shells. The panel stays dark. Capture the old and corrected
states. Fix and repeat any blocked task, lost focus, inaccessible reading or
false assurance. Report which tasks remain unobserved, even after a
successful [first session](https://www.w3.org/WAI/test-evaluate/involving-users/).

## Passive coverage roadmap

### OBS-1: Wi-Fi and Bluetooth continuity

Test **interfaces and capabilities**, never a brand allowlist. For every
new profile describe the installation mode, visible provider, driver API,
units, timestamp source, limits and failure states. Distinguish documented,
synthetic, replayed, isolated Core and observed hardware evidence. No
vendor count or kernel listing proves device coverage.

**Bluetooth transport changes.** At 4bcbaeb the same source ID could
carry an old signal and advertiser TX power from a proxy into a USB
scanner row. Three [regression cases](../tests/test_observations.py)
failed before the fix and passed afterward. They cover missing metadata,
partial registration lists, a local sibling, reordered groups and the
16-scanner detail limit. [Attribution now waits for a newer record](bluetooth-scanner-paths.md#when-a-scanner-changes-type)
when the reported transport changes. The [Core fixture](../tests/ha_smoke.py)
keeps the manager's selected advertisements and substitutes USB details
for one check. The [first native run](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52545225269)
left one address unmatched at the start of the group rotation test.
The fixture now checks recovery after each address reports again before
it checks rotation. This simulates a change in classification. Physical
firmware updates and swaps retaining the same source and type remain
unqualified.

**Wi-Fi identity.** At bd97550 a repeated or malformed physical radio
number could look like an omitted one. The station reader reported zero
retries across that break and both survey readers could report a busy
percentage. All three [regression cases](observation-continuity.md#invalid-radio-numbers)
failed on that revision. Rejecting the entire interface also lost the
current noise reading. With only the comparison disabled, 209 focused
cases passed on Windows and one Linux case skipped. The Core test
follows an affected interface and a healthy neighbor for five polls.
Both identity fixes passed [four Core configurations at 6cb8c8c](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52546946710).

**Wi-Fi link rotation.** At 6cb8c8c the station reader relied on the
association cache alone to identify multi-link connections. A synthetic
reply with link ID zero reached the relay as a single connection with
50 retries and a zero change. The [reader](local-wifi-links.md) now
checks the interface list and station reply too. Simply marking the
interface as conflicting left it out of every group when four other
links were present. It now rotates with its peers and omits the
ambiguous measurements. The [six checks](../tests/test_wifi_station.py)
cover a simultaneous retry reset, a valid packet increase and an
interface that disappears and returns with all three identifiers
unchanged. The [Core fixture](../tests/ha_smoke.py) exercises recovery
through the admin snapshot. These are synthetic inputs. Physical
multi-link operation and per-link station counters remain unverified.
The [four native jobs at e459e58](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52550286816)
passed the new recovery case, with matching archives. In the
[comparison tests](verification.md#comparing-wi-fi-links), a local
or relayed radio number could silently rejoin a comparison after a
gap. The panel now asks again when the returning link has no usable
revision. It also checks the socket that supplied the reading, even
when the Home Assistant connection object stays the same.

- **Wi-Fi.** Trace `nl80211.py`, `observations.py`, `wifi_hardware.py`,
  `wifi_link.py`, `wifi_worker.py` and `remote_wifi.py`. The independent
  [five-radio guest](evidence/device-compatibility/hwsim.md) complements
  the [20-directory Linux review](evidence/device-compatibility/linux-wireless.md).
  Both unprivileged readers kept all five transmit settings attached to
  the right interfaces despite different ordering. The local `iw` fallback
  now shows the two reported zero backlog values. Verify that a disabled
  interface’s setting and an empty cache cannot imply measured power.
  Compare native, fallback and relay output for fractional frequencies,
  partial dumps, multi-link counters, adapter replacement, zero, expiry
  and cancellation. Require the exact reported frequency and units or a
  stated gap. A transmit limit is not measured received power.
- **Bluetooth.** Use the [scanner contracts](bluetooth-scanner-paths.md)
  to replay a proxy firmware change alongside a local scanner. Vary roster
  order, stale records, partial inventories, hot removal and return.
  Verify no identity transfer or inferred signal at a missed check.
  Test a Wi-Fi delay in each direction. Keep anonymous histories bounded.
- **Next evidence.** Prefer public fixtures and documented OS interfaces.
  Where a replay cannot exercise a driver transition, use an isolated
  [virtual radio](https://docs.kernel.org/networking/mac80211_hwsim/mac80211_hwsim.html)
  only on suitable test infrastructure. Record unsupported cases separately
  from failures. Do not install drivers or firmware on an operating home.

### OBS-2: Zigbee, Z-Wave, Thread and Matter

Preserve MESH-1 and PATH-1 in [mesh diagnostics](mesh-diagnostics.md).
Repeat the [native mesh checks](../tests/mesh_ha_smoke.py) whenever a Core
pin changes. Recheck ZHA device roles, a missing Z-Wave driver versus a
missing node, controller links beyond the bounded search, and the first
loaded Matter adapter. Keep other working providers visible.

Matter's client still needs a private mapping count before its public list
copy. Track a supported bounded iterator or count API. Replace the guard
only after proving the new path never copies an oversized list. Cover
missing or changed cache shape, inconsistent counts, 256 and 257 nodes,
4,096 and 4,097 endpoints, split transports and a server swap. Require
partial or unavailable status instead of empty success. Verify Thread
router management status separately from [Matter transport](https://www.home-assistant.io/integrations/matter/)
and RF evidence. Extend the [137-fixture replay](evidence/matter-replay/README.md)
with independent device histories where available.

### OBS-3: Independent evidence and incident review

Exercise [managed signals](ha-signal-strength.md), relay data and
[incident review](incident-review.md) together. Change entity ownership,
pause a source, expire a receiver and interrupt an upload across a clock
change. Verify that held readings expire, saved event evidence remains
unchanged and duplicate paths do not count as independent witnesses.
Check frequency and time boundaries, evicted events and export cleanup.
Keep the shipped automation advisory only. Do not infer intent.

### SUPPORT-1: Home Assistant diagnostics

**Proposed, outside the current release unless reviewed.** The panel has
receiver reports and one-event export. The integration lacks a native
[config entry diagnostics download](https://contributors.home-assistant.io/core/quality-scale/diagnostics/).
A support request should be answerable without asking for full logs.

1. Define a small allowlist of provider states, coverage reasons, counts,
   age ranges and schema version. Read current caches without starting
   work. Omit configuration, entries, receiver names, network and device
   identifiers, keys and digests, event payloads, raw errors and recordings.
2. Exercise the official [Core diagnostics path](https://github.com/home-assistant/core/blob/2026.12.4/homeassistant/components/diagnostics/__init__.py)
   with active, disabled, unloaded and partly available providers. Verify
   access control, encoded size, no device calls and absence of seeded
   private values. Inspect Core's surrounding system metadata separately.
3. Document what the file contains and how to review it before sharing.
   If a safe, useful report cannot be demonstrated, defer the endpoint.
   Retain the current panel guidance.

The [Core 2026.12.4 tree](https://github.com/home-assistant/core/tree/2026.12.4/homeassistant/components)
has 1,600 component directories with a direct `manifest.json`. Of those,
472 have a direct `diagnostics.py`, including Bluetooth, ZHA, Z-Wave JS,
Matter, Thread and OTBR. Reproduce by listing the
[component tree](https://api.github.com/repos/home-assistant/core/git/trees/a5699f85c04352720cb63bffcde66e9a8baab699?recursive=1)
recursively, rejecting truncated results and matching the two filenames
under the same directory. File presence describes adoption only. This is
a proposed feature. The catalog does not require it.

## Release and compatibility gates

### CAT-1: Protect the existing submission

Keep [PR 16607](https://github.com/hacs/default/pull/16607) read-only.
Development uses `get_matter` and `async_get_node_from_device_id`, with
both optional integrations in `after_dependencies`. Confirm this in the
**published** archive before a separately authorized review request.
The review suggested a controller-device path as an alternative to
enabling optional statistics sensors. The existing stable predates this
work. Keep the [custom link](marketplace-install.md) available.

### REL-1: Qualify one release commit

Use the [full rehearsal steps](implementation-history.md#rel-1-qualify-one-release-commit)
with the current pins and version. Keep qualification separate from publication.

1. Recheck remote refs, release, [review state](hacs-readiness.md), Core
   stable and dependencies. Keep the minimum at 2026.12.2 unless deliberately
   changed. Review new stable tools and pin exact revisions or digests.
   Confirm the actual installed component, [license](../LICENSE), notices,
   icon and version. Stop if refs move or a tag already exists elsewhere.
2. Review [user guidance](../README.md), [release notes](../CHANGELOG.md)
   and the full diff. Check setup and option validation, what survives a
   save, when history resets, and the five existing entities. Only English
   is shipped. Document language and hardware limits. Record human review
   of changed screens and the disposition of every open finding.
3. Run [clean verification](../AGENTS.md#reproduce-the-development-checks)
   on the literal commit. Check exit codes, test counts, platform skips and
   individual job results. Verify cold install, upgrade from the latest
   published version, restart, settings resave, panel cache invalidation,
   failed upgrade recovery and removal. Rehearse on disposable instances.
4. Follow [archive verification](release-readiness.md). Compare checkout,
   workflow event, HACS reference, all native digests, retained transport
   hash, metadata, source ZIP, GitHub archive members and installed bytes.
   Require all applicable jobs including retention. Record exclusions.
   A mismatch, new commit, unexplained regression or failed review ends
   that freeze. Keep the last working version and repeat on corrected inputs.

### REL-2: Publish and verify only when authorized

**On hold.** The owner conditioned publication on the full quality review.
No tag, deployment, account consent, image push or upstream action follows
from a successful test run. After the conditions are met, follow the
[publication checklist](implementation-history.md#rel-2-publish-and-verify-only-when-authorized).
Verify the immutable tag, release assets and actual offered version on a
clean authorized Marketplace client. Do not move a released tag. If an
update fails, preserve the evidence and verify recovery from matching
backups before recommending it.

After an authorized review request, catalog approval, merge and indexing,
prove default discovery without a custom link and an existing installation's
update without duplication. Keep publication, catalog inclusion and home
deployment as separate decisions.

## Receiver qualification

- **RX-1 and RX-2.** Keep [software conformance](evidence/rx-1/README.md)
  and [simulated scheduling](receiver-architecture.md) separate from the
  integration. Recheck units, gain, clipping, channel limits, gaps, resets,
  concurrent requests, stale grants and cleanup. An offline scheduler or
  model cannot grant access. Shared radios remain observation-only.
- **PKG-1.** The [last package run](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52325024449)
  applies to 85e1471. Keep image distribution on hold. Rebuild when its
  inputs change and before any claim. Require reviewed package sources,
  licenses, advisory disposition, provenance, immutable digests, native
  tests and isolated rollback. [Known limits](evidence/pkg-1/README.md)
  remain separate from the Home Assistant source package.

### RX-3: Gate physical support by an approved profile

Use the [hardware protocol](implementation-history.md#rx-3-gate-physical-support-by-an-approved-profile)
only for an approved isolated receive-only device with exclusive ownership,
independent reference, numeric resource limits and a recovery plan.
Record driver, firmware, range, sample rate, units, calibration error,
gaps, p95 delay, CPU, RSS and teardown. Stop on contention, pressure,
unexpected state or failed cleanup. Do not retry automatically.
A result covers the tested mode and hardware only. No active scan,
transmission, wake or retune of shared equipment is part of this plan.

## Evaluation and claims

| Work | Evidence and decision | Required before expanding claims |
| --- | --- | --- |
| EVAL-1 · Detection | [Replay](rf-alert-replay.md) matched four of nine synthetic positives and two of six digital additions on measured backgrounds. Field rates remain unknown. | Freeze labels, exposure, timing and frequency tolerances. Match one-to-one. Report misses, latency, abstentions, gaps and false advisories per labeled hour on independent recordings. |
| EVAL-2 · Prediction | [Loss](offline-loss-benchmark.md) did not establish a win over persistence. The [multi-radio pilot](offline-multi-radio-pilot.md) had ten positives in 675 common windows. Keep models offline. | Split by site, recording and day. Prove inputs precede outcomes. Compare calibrated error, lead time and false alerts with persistence on identical windows and report excluded cases. Require independent replication and a resource budget. |
| EVAL-3 · Comparisons | [Existing comparisons](comparative-evidence.md) cover a limited payload task and documented capabilities. | Match device, input, question, freshness, accuracy, resource cost and missing coverage. Publish negative results. No general superiority claim. |

## Closing a work item

Start with the exact revision and a reproducer. If a fix already exists,
identify the test that proves it. For new behavior, run a focused test
that fails for the expected reason, make it pass and run the wider suite.
Preserve older failures. Keep feature, catalog and release work separate.
Keep [verification](verification.md) and [evidence](evidence/2026-12-17/README.md)
separate by revision. Record the change, tested limits, remaining risks,
rollback path, pass and skip counts, links and digests. Check remote file
bytes and all applicable jobs after pushing. Leave a failed item open.
Use one low-priority local workload at a time and defer it under pressure.
Keep personal data, credentials, site configuration, recordings and logs out
of Git. Follow the [product boundaries](../PRODUCT.md) throughout.
