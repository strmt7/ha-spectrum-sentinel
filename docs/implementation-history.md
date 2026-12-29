> **Historical record through 29 December 2026 at 92571e2.** Follow the [current implementation plan](implementation-plan.md) for priorities. All dates and decisions below describe earlier revisions.

# Spectrum Sentinel implementation plan

**29 December 2026 · HACS requested changes. Hold promotion.**
In response to the [maintainer review](https://github.com/hacs/default/pull/16607#pullrequestreview-6538109495),
development now uses Core helpers for the registered Z-Wave controller and
first loaded Matter adapter. [Reader limits](mesh-diagnostics.md) include
the remaining client size check. The [isolated Core fixture](../tests/mesh_ha_smoke.py)
passed 21 checks on 2026.12.2, including driver loss, recovery and partial
coverage. All four [native jobs](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52472033603)
passed at d714817. Its browser job failed. The [67c467a browser run](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52473680648/job/162331154781)
passed the held key, mouse, touch and overlapping frequency checks.
At 71de928, [verification](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52474406865)
and [Marketplace](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52474406932)
passed. The 327 archive files matched the public ZIP. Both coverage
notices and settings links fit at 320 pixels with 125% text. All 700
panel tests passed. The change since v0.16.0 spans 576 commits, 294
paths and 25 integration files at this checkpoint.

Development finds Z-Wave controllers beyond the first 256 entries via the
[controller link](https://github.com/home-assistant/core/blob/2026.12.4/homeassistant/components/zwave_js/__init__.py#L723-L731)
on registered devices. It follows each link once and rejects disabled,
stale or foreign links. The [pinned Matter client](https://pypi.org/project/matter-python-client/1.6.1/)
copies every node reference. The reader checks the size without invoking
a property, rejects count mismatches before reading endpoints and separates
an unreadable list from a lost connection. All 23 [isolated mesh checks](../tests/mesh_ha_smoke.py)
passed locally on Core 2026.12.2 and on the four native jobs at 291a15b.

**Time labels after [aa1ed21](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52476233457/job/162339542463).**
The new warning and settings link fit at 320 pixels with 125% text, but
the number in “Cache checked 4 s ago” sits on a different line from its
unit. Receiver reports now keep short ages together. The
[refresh tests](../tests/panel/report-refresh.mjs) keep focus on the
settings link while the time changes, disappears and returns. At 291a15b,
[Verification](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52476941778)
and [Marketplace](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52476941751)
passed, including the 320 pixel check with enlarged text.

**Account changes in an open panel.** Follow the
[Home Assistant connection and user](https://contributors.home-assistant.io/frontend/reference/hass-object/)
through a refresh, a reconnect and a change of administrator. Check
[pending downloads](../tests/panel/review-lifetime.mjs) and
[Spectrum](../tests/panel/waterfall.mjs) before the next reply and after
it arrives. Keep the same reader’s Peak hold choice across a reconnect.
Restore the default for a new reader or connection, clear the old slider
range and check the chart and its spoken reading together. At fa299d6
the [browser checks](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52479221740/job/162349360206)
passed at 320 and 1,360 pixels, including loss and recovery of peak data.
All four [Core jobs](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52479221740)
passed upgrade and rollback. The 327 archive files matched the public ZIP.

**Receiver reports on narrow screens.** The second line of “Home Assistant
integration” wraps under the Source label at 320 pixels with enlarged text.
Keep each value in its own column and leave the full row for guidance and
measurements. Check [reflow](https://www.w3.org/WAI/WCAG22/Understanding/reflow.html)
and [column headers](https://www.w3.org/WAI/tutorials/tables/one-header/).
Separate source rendering from measurements. Check that a numbered
controller or Matter server search uses the source name even when another
row contains that number in a channel, reading or count. Include legacy
reports with multiple Matter servers and repeat after a refresh.

The [327b22a browser run](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52481751106/job/162357784255)
confirmed alignment and keyboard selection. Its `mesh-search-phone` capture
shows a separate problem. Searching for channel 11 returns one report
with two channels. The overall signal follows channel 11, even though
the older report has no per-channel signal. Mark the matching channel
and explain which readings apply. Recheck filters after a new reading,
loss of a channel, a change to another channel and clearing the search.
The [first pass](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52481751106)
passed all four upgrades and rollbacks. The 327 archive files matched
GitHub. The [channel labels](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52482839757)
passed the same checks at d613932, including 709 panel tests.

**Searching by signal value.** The [Core 2026.12.4 node directory](https://github.com/home-assistant/core/tree/2026.12.4/tests/components/matter/fixtures/nodes)
still has the [pinned 137 inputs](evidence/matter-replay/README.md).
All three projections reproduced. Check the five Wi-Fi channel ranges
in the panel. Typing a number with dBm or dB should work like an exact
comparison. Make sure a number from another channel, a partial digit
match or an earlier report cannot satisfy the search. Keep numbered
sources and channel numbers distinct from readings. Check the keyboard
flow in both hosted browser sizes without starting a device request.
At 31f63ae, [both widths and all four Core jobs passed](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52485341682).
The 327 archive files matched the public ZIP.

**When a report moves.** The ARM64 median refresh time rose from
37 to 100 ms between hosted runs. An unchanged Bluetooth cache workload
also slowed down. Four alternating pairs on one Windows machine gave
41.5 and 39.6 ms for the same two panels. The cause on ARM64 is unresolved.
Measure DOM changes separately. In the [report workload](verification.md#receiver-report-refresh),
remove and restore a scanner ahead of the mesh, radio and sensor rows.
Keep unchanged controls connected, including keyboard focus and open
times. Check duplicate reports, changed registrations, a new reader and
the [fallback for browsers without moveBefore](https://developer.mozilla.org/en-US/docs/Web/API/Element/moveBefore).
Verify that a removed row never returns from a previous snapshot.
The [before and after checks](verification.md#receiver-report-refresh)
retained 0 and 66 of the 66 later rows respectively. Across four
alternating pairs, scanner removal took 52.6 and 37.1 ms, and return
took 61.5 and 43.1 ms. Ordinary refreshes took about 38 ms on both.
These are Windows jsdom medians and exclude layout and paint.

**Event times.** The [desktop review at 948fde6](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52488358774/job/162379965622)
shows a report ending half a second after detection. Its initial
reason says the frequency range was incomplete. The [reader](../custom_components/spectrum_observatory/radio_telemetry.py)
checks the end time first. Compare the browser example with an actual
offline decision and export. Distinguish the radio’s window from when
Home Assistant received the report. Check the original decision, the
latest check, [timestamp labels](https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Elements/time)
and UTC details after a locale change.
The [144ec90 checks](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52489844049)
passed the shared example on both architectures, 715 panel tests
and 364 embedded layouts. All 327 source files matched GitHub.

**Related radio reports.** A list index currently joins a name and
measurements to a review window. Check the join against the
[reader’s interval rules](incident-review.md#reading-the-result) and
the [version 1 export](../custom_components/spectrum_observatory/integration.py).
Reproduce missing, repeated and conflicting matches, including exact
time and half-hertz edges. Keep the saved event independent of later
radio snapshots. Preserve downloads from v0.16.0 without a review.
Check the keyboard path through a failed refresh, the
[error explanation](https://www.w3.org/WAI/WCAG22/Understanding/error-identification.html)
and recovery in the hosted phone layout.
At a45ff7a the [browser and four Core jobs](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52492650376)
and [Marketplace checks](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52492650344)
passed. The 320 pixel layout kept the error with the event. Enter
retried the review. All 719 panel tests passed and the 327 archive files
matched GitHub.

**When an older panel meets a new report status.** At
[a45ff7a](https://github.com/strmt7/ha-spectrum-sentinel/commit/a45ff7a)
the review skips unfamiliar status codes. When all codes are unfamiliar,
it says there are no reports. Count these separately from a missing
report. Keep the original file, hide unfamiliar labels and retain known
readings. Check mixed and empty results, the [WebSocket response](https://contributors.home-assistant.io/core/internals/websocket-api/)
after a refresh, and the enlarged phone layout.
The [regression test](../tests/panel/review-lifetime.mjs) reproduced
the false empty state with two unfamiliar results. All 44 focused
checks passed after counting them separately.
At [7a26acf](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52494407400)
all 720 panel tests passed. The 320 pixel test showed one unfamiliar
status and two known results, then cleared the notice on refresh.
All four Core jobs passed and all 327 files matched the GitHub archive.

**Radio readings during a refresh.** On the same 89-row workload,
ARM64 refresh medians ranged from 35.9 to 99.8 ms across nine runs.
A local [CPU profile](https://nodejs.org/api/cli.html#--cpu-prof)
showed repeated shadow tree lookups and replacement of unchanged
radio cells. Separate jsdom costs from actual DOM changes. Measure
cell replacement when one Bluetooth reading changes. Test ages, labels,
expiry, duplicates and removal. Keep the keyboard on the same radio
when another report moves or arrives. Check the three-report cutoff,
the disclosure button and [focus order](https://www.w3.org/WAI/WCAG22/Understanding/focus-order.html)
in Chrome. Compare both revisions on the same runner before drawing
conclusions about ARM64.
The [DOM cases](../tests/panel/report-refresh.mjs) caught 22 changes
on one unchanged radio and removal of the focused control. After
separating the preview and table renderers, that update produced no
mutations in either item. All 46 focused checks passed. The local
scanner workload retained all 40 radio cells on removal and return.
The [comparison](verification.md#comparing-hosted-runners) runs separately
from the regular checks.
The [matched jobs at 6859600](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52497530122)
did not reproduce the original jump. The [measured comparison](verification.md#comparing-hosted-runners)
found lower refresh medians in all four pairs on each architecture.
The [Chrome test](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52497530166/job/162410819153)
kept the same shortcut and selected radio focused without a blur.

**Reading a radio on a phone.** At 320 pixels and enlarged text,
`external-large-text-phone` shows a separator stranded before the age.
In `external-selected-phone` every label sits above its value despite
the two-column rule. Check [selector precedence](https://developer.mozilla.org/en-US/docs/Web/CSS/CSS_cascade/Specificity)
and verify actual cell positions. Keep the time, channel and each
measurement together where space permits. Recheck the SNR example in
`external-help-phone`, wide and narrow tables, search and keyboard return.
At [aa84dca](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52498778264)
all 723 panel tests and four Core jobs passed. The focused report at
320 pixels with enlarged text took 272 pixels of height, down from 384.
The 328 archive files matched the public ZIP.

**Stopping observation when settings change.** Home Assistant
[schedules update listeners](https://github.com/home-assistant/core/blob/2026.12.4/homeassistant/config_entries.py#L2897-L2907)
and [runs cleanup on successful unload](https://contributors.home-assistant.io/core/quality-scale/config-entry-unloading/).
With the reload held open on isolated Core 2026.12.2, the old observer
processed one change, one removal and two registry lookups after opt-out.
The [lifecycle test](../tests/ha_lifecycle.py) now sees zero of each.
All three waiting Wi-Fi tasks cancel before unload. Re-enabling creates
a fresh subscription. A refused manual unload retains the existing one
and a rename keeps all 24 events. The [test limits](verification.md)
distinguish task cancellation from stopping a running driver call.

**Cancellation inside Wi-Fi workers.** All four [Core jobs at 3b4e7be](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52501910011)
passed the opt-out test. Python [cannot cancel an executing thread call](https://docs.python.org/3.14/library/concurrent.futures.html#concurrent.futures.Future.cancel).
Holding synthetic replies exposed extra requests after cancellation.
The [worker checks](verification.md#wi-fi-inventory-workload) now stop
before a follow-up survey, station request, inventory dump, packet
decode or second interface. They also verify socket and file cleanup,
an independent reader and a fresh check on the same thread. All 173
Wi-Fi tests passed in the isolated Linux container. A system call
already underway can still finish. Existing timeouts remain in force.

**Alarm expiry between polls.** At [16abd94](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52504483827)
all four Core jobs installed 29 files. The [new timing test](../tests/panel/lifecycle.mjs)
found a gap in the [panel’s eight-second limit](scoped-snapshots.md#returning-to-the-panel).
With the first reply at 250 ms and the second still pending, the alarm
was still visible at 8.25 seconds. The new timer hides the alarm at
that point. The pending request, keyboard focus and prepared event file
survive. Recheck the waiting message when both request slots are full
and one becomes available. Keep the clock checks for
[delayed timers](https://html.spec.whatwg.org/multipage/timers-and-user-prompts.html#timers).
[Chrome at 69f7edc](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52507074194/job/162443213562)
confirmed expiry and recovery at 320 and 1360 pixels. Both captures
showed the clock, waiting message and focus on Overview without the old
alarm. All 727 panel tests passed.

**Events during an interruption.** Select one of two receiver names
that differ only in case. Hold a poll open across the display deadline.
Check the native picker, Show all, both pagers, a filter with no match
and a prepared review. Keep [keyboard focus](https://www.w3.org/WAI/ARIA/apg/practices/keyboard-interface/#focusabilityofdisabledcontrols)
visible and restore only controls that are still available. After a
failed request or a reconnect, verify the confirmed filter without
retaining the old rows or file. Check a different viewer or connection,
access loss and an empty history separately. Five of ten
[interruption cases](../tests/panel/events.mjs) failed before the change.
All ten passed after it, including both pagers on an unchanged middle
page. A separate check caught a tentative native selection while waiting.
Keep the native value and its visible label on the same receiver.
At [7eae7f1](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52510446732/job/162454601134),
Chrome restored the native picker and kept the same file after a late
action and a freeze. The 320 px capture at 125% text showed the focus
outline against the heading and a new background on the paused Show all
button. Measure the gap, leave the action in place and tell readers they
can save a prepared file only while the link is available. Check
`events-wait-phone.png` with the file open. The panel test also closes
the file while waiting and checks the message again before resuming.
[Chrome at 139416a](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52511263663/job/162457361938)
confirmed space above and below the message with the same file on
resume. The phone capture showed the save action and both muted controls.

**Wi-Fi survey precision.** The [iw output formats](observation-continuity.md#linux-frequency-offsets)
have different precision. Test fresh cache centers with no usable signal
and centers beyond the 256 displayed groups. Check both single and grouped
surveys, including recovery with a new counter baseline. Compare relay
checks with the text reader for fractional centers and local BSS timing.
Keep native kHz data, valid zero readings and older reports without a
declared reader. Use synthetic cache replies without extra device calls.
The [cache tests](../tests/test_observations.py) reproduced a 25% busy
reading at an ambiguous frequency. The text reader now checks the
in-use centers during one pass over the cache. [Scheduling tests](../tests/test_wifi_clock.py)
cover parsing both dumps off the Core event loop and skipping late work.
[All four Core jobs at 5699db2](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52514466730)
passed the [fixture](../tests/ha_smoke.py) for independent recovery on
two interfaces and a native upload at a rejected report’s timestamp.

**Airtime by channel.** Start on Sources with the default adapter. Pick
a frequency and change the order of the adapters. Keep the chart on
the chosen radio. Remove the frequency, clear its bars and explain
what disappeared. Check the return of the same frequency, a replacement
adapter and a different viewer. Verify keyboard focus and the message at
320 px with enlarged text. Apply the same precision and timing checks
to older single-channel reports as to groups. Keep valid cache readings.
The [panel regressions](../tests/panel/selection.mjs) reproduced a switch
from wifi0 to wifi1 and a false match at 915 MHz. A third check caught
the default jumping from 2,437 to 2,412 MHz as a new timer arrived.
Keep the visible choice stable. Only wait for a missing frequency if
the reader picked it. Check the [phone fixture](../tests/sidebar_browser.py)
with 425 ms on the selected radio and 1 ms on the other.
[Chrome at 0fabff9](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52517729968/job/162479069795)
kept focus through the gap and restored 425 ms. The 320 px capture
at 125% text showed the missing frequency and no old bars.

**Changes during a Wi-Fi reading.** Select a frequency and omit that
adapter from a partial report. Bring it back with the same identity,
then with a new revision. Change a group to one operating channel.
Keep the chosen frequency distinct from the one still reporting.
On Overview, hold a shortcut while its frequency or purpose changes.
Check the release and the next press with touch and mouse, then return
from Sources. Keep focus when only the counters or their order change.
Five [selection](../tests/panel/selection.mjs) and
[shortcut](../tests/panel/wifi-shortcuts.mjs) cases failed on 0fabff9.
They passed after separating the frequency choice from the chart and
checking the destination of each shortcut. A sixth case checks that a
new press on a named frequency overrides an earlier selection. Inspect
`wifi-airtime-single-phone.png` after choosing the remaining 915.005 MHz
channel with the keyboard. Its reported receive time is zero.
[Chrome at 4adec92](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52520608425/job/162488818387)
passed the pointer and keyboard checks. The focus outline cleared the
note but the unit wrapped to the next line. Keep the frequency together
and check the rendered text range. Compare refresh work on Overview and
Sources with unchanged readings, a changing interval, zero and expiry.
Repeat the paired four-adapter check with 16 channels per adapter. Use
the number of replaced meters and requests alongside elapsed time.
The [timing test](../tests/panel/selection.mjs) caught a replaced meter
on the first unchanged poll. It now checks both charts and whole-radio
timing, including the values read by assistive technology. On Windows,
two paired Node 26.15.1 runs in reverse order varied the last channel’s
receive time over 60 polls. Each run sent 61 requests including setup.
All four original meters stayed connected across all 60 polls after the
change. None survived the first poll at 4adec92. After 20 warmups the
two medians moved from 20.36 and 20.16 ms to 19.71 and 19.21 ms.
This small difference in a simulated DOM cannot establish a speedup
inside Home Assistant.
[Chrome at c51234f](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52521634422/job/162492263030)
kept 915.005 MHz on one line at 320 px with 125% text. Both native
architectures passed 749 panel checks.

**First Bluetooth check.** The [Core fixture](../tests/ha_smoke.py)
already holds Wi-Fi open during Bluetooth updates. Reverse the order.
Delay the executor job for the Bluetooth module after Home Assistant
has loaded it. Check the first Wi-Fi result, trend and advertiser
entity. Use only a component Core has set up. Cover a missing provider,
its return, removal during a pending Wi-Fi read and a disabled observer.
Keep reload cancellation and sensor expiry in the same verification run.
With that job held on Core 2026.12.2, c51234f reached the import
before the first Wi-Fi read. The [lifecycle test](../tests/ha_lifecycle.py)
now verifies four consecutive Wi-Fi results through Bluetooth startup,
loss and recovery. The [reverse case](observation-continuity.md#what-changed)
replaced the Bluetooth provider during a single Wi-Fi read. The
advertiser sensor recovered and the late Wi-Fi result left the last
trend point intact. Both passed in the isolated local Core fixture.
The [four native jobs at 7b5b047](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52524447045)
also passed.

**Controller recovery.** Home Assistant distinguishes a
[driver still starting](https://github.com/home-assistant/core/blob/2026.12.4/homeassistant/components/zwave_js/helpers.py#L410-L463)
from a single device that has left. Count device lookups during driver loss
with a full registry. Stop at the first driver error for that entry, keep
looking after a missing node and check the next controller. Follow a lost
cache reference and an interrupted Matter list through the admin snapshot
and recovery. Keep working readings and history, remove old values for
the failed source and disclose a closed connection only when confirmed.
On isolated Core 2026.12.2, the [fixture](../tests/mesh_ha_smoke.py)
counted 256 lookups at 7b5b047 and one after the change. A simulated
loss of the Z-Wave connection object originally stopped the refresh.
The admin summary now drops that controller’s readings and an interrupted
Matter list together, preserves the second controller and Thread router,
and shows both recoveries at the next check. All 25 mesh cases passed.

**Z-Wave startup in the panel.** At b8e606c the reader stops early, but
Overview still says “Cache unavailable” when Core knows the driver isn’t
ready. Carry that one condition through the numbered controller report.
Show when checks repeat and link to Z-Wave JS. Test a changed warning,
recovery, older reports and the link at phone and desktop widths. Keep
the server connection unknown unless the client explicitly reports it.
The [panel test](../tests/panel.test.mjs) reproduced the generic label.
It now finds “Driver not ready”, the 30-second interval and the settings
link. All 41 [report tests](../tests/test_receiver_paths.py) and 25 local
Core mesh checks passed, including the second controller during startup.

**Two controllers needing attention.** In the [2a29160 phone capture](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52528309316/job/162514945268)
the guide breaks “Z-Wave JS” across lines just above the same name on
the link. Explain whether checks continue after leaving the panel.
With two warnings, select the second controller and check where the only
settings link appears. Keep it with the selection through a refresh,
then verify the usual first visible failure gets it back after filtering.
The [regression test](../tests/panel.test.mjs) found the link on Controller 1
after selecting Controller 2. With the fix, keyboard focus stays on the
second controller’s link when its row changes and clearing the search
restores the original order. Both [Core matrices](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52527307343)
through [2a29160](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52528309316)
passed the driver and cache recovery checks. Their source archives each
matched all 330 files from GitHub.

**Warnings between panel updates.** The [716d2cc run](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52529403967)
passed the two-controller shortcut at 320 and 1360 pixels. Now hold the
panel on a Matter list warning. Between polls, replace the list failure
with unreadable endpoints and then bring the list warning back. Require a
fresh marker even with the same client. Preserve the marker for consecutive
identical checks. A starting Z-Wave driver exposes no client, so keep
clearing uncertain selections. Let the reader [open the current report](https://www.w3.org/WAI/ARIA/apg/patterns/button/)
directly from the change notice. Check Tab, Enter, the return trip, filters,
recovery and loss of administrator access.
The [isolated Core test](../tests/mesh_ha_smoke.py) reproduced the reused
marker at 716d2cc. The same three checks now return three distinct markers
and keep all of them out of history. All 26 mesh cases passed on Core
2026.12.2. The [panel test](../tests/panel.test.mjs) follows the latest of
three controller warnings and returns to its current Overview shortcut.

Keep release and upstream review separate.
The next work is a quality review of the app and repository. Use the
[review order below](#quality-review) before further feature work. The
17 December baseline and its receipts remain historical evidence.

| Task | Start here |
| --- | --- |
| Next code change | [Setup](../AGENTS.md), then [quality review](#quality-review) |
| Release | [REL-1][rel1], then REL-2 only with authorization |
| Catalog | [HACS requirements and review](hacs-readiness.md) |
| Evidence | [Receipts, screenshots and probes][evidence] |
| Hardware | [Qualification gates](#receiver-qualification) |
| Detection | [Evaluation](#evaluation-and-claims) before tuning |

## Quality review

The [development tree at 1599709](https://github.com/strmt7/ha-spectrum-sentinel/commit/1599709a219c9634db265b43a6fd2531d97aacb9)
is ready for isolated evaluation. The [published version][stable] is
still v0.16.0. There is no v0.17.0 tag at this checkpoint. The two
versions differ by 538 commits, 262 paths and 24 integration files.
Reproduce the counts with `git rev-list --count v0.16.0..1599709` and
`git diff --shortstat v0.16.0 1599709`, then limit the diff to
`custom_components/spectrum_observatory`. The old Bluetooth-only
candidate cannot stand in for this scope.

Work in small changes with a failing example, a correction and a second
review of the result. Retest the affected journeys after each refactor.
Keep a second pass for problems found in screenshots, timings and
recovery exercises. Record the commit and any unresolved findings.

| Order | Evidence and gap | What closes the work |
| --- | --- | --- |
| 1. Scope and tooling | The unreleased notes at 1599709 cover only Bluetooth. Review the [changes since stable](https://github.com/strmt7/ha-spectrum-sentinel/compare/v0.16.0...1599709). Check the tool versions below. | Match the user guide and change log to the actual menus, configuration choices and limits. Qualify current stable tools in clean environments, keep exact pins and review lockfile changes. |
| 2. Maintainability | The panel grew from 1,483 to 14,104 lines and from 94,914 to 800,581 bytes. Its DOM tests span 20,752 lines. These are review costs, not latency measurements. | Map the panel, Python collectors and tests by responsibility. Separate state, formatting, rendering and navigation in stages. Start with one independently testable view. Preserve the single installed asset, cache invalidation, focus and legacy snapshots. Measure before and after each extraction. |
| 3. Reliability and privacy | [Core lifecycle](evidence/qa-1/README.md), [passive continuity](observation-continuity.md) and [incident review](incident-review.md) cover different failure modes. | Recheck reload, cancellation, stale data, partial inventories, role changes, receiver key rotation, redaction and export lifetime using synthetic cases. Review dependency provenance, permissions and [deployment boundaries](../SECURITY.md). Keep production credentials and devices out of fixtures. |
| 4. Every user journey | The [browser checks](../tests/sidebar_browser.py) cover layout. No first-use participant results are recorded. | Walk setup, all five views, nested settings, filters, charts, recovery and exports with keyboard, touch and assistive technology. Compare dark layouts at small and wide container widths, with enlarged text. Record [UX-1 observations](evidence/ux-1/README.md) with consent, correct the failures and repeat. |
| 5. Cost and compatibility | Synthetic Core and DOM workloads exclude browser paint and live host memory. | Repeat [QA-1](#qa-1-bound-cost-and-verify-the-whole-sidebar) on both architectures. Compare first load, repeated refresh, memory, hidden panels and slow connections. Investigate regressions against matched inputs. Keep missing capabilities, zero and stale readings distinct across [driver fixtures](evidence/device-compatibility/README.md). |
| 6. Final review | [Verification](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52322063348) and [Marketplace validation](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52322063424) refer only to 1599709. | Resolve open findings, review scope and captures, then repeat [REL-1][rel1] on one frozen commit. Check upgrade from the current stable, restart, failed update recovery and every installed byte. A later documentation change also changes the archive. |

**First pass on 28 December.** The updated [unreleased notes](../CHANGELOG.md)
cover the five views, setup, history and restart behavior. Host checks
move from [Python](https://www.python.org/downloads/) 3.14.10 to 3.15.3
and [Node](https://nodejs.org/en/download/archive/) 24.22.3 to 26.15.1 LTS.
[Ruff](https://pypi.org/project/ruff/) moves from 0.17.7 to 0.17.8 and
[jsdom](https://github.com/jsdom/jsdom/releases/tag/31.3.0) from 27.4.0
to 31.3.0. The test lockfile drops from 45 packages to 29. Keep
`data-urls` and `whatwg-mimetype` within the versions supported by their
parents. The workflows use the reviewed v7 commits for
[checkout](https://github.com/actions/checkout/releases/tag/v7.0.1),
[setup-python](https://github.com/actions/setup-python/releases/tag/v7.1.0)
and [setup-node](https://github.com/actions/setup-node/releases/tag/v7.2.0)
instead of the v6 pins. NumPy 2.5.5 and upload-artifact 7.0.2 matched upstream.
Recheck upstream before updating, including runner support and image
digests. Keep the advertised Core floor alongside the newest stable Core
on amd64 and arm64. Keep historical measurements tied to their original tools.

The first clean jsdom 31 run exposed eight invalid test assumptions.
Three navigation tests omitted the tab gaps and rail padding. Five
focus tests used controls on a hidden page. The [fixtures](../tests/panel/)
now model the visible space and open Sources or Events before focusing
controls. Keep the independent browser checks for clipped tabs, keyboard
focus and returning to the active view. The [preceding runtime check](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52322063348)
passed 364 embedded layouts. Its four native jobs agreed on the source
archive, and its 28 integration files matched the reviewed Git tree.

**Panel review after 85e1471.** The simulated spectrum now owns its
cursor, marker and controls. It shares a renderer with saved event traces.
The [sample test](../tests/panel/spectrum.mjs) alternates clock formats
20 times with the marker visible. On the same Node and jsdom versions,
the original panel replaced the trace 20 times and the revised panel
kept it throughout. Both made one snapshot request. This measures DOM
replacement only. Live readings still redraw when a new frame arrives.

Six failing cases exposed redundant drawing and controls that took
Escape from the host. The [keyboard checks](../tests/panel/harness.mjs)
now cover shortcuts, text composition and keys already handled elsewhere.
Keep [focus predictable](https://www.w3.org/WAI/ARIA/apg/practices/keyboard-interface/)
when dismissing a nested view. Next, review ownership of pending requests
and local downloads across role changes, timeouts and reconnects using
the [isolated suites](verification.md#panel-test-memory).

**Follow-up on 8e8259d.** The full Windows run lost keyboard focus in
event review even though the same test passed in isolation. A pending
poll disabled the focused **Refresh** button. Keep it focusable and
[announce that it is unavailable](https://developer.mozilla.org/en-US/docs/Web/Accessibility/ARIA/Reference/Attributes/aria-disabled)
until the request ends. The [lifecycle test](../tests/panel/lifecycle.mjs)
holds the reply, checks repeated clicks and retries after a timeout.
The [browser check](../tests/sidebar_browser.py) covers focus on both
the button and a sensor elsewhere in the report.

**Review after 8f521a3.** [The previous checks](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52329316939)
passed 551 panel tests and 364 embedded layouts. The browser fixture
simulated a lost connection with a string. Both supported Core versions
use a client that rejects an interrupted request with a numeric error
inside a result. Five [regression cases](../tests/panel/review-lifetime.mjs)
exposed lost downloads on interruption, a retained link after a late
denial and incomplete comparisons of recorded events. Seven focused
tests now pass with both [client versions](verification.md#panel-test-memory).
The [Core exercise](../tests/ha_smoke.py) compares the exported event
with its snapshot independently of newer radio reports. Next, check
how reloading an entry or rotating a receiver key affects the last
visible readings and outstanding requests.

**Marketplace reliability.** The first HACS attempts for
[8f521a3](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52329316877/attempts/1)
and [625ec34](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52332073853/attempts/1)
reported an invalid `hacs.json`. Both reruns passed on the same commits
and validator image. The raw file for 625ec34 matched Git when checked
afterward. The first HTTP responses are unknown. Record status and
compare bytes before the [official validation](hacs-readiness.md#checking-the-public-manifest)
on future public pushes. Keep every upstream check enabled.

**Lifecycle review after [1749646](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52333283405).**
Renaming the entry cleared its history. Two quick edits requested two
reloads and left five old readings visible while the first reload waited.
The [lifecycle checks](../tests/ha_lifecycle.py) now verify that renaming
keeps 24 events and both edits share one reload. The integration withdraws
all five readings and cancels three timers before waiting for Core.
The [isolated Core tests](verification.md) also cover a refused unload
and uploads interrupted by key replacement or disabling input.

**Navigation review after [7278350](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52337260514).**
Two [navigation tests](../tests/panel/navigation.mjs) reproduced a stale
alarm after simulated sleep. Switching between summary tabs or selecting
the current tab could show the old reading before the first poll. Both
now check the [eight-second limit](scoped-snapshots.md) on activation.
The tests also cover delayed replies, focus, access loss and reconnect
through **All views**. Actual device sleep remains untested.

**First-use review after [7704398](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52338581233).**
The [empty preview](../tests/sidebar_preview.html) has two Wi-Fi adapters
with no recent readings. A second case, `no-interfaces`, exposed an empty
chart and a blank Measurements section above and below the source list.
Overview now shows setup help when independent local checks agree.
The [navigation tests](../tests/panel/navigation.mjs) cover partial checks,
a missing Bluetooth integration, returning readings and a count of zero.
The [browser exercise](../tests/sidebar_browser.py) follows **Receiver reports**
and the return to **Overview** with a keyboard at 320 and 1280 pixels.

**Second pass after [0d059f2](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52341070740).**
The first 320-pixel capture with enlarged text split Bluetooth, Spectrum
and Sensors across lines even though every control fit. The filters now
wrap as whole controls. The browser check measures each word against its
count. Wi-Fi and Bluetooth come before disabled sensors during setup.
The [focus test](../tests/panel/navigation.mjs) reproduced a link moving
offscreen as readings arrived. Restore a previously visible link while
respecting a reader who scrolled past it.

**Receiver filters after [b9c383c](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52342442718).**
[Report tests](../tests/panel/reports.mjs) reproduced loss of both search
text and source type when the last report disappeared. Keep the reader’s
filter through a valid gap. Clear temporary shortcuts, and clear all filters
on disconnect, lost access or unreadable data. Check Enter and Escape
between [search and results](receiver-paths.md) with 101 synthetic reports,
a gap and a partial recovery at 320px with enlarged text.

**Scanner identity after [a45f6ac](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52346000598).**
All 567 panel tests passed. Chrome showed the first complete result
and returned to the search box at 320px with 125% text. A numbered
search missed a warning when a scanner returned with the same type
and no revision. The [regression test](../tests/panel/reports.mjs)
uses a confirmed zero count to break continuity. Missing reports,
stale data and inconsistent counts don’t qualify. Switching to another
administrator clears the search. Check the [Core snapshot](../tests/ha_smoke.py)
for leftover numbers during a delayed Wi-Fi read.

**Report costs after [57267bf](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52347068648).**
All four Core jobs removed numbered scanner reports at zero. The new
[89-row workload](verification.md#receiver-report-search) exercises
typing, filtering and arrivals on Sources. A [regression test](../tests/panel/reports.mjs)
counted five reads of one label during a search. The panel now reads it
once and drops the index with the row. Across four paired local runs
median edit time fell from 5.52 to 3.51 ms. Refresh timings overlapped.
Two runs used more peak memory. Retained heap was similar.

**Report refresh after [5fbff60](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52350546951).**
The first hosted 89-row run took 95 ms per refresh on AMD64 and 152 ms
on ARM64 at the median in jsdom. Changing one scanner used to replace
the whole table. The [workload](verification.md#receiver-report-refresh)
now checks that the other 88 rows stay connected. The [refresh tests](../tests/panel/report-refresh.mjs)
compare updated and freshly rendered reports, including stale data and
changes of ownership. A retained mesh link could move offscreen during
a poll. Check its position when it had visible focus before the poll.

**Overview review after [7d51492](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52354356821).**
Chrome kept focus on Back and the Matter link during ordinary updates.
On Overview, adding or losing a reading detached the entire list.
The [new tests](../tests/panel/sensor-preview.mjs) caught the interruption
even when focus returned. Both lists now keep shortcuts by sensor number
until the settings revision changes. In the [eight-reading fixture](verification.md#overview-sensor-focus),
an identical poll went from 61 DOM mutations to zero inside the list.

**Measurements review after [b1fc682](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52355938917).**
The hosted browser kept focus on sensor 7 as sensor 8 left and returned.
When an earlier sensor started reporting, Back still named Measurements
after its original shortcut disappeared. The [regression test](../tests/panel/sensor-preview.mjs)
keeps the report open, checks the new Overview label and tries the old
shortcut after its number returns. The button now updates in place.
Check the destination on desktop and at 320px with enlarged text.

**Radio navigation review after [93537d1](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52356901877).**
Chrome checked the new sensor return label at 320px and 1360px.
Six of the first nine [radio return tests](../tests/panel/measurement-return.mjs)
failed. Escape stopped working when a status message replaced the table.
Removing the Wi-Fi link section lost the return action. A second pass
found that holding Escape could skip the search box. The panel now keeps
the route to Overview and ignores repeated Escape events. Verify the
[keyboard checks](verification.md#returning-from-radio-measurements)
in Chrome on desktop and phone.

**Events review after [bc304f2](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52360043634).**
Chrome returned to Overview after scanner, Wi-Fi signal and link section
loss at both widths. An arrival replaced every row in a full event
history. The [event tests](../tests/panel/event-refresh.mjs) now keep
23 of 24 rows connected and detect changes to the focused button.
Duplicate legacy events and corrections that change the recorded rise
no longer inherit expanded details or keyboard focus. Hidden buttons and
overdue snapshots cannot start a review. A prepared file remains available
while the list updates. Verify the [page transition](verification.md#event-history-refresh)
with the browser on both screen sizes.

**Empty Events review after [4ca1842](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52362296464).**
Chrome kept the focused event on page two at both widths. All six new
[shortcut tests](../tests/panel/events.mjs) failed on 4ca1842. A refresh
could change the destination of a pressed button. A hidden button could
still request power data. Late polls left three actions available.
Each action now has a fixed destination and uses the event list's
freshness check. All 57 Events and navigation tests passed locally.
Verify the [held Space check](verification.md#empty-event-list) at both widths.

**Overview review after [62b753a](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52365120261).**
Chrome checked the empty event list at both widths. The four isolated
Core jobs agreed on the candidate archive. All six new
[Overview tests](../tests/panel/navigation.mjs) failed on 62b753a.
A new adapter could inherit a press even when the button still said
View Wi-Fi. Overview now replaces the button when the report or radio
changes. Back leads to the current shortcut. All 28 navigation tests
passed locally. Check the [interface replacement](verification.md#overview-shortcut)
with a real key press on both screen sizes.

**Secondary Wi-Fi review after [dda7513](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52366874350).**
The main shortcut passed both Chrome checks. Three new
[secondary radio tests](../tests/panel/navigation.mjs) failed on dda7513.
Old shortcuts could still open a different interface or navigate from
a hidden workspace. The timing shortcut now names the adapter. Seven
Wi-Fi shortcuts retire their old buttons on a change of destination.
All 38 focused Wi-Fi tests passed locally. Verify the
[mouse and touch checks](verification.md#secondary-wi-fi-shortcuts).

**Tool review after [88ba1ca](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52368444674).**
Chrome checked the radio swap with a mouse at 1360px and touch at
320px. [NumPy 2.6.0](https://pypi.org/project/numpy/2.6.0/) became
available during this review. PyPI lists the NumPy release workflow
for the Python 3.15 Windows x64 and Linux x64 and ARM64 wheels.
The [source tag](https://github.com/numpy/numpy/tree/v2.6.0) points at
58ae5844. Test and offline requirements now pin 2.6.0. The independent
[pilot comparison](offline-multi-radio-pilot.md#reproduce) reproduced
every metric and model parameter before and after the scikit-learn
change. Verify the new test dependency in the full platform matrix.
The Home Assistant manifest and runtime are unchanged.

**Link navigation review after [95609c0](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52369627628).**
Both Linux jobs ran 613 panel tests with NumPy 2.6.0 installed. All four
Core jobs passed. Ten new navigation cases failed on this revision.
A press could follow a replacement connection. Escape could strand
the reader in Sources. A delayed update could leave old controls active.
The secondary shortcut now names the host and radio. Changing the host
or connection revision retires that button. The picker and Back share
one selection history. An overdue reading cannot change that history.

An unchanged update replaced all 40 rows in the full link fixture.
The new renderer keeps all 40 and leaves the open guide alone. Changing
one signal replaces one row. All 62 focused tests passed locally.
Chrome passed the [keyboard paths](verification.md#wi-fi-link-navigation)
at both widths. The 320px capture showed the full relay name, but the
test banner covered part of the Overview heading. Frame both together.

**Comparison review after [e0bb3f1](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52373550807).**
The [development tree](https://github.com/strmt7/ha-spectrum-sentinel/compare/v0.16.0...e0bb3f1)
now differs from v0.16.0 by 560 commits, 287 paths and 25 integration
files. Seven new comparison cases failed on e0bb3f1. Compare, Back,
both pickers and radio details accepted late actions. Hidden controls
could change the view. A comparison now owns the two selections,
the held sample and the choice to show radio details. Opening a new
comparison starts with fresh state. All 55 focused tests passed locally.
Chrome verified [recovery after sleep](verification.md#comparing-wi-fi-links).
The phone capture now shows the full heading, relay name and focus ring.

**Core review after [af212c5](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52375321255).**
Home Assistant published [Core 2026.12.4](https://github.com/home-assistant/core/releases/tag/2026.12.4)
during the comparison review. The workflow retains the 2026.12.2 floor
and pins the new stable image. The registry index, platform manifests
and image labels matched. Repeat installation, cold restart, rollback and Core
checks for the [two targets](verification.md#core-compatibility).

**Traffic review after [13c03b0](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52376313753).**
The two Core versions passed on AMD64 and ARM64, including installation,
upgrade, cold restart and rollback. All 321 files matched the GitHub
archive. A delayed picker change could switch from a relay to a local
radio with the same number. Replacing one counter detached all 17 rows.
The [traffic tests](verification.md#traffic-by-id) now cover hidden and
expired choices, link loss and account changes. In the 40-link fixture,
a single changed count updates one cell. An update to another radio
leaves this table untouched. The previous split capture at 960px
started with counts whose traffic ID had scrolled out of view. Check
the pinned ID, the new two-column layout and keyboard return in Chrome.
The [first browser run](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52379001207)
stopped at 320px. The counts fit, but the check for single-line labels
and timestamps failed. Restore the regular weight for the radio label.
Report each failing field with its line count and available width.
The [next run](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52379433612)
passed the 320px case and all four other sizes. In the new phone capture,
the chosen link appears twice. Keep one visible name and check the
table’s computed label in Chrome. The [Linux 7.4 inventory](evidence/device-compatibility/linux-wireless.md#traffic-by-id)
reproduced the five callback counts in all 20 vendor directories.
The shared wireless stack can provide per-ID fields even when vendor
sources contain no direct references to them.

**Selection review after [d595610](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52380775726).**
All eight hosted jobs passed. Six [selection cases](verification.md#receiver-and-channel-choices)
failed on that revision. Hidden or expired controls requested snapshots,
a hidden Wi-Fi picker changed interfaces and a refresh adopted an
unconfirmed frequency. Spectrum, Surveys and the Wi-Fi pickers now
restore the last accepted choice. Channel search follows the same rule.
The tests cover changes while a request is pending, connection loss
and account changes. Changing frequency now redraws only the airtime
chart. Check the label and focus ring with enlarged text in Chrome.

**Adapter review after [5f265d4](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52384082000).**
All 657 panel tests passed. Chrome kept the frequency, focus and chart
in sync after a late change. Of 245 captures, the three airtime screens
show the new labels and weights. Four unrelated images differed by at
most 47 pixels each. The single-adapter chart repeated the adapter number
next to “13 of 14”. It now says what that count measures. Three more
[adapter tests](verification.md#receiver-and-channel-choices) reproduced
an unwanted switch from Adapter 0 to Adapter 8, misplaced focus after
expiry and a redraw for an unrelated update. All 139 related cases passed
after the filters started using the same selection checks and the chart
began reusing unchanged bars. Verify the count, scale and accessible name
in the enlarged phone view.
The inventory can identify the current adapter number. Two devices with
identical reports and no observed gap can’t be distinguished by this view.

**Shortcut review after [a19d73d](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52385479720).**
All eight hosted jobs passed. The enlarged phone capture shows the
adapter and band above the scale, with 13 of 14 beside “Not disabled”.
The candidate matched all 324 files in the GitHub archive. Four
[Sources tests](verification.md#wi-fi-shortcuts-on-sources) reproduced
late presses opening the wrong adapter, alternate interface, operating
channel or band. Overview and Sources now replace the button when its
destination changes. A count change keeps focus. Back remembers the
original section after the button is gone. Check Space, mouse and touch
across a refresh in hosted Chrome. Next, check whether the other views
keep keyboard and pointer actions attached to the original reading,
especially when the receiver roster changes.

**Events review after [78c199d](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52387834247).**
Hosted Chrome kept Back on Sources after an adapter change during a
Space, mouse or touch press. All 664 panel tests passed locally.
Four [event filter cases](verification.md#event-history-refresh)
then showed that an unconfirmed choice could revoke a prepared file or
leave the picker out of sync. Events now uses the receiver from the
displayed page until a valid change arrives. All 152 related tests
passed, including a deliberate switch and an administrator change.
Check the count and **Show all** alignment in Chrome with enlarged text.
Next, review whether the live spectrum cursor and waterfall can hold
on to a selection from another report when the tab wakes.
Keep the observed UX-1 study separate from browser fixtures.

**Waterfall review after [012f735](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52389165192).**
All 668 panel tests passed locally. In hosted Chrome the event count
and **Show all** shared a line at 320 pixels with enlarged text. A
prepared event file survived delayed input and closed on a deliberate
receiver switch. Eight [waterfall cases](verification.md#waterfall-selection)
then reproduced unconfirmed or delayed changes. The chart now keeps
the selected time, frequency bin and **Peak hold** setting across
refreshes. A different receiver, grid or unit resets the marker, time
and frequency. Ten existing tests moved to the waterfall suite.
The gap and marker fixtures now send slider input before setting a
frequency. All 23 focused checks passed. Check keyboard recovery at
125% text in Chrome. Next, review survey navigation when a new set of
segments arrives while a frequency or gap is selected.

**Survey review after [3ae6732](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52390680271).**
All eight hosted jobs passed. Chrome kept the selected report at 125%
text. All 326 files matched the GitHub archive. Ten [survey cases](verification.md#survey-refresh)
reproduced lost selections and late actions. A separate empty reply
caused a panel-wide error. Surveys now keeps the selected bin on the
same receiver, backend, unit and segment grid. Ranges and gaps match
both edges. A partial survey leaves the receiver list available.
All 23 survey tests passed locally, including overlapping readings at
the same time and center frequency. Review the shorter gap label in
Chrome and check a peak that moves during a key or pointer press.

**Second survey pass after [5a82505](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52393391309).**
All 691 panel tests passed locally. In Chrome at 320 and 1360 pixels,
adding an earlier range preserved the 106.25 MHz reading and 98–106 MHz
gap. On the enlarged phone **Clear gap** wrapped onto a separate row.
The [second layout](verification.md#survey-refresh) puts the button
beside the endpoints and shares the MHz unit. Two tests reproduced
presses landing on a different peak, even with identical labels.
Changing only the power keeps focus on the same bin. A different target
retires the old button and moves focus to the frequency slider. Check
Space, mouse and touch in Chrome. Next, check gap and isolation controls
when the available ranges change during a press.

**Survey controls after [d714817](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52472033603).**
All 693 local panel tests passed. The hosted overlap check recorded no
click on the chart after a held touch. Keep the gesture in a single
WebDriver sequence and verify the release before the next tap. Three
[new cases](../tests/panel/surveys.mjs) reproduced a separate problem.
A refresh redirected **Show gap**, **Next gap** and **Isolate segment**.
The controls now preserve focus through renumbering and cancel a press
when the destination changes. All 54 focused checks passed. Verify the
[keyboard and pointer exercises](verification.md#survey-refresh) in Chrome.

**Touch follow-up after [9754e42](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52472919744).**
All 696 DOM checks passed. Chrome confirmed the old peak button was
detached before a trusted pointer release. The mouse left the cursor at
106.25 MHz, but a touch still jumped to 111.5 MHz. Reproduce the
[retargeted click](https://www.w3.org/TR/touch-events/#mouse-events)
on all three controls. Discard it without blocking the next intentional
tap, keyboard activation or scrolling. The panel now tracks the pressed
action until cancellation, a new pointer press or a click. Four new tests
cover redirected clicks and fresh input. All 58 focused checks passed.
Repeat both browser sizes including a fresh tap on **Next gap**.

**Decision after review.** Keep REL-2 on hold until the review and
follow-up passes are complete. Record what was tested and what remains
unverified before considering promotion. Deployment to
a home, account consent, publishing an image and changing the catalog PR
are separate decisions. [PR 16607][catalog] remained open with 14 passing
checks and review required on 28 December. Keep CAT-1 independent.
RX-3, PKG-1 distribution and live prediction remain outside the passive
integration. Claim hardware support only for capabilities actually verified.

## Development update

The [Core and workload record](evidence/qa-1/README.md) covers the
2026.12.2 lifecycle checks, delayed reload fix, keyboard recovery,
narrow receiver layout and synthetic workloads. The [compatibility matrix](verification.md#core-compatibility)
now keeps 2026.12.2 as the floor and tests 2026.12.4 separately on native
AMD64 and ARM64. Refresh the stable pin when a newer full release appears.

The [OBS-1 record](observation-continuity.md) covers Wi-Fi survey identity,
station intervals, independent Bluetooth checks during a stalled Wi-Fi
read, proxy replacement and the remaining limits of passive observations.

The [OBS-2 checks](evidence/obs-2/README.md) cover mesh availability,
bounded Matter reads, Z-Wave model replacement and managed report ordering.

[OBS-3](incident-review.md) adds an admin review to a single prepared
export. It preserves the automation event and distinguishes late telemetry
from the decision record. [RX-1](evidence/rx-1/README.md) passed the virtual receiver
matrix on amd64 and arm64. The [RX-2 simulation](receiver-architecture.md#rx-2-offline-lifecycle)
exercises lease ownership and cleanup. RX-3 remains externally gated.
[PKG-1](evidence/pkg-1/README.md) covers local archive reinstallation
and rollback. Distribution review is open. UX-1 remains part of the quality review.

The [scoped snapshot record](scoped-snapshots.md) covers API-1, UI-2,
MESH-1 and PATH-1 after UI-1. It includes the synthetic workload sizes,
compatibility boundaries, rollback order and test evidence. The original
findings and acceptance criteria below remain as the baseline. The
scheduler is a virtual-time experiment. Compact model comparisons do
not close EVAL-2. No live hardware, release or catalog gate was cleared.

## What exists and what does not

The implementation baseline is
[`f42a98635504deceba9b4b808af879b863180221`][base]. The commit containing
this plan is necessarily later. It changes the source archive, not the
integration. Re-read GitHub before acting on the snapshot. In particular,
check the latest full release, not just `main` or the expected `tag` in a
build receipt. All paths below are repository-relative unless a component
filename is used alone; those live in
[the integration directory](../custom_components/spectrum_observatory/).

| Deliverable | Verified | Outstanding |
| --- | --- | --- |
| [Stable v0.16.0][stable] | Custom-link install | Default discovery |
| [Candidate][candidate] | Bluetooth chart, upgrade | Release, tag install |
| [Default catalog][catalog] | 14 current checks | Review, merge, scan |
| Shared adapters | Existing caches and counters | Driver-specific gaps |
| RF | Bins, baseline, rises, exports | Calibration and field errors |
| Capture | Optional tools, virtual RX | Physical tests and deployment |
| Selection | Read-only paths, offline plan | Runtime ownership and leases |
| Prediction | Offline pilots | Evidence for live use |

### Scope of the review

The [source inventory](evidence/2026-12-17/source-manifest.json) accounts for
132 tracked files: 79 Python files parsed, nine JSON documents decoded,
43 text files checked and one PNG inspected. The 43 paths under `tests/`
include harnesses and fixtures, not 43 test suites. Implementation and test
reads below are targeted; parsing is not a line-by-line correctness audit.
The [release delta][delta] spans 17 paths. Only `integration.py`,
`observations.py`, `panel.js` and `manifest.json` changed in the component.
Do not use the private Node test package's version as the release number.

- **Stable** at `c7cfe54354ce7ba5005a74ff866dab6e676af640`: 262 Python
  passes and one skip, 57 DOM passes and 36 Core/Marketplace checkpoints
  per Linux architecture. The prior upgrade started from v0.15.0. See
  [the stable receipt](evidence/2026-12-17/v0.16.0/verification.json).
- **Candidate:** [Verification][verify] ran 271 Python passes and one
  platform skip, 63 DOM passes and 37 Core checkpoints on **each** native
  amd64 and arm64 runner. The nine history tests are included, not extra.
  The skipped non-Linux file-access guard passed separately on Windows.
  Seven hosted synthetic captures produced 30 measured graph checks,
  eight for Bluetooth. These do not test physical reception or a user
  completing setup. [Marketplace validation][validate] is separate.
- **Upgrade:** the real installer with replayed transport refused an
  incompatible version without mutation, restored old bytes on a failed
  update, and required a restart after a successful replacement. A new
  process kept entry identity, preferences and the credential digest.
  This is stronger than a file copy and narrower than a live tag install.
- **Optional receiver:** the [separate native run][soapy] passed 17 tests
  and checked 12 modules on each architecture. Its compiled fixture goes
  through the native binding. It is not a test of antennas, firmware,
  real-time throughput, USB ownership or actual band coverage. The
  [candidate receipt](evidence/2026-12-17/v0.17.0-candidate/verification.json)
  identifies each image and inventory. No registry release is implied.

### Follow the data before changing it

1. `config_flow.py` holds the user-facing options. `integration.py:202-247`
   schedules independent work; the normal tick is ten seconds. Entry
   identity and readiness guard the work. Keep platform setup, failed
   activation, retry, unload and task cancellation covered in
   [the Core harness](../tests/ha_smoke.py). A panel poll must never
   initiate a scan, a new collection pass or an adapter wake.
2. For Wi-Fi, distinguish `observations.py` cache counts and operating
   survey data from `wifi_hardware.py` driver centers,
   [channel restrictions](observation-continuity.md#wi-fi-driver-restrictions),
   [transmit limits](observation-continuity.md#wi-fi-transmit-limits),
   [regulatory density](observation-continuity.md#wi-fi-power-spectral-density-limits),
   [antenna configuration](observation-continuity.md#wi-fi-antenna-configuration) and
   `wifi_interface_flags.py` administrative flags. `wifi_link.py` checks
   associated-link counters separately. The hardware and link cadences
   are at least 60 and 20 seconds, respectively. [Inventory after suspend](observation-continuity.md#wi-fi-inventory-after-suspend)
   covers worker delays and expiry of both driver and interface data.
   Native requests and interface reads share the 60-second inventory limit.
   Station checks honor the earlier of the local and relay deadlines.
   [Wi-Fi adapter changes](observation-continuity.md#wi-fi-adapter-changes)
   covers generation changes during split reads and independent scanner removal.
   The [Linux source review](evidence/device-compatibility/linux-wireless.md)
   covers 20 wireless vendor directories and survey provenance checks.
   A visible PHY need not have an
   active interface. Empty AP results do not negate a valid busy-time
   sample. See [busy counter continuity](observation-continuity.md#busy-counter-continuity),
   [missing survey explanations](observation-continuity.md#missing-operating-channel-surveys)
   and [local link semantics](local-wifi-links.md).
3. For Bluetooth, `Runtime._observe_bluetooth` reuses selected HA cache
   records. `observations.py` bounds processing at 2,048 records and 16
   scanners. A first pass establishes time; later signal points use
   `(previous, current]`, not packet counts. At most 120 checks over
   20 minutes are retained. Preserve gaps, invalidation on a stale check,
   clock anomalies, opt-out and unload. Never replace missing RSSI with
   zero. See [Bluetooth scanner paths](bluetooth-scanner-paths.md) and
   [registered connection support](bluetooth-scanner-paths.md#registered-connection-support).
   [Requested and current modes](bluetooth-scanner-paths.md#requested-and-current-scanning-modes)
   show when an Auto request coincides with an active or passive check.
   The scanner list pairs each label with its value. It separates received
   signal from the device’s advertised power and keeps the unknown update
   time beside that saved value. The filter ignores the report timer.
   The [browser test](../tests/sidebar_browser.py) checks that the selected
   scanner fits inside the phone view. It checks field content, horizontal
   overflow and the visible bounds of the row separately at 320 CSS pixels.
   [Scanner activity](bluetooth-scanner-paths.md#scanner-activity-at-the-last-check)
   distinguishes a temporary connection pause from an expired observation.
   [Connection attempts](bluetooth-scanner-paths.md#connection-attempts)
   use the scanner's optional aggregate. Keep it independent of slot
   availability, mode and pause state. The [Core fixture](../tests/ha_smoke.py)
   counts two attempts for one synthetic target, then checks a pause with
   zero attempts. The phone test compares a UART reading with a missing
   USB reading. No connection is opened.
   The [activity shortcut](bluetooth-scanner-paths.md#inspect-scanner-activity)
   opens the first scanner that was not scanning, independently of the
   scanner supplying the selected signal reading.
   [Selected scanner RSSI](bluetooth-scanner-paths.md#signal-at-the-newest-selected-time)
   pairs the value with its own timestamp and expires it with the record.
   [Cached advertiser TX power](bluetooth-scanner-paths.md#cached-advertiser-tx-power)
   is optional administrator metadata from the same cache pass. Tests
   cover all 256 signed byte codes, ambiguity, expiry and isolated Core
   delivery. The sidebar explicitly labels both received signal and cached
   TX power because they share a unit. The advertiser's actual output remains
   unverified.
   [Between checks](bluetooth-scanner-paths.md#expiry-between-checks),
   advertiser counts, signal statistics and the saved transmit power
   range follow the same cutoff. The range covers eligible addresses
   even when the scanner list is unavailable. The 2,048-record test
   compares the count and both endpoints with an independent calculation
   at 640 times. Core checks that a replacement report can clear the range.
   Hosted Chrome checks a single value without RSSI and a range with no
   matching scanner shortcut. **View transmit power** uses the term from
   the reading above it. Check the link at 320 pixels and verify its
   accessible name identifies the Bluetooth device as the source.
   The [entity timer](bluetooth-scanner-paths.md#bluetooth-entity-publication)
   publishes expiry independently of Wi-Fi and the next cache read.
4. `ha_signal_source.py` and `managed_signals.py` track up to eight HA
   signals with a 120-second report lifetime. `last_reported` means HA
   received a write, not that RF acquisition happened then. After a
   [detected resume](ha-signal-strength.md#after-a-detected-host-resume),
   a later HA write is required to show a signal again. Separately,
   `mesh_observations.py` checks loaded integrations at 30-second intervals
   with a 75-second expiry. [Interrupted mesh checks](mesh-diagnostics.md#when-observation-is-interrupted)
   invalidate the diagnostic rows and availability chart together.
   A check time is not a sample timestamp.
   See [mesh meanings](mesh-diagnostics.md) and
   [HA signals](ha-signal-strength.md).
5. The optional collector views in `transport.py` enforce content and
   streamed limits. The primary and telemetry paths have separate limits
   of 128 KiB and 2 KiB, and admission budgets of 32 and eight requests
   per second. These are aggregate ceilings, not sustainable target rates.
   Collector authorization does not confer sidebar, export or host rights.
6. `power.py:223-256` uses eight learning frames, a baseline window of 16,
   and a per-bin threshold of at least 10 dB or six median absolute
   deviations, whichever is greater. Adjacent bins must persist for three
   frames. The live lifetime is 35 seconds. At most 512 bins and 48
   waterfall rows are retained per track. Preserve the difference between
   absolute power, full-scale and relative units. Never compare unrelated
   receiver references as if calibrated.
7. `sweeps.py` handles up to 1,536 segments and 4,096 bins separately.
   `radio_telemetry.py` keeps contextual reports distinct from measurements.
   A late overlap can annotate history without changing the decision.
   `integration.py` retains 24 recent rises. `transport.py:117-167` limits
   snapshots and single-event export to admins. Keep complete spectra off
   the automation bus. `receiver_health.py` tracks missing reports, not a
   drop in environmental power.
8. `receiver_paths.py` describes available evidence, not ownership or
   control. `panel.js` renders the admin sidebar; `sensor.py` and
   `binary_sensor.py` must remain useful without a browser. The package
   has no business importing `collectors/` or `receiver_broker/` at runtime.

## Work order

Tasks are proposals unless a completion record says otherwise. Roles describe
responsibility, not assignments to people. Each ID is a reviewable change
or an explicit external gate; there is no invented delivery date. Before
coding, reproduce the relevant failure on the current SHA. If already fixed,
record the closing test and skip that change. For each new behavior, run
one failing test for the right reason, make it pass, then run the wider
suite. Do not mix catalog changes, releases and feature work in one PR.

| Order | Work | Prerequisite | Outcome |
| --- | --- | --- | --- |
| P0 | CAT-1, REL-1 | Fresh reads | Freeze one candidate |
| P0 | [UI-1][ui1] | Complete on main | Stop hidden polls |
| P1 | API-1 → UI-2 | Implemented on main | Scoped replies |
| P1 | MESH-1 → PATH-1 | Implemented on main | Expose gaps |
| P1 | CORE-1, QA-1 | Floor and workload checks implemented | Repeat on new Core releases |
| Gated | REL-2 | REL-1, authorization | Publish verified version |
| P2 | OBS-1 to OBS-3 | Development changes on main | Passive observations and evidence review |
| P2 | RX-1 → RX-2 → RX-3 | Simulate; gate hardware | Qualify RX |
| P2 | PKG-1, UX-1 | See individual gates | Optional deployment |
| P2 | EVAL-1 to EVAL-3 | Frozen workloads | Test claims |

CAT-1 runs independently of the product. The quality review supersedes
the original Bluetooth-only proposal. Freeze again and apply all applicable
acceptance tests to the chosen SHA. After publication do not reuse an issued
version. Physical or research work must not block a properly scoped passive
release, nor ride along as an unverified feature.

## Immediate fixes

Run the [three baseline probes][probes] in a disposable clone. They need no
customer installation, external receiver or real-world data.

### UI-1: Stop hidden polls

**Return from background.** [Panel recovery](scoped-snapshots.md#returning-to-the-panel)
hides live measurements until the next eligible response. Four regression
cases failed on `772f94a` with the original 107 cases passing. The panel
suite also covers a wall-clock correction with a prepared download.
The hosted browser fixture exercises synthetic lifecycle events. Actual
phone suspension and browser history restoration remain field checks.

**Implemented on main, unreleased.** [The panel change](https://github.com/strmt7/ha-spectrum-sentinel/commit/35ba1af88c7ab3f5c3846e159ce64b08a3f5cc7f)
followed `9a42d75`. All five new tests failed before the fix while the
existing 63 passed. Across three cycles the panel issued zero snapshots
during each 15-tick hidden window and one on return. A hidden panel drops
its queued refresh and UI deadline. Outstanding calls still count toward
the two-slot limit. Hiding preserves an authorized export, while losing
access clears it. The eight-second deadlines, radio collection, entities
and detector are unchanged. These are scheduling results in jsdom. No
battery, network throughput or physical receiver claim follows.

- Windows with Python 3.14.10 and Node 24.22.3 passed the handoff lint,
  formatting, syntax and diff checks, 68 DOM tests and 264 Python tests.
  Eight Linux-only tests skipped. The non-Linux capture guard passed.
  The offline Python run used process-local `GIT_CONFIG_COUNT=0` because
  restoring the environment dropped empty Git configuration values.
- [Marketplace validation](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/50147405293)
  passed all ten HACS checks and hassfest reported zero invalid integrations.
  PR 16607 remained open with 14 passing checks and review required.
  The stable release remains v0.16.0.
- [Verification](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/50147405611)
  passed 271 Python tests with one non-Linux guard skipped and 68 DOM
  tests on each native Linux runner (amd64 and arm64). Both passed the
  isolated Core and Marketplace jobs. The layout job produced seven
  hosted PNGs matching the [candidate hashes](evidence/2026-12-17/screens.json)
  byte for byte. The UI-1 source ZIP SHA-256 is
  `55ee03994157088d07b75041e7ffa208c2bb059dea8a9ef6f60b41de4c5afac7`.
  Rebuild with the handoff archive procedure at the linked implementation
  commit. Later documentation changes alter the source ZIP.

**Original frontend finding and acceptance criteria.** At the baseline,
`panel.js:821-833` starts a four-second
interval on mount, and `:864-899` checks connection but not visibility.
The jsdom probe observed one call at mount and one more in a hidden
4.3-second window. This proves scheduling, not real browser throttling
or the amount of energy saved. It does not show a new radio query.

1. In [the panel harness](../tests/panel/harness.mjs), extend `controlTimers`
   and `mount` with explicit visible/hidden document state and cleanup.
   Assert the request type and count. First fail on visible → hidden
   followed by a poll. Also mount hidden. For ordinary tests, use a visual
   document so jsdom defaults cannot mask a real visibility check.
2. In [the panel](../custom_components/spectrum_observatory/panel.js),
   register one listener per connected element on its owning document.
   Stop the interval and detach any queued refresh on hide. Guard timer,
   connection, selection and pending-call reentry. Remove the listener,
   observer and timer on disconnect. Resume once when visible and eligible;
   coalesce with reconnect rather than replaying missed ticks.
3. Retire a stale UI response without pretending the underlying HA request
   was cancelled. Preserve the two-call transport ceiling and the existing
   eight-second snapshot deadline. Do not invalidate an authorized export just
   because the user switches apps. Still revoke on role, connection or
   identity loss, expiry and unmount. Ignore replies from earlier scopes.

**Accept:** over 15 controlled hidden ticks, zero newly issued snapshots;
one eligible refresh on return, one active interval after repeated cycles,
no listeners or queued work after removal. Exercise hide during timeout,
source changes, both slots occupied, pending export, role loss and remount.
Keep HA entity and watchdog tests green. Run `npm test` and the hosted
layout job. **Rollback:** revert this frontend change independently; no
option, schema or backend migration is needed.

### API-1: Make detailed payloads opt-in for new clients

**Core and protocol.** `integration.py:311-350` resolves a live track and
asks for both power and survey details even outside their workspaces.
`power.py:415-443` copies the waterfall. The constant 512-bin, 48-row
fixture serialized **156,452 bytes** for one selected detail object alone.
That is neither a maximum nor a measured network cost. An empty instance
does not always send a full waterfall.

1. Add a deterministic snapshot-size fixture using `PowerFeed` and the
   existing sweep parser. Exercise empty, passive only, one full track,
   multiple sources, full survey and simultaneous histories. Freeze time.
   Record compact UTF-8 bytes, compressed bytes and call counts separately.
2. Extend the admin snapshot schema with a proposed optional `view` enum:
   `summary`, `power` or `survey`. Missing means the existing full shape.
   Reject unknown values and invalid selectors. Preserve the old call
   signature for existing tests and old panels. Explicitly identify the
   view returned; a deliberately omitted detail is not an offline source.
3. Build summaries from the same clock pair. Skip the unrequested detail
   functions entirely, not just their serialization. Keep alarm, receiver
   health, paths, source availability, recent summaries and timestamps
   consistent. Inspect all consumers of `data.power` and `data.sweep`,
   including `describe_paths`, before deciding which summary fields to add.
4. Exercise `tests/ha_smoke.py` through the real admin WebSocket. Compare
   legacy and scoped answers, require non-admin denial, and prove that
   source replacement, unload, opt-out and expiry reveal no previous bins.
   Ensure summaries cannot request full event evidence. At frozen time,
   compare legacy → scoped → legacy and prove no shared source object or
   cached trend was mutated.

**Accept:** zero detail calls and no bin or waterfall arrays in summary;
selected views match the legacy values for their requested detail.
Record before/after sizes per fixture. Proposed budget: at least 80% fewer
uncompressed bytes for the one-full-track case with otherwise empty
sources, without dropping any summary answer. Report all other workloads
even if they show little gain. **Rollback:** return the client to the
legacy request before removing server support for the new field.

### UI-2: Request only what is visible

**Frontend, after UI-1 and API-1.** Make `#showPage`, `#refresh` and the
request identity agree on the workspace and source. Overview, Sources
and Events request summary. Spectrum and Surveys request only their
own detail. Preserve the separate, explicit export action. Show waiting,
not an empty chart or a false alarm transition, until a fresh detail arrives.

- In DOM tests switch pages and sources before the first response resolves.
  Include A → B → A with the original reply resolving last. Never flash
  an old chart or reset the current export. Confirm a hidden tab stays
  silent. Recheck transport pressure, timeout and selection eviction.
- Test an old panel against the new server. For a cached new panel with an
  old server, use only a narrowly recognized unsupported-schema fallback,
  once per connection. Never reinterpret denial, offline state, timeout or
  malformed content as permission to retry with more data.
- Compare hosted desktop and phone scenarios against the archived images.
  A design change can alter pixels; review it rather than updating a fixture
  to hide a regression. Record requests and bytes per workspace transition.

**Accept:** one coalesced refresh per eligible change, no hidden retries,
no old detail flashed as fresh, and identical automation state with or
without the sidebar. **Rollback:** revert UI-2 alone; an additive server
remains compatible with the legacy panel.

### MESH-1: Distinguish partial coverage from a healthy subset

**Integration, can run alongside UI-1.** `MeshCache._read` in
`mesh_observations.py:225-243` filters to loaded entries before calling a
provider. One loaded OTBR entry and the same entry plus one in setup retry
both produced `state: loaded, routers: 1`. The loaded count is truthful;
the other configured entry is invisible. This was reproduced for OTBR,
not asserted as a measured radio outage or a failure of every provider.

1. Start with `tests/test_mesh_observations.py`. Keep the loaded-only
   fixture. Add a retrying sibling, a disabled sibling, all unavailable,
   ignored entries, an exception, cap overflow and a recovery. Decide
   explicitly which disabled entries are excluded from expected coverage.
   Do not treat intentional opt-out as a fault. Test disabled siblings
   exactly at the four-entry cap and just beyond it.
2. Carry a bounded availability summary alongside usable rows, for example
   `coverage: partial` plus anonymous loaded and eligible counts when known.
   Keep existing measurements and units. Do not invent counts when the
   four-bridge cap prevents a complete pass. Keep no-data, not-configured,
   not-loaded, unavailable, stale and incomplete distinct. No entry IDs,
   names, topology, addresses or credentials cross this boundary.
3. Test ZHA, Z-Wave JS, Matter and OTBR independently with in-memory
   models in `tests/mesh_ha_smoke.py`. Include a mixed Matter bridge with
   multiple transport rows, so one missing entry is not counted once per
   transport. Exercise 30-second refresh, 75-second expiry, clock reversal,
   opt-out, reload and return to full coverage. Prove no companion commands.
4. Extend `receiver_paths.py` and the panel together. Keep the existing
   version if additions are genuinely optional; otherwise introduce a
   versioned reader with old-fixture support. Include a plain explanation:
   one entry loaded, another has not loaded. Do not report RF silence.

**Accept:** mixed and complete fixtures now differ; loaded data remain
usable, stale values disappear, an unsupported model affects its family
only, and opt-out removes rows. **Rollback:** revert projection and UI as
a unit. No storage migration or reconfiguration of companions.

The [Matter replay suite](evidence/matter-replay/README.md) checks nine
optional cache fields against 52 reduced profiles from 137 public Core
examples. A [second projection](evidence/matter-replay/README.md#reported-wi-fi-versions)
adds the cached Wi-Fi version to produce 53 profiles. A third projection
includes [Thread roles](evidence/matter-replay/README.md#cached-thread-roles)
and produces 58 profiles. All three sets run
independently. [Per-field node counts](evidence/matter-replay/README.md#which-nodes-contributed)
are checked again with all 137 inputs in one synthetic server. The
dashboard shows each count beside its measurement. The [large bridge checks](evidence/matter-replay/README.md#large-bridges)
exercise a shared 4,096-endpoint server limit, a 33-endpoint client cache
and loss and recovery of a reading. Physical qualification remains separate.

### PATH-1: Explain what can actually be observed

**Integration and UX, after MESH-1.** Extend the existing
[Receiver reports](receiver-paths.md), not a parallel device registry.
A path is a source plus evidence type. Do not count aliases and different
views of the same cache as independent hardware.

- Define a contract fixture for evidence kind, observation scope, source
  state, freshness basis, optional measured time, check age, limitations,
  units, and safe next step. Unknown must be representable. Provide an
  accessible plain-language description before optional technical fields.
- Keep an empty AP cache, missing survey, administratively down interface,
  disabled channel, stale counter, unconfigured feed and receiver outage
  distinguishable. Offer one relevant action, such as checking an existing
  integration, not an instruction to install an SDR for a cache problem.
- In `tests/test_receiver_paths.py` and DOM tests cover all combinations
  of metadata only, fresh passive observations, survey only, a live RF
  advisory and a stale source. Preserve existing status precedence.
  Compare a local/relay alias pair with an independent-source control.
  A path must not corroborate itself or disclose the fixture identifiers.

**Accept:** each row states what was read and what remains unknown, even
when all values are empty. No new query, permission, polling task or
logical device is created by rendering it. **Rollback:** remove optional
row fields and their renderer; retain underlying observations.

## Release and compatibility gates

### CAT-1: Protect the existing submission

**Project maintainer, external review pending.** Follow the
[HACS evidence matrix](hacs-readiness.md) rather than resubmitting. The
original PR referenced v0.15.0, correctly released after its validators.
The current stable is newer. Do not change upstream solely to refresh a
link. The chronological record and all current check links are in
[catalog.json](evidence/2026-12-17/catalog.json). The generated feed was
not independently verified. An open PR is not default inclusion.

**Accept:** preserve the custom link while waiting. After merge and the
scheduled scan, prove discovery and install on an empty supported client
without adding a custom link. Verify an existing custom installation can
update without duplication. **Fallback:** if a review or scan fails,
retain the working custom route and correct the documented cause. Do not
claim catalog availability, solicit reviews or open a replacement PR.

### REL-1: Qualify one release commit

**Release engineer, no publication here.** Start by choosing the exact
commit and confirming that its intended scope is approved. A documentation
commit changes the whole-tree archive even when all runtime files match.
Use [the release checklist](release-readiness.md) and
[the packaging implementation](../release_tools/candidate.py).

1. Record remote `main`, commit, tree, diff from the latest released tag,
   intended version, Core floor, changelog, component file count and panel
   digest. Stop if remote refs moved, there is an unexpected diff or an
   existing tag points elsewhere. Match `manifest.json` to the intended
   version and `hacs.json` to the actual minimum. No source ZIP override.
2. From a clean clone run the [handoff commands](../AGENTS.md). Build the
   bundle outside the checkout. The command below uses the version in the
   checked-out manifest as a validation input, **not** a tag creation step.
   Compare to the independently chosen version in step 1.

```sh
set -eu
sha=$(git rev-parse HEAD)
work=$(python -c 'import tempfile; print(tempfile.mkdtemp())')
manifest=custom_components/spectrum_observatory/manifest.json
tag=$(python -c '
import json, sys
print("v" + json.load(sys.stdin)["version"])
' < "$manifest")
python -B -m release_tools.candidate --commit "$sha" --tag "$tag" \
  --output "$work/bundle"
(cd "$work/bundle" && sha256sum --check --strict SHA256SUMS)
```

The remaining release checks use the chosen commit, not the working tree:

1. Inspect the literal SHA's [Verification workflow][workflow] and
   [Marketplace workflow][marketflow]. Require both native jobs, the
   browser job, the retention job, HACS with no ignores and hassfest.
   Verify the checkout, `REPOSITORY_REF`, workflow event, runner
   architecture, actual nonempty test summaries and job conclusions.
   A PR merge ref, skipped job, tag or previous green run is insufficient.
2. Cross-check native source hashes, retained bundle transport digest,
   inner ZIP checksum, `candidate.json`, file list and each blob. Compare
   GitHub-generated archives by member bytes, not wrapper hash. Verify the
   installed component has its license and icon; exclude docs, development
   dependencies and native tooling from the **installed component**, not
   from the full source proof. Re-run the separate Soapy workflow for
   relevant changes or a native package claim. Do not infer it ran from a
   docs-only push. Run CORE-1 and QA-1 for the scope being released.
3. Rehearse the exact prior stable → selected version with
   `tests/marketplace_release_smoke.py`. The workflow currently names
   v0.16.0 and its commit. If stable advances, update both together for the
   **next** release. Reject a self-upgrade masquerading as compatibility.
   Preserve incompatible-version denial, all-byte rollback, restart,
   settings resave, existing credentials and panel cache invalidation.

**Accept:** one immutable SHA, no missing or failed required job, human
review of scope and captures, matching hashes and a successful recovery
exercise. **Stop:** any mismatch, permission ambiguity or unknown source
means no promotion. Preserve the prior stable and correct the input before
restarting from step 1. Checksums prove integrity, not signer identity.

### REL-2: Publish and verify only when authorized

**Release maintainer, blocked on a separate publication decision.** Use a
full, non-prerelease GitHub Release only after successful validation of the
selected source. Review a draft first. State the actual comparison baseline,
visible changes, limitations, Core floor, restart behavior and recovery.
Attach the checked `candidate.json`, `SHA256SUMS` and matching versioned
source ZIP; do not make an Actions artifact the installation contract.

- Verify the draft target and assets before publication. Afterwards verify
  the immutable tag resolution, `draft=false`, `prerelease=false`, latest
  intended release, publication time after the gates, downloaded asset
  digests and GitHub source members. Record public links and a sanitized
  receipt. Never attach credentials, raw logs or a user's configuration.
- With separately approved access, test the actual offered tag through
  Marketplace Add from link in disposable Core. Verify installed bytes,
  configuration, panel, snapshot, restart as applicable and removal.
  If live authorization is unavailable, say so. Replay cannot replace it.
- If a bad version becomes public, stop recommending it. Preserve its
  identity and the diagnostic record. Validate the last compatible version
  in isolation against an equivalent backup and publish a reviewed forward
  fix when authorized. Never move a released tag or blindly downgrade a
  migrated live configuration. Restore only through an approved recovery
  procedure, never as part of this test.

### CORE-1: Keep lifecycle and access boundaries testable

**Core maintainer.** Extend the current pinned Core floor with a separately
pinned, supported newer version when available. Resolve the real image
index and both native platforms. Keep the floor, new stable and any future
preview results separate. Do not silently relax the floor after a failure.

- Add a compatibility matrix covering `async_add_entry`, late activation
  failure, retry, repeated unload/reload and two rapid options changes.
  Hold the hardware and link tasks independently while advancing ordinary
  ticks. A stale completion must not publish into a replacement runtime.
- Verify both HA user roles on snapshots and exports, plus credential
  rotation, removal, disabled routes, malformed and oversized streamed
  bodies, independent intake budgets and source expiry without polling.
  Assert no operational secret appears in logs, events, HTML or exports.
- Keep a real Core installer rehearsal for custom entry, failed activation,
  upgrade and uninstall. Use the existing no-network fixture with synthetic
  storage. Record which APIs are private companion model dependencies.
  A changed companion shape must degrade to unavailable, not crash setup.

**Accept:** unchanged permissions, no duplicate sidebar, timers or leaked
subscriptions, no published state after unload, byte-for-byte recovery and
working setup on all claimed versions. **Rollback:** revert the incompatible
adapter change and its advertised support, not the failure checks.

### QA-1: Bound cost and verify the whole sidebar

**Test owner, required for any affected surface.** Reuse the pinned test
dependencies and the limits in [Verification](verification.md). Use one
bounded local process at a time for load work, disposable storage, no
production config, no devices, no network in Core rehearsals and no local
browser. Use approved hosted synthetic rendering for layout proof.

1. Add workload fixtures for missing inputs, passive only, 2,048 selected
   Bluetooth records, repeated identical timestamps, full histories, dense
   power and survey data, Wi-Fi inventory and a stalled transport.
   The [inventory case](verification.md#wi-fi-inventory-workload) closes
   two gaps reproduced on `994f707`. The largest band summary ran on
   Core's event loop and identical snapshots replaced the radio, antenna
   and queue rows. Check driver worker placement and row identity on
   every run. Record setup separately
   from steady-state p50/p95 update and render time, compact and compressed
   response bytes, outstanding calls, lag, retained rows and process RSS.
2. Run the [Bluetooth workload][ble-load] on the pinned source.
   The one synthetic `BluetoothCache.record` run used 120 checks and
   reported 0.595 ms median, 0.694 ms p95 and 8,401 history JSON bytes.
   It excludes creating records and the initial pass. Do not turn one
   machine's timing into a cross-platform guarantee. Compare the same
   workload and runner class across at least three paired runs. Investigate
   a repeatable increase above 20% in p95 or peak memory before approval.
3. Check keyboard tabs, focus when a source disappears, visible labels,
   non-color cues, narrow displays, the [dark panel](../DESIGN.md#layout-and-typography)
   in both light and dark Home Assistant shells, reduced motion, enlarged
   text, no-data guidance, stale intervals and the example label. Test all
   five workspaces at 14 panel widths and two text sizes while the desktop
   stays the same width. Verify selected tabs and chart bounds after resize.
   At 320 px with 125% text, check that the in-use frequency table keeps
   each value on one line and headings no larger than their values.
   Check the chart cursor when history is evicted. Report any manual
   assistive-technology testing separately from DOM assertions.
4. Keep `tests/sidebar_preview.html` synthetic. In `tests/sidebar_browser.py`
   use the existing mask/restore priming cycle, then the two measured
   cycles, layout bounds and negative controls. Check the actual downloaded
   PNGs. Each capture uses exclusive creation so a duplicate filename
   fails the run. Check `wifi-link-airtime-phone.png` for one connection
   and `wifi-airtime-phone.png` for channel activity. Never relax thresholds
   to conceal a timing issue.

**Accept:** no work after disconnect, no growth beyond caps, no evicted
state returning, no private label in public evidence, no clipped controls
or unlabeled fabricated trace. Require paired numbers for a performance
claim. **Rollback:** revert the costlier or inaccessible change and retain
the test that exposed it. An unavailable runner is not a pass.

## Passive coverage roadmap

The product goal is to **use every safe observation**, not to claim that
every radio can measure a spectrum. Add one adapter contract at a time.
Each must state where it runs, what it reads, its side effects, time basis,
units, limits, opt-out and cleanup. Prove equivalent diagnostic value from
existing information before adding a new read. See
[product scope](../PRODUCT.md).

### OBS-1: Wi-Fi and Bluetooth continuity

Development checks and rollback are in the [continuity record](observation-continuity.md).

**Bluetooth timing.** [Suspend and cache recovery](bluetooth-scanner-paths.md#suspend-and-cache-recovery)
uses a shared host clock for Bluetooth and Wi-Fi. Test retained proxy
records with `tests/test_bluetooth_resume.py`, the isolated Core manager
fixture and the hosted phone layout. Physical resume behavior remains
unqualified.

**Wi-Fi timing.** [Scheduling and suspend handling](local-wifi-links.md#timing-and-resume)
covers relay timer jitter, station worker delays and stale Wi-Fi readings
after detected Linux resume. Local and relayed cache checks discard
expired or interrupted counter baselines. Station intervals respect the
prior request's expiry. Failed delivery resets station and survey
comparisons without resetting the worker cooldown. The native reader checks the
remaining time before each dump. Reproduce with `tests/test_wifi_clock.py`
and the isolated Core checks.
The [Wi-Fi count sensor](observation-continuity.md#wi-fi-count-expiry) now
expires local and relay contributions independently between polls.

**Relay station diagnostics.** [Linux relays](local-wifi-links.md#linux-relays)
can opt into the same bounded managed-link checks as Core. Synthetic
collector, admission, panel and isolated Core fixtures cover the new
extension. Physical driver qualification and observed UX-1 remain open.

**Wi-Fi adapter identity.** The [iw fallback](observation-continuity.md#iw-interface-labels)
checks the interface named in each scan and survey result. A three-adapter
fixture covers a mixed cache, a survey mismatch and recovery without a
counter jump. The [full interface check](observation-continuity.md#multiple-wi-fi-interfaces)
also catches duplicate identifiers outside the four-adapter limit. Isolated
Core tests check that the affected adapter starts over while other readings
continue. No additional device request is needed.

**Transmit queues.** [The interface view](observation-continuity.md#wi-fi-transmit-queues)
separates the current backlog from counter changes between checks.
Local and relayed native reports use the same fields. Tests cover gaps,
resets, replacement, partial reports, Core and keyboard access to extra
counters on a narrow phone.
[Local adapter queues](observation-continuity.md#adapter-queue-limits)
use the existing hardware check. They can show limits even when no
interface reports a backlog. Only packet counts share a meter with
their limit. Physical driver coverage and counter accuracy remain unverified.

**Adapter filters.** [The panel](observation-continuity.md#filter-by-adapter)
keeps a selected adapter and band visible when another device drops out.
Synthetic refresh tests cover keyboard focus, reconnection and the loss
of the selected adapter while its queue details are open. A driver can
also stop reporting one band. The panel names the missing band and
offers to find it on other adapters in the same report.

**Multi-radio adapters.** [The inventory](observation-continuity.md#physical-radios-inside-an-adapter)
separates Linux adapters from the physical radios they contain. The
existing driver request can supply multiple ranges and an antenna count
per radio. Wire, Core and phone fixtures cover independent indices and
sparse reports. [Interface permissions](observation-continuity.md#which-radios-an-interface-can-use)
come from the local driver and only appear alongside a matching adapter
inventory. Physical multi-radio testing remains open.

**From interface to adapter.** [The interface shortcut](observation-continuity.md#from-a-wi-fi-interface-to-its-adapter)
uses the local driver's adapter number to open the matching inventory and
clear old filters. Synthetic native and iw tests cover missing and
duplicate identities, shared radios and relay isolation. Core checks
rotation and the browser exercise opens a different number from the
interface suffix by keyboard. The return path lists matching local
interfaces, flags partial updates and opens the chosen interface by keyboard.
[Replacement checks](observation-continuity.md#when-an-interface-name-is-reused)
also cover shortcuts when the driver reports no saved networks.
A change in the reported adapter number restarts survey, whole-radio
and station comparisons. Core checks that unaffected interfaces continue
reporting. Relay history follows the change without exporting radio numbers.

**Filter by adapter.** [The adapter selector](observation-continuity.md#filter-by-adapter)
narrows the band chart, stream tables, limits and antenna counts together.
The chart keeps its original scale. DOM tests cover adapter zero, antenna-only
reports, removal, account changes and Overview shortcuts. The phone exercise
uses the keyboard to switch between two adapters while a band is selected.

**Reading a stream table during refresh.** The panel keeps open tables
with the same radio, band and mode when another radio changes or the
driver lists radios in a different order. DOM tests cover conflicting
identities and removal. The 320 CSS pixel browser exercise checks focus,
visibility and updated counts after a new report.

**Wi-Fi 4 and 5 spatial streams.** [The band view](observation-continuity.md#wi-fi-4-and-5-spatial-streams)
shows separate receive and send limits without requiring a role report.
Tests cover the 80 Wi-Fi 4 receive bits, 256 transmit parameter values,
Wi-Fi 5 map offsets, conflicting fragments, removal, Core and the
320 CSS pixel phone view. Each stream table has an accessible name
that includes its band and radio number.

**Wi-Fi 7 spatial streams.** [The radio details](observation-continuity.md#wi-fi-7-spatial-streams)
keep Wi-Fi 6 and 7 limits separate. Linux tests cover both 20 MHz formats,
all 256 receive/send byte values, mixed widths and missing data. The Core
and phone fixtures check the split by generation. Only a 6 GHz band can
show a 320 MHz row. This adds no queries or radio operations.

**Wi-Fi 6 spatial streams.** [The radio details](observation-continuity.md#wi-fi-6-spatial-streams)
show separate receive and send limits per role and channel width. The
Linux fixtures cover all 65,536 rate maps, asymmetric limits and omitted
widths. Core checks the snapshot, the panel test keeps focus between
identical polls and the 320 CSS pixel browser fixture checks that the
column headings and each number with its MHz unit stay together at 125% text size.

**Supported Wi-Fi roles.** [Sources](observation-continuity.md#supported-wi-fi-roles)
lists the roles Linux reports for each adapter, even without band data.
The [driver review](evidence/device-compatibility/linux-wireless.md#interface-roles)
explains why this uses the current inventory. Fixtures cover 14 roles,
split and conflicting replies, software handling, the admin snapshot,
128 adapters, removal and keyboard access at phone and desktop sizes.
The DOM suite also loads both previews to check that adapter roles
and band-specific modes reach separate sections.
Browser checks measure the space around the keyboard focus outline
for supported roles and transmit queues.
Concurrent operation and physical device support remain unverified.

**Wi-Fi modes by role.** [The band list](observation-continuity.md#wi-fi-modes-by-role)
separates client, access point, mesh and peer-to-peer reports. The
Linux, Core and browser fixtures cover split replies, sparse roles
and removal. Band-wide Wi-Fi 4 and 5 reports also work without any role
data. Tests cover partial pairs, repeated fragments and two radios on
the same frequency. No role is activated.

**60 GHz Wi-Fi.** [The band list](observation-continuity.md#60-ghz-wi-fi)
separates 802.11ay channel numbers, single-block widths and paired
blocks from operating settings. Synthetic Linux, Core and phone tests
cover split reports and all 12 width configurations across the suite.
The phone check keeps each pair together at 320 CSS pixels.
Physical 60 GHz validation remains open.

**Sub-1 GHz Wi-Fi.** [The channel view](observation-continuity.md#sub-1-ghz-wi-fi)
preserves precise S1G operating centers and explicitly reported 2 MHz
primary channels. Linux, relay, Core and phone fixtures cover fractional
frequencies and older reports. Physical radio qualification remains open.

**Radar checks.** [The band list](observation-continuity.md#radar-checks-dfs)
shows the last reported DFS state counts and check lengths. The split
dump, Core and phone fixtures cover missing states, independent duration
coverage and stale data. **Check times by frequency** pairs the last
state and required listening time for each center. A keyboard exercise
opens the list on a 320-pixel phone. No radar check is started.

**Wi-Fi HaLow and inventory continuity.** On `e20d03b`, a synthetic band
with two frequency lists lost the first list, including its disabled
flag and a center at 916 MHz. The [wire tests](../tests/test_wifi_phy.py)
exercise both orders and malformed data. Both lists now reach the same
bounded merge. [HaLow details](observation-continuity.md#wi-fi-halow)
use the existing read. Fixtures cover all 256 values of each stream map,
mixed band IDs, conflicting widths, removal, the admin snapshot and
enlarged phone text. Physical 802.11ah qualification remains open.

**Time in a DFS state.** The [kernel encoder](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/net/wireless/nl80211.c#L1537-L1553)
reports a separate timer for the status. Keep it with the frequency and
state that supplied it. Display it under Status, keeping the required
listening time in its own [labelled column](https://design-system.service.gov.uk/components/table/).
The wire and panel tests cover zero, conflicting fragments, old snapshots
and changing states. The [Core fixture](../tests/ha_smoke.py) checks that
both values survive the admin snapshot. The [phone exercise](../tests/sidebar_browser.py)
checks elapsed time without a check length and the reverse. Physical
radio qualification remains open.

**Narrow channel widths.** [The band list](observation-continuity.md#narrow-channel-widths)
counts explicit 1, 2, 4, 8 and 16 MHz reports per adapter. These use
the existing Linux inventory and stay separate from the operating
width. **Widths by frequency** and **Restrictions by frequency** use
the same grouped reports. Core checks that the original frequency
survives the snapshot. The phone exercise checks both tables with a
keyboard, including a fractional MHz center and overlapping restrictions.
Driver coverage beyond the synthetic tests is unverified.

**Driver restrictions.** [The local band list](observation-continuity.md#wi-fi-driver-restrictions)
counts 17 more Linux flags for widths, modes, indoor use and client roles.
Synthetic split dumps, Core snapshots and browser fixtures cover the
display path. The browser check also verifies that the antenna headings
fit on one line. Driver flags do not establish device qualification.

**Wi-Fi links without readings.** [The panel](observation-continuity.md#wi-fi-transmit-power)
keeps the IDs of links listed without a channel or transmit level. The
native, iw, relay, Core and browser fixtures exercise partial reports.
An empty link list cannot establish the state of a connection.

**Wi-Fi frequency ranges.** [Channel settings](observation-continuity.md#wi-fi-operating-channels)
show both parts of an 80 + 80 MHz channel in control-first order. The
native, iw, relay, Core and phone fixtures cover block boundaries and
mixed link settings. Physical split-channel testing remains open.

**Disabled Wi-Fi segments.** The [channel view](observation-continuity.md#wi-fi-operating-channels)
marks each disabled 20 MHz segment and lists its frequency range. The
parser uses the same interface listing for local and relayed radios.
Coverage is synthetic. Physical Wi-Fi 7 confirmation remains open.

**Operating channels.** [Control frequency and channel width](observation-continuity.md#wi-fi-operating-channels)
come from the existing interface report. The panel matches them to transmit
settings by link ID, including when a link reports only one of the two.
The Linux, relay and browser fixtures cover sparse links and split channels.

**Wi-Fi transmit power.** [Interface and link settings](observation-continuity.md#wi-fi-transmit-power)
use the existing Linux interface listing. The synthetic native, iw, relay,
Core and browser checks cover separate multi-link settings, unavailable
scan results and the distinction between driver settings and measured power.
Physical output remains unverified. When several hosts report Wi-Fi,
the picker [groups interfaces by source](https://www.w3.org/WAI/WCAG22/Techniques/html/H85.html).
The selected host and interface remain visible above the picker.

**Shared Wi-Fi hardware.** [Interface selection](observation-continuity.md#sharing-the-four-interface-limit)
now prioritizes distinct driver-reported devices. A six-interface fixture
covers three devices within four slots on both paths. Overview and Wi-Fi
show when the cache report leaves interfaces out. [Managed Wi-Fi links](local-wifi-links.md#more-than-four-managed-interfaces)
rotate separately in pairs of checks. The synthetic nine-interface test
covers each eligible link at 20-second and 45-second cadences. The cache also
rotates in pairs within the same polling budget. The nine-interface
native test checks survey baselines after a gap. The six-interface
Core fixture checks that a change of group splits Wi-Fi history even
at equal counts. The same test replaces a wireless device under the same
name and index. [Channel view revisions](observation-continuity.md#when-an-interface-name-is-reused)
reset searches and expanded rows for a replaced adapter while keeping
the other local adapters' revisions unchanged. Native cache tests cover private IDs without survey access.
[Continuous collectors](observation-continuity.md#when-a-remote-collector-changes-adapters)
now signal a new group without sending driver IDs. The relay and Core
tests cover a missed first report after a swap, unchanged counts, rejected
timestamps and expiry. Panel tests preserve isolated points and the
Bluetooth line. These fixtures do not qualify physical adapters.

**Coverage at the selected time.** On `e29cfb3`, two new panel tests
found that the activity slider gave no indication of omitted interfaces,
even with the number in the selected sample. The current report can
describe a different group. [Wi-Fi history](observation-continuity.md#sharing-the-four-interface-limit)
now keeps a single optional number from reports that contributed results.
The [Linux interface model](https://wireless.docs.kernel.org/en/latest/en/users/documentation/iw/vif.html)
rules out using that number as a radio count. Core fixtures cover rotation
and relay updates. Panel and browser checks follow the selected sample
through line switches, a refresh, **Previous change** and **Show latest**.

The [Grafana time series controls](https://grafana.com/docs/grafana/latest/visualizations/panels-visualizations/visualizations/time-series/)
offer details on hover. Here the number also needs to work by touch and
keyboard. A literal search of 2,834 TypeScript and CSS files under
[Home Assistant frontend src](https://github.com/home-assistant/frontend/tree/fdda759a62a4231de9ece48ba06c7b2d26546ecc/src)
found eight containing `aria-valuetext`, including the
[chart zoom slider](https://github.com/home-assistant/frontend/blob/fdda759a62a4231de9ece48ba06c7b2d26546ecc/src/components/chart/ha-chart-zoom-slider.ts#L77)
and [scrubber](https://github.com/home-assistant/frontend/blob/fdda759a62a4231de9ece48ba06c7b2d26546ecc/src/components/ha-control-scrubber.ts#L329).
Following the [WAI slider example](https://www.w3.org/WAI/ARIA/apg/patterns/slider/examples/slider-seek/),
the visible note travels with the slider's spoken value. Screen reader
and first-use observation remain open.

At 320 CSS pixels and 125% text, the `666d684` capture
(`activity-interfaces-phone`) ran the two notes together over five lines.
They now [reflow](https://www.w3.org/WAI/WCAG22/Understanding/reflow.html)
as separate paragraphs, each marked with its line color and named in
text. In line with the [Home Assistant writing guide](https://contributors.home-assistant.io/writing/reference/style/),
zero signal readings now read as “No signal readings” in the note. The
Bluetooth chart keeps its measured zero. Browser checks cover both
paragraphs, their order in the slider value and switching back to Wi-Fi.

**18 December 2026 scanner follow-up.** The [hardware compatibility review](evidence/device-compatibility/README.md)
documents the 512-case synthetic scanner matrix, partial roster recovery
and independent physical qualification requirements. No extra radio access
or hardware claim follows from these checks.

**18 December 2026 activity follow-up.** [Station activity and frame signals](local-wifi-links.md#station-activity-and-frame-signals)
separates driver inactivity, beacon averages and acknowledgement signals.
Inactivity alone cannot establish signal age or provide a signal shortcut.

**18 December 2026 station follow-up.** [Per-chain signal](local-wifi-links.md#per-chain-signal)
preserves sparse local receive paths from the existing managed station
reply. A chain-only report can lead from the overview to the matching
driver row. Association rechecks and the shared deadline still apply.

**[Saved access point](local-wifi-links.md#saved-access-point).** Use
the final association recheck to show optional saved signal, score and
receive chains separately from station samples. Keep the same query
ceiling and deadline. When the [station operation is unsupported](local-wifi-links.md#when-the-driver-lacks-station-statistics),
recheck only a usable saved entry with wireless device identity. Verify
that a cache-only check interrupts counter history without shortening the
cooldown. Test changed peers, fractional frequency changes,
ambiguous entries, signed chain bytes and age limits with the
[station fixture](../tests/test_wifi_station.py). Test relay compatibility,
expiry and partial readings in Core and compare a local radio and a relay
with the same alias in the [phone exercise](../tests/sidebar_browser.py).
Check that each saved value fits on one line at 320 px. Test both columns
in seconds down to 1 ms and distinguish a zero score from a missing one.
In UX-1 ask which value came from a packet and what the entry age measures.
Physical signal accuracy and driver coverage remain unqualified.

**Station airtime.** The existing station reply supplies optional RX and
TX durations. Comparisons require consecutive verified checks on the same
association and frequency. Retry and duration resets stay independent.
[Station airtime](local-wifi-links.md#station-airtime) documents Linux and
driver sources. Station tests cover sparse, duplicate and large counters.
Relay tests cover contradictory windows and expiry. A replay against
`5492f57` preserved existing retry fields and left an airtime-only row
at `no_metrics` on that older receiver. The isolated Core fixture checks
local and relayed snapshots. Hosted Chrome checks the 320 px layout.

**[Wi-Fi traffic and throughput](local-wifi-links.md#traffic-and-estimated-throughput).**
Read the optional station counters and estimate from the existing managed
link check. Keep packets separate from retry and received frame counts.
Check the [kernel’s dual byte encoding](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/net/wireless/nl80211.c#L8498-L8512)
before comparing totals. Use [decimal units](https://physics.nist.gov/cuu/Units/binary.html)
on Overview and exact numbers in [tables with labeled rows](https://design-system.service.gov.uk/components/table/).
Verify current and legacy counters, resets, missing estimates, expiry,
Core snapshots and keyboard access at 320 px. The [driver-to-relay matrix](../tests/test_wifi_station.py)
covers 882 synthetic combinations. Four synthetic replays
against `0b0feb9` retained link revisions and any existing retry counts.
The previous reader kept extension-only rows at `no_metrics`.

The `a324100` phone capture stacked three labels above large totals.
Group each direction with its own [summary list](https://design-system.service.gov.uk/components/summary-list/)
and [align the amounts](https://service-manual.ons.gov.uk/data-visualisation/guidance/tables).
Identify 32-bit totals even in a mixed report. Check the right edges and
visibility of the four byte amounts at 320 px with 125% root text.

**[Wi-Fi link rates](local-wifi-links.md#wi-fi-link-rates).** Use the
existing station reply, as in [iw](https://wireless.docs.kernel.org/en/latest/en/users/documentation/iw.html).
[Realtek](https://github.com/torvalds/linux/blob/93204efc930bd7e1d6c4ac323e77b7d1bd856023/drivers/net/wireless/realtek/rtw89/mac80211.c#L1106-L1107)
can supply a transmit rate. [Broadcom](https://github.com/torvalds/linux/blob/93204efc930bd7e1d6c4ac323e77b7d1bd856023/drivers/net/wireless/broadcom/brcm80211/brcmfmac/cfg80211.c#L3244-L3254)
can supply each direction independently. Keep the two rates separate
as in [Android](https://developer.android.com/reference/android/net/wifi/WifiInfo)
and [Windows](https://learn.microsoft.com/en-us/windows/win32/api/wlanapi/ns-wlanapi-wlan_association_attributes).
Explain the [difference from internet speed](https://www.tp-link.com/us/support/faq/2435/).
No changes to polling, driver settings or scan permissions.

Synthetic tests cover legacy and wide rates, sparse driver fields,
inconsistent coding, roaming, expiry and malformed relay data. Four
replays against `9cf2b30` preserved retry and airtime readings when present.
The isolated Core fixture checks local transmit and relay receive data.
The 320 px browser exercise follows the rate-only shortcut by keyboard
and checks the reported format, MCS, width and stream count.
In the `649b983` phone capture the width unit wrapped by itself.
Keep [numbers with their units](https://www.stylemanual.gov.au/grammar-punctuation-and-conventions/numbers-and-measurements/measurement-and-units)
and [wrap related fields together](https://developer.mozilla.org/en-US/docs/Web/CSS/Guides/Flexible_box_layout/Wrapping_items).
Chrome measures each rendered group at 125% text size.

**Wi-Fi format without a numeric rate.** Keep the [format and MCS](local-wifi-links.md#driver-and-relay-contract)
when Linux omits both bitrate fields. Preserve separate receive and transmit
readings and keep malformed rates out. Use an optional relay extension so
older installations retain numeric rates and counters. Four replays against
`597558a` confirmed this with and without each field. The isolated Core
fixture checks mixed readings on two sources. The phone exercise checks
both directions when neither has a speed. The `8875318` phone capture
wrapped only the receive value. Use [short labels](https://learn.microsoft.com/en-us/style-guide/responsive-content)
for the two directions and keep the full term for screen readers. Chrome
checks that each label lines up with its value at 320 px.

**Wi-Fi resource units and guard intervals.** Use the [existing station reply](local-wifi-links.md#resource-units-and-guard-intervals)
to show the tone allocation and guard interval for each direction under
Wi-Fi links. [MediaTek](https://github.com/torvalds/linux/blob/93204efc930bd7e1d6c4ac323e77b7d1bd856023/drivers/net/wireless/mediatek/mt76/mt7996/mac.c#L354-L363)
and [Qualcomm](https://github.com/torvalds/linux/blob/93204efc930bd7e1d6c4ac323e77b7d1bd856023/drivers/net/wireless/ath/ath11k/dp_rx.c#L1482-L1485)
illustrate different driver paths. Synthetic cases exercise seven HE and
sixteen EHT allocations, malformed options and expiry. Four replays against
`0b4033d` preserved rates, formats and counters when present. The isolated
Core fixture checks both sources. The phone test keeps these details out
of Overview and checks the full allocation at 320 px. No new polling or scans.

**Wi-Fi receive counts.** [Station attributes 28, 36 and 37](local-wifi-links.md#receive-counts)
provide optional drop, frame and FCS error counts. The existing query and
connection checks cover all three. Parser and relay tests cover sparse
fields, widths, resets, channel changes, inconsistent windows and expiry.
The isolated Core test checks local and relayed admin snapshots. Hosted
Chrome checks the 320 px view with [row and column headers](https://www.w3.org/WAI/tutorials/tables/two-headers/)
and [aligned numbers](https://design-system.service.gov.uk/components/table/).
Large totals use full-width rows. No loss percentage is inferred.
Four relay replays against `5ff0ef7` preserved retry and airtime readings
when present. A receive-only link stayed at `no_metrics` on that receiver.
At [320 CSS pixels](https://www.w3.org/WAI/WCAG22/Understanding/reflow.html),
Chrome checks that the interval and unit share a line and row dividers
reach the totals. Large counts keep the same heading and name missing
comparisons explicitly.

**[Wi-Fi beacons](local-wifi-links.md#wi-fi-beacons).** Linux
[tracks received beacons](https://github.com/torvalds/linux/blob/93204efc930bd7e1d6c4ac323e77b7d1bd856023/net/mac80211/sta_info.c#L3102-L3117)
and [counts loss events separately](https://github.com/torvalds/linux/blob/93204efc930bd7e1d6c4ac323e77b7d1bd856023/net/mac80211/mlme.c#L5202-L5206).
Reuse the station read and the existing 20 s schedule. Keep the two units
visible in separate rows. Tests cover sparse replies, counter resets,
roaming and contradictory windows without transmit data. The isolated
Core fixture checks local and relay readings. Four replays against
`1e1997a` kept older retry and airtime fields intact when present.
Hosted Chrome checks both tables on a 320 px screen.

**18 December 2026 adapter follow-up.** [Adapter airtime](observation-continuity.md#adapter-airtime)
uses optional receive and transmit counters from the existing Linux survey.
Both readers, receiver paths, relay and dashboard support either direction
without requiring access-point records or a busy counter. The
[additional channel times](observation-continuity.md#additional-channel-times)
include local BSS reception and extension-channel occupancy where reported.
[Operating-channel scan time](observation-continuity.md#operating-channel-scan-time)
uses the same native survey and a separate interval from whole-radio
scanning. The Core fixture supplies both counters in one response.
[Whole-radio timing](observation-continuity.md#whole-radio-timing) uses
the same read for channel-independent counters. Synthetic Core and sidebar
fixtures cover interval handling and presentation. Physical support remains
driver-dependent.
[Core prefers native Linux reads](observation-continuity.md#wi-fi-reader-selection)
to preserve optional counters even when `iw` is installed.
[Device selection](observation-continuity.md#interface-replacement-during-a-read)
now covers interface reuse within a refresh. The Core fixture exercises
the parser through the panel with synthetic kernel messages.
[Multi-adapter checks](observation-continuity.md#multiple-wi-fi-interfaces)
isolate conflicting device identifiers and keep valid interfaces visible
within the existing query limit. Hardware accuracy remains unqualified.

**18 December 2026 clock follow-up.** [Collector clocks and slot reuse](observation-continuity.md#collector-clocks-and-slot-reuse)
covers four upload paths, bounded duplicate suppression after eviction
and exact expiry for relayed Wi-Fi and measured surveys.

**18 December 2026 survey follow-up.** [Operating-channel busy time](observation-continuity.md#wi-fi-busy-time)
preserves interval durations through both Linux readers, the optional relay
and the dashboard. The selected observer wraps above the reading and the
selector puts the interface first for narrow screens. Existing percentage-only relays cannot recover precision
already lost at the sender.

**18 December 2026 frequency follow-up.** The [offset and signed mBm fixtures](observation-continuity.md#linux-frequency-offsets)
exercise current Linux cache formats and separate survey intervals at kHz
resolution. Hardware acceptance remains a separate RX-3 decision.

**18 December 2026 follow-up.** The [relative signal fixtures](observation-continuity.md#relative-wi-fi-signal)
extend both Linux readers, relay validation and the channel table. This is
software evidence only. No driver or physical receiver is qualified by it.

**Observation maintainer, after PATH-1 and QA-1.** Build a fixture matrix
around `observations.py`, `nl80211.py`, `wifi_link.py`, `wifi_hardware.py`,
`wifi_interface_flags.py`, `remote_wifi.py` and the existing cache relay.

- Give each Wi-Fi backend the same empty, partial, denied, disappearing,
  unassociated, roamed, reset, multi-link and busy-counter scenarios.
  Keep one deadline for the station query and its association rechecks.
  Ambiguous peer, channel or identity means no delta. Use existing data,
  never monitor mode or an active scan. Keep aliases separate for local
  and remote observations; do not sum overlapping AP counts as unique.
- Chart only consecutive comparable values. Show busy time only when the
  driver provides a valid interval. Distinguish an operating-channel
  survey from wideband RF. Show why a link statistic disappeared. Add
  assertions to `test_wifi_link.py`, `test_wifi_station.py`,
  `test_wifi_interface_flags.py`, `test_wifi_phy.py`, `test_nl80211.py`
  and `test_observations.py` under `tests/`.
- Extend `tests/test_ble_signal_history.py` and the Core harness for
  multiple proxies seeing one device, selected-record replacement, missing
  RSSI, no scanner and a partial roster. Exercise the 20-second interval
  limit, the 40-second stale boundary and wall time drifting by more than
  two seconds relative to elapsed time. Start fresh after a stale gap.
  Preserve existing cursor and missing-interval semantics. Never publish
  advertiser addresses, scanner identifiers or a packet count estimate.

**Accept:** one cache pass per scheduled observation, no additional RF or
network demand, no stale resurrections or invented zeroes. A missing Wi-Fi
backend must not stall Bluetooth, mesh or an independent RF receiver.
**Rollback:** remove any new derived series, keeping simpler cache results.

### OBS-2: Zigbee, Z-Wave, Thread and Matter

See [development evidence and limitations](evidence/obs-2/README.md).

**Companion maintainer, after MESH-1 and PATH-1.** Add separate, pinned
model fixtures per family. Use the existing cache translation boundary in
`mesh_observations.py`. Add a timeline only for meaningful report times;
if only cache-check time exists, graph availability, not new measurements.

| Source | Safe evidence | Do not infer |
| --- | --- | --- |
| ZHA | [Cached RSSI, LQI and coordinator settings](evidence/zigbee-cache/README.md), [distinct contributors by role](evidence/zigbee-cache/README.md#devices-with-readings) | Whole link, calibrated LQI or actual radiated power |
| Z-Wave JS | Reported counters, indexed RSSI and [Long Range controller settings](evidence/zwave-cache/README.md#long-range-controller-settings) | Loss, MHz from index, device route or measured power from a limit |
| OTBR | Loaded entry coverage | Physical devices or signal strength |
| Matter | Thread CCA and [cached roles](evidence/matter-replay/README.md#cached-thread-roles), Wi-Fi RSSI and reported version with a matching channel, Ethernet presence | Active route, border router identity or maximum radio capabilities |
| Managed signals | Explicit source, unit and HA write | RF sample time |

Overview and Receiver reports now show [Matter nodes by channel](evidence/matter-replay/README.md#nodes-by-channel).
Count each node once per channel within a server and transport. Reuse
the cached channels and keep the original total for older clients.
The [phone check](../tests/sidebar_browser.py) compares both views at
320 CSS pixels and 125% text. The next usability check should ask a new
user which channel has the most reports and what that tells them about
traffic. The counts alone say nothing about airtime.

For [Wi-Fi signal by channel](evidence/matter-replay/README.md#wi-fi-signal-by-channel),
pair cached readings on the same Matter endpoint. Keep unmatched signals
in the overall range. Check whether a new user can tell how many nodes
reported a channel and how many also supplied a signal.
The [search example](mesh-diagnostics.md) should lead to that channel
even when another channel has a weaker reading.

Like [Home Assistant table filters](https://www.home-assistant.io/docs/organizing/tables/),
the channel filter uses a specific field. It checks the displayed Matter,
Zigbee and Z-Wave channels. A text search used to match digits in
unrelated fields. Keep channel numbers separate from radio frequencies and
restrict signal comparisons by channel to paired Matter Wi-Fi values.
The [browser test](../tests/sidebar_browser.py) checks keyboard focus,
the search tip and signal range alignment at 320 and 1,360 CSS pixels.
The [narrow view](https://www.w3.org/WAI/WCAG22/Understanding/reflow.html)
uses the panel’s smaller text size for readings, scaled with the user’s font.

Overview now pages through cached device diagnostics three reports at a
time. [Home Assistant can have several Thread networks](https://www.home-assistant.io/integrations/thread/).
Keep each reading with its reporting source. A common channel or a server
number cannot establish network identity. The [paging controls](https://www.w3.org/WAI/tutorials/carousels/functionality/)
keep keyboard focus and announce the range. [Panel tests](../tests/panel.test.mjs)
exercise 17 mixed reports, a conflicting filter, lost coverage and a viewer
change. The [phone fixture](../tests/sidebar_browser.py) reaches a second
Matter server with Enter. In UX-1, ask a new user to find its Wi-Fi reading
and open the matching report without losing a saved search.

In the ZHA preview, role bars use the distinct device count as their
denominator. They show how many cached entries supplied either metric.
The [phone check](../tests/sidebar_browser.py) exercises labels and
counts at 320 CSS pixels and 125% root text.

The [Z-Wave settings preview](evidence/zwave-cache/README.md#long-range-controller-settings)
keeps each payload or transmit limit with its unit at 320 CSS pixels.
Capabilities alone appear under setup with no measurement or alarm.
Overview and Receiver reports use the same Z-Wave channel rows and
[controller message counts](mesh-diagnostics.md). A channel status takes
precedence over a conflicting number. An estimated average requires a
numeric reading for that channel. The browser check compares both views
at 320 CSS pixels and 125% text size. For reports taller than the table,
the shortcut keeps the source and first group visible. Zigbee uses the
same count layout as Matter with separate units and [reading guides](mesh-diagnostics.md).
The chart counts distinct devices even when a device supplied both fields.

[Zigbee2MQTT state review](evidence/external-radio/README.md#clock-corrections-and-cached-bridge-data)
found no per-field measurement time in generic combined state. Skip automatic
ingestion. The external feed now protects against repeated timestamps after
source rotation and clock rollback within one loaded instance.

For integrations without a documented cache contract, first use the
existing aggregate or managed-signal route. For example, evaluate already
published Zigbee bridge statistics only if their units, age and ownership
can be established. Do not query a coordinator for missing samples. Preserve
Z-Wave's distinction between a real report and a model initialized with
zeroes. Matter is not a radio. Report only available transport data:
Thread channels, roles on those endpoints and cumulative clear-channel assessment errors, Wi-Fi
RSSI and Ethernet presence. Wired evidence is not RF. Never read a Thread
dataset or infer a network route. For new cumulative counters require
stable identity, scope, timestamp and known reset semantics; suppress
uncertain deltas. Keep anonymous histories
bounded by time and count. Limit load before traversing large collections.

**Accept:** exercise the actual pinned models with no devices, network or
companion startup. Test missing fields, unsupported versions, zero versus
unknown, stale writes, resets and reassignment in the mesh and managed
signal suites. Neither a bridge outage nor an RSSI change can assert a
power rise. **Rollback:** disable only the new adapter path, leave the
underlying integration and its configuration untouched.

### OBS-3: Independent evidence and incident review

See the [review contract and verification](incident-review.md).

**Host suspend.** [RF continuity and recovery](incident-review.md#host-suspend)
covers power, sweep and telemetry expiry, receiver health, interrupted
uploads and the retained incident evidence. Verify with the cross-feed
tests and isolated Core fixture. Physical host suspend remains unqualified.

**Telemetry maintainer, after PATH-1.** Trace `radio_telemetry.py`,
`power.py`, `receiver_health.py`, `integration.py` and `transport.py`.
Preserve the current event contract. Add a bounded, admin-only explanation
of why a context report did or did not match. Require a reported time
window and frequency overlap. Keep clocks, gaps, unknown bands and units
visible. Never infer causation or a second witness from duplicate routes.

- Test both interval edges, partial-bin overlap, late telemetry, expired
  records, wrong band, a noisy source and a missing clock. Preserve the
  original bins, decision-time reference and event fields even after
  replacement of the live track. Export one event only. Reject the evicted
  ID after the 25th event insertion and all non-admin requests.
- Use `tests/test_radio_context.py`, `tests/test_radio_telemetry.py`,
  `tests/test_rise_events.py`, `tests/test_receiver_health.py` and the real
  Core harness. Stop source traffic with no panel polling and prove expiry
  still changes the correct health entity, not an attribution alarm.
- Check the [automation example](../examples/corroborated_rf_advisory.yaml)
  against the unchanged contract. Do not enable an automation, persist
  full spectra or export site names as part of this work.

**Accept:** a late report may change historical context only. A recorded
survey never drives the live detector. UI, export and event state agree on
what was known when. **Rollback:** keep the existing summary and export;
remove only the additional explanations.

## Receiver qualification

There is no requirement to acquire more equipment to complete the software
work below. The default path remains pure observation. If dedicated hardware
and separate authority are missing, stop at virtual qualification. Shared
Wi-Fi, Bluetooth, Zigbee, Z-Wave and Thread radios are never test substitutes.

### RX-1: Complete the software conformance matrix

**Implemented in software.** See the [native matrix and limitations](evidence/rx-1/README.md).

[AR9287 HT40 replay](wifi-fft-recordings.md#ar9287-ht40-replay) adds two historical
recordings with separate half scales. Three individual peaks missed the target
by more than one bin. The [full tone corpus](wifi-fft-recordings.md#full-tone-corpus) now exercises 640
recorded samples through the survey JSON contract, including all six remaining
labeled files. Live radio qualification remains open.

The [burst reference check](receiver-compatibility-testing.md#burst-power-reference)
separates changed gain requests and sample conversions from an RF rise.
The native fixture covers the five unpacked encodings, two equal-total
CS16 gain allocations and a nonfinite stage value. Physical gain accuracy
and changes outside the collector remain unverified.
[Native sample scale](receiver-compatibility-testing.md#native-sample-scale)
now covers non-unit CF32 burst and continuous driver doubles. The native
fixture also supplies a malformed list containing a valid first choice.
[Stream lifecycle checks](receiver-compatibility-testing.md#stream-lifecycle)
cover invalid handles, start and stop failures and withholding a single frame
through close. The virtual module exercises failed activation and close.

**Receiver maintainer, device-free.** Use the
[existing hardware-independent strategy](receiver-compatibility-testing.md).
The first PR adds a named capability matrix and missing negative cases,
not another vendor allowlist. Label a result as parser, driver double,
native virtual module, historical recording or physical test. Never upgrade
one evidence class into another.

1. Pin the mode, API, ABI, sample format, units, timing source, MTU, range,
   clock assumptions, failure behavior and cleanup expected per profile.
   Extend `tests/soapy_native/receiver.cpp` and `tests/soapy_image_smoke.py`
   only in their isolated build context. Verify the stock image cannot
   discover the fixture, and its default software check opens no receiver.
2. Test `collectors/soapy_rx.py` and `collectors/continuous.py` with CF32,
   CF64 and interleaved CS8, CS16 and CS32. The
   [unsigned extension](receiver-compatibility-testing.md#unsigned-iq)
   adds CU8, CU16 and CU32 to the virtual receiver and image checks.
   Cover both tone directions,
   actual returned counts, unsupported packed formats, short reads, early
   ends, overflow after valid FFTs, timestamp jumps, cancellation and
   failed cleanup. Use distinct tones before and after the gap. Verify
   linear-power averaging separately from peak hold and mark unknown
   reference levels as relative, not dBm.
3. For `SpectrumWindow`, `read_burst`, `continuous_frames` and
   `LatestPublisher`, test a slow consumer and bounded disconnection.
   Count skipped windows, preserve timing provenance, discard incomplete
   FFTs and require no stale backlog on reconnect. Check stream deactivation
   and close order on every exit. Do not silently retry a wedged device.
4. Exercise `collectors/ath_fft.py`, `sigmf_survey.py` and `sweep_csv.py`
   through the existing import tests and Core survey path. The
   [multi-capture SigMF check](evidence/rx-1/README.md#multi-capture-sigmf-surveys)
   follows two retunes through the CLI into a single Core survey. Cover malformed
   headers, byte order, offsets, retunes, duplicates, unknown measurement
   time and unsafe inputs. Keep imported captures read-only, time-honest
   and out of alarms. Preserve [FFT recording limits](wifi-fft-recordings.md).

**Accept:** both native architectures exercise the real binding and all
claimed formats, verify frequency and magnitude tolerances, no partial
publish, bounded buffers and clean exits. Save profile, fixture hashes,
image IDs, counts, negative controls and unresolved cases in the repo.
**Rollback:** revert the unsupported profile, do not force a fallback
encoding or change a system driver.

### RX-2: Prove a broker lifecycle with fake drivers only

**Implemented as a simulation.** See the [lifecycle and test command](receiver-architecture.md#rx-2-offline-lifecycle).
The [shared policy tests](receiver-architecture.md#shared-receiver-state)
cover conflicting aliases at planning and reservation, including 128
concurrent requests across eight synthetic groups.
[Cleanup deadline tests](receiver-architecture.md#cleanup-deadlines) exercise
serialized dispatch across up to 128 independent simulated owners, including
overload refusal and cancellation before optional receive work.

**Host-service maintainer, after RX-1.** The current
[planner](../receiver_broker/planner.py) chooses among offers and grants;
it does not implement ownership. Follow the
[architecture](receiver-architecture.md).
Do not add a Core shell command, a network listener or a live provider in
this phase. The following modules are offline fixtures only.

1. Add `receiver_broker/registry.py` for local provider descriptions,
   generation, supported operations and physical conflict groups. Resolve
   aliases locally. Unknown state, ambiguous ownership, stale grants,
   unsupported wake effects and administrative or RF blocks must deny
   stateful work. Observation must remain possible without a grant.
2. Add `receiver_broker/leases.py` for atomic acquisition per conflict
   group, generation fencing, expiry on a monotonic clock and explicit
   revocation. Include the whole operation, waits and cleanup in finite
   budgets. Never derive execution rights from a data-ingest credential.
3. Add `receiver_broker/session.py` with a fake adapter and fake clock.
   Model plan → reserve → revalidate → acquire → receive → release →
   verify. Check ownership before each transition. Cancel on budget,
   disconnect, replacement or consent loss. Restore only state this lease
   owns. If recovery is uncertain, quarantine the physical conflict group,
   surface a fault and forbid automatic retry. A stale completion must
   never release a new job.
4. Add `tests/test_receiver_leases.py` beside `test_receiver_broker.py`.
   Interleave two aliases, stale revision, duplicate request, competing
   owners, unplug/replug, blocked state, crash, lost acknowledgement,
   shutdown and failed cleanup. Record the ordered fake calls. Inject a
   failure at each transition. After a failed release, deny a second alias
   even after lease expiry. No real device enumeration, wake, active
   discovery or transmit operation belongs in this test suite.

**Accept:** at most one owner per physical domain, no calls beyond the
allowed fake operations, no acquisition on denial and exactly one verified
release or explicit quarantine after acquisition. Keep the planner CLI
read-only. **Rollback:** remove the simulation modules independently of
Core. The old planner is still usable and no device state has changed.

### RX-3: Gate physical support by an approved profile

**Hardware qualification owner, externally gated.** No new access is
approved by this plan. A physical test requires a specific, already
available, isolated receive-only device with proven exclusive ownership,
a supported driver contract, an agreed resource ceiling and an approved
recovery procedure. Ambiguous probe effects, shared use or no suitable
receiver means **not tested**. Do not enlist an operating home as a lab.

- Before a controlled trial, record only a non-identifying compatibility
  profile, expected reference, tolerance, budget and stop conditions. Use
  an independent known reference. No active scan, transmission, service
  restart, driver change or automatic wake is authorized.
- Qualify a bounded snapshot before a longer receive test. Measure actual
  sample rate, gap and overflow rate, reference error, latency, CPU, peak
  memory and cleanup. Stop on competing ownership, interference with other
  work, unexpected state, resource pressure, timeout or failed teardown.
  Never repeat a failing hardware test automatically.
- Require independent acceptance of the result, stop behavior and recovery.
  Record supported and unsupported modes and the exact tested range. A
  single device cannot qualify a different firmware, antenna or band.

Record the profile and evidence class, scope approval, start and stop
conditions, before/after ownership, expected versus actual sample rate
(samples/s), offset error (Hz), gaps and overflows (counts and duration),
p95 delay (ms), peak RSS (MiB), CPU use (percent of one core), teardown
outcome and verdict. Set numeric limits and an abort action for each
resource **before** the trial. A missing limit or result fails that claim.

**Accept:** all predeclared limits pass, exclusivity and recovery are
verified and no unrelated state changes. **Rollback:** leave the profile
unavailable; any recovery outside proven ownership needs the operator.
No physical result is required to preserve existing passive functions.

### PKG-1: Separate image distribution from the integration

**Partial.** See the [package evidence and remaining gates](evidence/pkg-1/README.md).
The native jobs verify saved image contents and local rollback. Keep the
distribution gate closed until advisory, licensing and promotion work is complete.

**Package maintainer, after RX-1.** Reuse the
[package workflow](../.github/workflows/soapy-package.yml) and
[deployment notes](soapy-collector-container.md). A working Dockerfile
is neither a published image nor an automatically installed HA OS app.

- Evaluate the exact non-root runtime on each native architecture. Retain
  image IDs, immutable base and manifest digests, source and binary package
  versions, licenses, bill of materials, provenance and advisory review.
  Require documented disposition of unresolved findings, never suppress
  them. Keep test modules, compilers and machine inventory out of the image.
- Prove a clean install by digest, software-only startup, no implicit
  device discovery, bounded and redacted diagnostics and rollback to a
  known-good digest. No privileged mode or broad device mounts. Keep
  the data channel opt-in and separate from any control policy.
- If distribution is authorized later, test the exact staged multi-platform
  image before promotion and verify registry contents afterwards. A
  repeatable test by digest is not a reproducible build. Pin a package
  repository snapshot and compare rebuilds before claiming the latter.
  Require RX-3 for hardware claims. Do not imply the standard HA package
  installs a receiver service or provisions device access.

**Accept:** reproduce both software checks from a documented digest with
matching evidence, license and failure behavior. **Rollback:** withhold
promotion or return the optional deployment to its previous qualified
image; never change the working integration to mask an image failure.

### UX-1: Keep advanced hardware optional

**Receiver recovery.** Ask a first-time user to compare two IDs that
differ only in capitalization. Can they inspect the reporting sender
without changing the watch, then find the field to edit if needed?
The [recovery checks](evidence/ux-1/README.md#receiver-id-guidance)
cover a competing power rise, a paused watch and 32-character IDs.
The [receiver pickers](evidence/ux-1/README.md#live-receiver-recovery)
wrap long labels in Spectrum and Surveys. Check the focus outline and
the complete ID before and after switching senders.

**When monitoring is off.** Ask a first-time user where they would turn on
[signal sensors](ha-signal-strength.md#choose-your-sensors) and how they
would check a [disabled ZHA integration](mesh-diagnostics.md). The
[panel tests](../tests/panel.test.mjs) compare all four option names with
the shipped English forms and check each integration link. The
[marketplace fixture](../tests/marketplace_smoke.py) checks Core's output
with all four options off. Review `monitoring-off-phone.png` for the
single **Choose data sources** link at 320 px with enlarged text. Compare
`monitoring-off-tablet.png` and `monitoring-off-desktop.png` for alignment
of the same four choices. The [browser checks](../tests/sidebar_browser.py)
also verify that “Z-Wave” and “dBm or dB” each fit on one line at 960 and
1360 px. The [frontend shipped with Core 2026.12.3](https://github.com/home-assistant/core/blob/2026.12.3/homeassistant/components/frontend/manifest.json)
labels the [gear on the integration entry](https://github.com/home-assistant/frontend/blob/fdda759a62a4231de9ece48ba06c7b2d26546ecc/src/panels/config/integrations/ha-config-entry-row.ts)
**Configure**. Check whether people can find it and explain why a count
of Bluetooth addresses can exceed the number of devices. Home Assistant
documents [address rotation](https://www.home-assistant.io/integrations/ibeacon/#randomized-mac-addresses).

Overview groups the four choices and the settings link in one card
when all four local sources are off. It omits the empty Measurements
card only during this setup step. The panel tests check that a scanner
reading, receiver recovery or earlier activity restores the usual view.
The separate **Sample spectrum** card names the **Show sample** button.
The browser checks that the two cards line up and keep their own padding
at 320, 960 and 1360 px. Opening Spectrum still leaves the sample closed.
For a missing sensor, the panel points to **Configure → Signal sensors**.
The [options form](../custom_components/spectrum_observatory/config_flow.py)
only offers **Close gaps in the panel** if another saved sensor remains.

**Saving settings.** The first unchanged save used to copy setup data into
empty options. Core treated that as an edit and reloaded the integration.
The [Core test](../tests/ha_smoke.py) now checks the same running receiver
and all 24 event IDs after submitting the [options form](https://contributors.home-assistant.io/core/integrations/options-flow/)
with optional sections both omitted and filled in. The marketplace test
also turns signal monitoring on and back off. Ask what the user expects to
keep after a real edit and how they would save a rise before making one.

**Returning to an event.** Ask the participant to compare a second frequency,
leave the review open, then return to the same file and check for newer
reports. Can they tell which file **Save JSON** will download when the
check fails? The [review tests](../tests/panel/events.mjs) cover timeouts,
late replies, changed event details, denied access and a retry with a
different file. Compare `review-actions-phone.png` and
`review-refresh-phone.png` in the hosted layout run. The review uses a
[status message](https://www.w3.org/WAI/WCAG22/Understanding/status-messages.html)
for progress and retires the [local file link](https://developer.mozilla.org/en-US/docs/Web/URI/Reference/Schemes/blob)
on replacement or dismissal. See [event review](incident-review.md).

**Integration status.** Overview now pages through [all setup reports](evidence/mesh-setup/README.md#checking-later-reports)
instead of stopping after four. The [panel tests](../tests/panel.test.mjs)
cover a failure on a later page, numbered Matter servers sharing an error,
keyboard focus during reordering, recovery and loss of access. Check
`setup-pages-phone.png` in the hosted sidebar job for the 320 px layout with
125% text. During an observed session, ask which integration needs attention
and where the participant would go to investigate. The automated test
cannot establish that a first-time user understands the distinction.

For [skipped mesh checks](evidence/mesh-setup/README.md#when-a-cache-check-is-skipped),
the same page now offers a link to the affected Home Assistant integration.
Verify that Tab reaches Matter then OpenThread Border Router in the hosted
phone test. In the panel tests, check that filtering preserves one visible
link per integration and never promotes a stale or unknown limit.

**First use and recovery.** The [interface review](evidence/competitive-review/interface-review.md#setup-and-navigation)
compares installed forms, menus and empty states. Use **Spectrum** and
**Sources** for the tabs previously called Live spectrum and Radio sources.
On **Events**, an administrator with reports off can now open receiver
settings or view existing sources. Check the keyboard handoff as reports
resume in [panel tests](../tests/panel.test.mjs) and both actions in
`events-empty-phone.png` from the hosted sidebar job. In the next
[observed session](evidence/ux-1/README.md), ask what the person would
do with no receiver. Record where they go without naming the controls.

**Survey selection.** When a pinned survey expires, name the available
alternative and keep the selected receiver visible. Check expiry, removal,
multiple alternatives and return in the panel tests. Compare
`survey-stale-phone.png` with the receiver selection. The hosted captures for
Events and disconnection also check that the synthetic banner leaves the
header and the relevant action or status in view.

Setup and options distinguish missing, malformed and unused receiver keys.
If validation fails, Core suggests the previous **Stop watching all receiver IDs**
choice. Omitting that checkbox on retry does not authorize removal. The
[Core smoke test](../tests/ha_smoke.py) checks the serialized form, blank key
field, loaded translations and saved options. See [Home Assistant form
defaults](https://contributors.home-assistant.io/core/integrations/flow-steps/#defaults-and-suggested-values)
and [GOV.UK validation guidance](https://design-system.service.gov.uk/patterns/validation/).
An observed first-use session remains open.

**Comparing sensor reports.** A tick on a signal bar marks the preceding
[Home Assistant report](ha-signal-strength.md) seen from that sensor.
The [statistic card](https://www.home-assistant.io/dashboards/statistic/)
shows change over a period. Here the interval varies, so show both report
ages and the difference in dB. As in a [bullet graph](https://help.tableau.com/current/pro/desktop/en-us/qs_bullet_graphs.htm),
the reference shares the bar’s scale. Include the direction in words.
The reference is a reading from the same source, never a target or alarm.

**Relative sensor readings.** The [Core source review](evidence/device-compatibility/signal-units.md)
found signal sensors that report gain, loss or quality in dB. Keep
these readings numeric and reserve the bars for dBm. Both units
share the existing eight slots. A unit change breaks comparisons.
The [Core exercise](../tests/ha_smoke.py) checks both directions through
the admin WebSocket. The [browser exercise](../tests/sidebar_browser.py)
checks mixed units, report times and a dB search on desktop and phone.
In an observed follow-up, ask which reading changed and whether that
alone tells the participant that reception improved.

**Reading the preview on a phone.** Keep receipt times, bar scale and
the previous report marker above the readings. Put extra context about
labels and relative units in [About these readings](ha-signal-strength.md)
below them, following the [GOV.UK guidance on details](https://design-system.service.gov.uk/components/details/).
The mixed-unit browser check limits the caption to five lines, opens
the guide with Enter, closes it with Space and checks the full-row focus
outline. Compare `sensor-units-phone.png` and `sensor-guide-phone.png` at
320 CSS pixels and 125% text. Ask whether the reader can tell what the
time means before opening the guide.

**Choosing sensors.** An eighth active sensor can keep a ninth out of
automatic discovery indefinitely. The optional [ordered list](ha-signal-strength.md#choose-your-sensors)
uses Home Assistant's [entity picker](https://www.home-assistant.io/docs/blueprint/selectors/#entity-selector)
and [registry lookup](https://github.com/home-assistant/core/blob/2026.12.3/homeassistant/helpers/entity_registry.py#L1409-L1417).
Of 1,022 files named exactly `config_flow.py` under `homeassistant/components/`
in the [Core 2026.12.3 source](https://pypi.org/project/homeassistant/2026.12.3/#files),
46 contain the literal `EntitySelector(`. Only [Group](https://github.com/home-assistant/core/blob/2026.12.3/homeassistant/components/group/config_flow.py)
also contains `reorder=True`. The [selector](https://github.com/home-assistant/core/blob/2026.12.3/homeassistant/helpers/selector.py#L1127-L1201)
accepts entity IDs or registry IDs. Check ownership, duplicates and the
eight-sensor limit on edits. Require an enabled sensor with the right
class and unit for new choices. A saved owner can move while disabled
or awaiting setup. The observer still checks each report before use.
The [Core exercise](../tests/ha_smoke.py) covers rename, replacement,
opt-out, gap removal and reset. In UX-1, ask a participant to find the
third selected sensor when the second has no reading. Check whether
they can identify their sensor and return to automatic selection.
The [phone and desktop checks](../tests/sidebar_browser.py) cover the
panel shortcut and gap, separate from the participant task.
If the whole list falls silent, keep any existing activity history.
With no chart or other preview to show, use that space for each sensor's
status and keep **Check signal sensors** as the main action. Each number
opens its own report, even when a search matches another missing sensor.
The [keyboard check](../tests/sidebar_browser.py) follows the second
sensor to a report without a time and back. Check the [focus outline](https://www.w3.org/WAI/WCAG22/Understanding/focus-not-obscured-minimum.html)
and the full row [target](https://www.w3.org/WAI/WCAG22/Understanding/target-size-minimum.html)
over the status as well as the number. Compare
`selected-sensors-phone.png` and `quiet-sensors-phone.png` at 125% text.

**Reused sensor numbers.** The integration [reloads on an options change](../custom_components/spectrum_observatory/integration.py).
This follows the [Home Assistant update listener lifecycle](https://contributors.home-assistant.io/core/integrations/options-flow/)
also used by [Bluetooth](https://github.com/home-assistant/core/blob/2026.12.3/homeassistant/components/bluetooth/__init__.py).
Of 1,576 `homeassistant/components/*/__init__.py` files in the
[Core 2026.12.3 source](https://pypi.org/project/homeassistant/2026.12.3/#files),
93 contain calls to both `.add_update_listener()` and `.async_reload()`
in their Python syntax trees. Co-occurrence alone does not establish
which changes trigger a reload. The [Core check](../tests/ha_smoke.py)
verifies that saving a reordered list changes the [numbering marker](ha-signal-strength.md#scope-and-privacy).
Apply the [keyed rendering principle](https://lit.dev/docs/templates/directives/#keyed)
to sensor shortcuts and receipt times. Keep the report search intact.
The [browser check](../tests/sidebar_browser.py) reuses the same number
and reading, checks focus after the change, then reopens the times
by keyboard. In the first phone capture, the old scroll position left
the new reading on screen with its name out of view. For a visible
selection, align the first matching sensor below the sticky header
after a reload. Leave an offscreen reader's position alone. Check the
[scroll margin](https://developer.mozilla.org/en-US/docs/Web/API/Element/scrollIntoView)
and label in `sensor-reload-phone.png`. In UX-1 ask which sensor
the number refers to after the list changes.

**Finding a sensor before the first reading.** A [review of Core sensor definitions](evidence/device-compatibility/signal-units.md#disabled-sensors)
found signal diagnostics that start disabled across 82 integrations.
Use the [registry](https://contributors.home-assistant.io/core/entities/registry/#disabled-entities)
to show a positive hint in automatic mode. A saved sensor can instead be
absent, disabled, awaiting setup or reporting an unusable state. Keep
these [reasons](ha-signal-strength.md#why-did-a-reading-disappear)
separate from a measurement. The Core check exercises the anonymous hint,
the lookup budget and recovery. The browser check filters the visible
actions in `sensor-setup-phone.png`. Keep each settings link beside the
first visible explanation that needs it. On refresh, preserve keyboard
focus only if the link still belongs to the same position. The hosted
keyboard check measures the focus outline on both settings links and
the return button against the text, sticky header and scroll area.
In UX-1 ask which sensor could still
report under its existing number and where to investigate it.

**Looking up report times.** A user who starts in **Receiver reports**
can now select a sensor's age to check both receipt times in the same row.
The [disclosure](https://www.w3.org/WAI/ARIA/apg/patterns/disclosure/)
keeps the [search](https://www.home-assistant.io/docs/organizing/tables/)
and focus in place. [Panel tests](../tests/panel.test.mjs) cover midnight,
a repeated hour, date preferences and refreshes that change the matching
rows. The [browser exercise](../tests/sidebar_browser.py) types a search,
opens the fourth sensor's times by keyboard and pointer and closes them
with Escape at 320 and 1360 CSS pixels. At 320 pixels the eighth sensor
also checks minutes and seconds at 125% text. Measure the sensor name on
one line, clear of the arrow and focus outline. In a follow-up to exercise F,
ask a participant to find when both reports arrived from Sources.

**Missing signal readings.** In a mixed set, Overview counts each
tracked sensor once. Follow **Check missing readings** to the first
matching gap. The [status and next step](ha-signal-strength.md#why-did-a-reading-disappear)
distinguish expired reports, [unknown and unavailable states](https://developers.home-assistant.io/docs/core/integration-quality-scale/rules/entity-unavailable/)
and unusable values. Keep the [status update](https://www.w3.org/WAI/WCAG22/Understanding/status-messages.html)
separate from the action. The [browser exercise](../tests/sidebar_browser.py)
follows a filtered gap by keyboard at 320 and 1360 CSS pixels. It also
measures each elapsed time as a [number with its unit](https://developers.google.com/style/units-of-measure).
The label and age can stack at narrow widths without splitting “43 s ago”.
The [Core exercise](../tests/ha_smoke.py) checks both snapshot views
for private text and retained report times. In the usability follow-up,
ask which sensor stopped reporting and whether the time shows when
it stopped. Also check that a cached Matter signal leaves the local
Wi-Fi setting clear. The participant study remains open.

**Recovery between checks.** A short outage can fit between two ten-second
checks. Use [Core’s filtered change tracker](https://github.com/home-assistant/core/blob/2026.12.3/homeassistant/helpers/event.py#L593-L648)
for the eight tracked sensors. Changes can break a comparison, never renew a
value. [Reporting again](ha-signal-strength.md#which-reports-can-be-compared)
appears on the first checked reading after a gap. The
[Core test](../tests/ha_smoke.py) sends both changes from one callback,
then verifies the first two checked reports. It also checks a busy ninth
sensor, slot replacement and listener cleanup. The
[panel test](../tests/panel.test.mjs) keeps the report open during recovery
and checks that the old value, time and marker disappear together.

The [cache tests](../tests/test_managed_signals.py) cover repeated values,
retirement and owner changes. A [snapshot test](../tests/test_snapshot_views.py)
checks that a clock correction can shorten either deadline, even between
writes. The [Core exercise](../tests/ha_smoke.py) covers state removal and
return under the same registry entry, including queued updates at capacity.
It checks which reports reach the admin WebSocket. When a batch starts
with an unavailable state, the observer reads the latest state
[on the next loop turn](https://docs.python.org/3/library/asyncio-eventloop.html#asyncio.loop.call_soon).
The same exercise verifies the 32-event limit across a tick, duplicate
additions, cancellation on removal and shutdown. It replays the last
write before removal, including a write between checks. At capacity,
test that a rejected reading leaves every existing row intact and a
returning sensor can reuse its own place in the retirement history.

The [panel tests](../tests/panel.test.mjs) check search, reordering and
incomplete comparisons. The [browser checks](../tests/sidebar_browser.py)
measure the ticks against the scale and follow a named sensor from
Measurements and back at 320 and 1360 CSS pixels. At 320 pixels they also
check the marker in forced colors, [visible keyboard focus](https://www.w3.org/WAI/WCAG22/Understanding/focus-not-obscured-minimum.html)
after removal, and the reading position after scrolling past a focused
row. When all visible reports are sensors, a narrow table groups repeated
labels on current readings and keeps the [header associations](https://www.w3.org/WAI/tutorials/tables/one-header/)
for each cell. Missing readings keep their status and guidance. The
320-pixel exercise fits three adjacent summaries at
125% text and checks scrolling at a shorter height. It checks sensor
numbers, both report ages and missing measurement names for split
lines and verifies the dark panel reaches the bottom of a light host.
Measurement names use [inline text](https://www.w3.org/TR/css-text-3/#line-breaking)
so a comma stays with the name. The browser check measures both on the
same line while waiting for readings at 320 and 390 CSS pixels.
Each [grid row](https://www.w3.org/TR/css-grid-1/#abspos)
contains its own visually hidden labels. [Exercise F](evidence/ux-1/README.md#prompts)
asks a first-time user to check a change outside the first three sensors,
interpret the report times and distinguish two equal readings from a
missing comparison. The participant session remains open.

**Checking a measurement.** Overview names the source beside each value.
When two or more readings are missing, Measurements lists them once
below the available actions. A single missing reading stays in its row.
The panel tests follow a focused 0% as sources arrive, expire or disconnect.
The layout check uses one reported sensor and three missing measurements.
A single-channel survey includes its frequency. When a report changes
hands, its shortcut loses focus and Escape returns to the main source
button. The [panel tests](../tests/panel.test.mjs) cover retuning,
recycled scanner numbers, ranking changes and centers 1 kHz apart.
An alias alone cannot detect hardware replacement if the provider sends
no change in identity or revision.

At `fea368d`, a [sensor](ha-signal-strength.md) hid the access point,
[Wi-Fi link](local-wifi-links.md#station-activity-and-frame-signals) and
[scanner](bluetooth-scanner-paths.md) shortcuts. The four-source
[panel test](../tests/panel.test.mjs) reproduced a single **View signal**
action. Each kind now has a separate row when available, with up to
seven measurements in all. The rows use the same validated snapshot as
the reports. Following all four shortcuts leaves the request count at one.

Keep the [sensor’s reported unit](evidence/device-compatibility/signal-units.md).
For a single access point frequency, show the median in dBm or the
median adapter score out of 100. If the driver supplies only a strongest
dBm value, name it explicitly. A mixed distribution opens both scales.
For a Wi-Fi link the first available field in report order is the last
packet, average, beacon average, last ACK, average ACK or a chain value.
If only chain readings exist and there are several, open them together.
The scanner value is received signal strength. Advertised transmit power
cannot fill it in. These readings can have different ages.

The [browser checks](../tests/sidebar_browser.py) follow all four values
and return with Escape at 320 and 1,360 CSS pixels. See
`measurements-phone.png` and `measurements-desktop.png`. In UX-1, ask
which radio provided the noise reading and whether the Bluetooth
reading describes a received signal or a transmit setting.

**Compare Wi-Fi readings.** At `051f95a`, the [three-interface test](../tests/panel.test.mjs)
found no shortcut to the third survey in Measurements. The first two
interfaces supplied busy time and noise separately. A third reported
both. Keep those first two shortcuts and show a
[disclosure](https://www.w3.org/WAI/ARIA/apg/patterns/disclosure/)
when another reading would otherwise be hidden. Skip duplicate inspector
keys and the case already covered by the noise list.

Like the [Meraki RF spectrum view](https://documentation.meraki.com/Wireless/Operate_and_Maintain/User_Guides/Monitoring_and_Reporting/RF_Spectrum_Page_Overview),
keep the source and sampling period in mind when comparing busy time.
Here the [driver supplies optional survey fields](https://docs.kernel.org/driver-api/80211/cfg80211.html#c.survey_info).
Two interfaces can share one physical device. Keep per-channel readings
separate and show missing values explicitly. Use the existing snapshot
and inspector without scanning, ranking interfaces or averaging channels.

The [browser exercise](../tests/sidebar_browser.py) follows a report
1 kHz from its neighbour by keyboard and returns to the same row. See
`wifi-adapters-phone.png` and `wifi-adapters-desktop.png`. For UX-1,
ask which source reported both values and what a missing value means.
The [first browser run](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52126189017/job/161182177641)
passed the 224 layouts before the new keyboard check sent a request
without [WebDriver’s argument list](https://www.w3.org/TR/webdriver2/#executing-script).
Send an empty list for these checks. Layout alone cannot verify the
round trip.

At `42f5cfc` the 320-pixel preview put a separator at the start of the
second line of the Wi-Fi link label. Let the statistic
[wrap as a unit](https://developer.mozilla.org/en-US/docs/Web/CSS/Guides/Flexible_box_layout/Wrapping_items)
at caption size. The embedded panel checks also distinguish the colour
of **No report** from a measured zero in the comparison.

**Long Wi-Fi comparisons.** At `77b5e95` both lists rendered 36 buttons
in the [full-roster test](../tests/panel.test.mjs). That’s four interfaces
each on the [local host and eight relays](../custom_components/spectrum_observatory/snapshots.py).
Reuse the three-row preview for saved results and for busy time and noise.
Keep the [page range](https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Elements/output)
with the controls. **Show all** lets someone compare distant rows
without paging back and forth. Neither action asks for a new snapshot.

The tests traverse both lists, change an interface revision and reorder
the reports while the inspector is open. Keep
[keyboard focus](https://www.w3.org/WAI/ARIA/apg/practices/keyboard-interface/#discernibleandpredictablekeyboardfocus)
with the original row if it survives. Drop the page and the full list
when the connection ends. In UX-1 ask someone to compare the home
interface and the last relay, open one report and return.

The [first phone capture](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52130896230)
split the last digit of `radio-4` onto its own line next to a count of
four. Group the host and interface as [separate names](https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Elements/bdi).
Stack them in narrow columns. Keep the [focus outline](https://www.w3.org/WAI/WCAG22/Understanding/focus-appearance.html)
above the next row in both lists. The browser checks measure each name
and check the outline on a middle row.

**Which host left out interfaces?** At `966f358` the total in Sources
was plain text. The new duplicate-name test also found nine omissions
where only four could be attributed unambiguously. Keep the aggregate
visible and [expand the details](https://design-system.service.gov.uk/components/details/)
in place. Page by affected host, keeping its four reported interfaces
together. As with [Grafana data links](https://grafana.com/docs/grafana/latest/visualizations/panels-visualizations/configure-data-links/),
open the report for the selected row. Keep its
[visible words in the accessible name](https://www.w3.org/WAI/WCAG22/Understanding/label-in-name.html).
No change to the collector, history or polling interval.

Of 2,834 TypeScript and CSS files in the [pinned Home Assistant frontend](https://github.com/home-assistant/frontend/tree/fdda759a62a4231de9ece48ba06c7b2d26546ecc/src),
63 contain `<ha-expansion-panel`. Examples include
[Wi-Fi settings](https://github.com/home-assistant/frontend/blob/fdda759a62a4231de9ece48ba06c7b2d26546ecc/src/panels/config/network/supervisor-network.ts#L135)
and [Matter device details](https://github.com/home-assistant/frontend/blob/fdda759a62a4231de9ece48ba06c7b2d26546ecc/src/panels/config/devices/device-detail/integration-elements/matter/ha-device-info-matter.ts#L53).
The sidebar uses its existing native disclosure and page buttons. The
[panel tests](../tests/panel.test.mjs) traverse all nine sources, reorder
them during inspection, replace an interface and expire readings.
See `wifi-limit-pages-phone.png` and `wifi-limit-pages-desktop.png` in
the hosted captures. In UX-1 ask someone to find which host reported
four of six interfaces and return from its first interface.

The [first capture](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52138697467)
called both the nine hosts and their 36 interfaces “sources”. Use
[distinct labels](https://www.w3.org/WAI/WCAG22/Understanding/headings-and-labels.html)
in the two controls and their accessible names. At 320 CSS pixels and
125% text, keep each example heading on one line at the roster text
size, with a [44-pixel target](https://www.w3.org/WAI/WCAG22/Understanding/target-size-enhanced.html).
The fixture now marks the change from one source to nine so its chart
doesn’t suggest that the original source saw a spike.

Expanding a saved Wi-Fi channel leaves the inspector selection and search
alone. Unchanged rows survive refreshes. Changes to values, access or
number formatting invalidate the rendered data. The [browser checks](../tests/sidebar_browser.py)
exercise the disclosure and two adapters sharing an alias at 320 px with
125% text and 1360 px with default text. They check line breaks in channel
numbers, adapter names and frequencies, plus [signal group alignment](../DESIGN.md).
The mixed scales are a synthetic test case. Hardware qualification and
observed first use remain open.

**Finding a report.** On Sources, **Jump to** follows the
headings present in the current snapshot. If a report disappears while
its shortcut has focus, focus returns to the button. Tests cover a held
link, access changes and keyboard navigation at 320 px with enlarged text.
The shortcuts reuse the open page without a new Home Assistant request.

**Opening counts from Overview.** Home Assistant's
[integration rows](evidence/workspace-navigation/README.md#opening-a-count)
link counts to the corresponding list. The [Sources shortcuts](receiver-paths.md#open-a-count-from-overview)
keep the destination inside the panel. As with [Grafana data links](https://grafana.com/docs/grafana/latest/visualizations/panels-visualizations/configure-data-links/),
the source matters. Only a single matching interface with reconciled
channel counts gets a direct Wi-Fi shortcut. Mesh and sensor counts
open a temporary group, including any gaps. Following [Power BI's guidance on returning](https://learn.microsoft.com/en-us/power-bi/guidance/report-drillthrough),
the heading offers a way back. The keyboard exercise checks focus,
filter restoration and all three destinations at 320 and 1360 CSS pixels.
With a partial mesh report the check measures the [focus outline](https://www.w3.org/WAI/WCAG22/Understanding/focus-appearance.html)
and requires two extra pixels between it and the adjacent text. The
[44 pixel targets](https://www.w3.org/WAI/WCAG22/Understanding/target-size-enhanced.html)
stay full width when the labels wrap.
In UX-1 ask someone to find a missing sensor and return to a Wi-Fi search.

**Finding a missing mesh report.** [Z-Wave JS](https://www.home-assistant.io/integrations/zwave_js/)
can use separate servers for multiple adapters. Each [mesh warning](mesh-diagnostics.md#find-the-report-behind-a-warning)
names the affected integration or anonymous slot and opens the row with
that symptom. The layout follows [Carbon's inline notification guidance](https://carbondesignsystem.com/components/notification/usage/).
The [Core test](evidence/mesh-setup/README.md#when-a-cache-is-unavailable)
combines setup, connection and cache problems with working Matter reports.
Panel tests cover reordering, access changes, filters and recovery. The
hosted keyboard check follows the middle of three warnings and returns to
it on desktop and phone. In UX-1, ask which server lost its connection
and whether this explains the other missing readings.

**When a server number is reused.** A [warning marker](evidence/mesh-setup/README.md#when-a-number-is-reused)
prevents a replacement Matter server or Z-Wave controller from inheriting
a selection. Preserve unrelated controls and the current search. On a
replacement, [move focus](https://www.w3.org/WAI/ARIA/apg/practices/keyboard-interface/)
from a retired control to a short explanation. The [first phone capture](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52108109945)
showed another server’s signal below the notice with its name scrolled
out of view. Check the first visible row and the affected source below
the sticky header after the table rebuilds. Inspect
`mesh-warning-change-phone.png` in the matching browser run. In UX-1,
ask whether the person would assume two warnings with the same number
refer to the same hardware.

**Returning from a report.** [Report navigation](../DESIGN.md#report-navigation)
restores focus to a section shortcut, the originating Overview control or
the link to a related Bluetooth or Wi-Fi report. Moving within Radio
sources keeps a held link even when following scanner details. The
[panel tests](../tests/panel.test.mjs) cover source replacement and
disappearance. The [browser checks](../tests/sidebar_browser.py) cover
keyboard return at 320 px and button placement across the width matrix.
For a stale Wi-Fi source, they check focus on the return control, source
picker and named alternative in sequence, then follow Escape from the
working report heading back to the original Overview shortcut.

**Wi-Fi without saved results.** Show [one connection](local-wifi-links.md)
when a link is the main action and no chart or other report fills Overview.
Use the same validated rows as Sources. Prefer signal, then a link
with a comparable interval, then totals, then a link rate, then idle time. Keep a separate
shortcut when another source has priority. The preview follows
[summary list guidance](https://design-system.service.gov.uk/components/summary-list/).
The [keyboard check](../tests/sidebar_browser.py)
verifies [focus order](https://www.w3.org/WAI/WCAG22/Understanding/focus-order.html)
and opens a relay below four local radios at 320 CSS pixels, including a
matching radio alias. Panel tests cover missing signal, stale rows, invalid
intervals, zeroes, power alert priority and focus when a shortcut disappears.
No new collection or snapshot fields are required.

**Traffic by ID.** [mac80211 station lookups](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/net/mac80211/cfg.c#L1036-L1049)
can include [per-ID counters](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/net/mac80211/sta_info.c#L2882-L2920).
The [link panel](local-wifi-links.md#traffic-by-id) reads them from the
existing check. Keep each source separate. Preserve missing fields, real
zeroes and the non-QoS group. The optional relay map leaves the legacy
station row intact. No per-ID deltas, traffic classification or scan.
Use [row and column headers](https://www.w3.org/WAI/tutorials/tables/two-headers/)
and [reflow](https://www.w3.org/WAI/WCAG22/Understanding/reflow.html) at
narrow widths. Render only the selected link while expanded.

[Station fixtures](../tests/test_wifi_station.py) cover old and new
nesting, malformed fields, all 17 slots and unchanged request count.
[Relay tests](../tests/test_relay_station.py) cover admission, size and
expiry. [Panel tests](../tests/panel.test.mjs) cover source changes,
rotation and access loss. [Browser checks](../tests/sidebar_browser.py)
exercise five layouts from 320 to 1,360 px including 125% text, [keyboard
focus](https://www.w3.org/WAI/ARIA/apg/practices/keyboard-interface/#discernibleandpredictablekeyboardfocus)
and scrolling to the last of 17 groups. Keep hidden workspaces from
redrawing counts. Recheck link identity before rendering on return.

A synthetic four-interface report with 200 channels per interface and
all 68 traffic groups crossed the 128 KiB upload limit. The relay can
omit redundant labels while preserving the receiver’s readings.
The relay tests also cover the warning when traffic IDs must be omitted
and an oversized report that cannot be sent. In UX-1 ask which
group has no failures and which has no failure reading. Synthetic
reports don’t qualify a driver or replace the observed session.

**Channel and link checks can disagree.** The Linux driver reports
[nearby access points](https://docs.kernel.org/6.18/driver-api/80211/cfg80211.html#scanning-and-bss-list-handling)
and [station information](https://docs.kernel.org/6.18/driver-api/80211/cfg80211.html#c.station_info)
separately. The phone fixture showed an adapter warning directly above
link readings from the same relay. Scope the [empty state](https://www.carbondesignsystem.com/building-blocks/core/patterns/empty-states)
to the channel check and point to current links from that source only.
Test source changes, stale link data, Overview and the 320 px layout.

**Choosing a Wi-Fi link.** Add a [single selection filter](https://www.carbondesignsystem.com/building-blocks/core/patterns/filtering#single-selection)
to Wi-Fi links when several radios report. Match both the source and radio
alias, including during partial updates. Keep the channel view, Overview
and collection independent. Test the same alias on different hosts,
disappearance, rotation, keyboard navigation and a return from Overview
shortcuts. Follow [predictable input behavior](https://www.w3.org/WAI/WCAG22/Understanding/on-input.html)
and [announce changes](https://www.w3.org/WAI/WCAG22/Understanding/status-messages.html)
without reading out every poll timestamp.

The `4b75003` capture clipped a relay name in the closed menu. Retain the
[native select](https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Elements/select)
for keyboard, touch and assistive technology. Let its visible text
[wrap at 320 px](https://www.w3.org/WAI/WCAG22/Understanding/reflow.html).
Check the full 32-character relay name, focus outline and pointer target.

**Compare two Wi-Fi links.** In Sources, let readers put two existing
reports side by side. Start with the selected link. Use
[signal and retry readings](https://help.ui.com/hc/en-us/articles/32064585817495-WiFi-Troubleshooting-Guide)
as separate clues. Keep [driver estimates](https://docs.kernel.org/driver-api/80211/cfg80211.html#c.station_info)
apart from measured traffic. Show both check times and each counter
interval. Leave lifetime totals in the list because drivers can restart
independently. Share the Bluetooth table layout with
[row and column headers](https://www.w3.org/WAI/tutorials/tables/two-headers/).
Test keyboard selection and reflow at 320 px in hosted Chrome. Cover reused
numbers, partial updates, expired reports and viewer changes in DOM tests.
The comparison adds no polling or driver requests.

**Compare different Wi-Fi groups.** With eight managed interfaces,
two groups can alternate without ever showing a chosen pair together.
[Grafana Explore](https://grafana.com/docs/grafana/latest/visualizations/explore/get-started-with-explore/)
lets readers compare separate time ranges. Give Link A an optional
[hold control](https://www.w3.org/WAI/WCAG22/Understanding/pause-stop-hide)
for rotating groups. Keep one reading in the visible panel, label it in
each table and show both check times. Link B follows live reports.
Keep the four-interface limit, cadence and counter validation unchanged.
Test keyboard navigation across groups in hosted Chrome and cover
replacement, missing readings, expiry, suspension and access changes
in the panel suite. See [Wi-Fi groups](local-wifi-links.md#more-than-four-managed-interfaces).

**Connection duration.** [WiFi Signal Pro](https://docs.intuitibits.com/wifisignalpro/review-connection-history)
records individual roams. Our periodic checks can miss events between
reports. Show [the driver's connection timer](local-wifi-links.md)
as a reading at the last check, separate from idle time, report age
and counter intervals. Use the existing station reply and optional relay
maps. Keep the association timestamp private and preserve the existing
identity checks. Test zero, malformed fields, expiry, older clients,
admin snapshots, Overview and two sources on a 320 px screen.

**[Airtime weight](local-wifi-links.md#airtime-weight).** The driver may
supply a [scheduling weight](https://docs.kernel.org/6.18/driver-api/80211/cfg80211.html#c.station_info)
for a managed link. For example, [mt76](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/drivers/net/wireless/mediatek/mt76/mac80211.c#L459-L461)
advertises airtime fairness. Use the existing station reply and optional
relay map. Keep each adapter’s setting separate from measured durations.
The [Linux v4.19 header](https://github.com/torvalds/linux/blob/v4.19/include/uapi/linux/nl80211.h)
lacks the field. The header and station writer agree on attribute 40
and u16 at v5.4, v5.10, v5.15, v6.1, v6.6, v6.12, v6.18 and
`a79543c10b20`. These checks cover source compatibility only.

[Station tests](../tests/test_wifi_station.py) check query count and
invalid fields. [Relay tests](../tests/test_relay_station.py) check
expiry, rejected updates and older frames. The [Core fixture](../tests/ha_smoke.py)
keeps local and relay settings separate. [Panel tests](../tests/panel.test.mjs)
include a weight-only report and a held comparison. The [phone check](../tests/sidebar_browser.py)
compares two sources with the same alias at 320 CSS pixels. In UX-1
ask where to find the time actually spent sending data.

**[Protection and timing](local-wifi-links.md#protection-and-timing).**
Read the three positive flags from the same station reply as the
beacon schedule. [Linux](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/include/uapi/linux/nl80211.h#L4366-L4382)
defines the flags and [mac80211](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/net/mac80211/sta_info.c#L3468-L3480)
can populate all three. Drivers differ in what they supply, so never
turn an omission into **Off**. The nine revisions listed under Beacon
schedule below use nested attributes 1–3 and `nla_put_flag` for all three.
[Decoder tests](../tests/test_wifi_station.py) cover all eight subsets
with and without a schedule. Check malformed flags, local and relay
expiry, held readings and alias reuse. The [keyboard exercise](../tests/sidebar_browser.py)
compares two radios at 320 CSS pixels. In UX-1 ask what a dash tells
the reader about CTS protection on the second link.

**Beacon schedule.** Read the [two optional settings](local-wifi-links.md#beacon-settings-on-the-wire)
from the existing station reply. Both [mac80211](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/net/mac80211/sta_info.c#L3477-L3480)
and [brcmfmac](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/drivers/net/wireless/broadcom/brcm80211/brcmfmac/cfg80211.c#L3062-L3064)
can supply them. Checked the enum positions in `include/uapi/linux/nl80211.h`
and integer widths in `net/wireless/nl80211.c` at Linux v4.19, v5.4, v5.10,
v5.15, v6.1, v6.6, v6.12, v6.18 and `a79543c10b20`. All nine match.
This checks the Linux interface only. Test missing and repeated fields,
local and relay expiry, held comparisons and the same radio number on
two hosts. Keep settings separate from measured beacon counts.

**Radio details in the comparison.** [WiFi Signal Pro](https://www.intuitibits.com/products/wifisignalpro/)
shows transmit rate alongside MCS. Use the existing [Linux rate fields](https://docs.kernel.org/driver-api/80211/cfg80211.html#c.rate_info)
to align formats, width, streams, tones and guard intervals for each
direction. Keep the extra rows optional and retain format-only readings
when collapsed. Test mixed drivers and disappearing fields. The 320 px
capture at `717585b` split the last letter of “throughput” onto its own
line. Check the word itself in Chrome as well as overall table width.

**Wi-Fi link replacement.** Linux can [assign a requested interface index](https://github.com/torvalds/linux/blob/93204efc930bd7e1d6c4ac323e77b7d1bd856023/net/core/dev.c#L11089-L11120).
A [wireless device ID](https://github.com/torvalds/linux/blob/93204efc930bd7e1d6c4ac323e77b7d1bd856023/net/wireless/core.c#L1743-L1751)
belongs to a [wiphy with potentially several interfaces](https://docs.kernel.org/driver-api/80211/cfg80211.html).
Use the existing inventory to track [link revisions](local-wifi-links.md#linux-relays)
without extra requests. Invalidate both the selection and any return shortcut
when their own interface changes. Preserve keyboard focus and
[explain how to continue](https://design-system.service.gov.uk/components/error-message/).
Cover rotation, gaps, ambiguous claims, older relay frames, Core snapshots
and deliberate reselection at 320 px in the hosted browser test.

**Phone review.** In the `2bb912b` capture, “Transmitting” could read as
a current radio state. Give retries and failed transmissions separate
numeric rows, including zeroes. Use “Failed frame checks” on Overview and
keep the technical term in the full report. Explain the chart requirement
in one sentence below the readings. The hosted check requires that
note to fit below all seven example readings. See
[GOV.UK interface writing](https://www.gov.uk/service-manual/design/writing-for-user-interfaces)
and [GNOME label guidance](https://developer.gnome.org/hig/guidelines/writing-style.html).

Overview and Receiver reports keep each Matter reading beside its own
node count. The [Matter guide](mesh-diagnostics.md) explains the fields
shown, including [Thread roles](https://openthread.io/guides/thread-primer/node-roles-and-types)
and the difference between a busy channel and a failed frame check.
The phone test opens the guide by keyboard at 125% text size. The panel
test checks focus recovery when readings expire.

The Overview status explains the readings a user has. A zero count,
a Bluetooth reset, idle scanners and disabled monitoring get distinct
messages. The receiver setup card and Spectrum still explain the
hardware requirement. Power alerts take priority over nearby activity.
This follows [Home Assistant’s writing guidance](https://contributors.home-assistant.io/writing/reference/style/)
and [Microsoft’s advice on relevant UI content](https://learn.microsoft.com/en-us/power-platform/well-architected/experience-optimization/user-interface-content).

The [interface review](evidence/competitive-review/interface-review.md) links
the setup and Overview changes to specific menus in 20 projects.
Following [IBM’s empty state guidance](https://www.carbondesignsystem.com/building-blocks/core/patterns/empty-states),
Nearby activity distinguishes disabled sources, the first Wi-Fi check,
missing saved results and a current count without chart history.
If history is missing, a current Wi-Fi measurement or band list appears
above the explanation. The activity chart takes its place once readings arrive.
When the visible noise readings share one source, its name appears once
above the radios. Each button keeps its full source and radio name for
screen readers. The noise preview now pages through every valid reading
in the snapshot, three interfaces at a time. Linux reports [channel noise in
dBm only when supplied](https://docs.kernel.org/driver-api/80211/cfg80211.html#c.survey_info).
Keep it with the reported frequency and skip missing values. The
[phone check](../tests/sidebar_browser.py) opens the second source’s
radio even when the first source uses the same name. The [panel test](../tests/panel.test.mjs)
follows a focused radio across pages after a refresh and checks access loss.
This leaves the per-source collection limit unchanged.

At `9549339`, returning from a noise report after reordering 36 interfaces
left Overview on page one when the selected interface was on page twelve.
The [phone capture](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52143231390)
also split a source and interface name over three lines. On narrow panels
a [container query](https://developer.mozilla.org/en-US/docs/Web/CSS/Guides/Containment/Container_queries)
now gives mixed-source names their own line above the frequency and level.
Like [keyed lists](https://lit.dev/docs/templates/lists/) in the
[Home Assistant frontend](https://github.com/home-assistant/frontend/blob/fdda759a62a4231de9ece48ba06c7b2d26546ecc/src/components/ha-control-select.ts),
the [noise preview](evidence/ux-1/README.md#operating-channel-noise)
reuses the same button through reordering. The key includes every reported
frequency. The [shortcut checks](observation-continuity.md#when-an-interface-name-is-reused)
cover a name reused after a change of interface or channel list revision.

At `0346f26`, the noise pager called five interfaces five radios even
when two pairs shared adapters. [Linux wireless interfaces](https://wireless.docs.kernel.org/en/latest/en/users/documentation/iw/vif.html)
can share one physical device. Both views now use the same
[local grouping](evidence/ux-1/README.md#operating-channel-noise)
and count interfaces. The panel prepares the Wi-Fi report once per
snapshot or locale change. A test counts interface list reads while
paging and opening details. A new snapshot replaces the report, including
when a disconnect clears the readings.

The Wi-Fi table explains shared frequencies and power limits only when
the visible rows include them. Each limit keeps its own coverage count.
**All listed frequencies** shows disabled centers, limits on initiating
transmissions and radar requirements. It matches adapters by exact kHz
before filtering. Tests change a peer while the selected adapter stays
the same, check a 1 kHz difference and verify that inconsistent reports
suppress peer names. The keyboard exercise checks that overlapping flags
appear as separate list items. The phone and desktop checks verify that
the counts stay beside their labels even when a label wraps.

The panel checks each frequency against the [adapter’s channel list](observation-continuity.md#comparing-wi-fi-radios).
Tests cover disabled entries, a 1 kHz mismatch, a radar time on a
frequency with no radar requirement, conflicting peer totals and recovery
after an incomplete snapshot. The phone exercises use full channel maps
for power, radar, narrow widths and restrictions.

**Multiple operating channels.** Keep [noise by channel](observation-continuity.md#noise-by-channel)
when a driver marks several frequencies in use. Reserve `survey` for a single
channel. [Wire fixtures](../tests/test_nl80211.py) cover offsets,
duplicates, a separate radio counter and a fresh baseline after the group
disappears. Both Linux readers must agree across 384 cases. The test
varies the order of three channels and gives each a missing value,
−127 dBm, −89 dBm or 0 dBm.
[Core](../tests/ha_smoke.py) exercises the relay and admin snapshot.
The [phone exercise](../tests/sidebar_browser.py) opens four
frequencies from a three-row preview at 320 CSS pixels and 125% text.
Give the source name its own line and keep short adapter names together.
The panel also discards a whole-MHz iw group if a cached frequency
reveals a hidden offset. Keep the visible channel action at
the [start of the accessible name](https://www.w3.org/WAI/WCAG22/Understanding/label-in-name.html)
so a voice command can use the same words.
[Busy time by channel](observation-continuity.md#busy-time-by-channel)
uses the same survey response. The two Linux readers replay nine checks
with reordered frequencies, counters above 2⁵³, a reset, a changed set,
a 40-second gap and changes in interface identity. Compare the exact
intervals again after relay validation. Core checks opposite list orders.
The phone exercise opens the busy time shortcut by keyboard and checks
zero, a small positive interval and an unavailable comparison alongside
noise. Keep the two durations on one line for the short examples in
the phone fixture. Name the time on channel in the accessible value.
When a comparison fails, [explain the missing information](https://www.carbondesignsystem.com/building-blocks/core/patterns/empty-states)
in [plain language](https://learn.microsoft.com/en-us/style-guide/global-communications/writing-tips).
These exercises leave physical driver qualification open.
In UX-1 ask which channel has a measured zero, which is waiting for
a reading and what the activity percentage measures.

[Airtime by channel](observation-continuity.md#airtime-by-channel)
uses the same bounded survey. Compare both readers across 125 combinations
of receive, transmit and extension busy counters. Native tests also cover
two frequencies 5 kHz apart, local BSS reception and scan time. Relay
tests reject different time bases on the same channel and keep the last
accepted report. Core checks all three lists in one admin snapshot.
The [phone exercise](../tests/sidebar_browser.py) uses a
[labeled frequency selector](https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Elements/select)
to move from a reported zero to five activities and then to a channel
with no reading. Keep the [focus outline](https://www.w3.org/WAI/WCAG22/Understanding/focus-appearance.html)
clear of the label and note. When the selected channel shows zero
scan time, name the other frequency with scan time or give the count
if several reported it. Keep whole-radio scan time separate.
In UX-1 ask which frequency has no airtime measurement
and whether the bars can overlap.

For a single channel, the Wi-Fi inspector groups busy time, the measured
interval and noise floor under one frequency. The [operating channel limits](observation-continuity.md#wi-fi-transmit-limits)
come from a separate local inventory check. The phone exercise shows
a 6 GHz survey alongside both limits. Tests switch adapters, change
the center by 1 kHz and check that ambiguous or stale matches disappear.
For several active frequencies, show only limits confirmed on the same
local adapter. The [Core fixture](../tests/ha_smoke.py) keeps centers
5 kHz apart through two updates, then replaces the wireless device.
The [panel tests](../tests/panel.test.mjs) exercise all 16 combinations
of four repeating disable flags across 16 frequencies. Keep unknown
cells distinct from zero. The [phone exercise](../tests/sidebar_browser.py)
checks [row and column headers](https://www.w3.org/WAI/tutorials/tables/two-headers/),
partial limits and line wrapping at 320 CSS pixels and 125% text.
In UX-1 ask whether a listed limit reveals current output power.
These fixtures do not verify a physical adapter.

When the survey is empty, check the [configured control frequency](observation-continuity.md#wi-fi-transmit-limits)
on each link. Keep limits with the settings and leave the reason for
the missing survey visible. The Core fixture retains a 5180 MHz setting
and a 1750 mBm inventory limit through a failed survey. The panel tests
cover sparse links, repeated frequencies, 1 kHz differences and recovery.
Use a [description list](https://www.w3.org/WAI/WCAG22/Techniques/html/H40.html)
to pair each setting or limit with its value. The phone exercise checks
that the three values align and stay with their units at 125% text and
[320 CSS pixels](https://www.w3.org/WAI/WCAG22/Understanding/reflow.html).
In UX-1 ask which value the user would expect to change if they
lowered the transmit setting.

Keep a frequency or channel width with its unit when the label wraps.
The narrow browser fixture checks the aligned values on separate links
for 80 + 80 MHz and 320 MHz, plus the 4 MHz sub-GHz example. The report
navigation checks also reserve room for the visible keyboard outline
between a heading and its return button.

The native reader checks interface continuity across inventory reads,
including interfaces outside the current rotation. A Core exercise
replaces a wireless device while keeping its interface and adapter numbers.
It checks that the replacement cannot inherit the previous power match.
The same check protects both adapter shortcuts and the list of allowed
radios, even without survey readings. If the shortcut has keyboard focus
when it disappears, focus moves to the Wi-Fi channels heading.
A fallback exercise follows six `iw` interfaces across the four query
slots. Replacing a device or moving it to another adapter breaks the match.
The Source menu groups confirmed local interfaces by adapter. Without a
hardware list it uses the adapter numbers in the current interface report.
The phone exercises select a second interface on Adapter 0 and open a
confirmed interface on Adapter 8 when only Adapter 0 reports radio details.
Panel tests keep keyboard focus as the details return and verify that two
adapters sharing a frequency cannot share one adapter’s power limit.
A Core exercise removes and restores the Linux wireless device ID. The
survey stays visible and interval counters restart. The panel explains
why the link is missing and counts unmatched interfaces across the host,
independently of the adapter filter and the four-interface rotation.
A second exercise keeps the device ID and removes the adapter number.
Two consecutive reports can still show interval readings. Restoring the
number starts a new interval. The panel uses one inventory per update for
both shortcuts, channel limits and adapter filters. The phone exercise
keeps the noise reading visible alongside the missing number explanation.
The empty list message names the missing access point signals so it can
appear beside a valid channel reading without suggesting the channel is quiet.
A missing access-point list leaves the survey readings visible.
An invalid frequency clears all channel measurements together. The meter
uses the visible frequency and label for its accessible name and includes
the exact durations when available ([WAI meter guidance](https://www.w3.org/WAI/ARIA/apg/patterns/meter/)).

The channel table separates [Linux signal scales](https://docs.kernel.org/driver-api/80211/cfg80211.html#c.cfg80211_signal_type).
A channel with both dBm readings and adapter scores has two rows. Each
shows its share of the total, median and strongest signal. The channel
and scale identify the row so each [measurement has its own cell](https://www.w3.org/WAI/tutorials/tables/tips/).
On narrow screens the statistics stack under the channel name. The chart
groups the same values under [separate headings](https://design-system.service.gov.uk/components/summary-list/).
Expand any bar to read the same measurements in place. The
[disclosure](https://www.w3.org/WAI/ARIA/apg/patterns/disclosure/)
stays open across ranking changes for the same source and frequency.
Switching sources or losing a reading clears its expansion.
The operating channel links to the selected adapter's saved results only
when the frequency matches exactly. A match below the first 12 appears
after those channels. The shortcut opens the row and moves focus to it
without asking for a scan.

When an adapter reports more than 12 channels, search the full table by
channel number or exact frequency in MHz. Matching channels across bands
stay visible. The count includes a channel only once if it has both scales.
The [table search](https://www.carbondesignsystem.com/building-blocks/core/components/data-table/guidelines)
[announces matches](https://www.w3.org/WAI/WCAG22/Understanding/status-messages.html)
without moving focus. Switching adapters or losing all results clears
the search. No search terms leave the panel.

Wi-Fi links show the [driver’s signal measurements](https://docs.kernel.org/driver-api/80211/cfg80211.html#c.station_info)
as [labelled readings](https://design-system.service.gov.uk/components/summary-list/).
The last packet, beacon average, acknowledgements and receive chains stay
separate. Idle time describes traffic at the check and cannot date a signal
sample. A missing counter stays distinct from a reported zero. A change
requires a matching total for each counter and a gap greater than zero
and less than 40 seconds. The panel checks the same bounds as both readers
so a long pause cannot look like a recent burst of retries. Changes appear
above the driver totals. The [expandable guide](https://design-system.service.gov.uk/components/details/)
explains only the measurements shown. The phone check opens it with Tab
and Enter at 125% text size.
When there is no connection, one status covers both columns. Bluetooth
shows only available statistics. A reported count of zero stays visible
while a missing scanner gets a setup message.

At 320 CSS pixels and 125% text, the five view names used to take up
three rows. They now share one row. Swipe or use the arrows to see more
tabs without changing what you're reading. Selecting a view brings its
name into sight. The [Carbon tab guidelines](https://www.carbondesignsystem.com/building-blocks/core/components/tabs/guidelines)
inform the scrolling controls. The [W3C tabs example](https://www.w3.org/WAI/ARIA/apg/patterns/tabs/examples/tabs-automatic/)
covers keyboard selection. Before adding arrows, the panel drops the icons
and tightens the padding to keep all five names visible when possible.
If the labels still overflow, the panel measures the widest tab and fits
as many whole labels as the available width allows.
[Scroll snapping](https://developer.mozilla.org/en-US/docs/Web/CSS/Guides/Scroll_snap/Basic_concepts)
aligns the row after a swipe. Hosted browser checks test every visible
label and reach all five tabs in both directions at 125% text size.
Scrolling alone leaves the selected view and its readings unchanged.
Selecting the current tab keeps the report menu and comparisons open.
The [hosted resize check](../tests/sidebar_browser.py) visits each tab
at 320 px with [200% text](https://www.w3.org/WAI/WCAG22/Understanding/resize-text.html).
It then widens the panel to 600 px at default text size, checks all five
names and presses Enter after focus moves from the disappearing arrow
to Sources. Inspect `workspace-tabs-compact.png` and the
[source records](evidence/workspace-navigation/receipts.json).

**Going straight to a view.** At 320 px with enlarged text, only one
tab may fit. Keep the scroll controls and offer [All views](../DESIGN.md#workspaces)
beside them, as in the [Firefox tab list](https://support.mozilla.org/en-US/kb/tab-overview-menu).
Use a [disclosure](https://www.w3.org/WAI/ARIA/apg/patterns/disclosure/examples/disclosure-navigation/)
so browsing the choices leaves the current page and request scope alone.
The [panel tests](../tests/panel.test.mjs) count requests while jumping
between views. The [browser test](../tests/sidebar_browser.py) checks
Tab, Enter, Space, Escape and resizing with focus inside the list. Inspect
`all-views-phone.png` in the matching browser run. In an observed session
ask a new user to find the receiver reports from Overview without naming
the destination or the control.

**Browsing with the keyboard.** Sources is now the second tab. Moving
focus with the arrows, Home or End preserves the current reading and
open report. Compare `workspace-tabs-compact.png` and
`workspace-tabs-focus.png` in the same hosted run. The latter shows
focus on Spectrum while Sources stays open. Check whether a participant
can identify the open view, return with Escape and open a different view.
The [request and browser checks](evidence/workspace-navigation/README.md#browsing-before-opening-a-view)
also cover the availability hints in All views and leaving the tab list.

**Browser history shortcuts.** The [frontend review](evidence/workspace-navigation/README.md)
found a conflict between tab selection and Back or Forward. Only handle
plain arrow, Home and End keys on tabs. Leave modified keys, text composition
and events already handled by the host alone. Test both focus and the
requested data so navigating browser history cannot trigger a view change
in the panel.

Spectrum, Surveys and Events keep their own status when nearby
Wi-Fi or Bluetooth results arrive. Past events can still be reviewed
without a current power reading. The Surveys tab counts receivers with
recent recordings and explains whether the view follows the newest recording
or stays on one receiver. Live alerts and baseline progress stay
visible across views. The [status message guidance](https://www.w3.org/WAI/WCAG22/Understanding/status-messages.html)
informs when to update the existing live region.

If an account loses administrator access, the panel replaces all five
tabs with a single sign-in message. Following the [W3C guidance on keyboard
focus](https://www.w3.org/WAI/ARIA/apg/practices/keyboard-interface/),
focus moves from a disappearing control to that message. Restoring access
returns focus to the selected tab if the message still has focus. Browser
checks cover Events and Refresh at 320 and 1360 CSS pixels, including
full viewport coverage and clearance around the keyboard focus outline.

Following [GOV.UK guidance on service problems](https://design-system.service.gov.uk/patterns/problem-with-the-service-pages/),
the panel distinguishes a disconnected Home Assistant session from a failed
request. During a disconnect it hides the controls, clears the readings and
resumes the selected tab on reconnect. A failed request keeps Refresh
available and retries on the existing polling schedule.

The [sensor comparison](ha-signal-strength.md) follows the
[W3C disclosure pattern](https://www.w3.org/WAI/ARIA/apg/patterns/disclosure/).
It shows three reports initially and up to eight on request. The keyboard
test checks both Enter and Space, focus and a common scale. At 320 CSS
pixels each bar sits below its label so the sensor number stays with its name. The chart and
Receiver reports apply the same checks to aliases, units, values and report times.
Each sensor number opens its own report in the existing snapshot. A
[button moves focus](https://www.w3.org/WAI/ARIA/apg/patterns/button/)
to that row. **Back to sensors** and Escape return by alias even if the
rows changed order. Duplicate aliases cannot identify a report. The
phone and desktop checks follow the fourth sensor and return to it. They
also select a different sensor directly on its bar by touch or mouse.

[Receiver reports](mesh-diagnostics.md#checking-setup) separate saved readings
from the [Home Assistant entry state](https://contributors.home-assistant.io/core/integrations/config-entries/).
Both setup shortcuts lead to confirmed errors before pending retries.
Confirmed setup, migration and unload failures and disconnected servers
link to the [Home Assistant integration page](https://github.com/home-assistant/frontend/blob/20261125.7/src/panels/config/integrations/ha-config-integrations.ts).
The panel uses fixed destinations for ZHA, Z-Wave JS, Matter and OpenThread
Border Router. Scheduled retries alone have no settings link. Offline
exercises disable the destinations before any subsequent refresh.
Following the GOV.UK guidance on [tables](https://design-system.service.gov.uk/components/table/)
and [status labels](https://design-system.service.gov.uk/components/tag/),
the table names each failure and marks only its line when other entries
are retrying. Exercise C checks that the failure and the available signal
stay in their respective columns at 125% text size.

The [Receiver reports](receiver-paths.md#find-a-report) search runs
locally. Its placement follows the [Carbon table guidance](https://www.carbondesignsystem.com/building-blocks/core/components/data-table/guidelines).
The [result count](https://www.w3.org/WAI/WCAG22/Techniques/aria/ARIA22.html)
announces changes without moving focus. Hosted keyboard checks cover typing,
arrow keys, Escape and an Overview shortcut to a hidden row at 320 and 1360 CSS pixels.

[WiFi Explorer](https://www.intuitibits.com/2018/04/08/filtering-results-wifi-explorer/)
supports signal limits. [Grafana](https://grafana.com/docs/learning-paths/data-transformation/filter-by-value/)
applies comparisons to a selected field. Receiver reports accept one limit
with an explicit unit because [one provider can publish both units](evidence/device-compatibility/signal-units.md).
The comparison uses validated values belonging to the displayed report.
Panel tests cover range endpoints, stale and mixed-unit reports, scanner
transmit power, noise and mismatched radio samples. Incomplete limits get
[an error on the field](https://www.w3.org/WAI/WCAG22/Techniques/aria/ARIA21.html)
and a correction in the live result count. The hosted keyboard exercise
opens **Tips**, edits a limit and clears it on phone and desktop.

A search starting with `scanner 1` matches the whole Bluetooth scanner
number. The panel test excludes a similarly named relay from the count
and keeps the next-group hint. The 320-pixel keyboard exercise starts with scanners 17 and 18,
then checks that scanner 1 appears alone after a group change, with
the search and keyboard focus intact.

At `fb7c29a` a new registration could reuse a number during a search
without changing the count or adapter type. A [numbered search](bluetooth-scanner-paths.md#read-a-group-before-it-changes)
now checks the same registration evidence as a held review. Once the
requested number appears in a confirmed group, the panel tracks it even
while a shortcut hides the filter. Older snapshots can still show a
change in count, a known type change or a missing number on a complete
ungrouped list. A [cached report can outlast a registration](https://github.com/Bluetooth-Devices/habluetooth/blob/v7.2.1/src/habluetooth/manager.py#L1352-L1357).
Report age and signal strength never establish scanner identity.

The [inline status](https://www.w3.org/WAI/WCAG22/Techniques/aria/ARIA22)
leaves focus in place. The hosted phone exercise changes only the
registration revision, checks the notice and uses the keyboard to
dismiss it. For UX-1, ask what the reader can tell about scanner 1
after the list changes. The revision covers the whole list.

The 320 px capture on `d45469d` put **Clear filter** on a separate line
below **Review scanner**. The buttons now wrap together. Narrow panels
show **Clear** beside the review button and keep [the full accessible
name](https://www.w3.org/WAI/WCAG22/Understanding/label-in-name.html).
The embedded layout test checks alignment and 44 px targets for one, two
and three matches at 14 widths with standard and enlarged text.
On `3bd0535`, the **Sensors** phone capture showed three rows of controls
where two had fit before. **Restore previous filter** now wraps independently.
The 320 px shortcut check keeps the count and **Clear filter** together
above it.
The desktop filter capture on `69ec0f0` stopped before the phone check.
The [capture check](verification.md) now waits for two still frames and
tests both consecutive animations and a stalled one.

If a shortcut clears the filter, **Restore previous filter** brings back
the search and source type. The panel applies them to the latest reports.
The [source filter](https://design-patterns.service.justice.gov.uk/patterns/filter-a-list/)
starts with all rows and combines one source type with the search terms.
As in [Home Assistant tables](https://www.home-assistant.io/docs/organizing/tables/),
changing the filter narrows the current list. Each source shows the number
of reports matching the search across the whole list. Following [Carbon’s
search guidance](https://v10.carbondesignsystem.com/patterns/search-pattern/),
empty results distinguish a match elsewhere from a search with no matches.
The accessible name includes the report count. Hosted keyboard checks verify
that four choices fit in two rows at 320 CSS pixels with 44 px tap targets.
Each radio button has a [linked label](https://www.w3.org/WAI/tutorials/forms/labels/).
Overview and Receiver reports share one check for supported rows. The
[empty state](https://v10.carbondesignsystem.com/patterns/empty-states-pattern/)
distinguishes an empty list from an unreadable one. A reported relay
sample links to Radio readings only when its alias, medium and timestamp
match a current report in the same snapshot. The hosted keyboard check
searches five rows by name and dBm value and opens the matching report
without clearing the search. Channel, readings and measurement window
are searchable only while the matching report is current. Age stays out
of search results.
The [return button](https://design-system.service.gov.uk/components/back-link/)
and Escape restore [keyboard focus](https://www.w3.org/WAI/WCAG22/Understanding/focus-order.html)
to the original source after a refresh, or to the search field if the
source no longer matches. The 320 px browser check covers both the
expanded Overview list and filtered receiver reports. Only the opened
source is [marked as current](https://developer.mozilla.org/en-US/docs/Web/Accessibility/ARIA/Reference/Attributes/aria-current)
while the user reads the guide. The mark follows the source through
reordering and clears on return, removal or a manual tab change.
On phones, the explanation below each source uses the full row. The large-text
browser check verifies that the field label leaves room for the explanation.

Compare the [check and report times](receiver-paths.md) on Sources.
A new check can still show an older reading. Home Assistant's
[last reported time](https://www.home-assistant.io/docs/configuration/state_object/)
records a state write, even if the value stayed the same. For saved Wi-Fi
results, **Sender checked** gives the time of the external check. On Live
spectrum, select a waterfall row to read its age to the nearest second.

Activity, Bluetooth and mesh history use the Home Assistant profile clock.
When midnight or a UTC offset change falls between a check and the snapshot,
the readout includes the date and offset. Activity and Bluetooth then show
ages at the ends of the axis. A time zone change updates a selected mesh
check even when every status is unchanged. The hosted check covers all
three histories at Pacific midnight. Panel tests cover the repeated hour
in New York and a switch to UTC. See [Grafana time settings](https://grafana.com/docs/grafana/latest/visualizations/dashboards/build-dashboards/modify-dashboard-settings/)
and [Highcharts axis labels](https://www.highcharts.com/docs/chart-concepts/axes#axis-labels-tickmarks-and-gridlines).

The local Wi-Fi setup link requires a single disabled Home Assistant cache
path. An empty list, a missing adapter or a disabled relay cannot trigger it.
When both local monitors are off, Overview offers one link to the
[integration settings](https://www.home-assistant.io/common-tasks/general/integrations/).
Relay readings remain visible even if local monitoring is off.

When Home Assistant reports no Bluetooth scanners, Overview and Radio
sources link to [Adapters](https://www.home-assistant.io/connectivity/bluetooth/)
in the [Home Assistant frontend](https://github.com/home-assistant/frontend/blob/20261125.7/src/panels/config/integrations/integration-panels/bluetooth/bluetooth-config-dashboard.ts).
If Bluetooth needs setup, the link opens Devices & services. If nearby
monitoring is disabled, it opens Spectrum Observatory settings. These
links change no settings and are inactive in the offline exercises.

The Overview count opens **Bluetooth nearby**. Each address counts once
across scanners. [Home Assistant documents why a device can change
addresses](https://www.home-assistant.io/integrations/private_ble_device/).
The [Core exercise](../tests/ha_smoke.py) repeats a report and sends the
same name and payload under a second address. It checks the sensor, the
sidebar count and the absence of both addresses in the response.

For 17 to 128 unique registrations, [scanner groups](bluetooth-scanner-paths.md#scanner-groups)
rotate through up to 16 detailed reports per scheduled check. The Core
exercise checks coverage of 17 synthetic registrations over two checks.
One unreadable source in a list of 18 still allows all 17 remaining
scanners to appear. The exercise simulates the missing registration,
checks both groups and restores the complete Home Assistant list.
The panel distinguishes available details from the group on screen.
It also verifies that a 0 dBm [device TX reading](bluetooth-scanner-paths.md#cached-advertiser-tx-power)
reaches its scanner row exactly once across both groups. The 320-pixel
reset exercise checks that the heading and chart fit together when the TX
shortcut appears. The timing notice explains the reset once, and the count
and signal labels identify the shorter window.

The Bluetooth summary separates the number scanning at the last check
from the number that support connections. Each count requires complete
data for that field. [Free connection slots](bluetooth-scanner-paths.md#bluetooth-connection-slots)
come from a separate optional reading on each connectable scanner.
The summary counts scanners with room only when all of them report
capacity. With a complete scanner list, missing activity or connection
flags leave shortcuts to the individual readings that are available.
The phone test opens a paused USB scanner by keyboard while only a
remote scanner reports free slots. The panel test checks filter recovery,
loss of access and the difference between a connection pause and a missing
activity flag. At 320 CSS pixels the **Scanners reporting** section puts
each count beside its action. The accessible name spells out how many
scanners supplied the reading.

At `867bd21`, searching for `free slots` matched the field label even
when the count was zero. [Home Assistant’s adapter page](https://github.com/home-assistant/frontend/blob/fdda759a62a4231de9ece48ba06c7b2d26546ecc/src/panels/config/integrations/integration-panels/bluetooth/bluetooth-adapter-info-page.ts#L309-L316)
uses allocated and free slots per adapter. The [Bluetooth dashboard](https://github.com/home-assistant/frontend/blob/fdda759a62a4231de9ece48ba06c7b2d26546ecc/src/panels/config/integrations/integration-panels/bluetooth/bluetooth-config-dashboard.ts#L160-L167)
also sums allocations. For [report filters](receiver-paths.md#find-a-report),
compare free slots on one scanner at a time. [Proxy capacity](https://esphome.io/components/bluetooth_proxy/)
and scanning mode are independent. Keep the [source filter](https://www.home-assistant.io/docs/organizing/tables)
when choosing a shortcut. Panel tests cover missing flags, bad counts,
rotating groups and a comparison held while a slot fills. The browser
exercise at 320 and 1360 CSS pixels checks [focus recovery](https://www.w3.org/WAI/ARIA/apg/practices/keyboard-interface/)
when **Free slots** disappears from **Tips**.

In the `4c35129` phone capture the first scanner name fell below the
1080-pixel view with **Tips** open. The desktop capture left the right
half empty. Use the [panel width](https://developer.mozilla.org/en-US/docs/Web/CSS/CSS_containment/Container_queries)
to place the two sets of shortcuts side by side when they fit. Keep
the same [keyboard order](https://www.w3.org/WAI/WCAG22/Understanding/focus-order.html)
when they stack. The browser check measures the start of the first
report as well as button size, alignment and overflow. The desktop
fixture also opens **Tips** at 14 panel widths with 100% and 125% text.

For rotating groups, **Reporting in this group** counts only the named
scanners on screen. The phone test opens a proxy with two free slots
in the second group using Enter. Panel tests check an incomplete list,
a missing activity flag, malformed groups, filter recovery and a group
change that leaves the count unchanged. No group can supply the
installation-wide scanning status.

[Reports chosen](bluetooth-scanner-paths.md#selected-reports-per-scanner)
uses the existing Home Assistant cache pass. Compare both counts in
one [table row](https://service-manual.ons.gov.uk/data-visualisation/guidance/tables)
when available. Keep the older yes/no question for incomplete or legacy
snapshots. The manager fixture checks one address heard by two scanners.
The phone fixture compares 14 with zero. [Device examples](https://espresense.com/devices/)
show why addresses cannot establish a device total.

At `00c0154` an older measurement disappeared from the scanner details
when the latest report lacked RSSI. The [Home Assistant advertisement monitor](https://github.com/home-assistant/frontend/blob/fdda759a62a4231de9ece48ba06c7b2d26546ecc/src/panels/config/integrations/integration-panels/bluetooth/bluetooth-advertisement-monitor.ts#L179-L195)
shows RSSI per record. Keep the panel anonymous by counting selected
reports **With signal strength** per scanner and reserving **Received
signal** for the latest timestamp. [Cache tests](../tests/test_observations.py) compare
the two counts with a direct filter at 320 times across 2,048 records
and 16 scanners. The [Core fixture](../tests/ha_smoke.py) checks three
views from one cache read. The [phone check](../tests/sidebar_browser.py)
follows the shortcut from a partial signal count to the affected scanner.

At `5986714` the count could show that a signal was available without
showing its value or age. [Home Assistant’s Bluetooth cache](https://contributors.home-assistant.io/core/integrations/bluetooth/)
holds [selected records by address](https://github.com/Bluetooth-Devices/habluetooth/blob/v7.2.1/src/habluetooth/manager.py#L1716-L1726).
Like [Grafana’s last and last non-null readings](https://grafana.com/docs/grafana/latest/panels-visualizations/query-transform-data/calculation-types/),
the latest report and the latest usable reading answer different questions.
[Earlier signal](bluetooth-scanner-paths.md#signal-at-the-newest-selected-time)
shows the second with its own age. The adapter can be the same even when
the advertiser differs. Keep the value out of current signal searches.
Check the one-minute boundary, tied timestamps, a returning proxy and
the frozen comparison. For UX-1, ask which report supplied the dBm value
and whether the two reports identify the same device.
The [first phone run](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52171927918/job/161328817284)
stopped at the comparison because the test declared `table` twice.
Bluetooth checks now use the panel helper. Only Wi-Fi link checks add the
Wi-Fi table and selector. The [next run](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52172887676/job/161331920962)
exposed two asynchronous Wi-Fi checks that bypassed the panel helper.
Held and replaced links now use the same helper as synchronous checks.

In the 320px capture at `4855295`, the total dropped below its label
on the left while the number with a reading stayed on the right.
Keep the [description list](https://design-system.service.gov.uk/components/summary-list/)
and let long labels wrap beside a [right-aligned number](https://designsystem.digital.gov/components/table/).
Check both values in `scanner-signal-coverage-phone.png` and with 2,048
reports across 14 embedded widths at 100% and 125% text size.

For [scan modes](bluetooth-scanner-paths.md#requested-and-current-scanning-modes),
pair the reported mode with activity from the same check. Count only
running scanners with a known mode. Keep paused scanners and unknown
modes separate. [Auto can switch](https://www.home-assistant.io/connectivity/bluetooth/#scanning-modes)
and [connection support is independent](https://developers.esphome.io/architecture/components/bluetooth/).
Use the existing report filter and [visible control names](https://www.w3.org/WAI/WCAG22/Understanding/label-in-name.html).
The panel tests cover mode changes, unavailable activity, incomplete
groups, filters and loss of access. The phone test follows Passive to
a USB adapter with Tab and Enter. At 320 CSS pixels it also checks
that each reading shares the first line of its label and all four
[values align](https://service-manual.ons.gov.uk/data-visualisation/guidance/tables).
Keep [status filters](https://www.home-assistant.io/docs/organizing/tables/#filtering-entities-by-status)
separate from settings. Searching for `active scan` requires matching
activity and mode on the same scanner. The phone test types `active`,
then ` scan`, and checks the [result count](https://www.w3.org/WAI/WCAG22/Understanding/status-messages.html)
changes from three to two without losing focus. Panel tests cover missing
flags, paused adapters, a mode change during review and exact scanner
numbers. In UX-1 ask which scanner was only listening and whether opening
its report changed the mode.

[Scanner review](bluetooth-scanner-paths.md#read-a-group-before-it-changes)
provides a [pause for changing content](https://www.w3.org/WAI/WCAG22/Understanding/pause-stop-hide)
without stopping collection. Only the matching scanner details from one
group remain on screen. The panel test checks filter retention, access
loss, page visibility and continued polling. The 320-pixel keyboard test
opens the second group, rotates to the first in the background and checks
that Escape restores live reports and focus.

Review also works with a single scanner or a small list. Two matching
scanners use a comparison table with [row and column headers](https://www.w3.org/WAI/tutorials/tables/two-headers/).
It shows selected readings from each scanner independently. The 320-pixel
test pairs a UART adapter with a USB adapter and distinguishes a missing
reading from zero free slots and 0 dBm. Panel tests cover duplicate aliases,
an incomplete list and filtering back to one report. The rotating phone
check also verifies that the entire comparison fits with enlarged text
and reports focus, content and viewport failures separately. The local
adapter comparison checks word boundaries inside every phone table cell.
For three to 16 matches the review offers two [labeled menus](https://www.w3.org/WAI/tutorials/forms/labels/)
in a [shared fieldset](https://www.w3.org/WAI/tutorials/forms/grouping/).
Panel tests cover filtered choices, duplicate prevention, rotation and
access changes. Hosted Chrome selects a different pair by keyboard on
the phone layout and checks that Escape restores focus and clears the menus.
Keep activity and available capacity visible in [expandable summaries](https://design-system.service.gov.uk/components/details/).
For mixed lists, **Free slots first** moves only confirmed openings up.
Keep the original order within both sets. The [keyboard order](https://www.w3.org/WAI/WCAG22/Understanding/focus-order.html)
and both comparison menus follow the list. Never change which scanner
Home Assistant uses. The [panel tests](../tests/panel.test.mjs) cover
16 scanners, partial details, open rows, held pairs and access loss.
The [phone exercise](../tests/sidebar_browser.py) uses Space, Tab, Enter
and Escape at 320 CSS pixels. [Wrap whole readings](https://www.w3.org/WAI/WCAG22/Techniques/css/C31.html)
when the line is too short. The phone check verifies that all eight
activity and capacity labels in the fixture stay intact, including
the last digit of the slot count. In UX-1 ask which scanner had room at the
last check and which one didn’t supply a count.

A complete scanner list remains reviewable if the cache check stops early
or a report lacks a source. The panel shows **Unknown** for unconfirmed
matches and withholds selection totals. Python tests check that both cases
retain connection counts. The phone fixture compares a UART adapter and
a remote scanner with no free slots.

The scanner review uses a [status message](https://www.w3.org/WAI/WCAG22/Understanding/status-messages.html)
when the live list changes. Compare the count for complete registrations
and the known adapter types for reviewed numbers. Only a complete list
shown all at once can establish that a reviewed number is missing. A
rotation alone says nothing about a scanner leaving. Use the existing
[Home Assistant diagnostics](https://contributors.home-assistant.io/core/integrations/bluetooth/)
and keep no scanner objects. See the [source records](evidence/scanner-review/receipts.json).
The phone exercise removes a remote scanner while its menu has focus,
checks the held comparison and exits to the remaining two scanners. Panel
tests cover a returning number, incomplete lists and loss of all scanners.

At `0c2355c` the review closed when the live list crossed 16 scanners.
The [Home Assistant monitor](https://github.com/home-assistant/frontend/blob/fdda759a62a4231de9ece48ba06c7b2d26546ecc/src/panels/config/integrations/integration-panels/bluetooth/bluetooth-advertisement-monitor.ts#L76-L82)
subscribes to advertisements and scanner details separately. As in
[Grafana’s log review](https://grafana.com/docs/grafana/latest/visualizations/explore/logs-integration/),
let people finish reading a snapshot. Keep polling and preserve
[keyboard focus](https://www.w3.org/WAI/ARIA/apg/practices/keyboard-interface/)
on the selected pair. Panel tests reproduce both directions and a filtered
review across incomplete lists. The phone exercise checks the first
confirmed change from 18 to 16 and uses Escape to reach the new list.

An optional [list revision](https://kubernetes.io/docs/reference/using-api/api-concepts/#resource-versions)
lets the panel recognize replacements when both the count and displayed
adapter types stay the same. Treat the [version label](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/ETag)
as an equality check. This is a snapshot field, with no change to HTTP
requests. The [cache tests](../tests/test_observations.py) replace the
last of 128 scanners while viewing the first group. The [Core fixture](../tests/ha_smoke.py)
swaps two remote registrations, checks continuity across a partial list
and verifies the change on removal. Older responses still support count,
number and adapter type comparisons.

The isolated Core test `check_bluetooth_paths` simulates an adapter
going offline during a poll. It checks that Wi-Fi still updates, that
a failed scanner list leaves the advertiser count available and that
the sensor recovers after a failed cache read. Unit tests cover
interrupted streams, individual properties and task cancellation.

The Bluetooth chart draws a single line when every measured check has
the same median and strongest signal. A gap stays empty. The selected
check keeps its timestamp as the chart switches between one and two lines.
Distinct series keep their [solid and dashed keys](https://www.w3.org/WAI/WCAG22/Techniques/general/G111).
The readout follows [ONS chart text guidance](https://service-manual.ons.gov.uk/data-visualisation/guidance/chart-text)
and gives a shared value once.

[Bluetooth nearby](bluetooth-scanner-paths.md) shows how many addresses
supplied usable signal readings. Core tests retain the address sensor
when RSSI disappears. Tests cover every LE RSSI byte. With `0x7F`, the
Core fixture keeps the address count and advertiser TX power, drops the
previous scanner signal and leaves a gap in the chart.
The dense expiry test checks both totals, the
median and the strongest signal at 640 points. Hosted Chrome checks
partial coverage at phone and desktop widths. The 320-pixel phone check
also keeps the TX shortcut when the scanner reports no signal strength.
One message explains the missing reading. Older chart points keep their
own timestamps.

The Bluetooth chart separates readings when different scanners supply
the new signals. The Core test replaces a registered proxy while two
addresses remain visible. The signal tests cover alias reuse, reordered
scanners and gaps. The panel test checks both lines and the slider's
spoken description. With no scanner list, a Core fixture checks four
cache reads, one handoff and no invented scanner rows. The signal tests
also exercise partial lists, optional source failures and the 16-entry
limit for unverified sources. With a complete list, the chart compares
all contributing scanners up to 128, including those outside the displayed
group. The Core exercise changes one of 17 contributors while keeping the
count constant, then keeps the set unchanged across a group rotation.
The phone exercise checks the contributor count at the selected change
and unmatched reports one interval earlier. With a complete scanner list,
a point with unmatched signals carries `unmatched_reports` in place of
`contributing_scanners`. The Core fixture removes a proxy between cache
and roster reads. Two of three readings lose their match and all three
still contribute to the signal statistics.

At `a962807` the panel could show a positive last-minute count and zero
matches for every scanner without explaining the difference. Core exposes
[discoveries and current scanners separately](https://github.com/home-assistant/core/blob/2026.12.3/homeassistant/components/bluetooth/api.py#L79-L99).
[A discovery can outlive a registration](https://github.com/Bluetooth-Devices/habluetooth/blob/v7.2.1/src/habluetooth/manager.py#L1352-L1357).
Use the [whole-minute mismatch count](bluetooth-scanner-paths.md#selected-reports-per-scanner)
from the same read. Check all registrations, including other groups.
The [Core exercise](../tests/ha_smoke.py) distinguishes earlier reports
from the two new signals. The [expiry test](../tests/test_ble_signal_history.py)
checks 640 instants over 2,048 reports and preserves the advertiser sensor
deadline. In `bluetooth-unmatched-minute-phone.png`, follow the address count
from Overview to see how many reports lack a match. Ask a new user
whether that number can tell them how many scanners disconnected.
Keep `bluetooth-unmatched-phone.png` for the chart interval. At `e3bc568`
the two captures shared a filename. [Local checks](../tests/test_sidebar_capture.py)
now catch repeated literal names before the hosted run. Exclusive writes
still protect images with generated names.

Both lines show unmatched intervals as isolated diamonds with
[explanatory text](https://www.w3.org/WAI/WCAG22/Understanding/use-of-color.html).
**Previous change** remains reserved for changes reported by the backend.
Tests cover adjacent unmatched readings, recovery, keyboard selection and legacy data.
No extra scan or connection is needed.

**Comparing activity at different scales.** The Home Assistant
[history chart](https://github.com/home-assistant/frontend/blob/fdda759a62a4231de9ece48ba06c7b2d26546ecc/src/components/chart/state-history-chart-line.ts#L396-L408)
keeps series names and values together. [Grafana](https://grafana.com/docs/grafana/latest/visualizations/panels-visualizations/configure-legend/)
can isolate a series from its legend. **Nearby activity** uses a visible
[radio group](https://www.w3.org/WAI/ARIA/apg/patterns/radio/) with
**Both**, **Wi-Fi** and **Bluetooth**. It appears when the window has
multiple checks and a reading from each source. Choose a line to rescale
the counts without moving the selected time. The choice stays in the
panel and resets if either history disappears. No extra data is fetched.

The caption uses the [displayed time range](https://grafana.com/docs/grafana/latest/visualizations/dashboards/use-dashboards/#common-time-range-controls)
from the first and last check, rounded to the nearest second. It counts
missing values on visible lines. A zero or a change of source alone does
not add to that count. Signal coverage is counted separately only where
a Bluetooth total exists. For channel details, Overview and Sources now
offer signal guidance based on the rows shown, including count-only results.

**Finding missing counts.** A Bluetooth-only history used to include
an empty Wi-Fi legend and a spoken “no reading” for Wi-Fi. Each source
now needs at least one value in the window, including zero. Leave
[breaks in the line](https://service-manual.ons.gov.uk/data-visualisation/chart-types/line-chart#missing-data)
at missing checks. **Show gap** selects the start of the next gap and
wraps to the first. **Next gap** appears within a gap if others exist.
Keep the gap number with the [spoken time](https://www.w3.org/WAI/ARIA/apg/patterns/slider/examples/slider-seek/).
When the set of missing counts changes, start a new gap so both
conditions are reachable. Changing lines recalculates the gaps locally.

The keyboard exercise in `check_activity_cursor` uses 115 checks. At
index 44 the first of five missing Wi-Fi counts coincides with 10
Bluetooth addresses. Check `activity-gap-phone.png` for alignment,
then select index 46 and use **Gap start** to return to 44. The panel
tests also cover overlapping gaps, a missing Bluetooth total, source
changes, rolling history and losing access. Ask a new user to find the
Bluetooth count at the start of that gap and return to the newest check.

**Two times on Overview.** In the phone exercise, the selected check
has no Wi-Fi count but the latest report lists 11 results on channel 6.
The [panel time controls in Grafana](https://grafana.com/whats-new/2025-10-29-consolidated-panel-time-settings-and-time-comparison/)
are an example of a chart using a different time from its dashboard.
Here, the slider controls only Nearby activity. While inspecting a past
check, the previews and Sources show when Home Assistant assembled the
snapshot. The slider also describes which readings it controls.
Compare `activity-gap-phone.png` and `activity-coverage-desktop.png`.
Ask a participant which update includes the 11 results and whether
they can infer the count at the earlier check. Check the
[clock tests](observation-continuity.md#activity-check-times) before
changing how selected times survive updates.

The [panel tests](../tests/panel.test.mjs) compare a Wi-Fi peak of 401
with Bluetooth counts from 0 to 3. **Last reading** uses the most recent
check with a value on a visible line, including zero. The [browser checks](../tests/sidebar_browser.py)
switch lines at a Wi-Fi gap with touch, mouse and arrow keys. See
`activity-line-phone.png` at 320 CSS pixels and 125% text. In UX-1,
ask a participant to find the Bluetooth count during a Wi-Fi gap and
return to both lines. Check whether they notice the change of scale.

**Bluetooth** can also compare the address total with the number that
had [signal readings in the same minute](bluetooth-scanner-paths.md#address-counts-in-nearby-activity).
The second line appears if the counts differ at any check. It uses a
[distinct line pattern](https://www.w3.org/WAI/WCAG22/Techniques/general/G111)
and [leaves gaps](https://service-manual.ons.gov.uk/data-visualisation/chart-types/line-chart)
when the count is missing. In UX-1, ask how many of the ten addresses
had signal readings at the selected check in `activity-coverage-phone.png`.
The [browser fixture](../tests/sidebar_preview.html) gives seven and omits
the preceding signal count. At the first check the signal count is zero.
Check that the participant can tell the difference.

On narrow panels, changing a count from two digits to one used to shift
the line key and label. Keep the keys at the start of each row. Align
the digits at the other end, as in Home Assistant's
[logbook](https://github.com/home-assistant/frontend/blob/fdda759a62a4231de9ece48ba06c7b2d26546ecc/src/panels/logbook/ha-logbook-chain.ts#L475-L489).
The browser checks measure each key and the rendered text at 320 CSS
pixels and 125% text, including zero and a missing reading. They check
that neither moves the slider as the reader steps through those times.

The [Core checks](../tests/ha_smoke.py) exercise partial readings, resume
and all four views without another discovery read. The [passive fixture](../benchmarks/snapshot_fixtures.py)
has 120 checks with one address and one signal reading each. Removing
only `ble_signals` from its summary reduces compact JSON from 15,676
to 13,756 bytes. Both encoded to 1,227 bytes locally using the same zlib
level 6 as the [snapshot tests](../tests/test_snapshot_views.py). Live message sizes
depend on the counts, other fields and WebSocket compression.

On **Nearby activity** and the Bluetooth signal chart, tap or click a time
to inspect the nearest recorded check. Arrow keys move one check at a time.
**Previous change** and **Next change** select the first reading after
Wi-Fi sources or Bluetooth scanner coverage changed. Press Left to compare
the reading just before it. Only adjacent readings on visible lines count.
Check that the buttons stop at either end and disappear together when no
changes remain. When the only change is at the newest check, a single
button switches between **Before change** and **Show latest** on all
three charts. Check that the **Wi-Fi sources changed** label and the
number of excluded interfaces follow the selected time. The
[focus outline](https://developer.mozilla.org/en-US/docs/Web/CSS/Reference/Properties/outline-offset)
has space above the Bluetooth readout. **Show latest** resumes live updates.
Choosing a gap leaves missing values
blank or marked unavailable. The [browser checks](../tests/sidebar_browser.py)
exercise touch at 320 CSS pixels and mouse input at 1360 CSS pixels, then
continue with the keyboard. The focus outline must fit after selecting a
check in activity, Bluetooth and mesh histories. In a 320 × 260 workspace,
tap a Bluetooth signal while its slider extends below the screen. Check
the time and dBm value in `bluetooth-short.png`. A refresh should keep
the selected time without scrolling unless the focused control retires.
The chart converts screen coordinates with an
[SVG point](https://developer.mozilla.org/en-US/docs/Web/API/SVGSVGElement/createSVGPoint)
and the inverse screen transform. Using a completed click keeps the chart usable
[without dragging](https://www.w3.org/WAI/WCAG22/Understanding/dragging-movements.html)
and allows [pointer cancellation](https://www.w3.org/WAI/WCAG22/Understanding/pointer-cancellation.html).

The **Receiver reports** section explains Wi-Fi and mesh below the filter
only when the corresponding rows are visible.
**View mesh history** opens the time slider from Overview when history is available.
**Mesh history** keeps one mark per check, as in a
[status history](https://grafana.com/docs/grafana/latest/visualizations/panels-visualizations/visualizations/status-history/).
Verify that a loaded integration has a hollow mark and its own legend
entry so it can be distinguished from a report
[without relying on color](https://www.w3.org/WAI/WCAG22/Understanding/use-of-color.html).
Select a position on
[any row](https://www.w3.org/WAI/WCAG22/Understanding/target-size-minimum)
to move all rows together. The [slider](https://www.w3.org/WAI/ARIA/apg/patterns/slider/)
then takes focus for adjustments with the arrow keys. Both change buttons
visit a check once even if several rows changed together. While either
Sources chart shows an earlier check, verify the timestamp beside
**Receiver reports** still follows the latest snapshot. **Show latest**
and the end of the slider both resume live updates. The keyboard checks
at 320 and 1360 CSS pixels cover navigation, focus and the time readout.
The clock and check count can move to separate lines. The enlarged
phone fixture checks that the AM marker stays with its time. Crossing
midnight adds the date and offset even when the reports are unchanged.
See the
[mesh chart guide](mesh-diagnostics.md#reading-the-availability-chart),
[Grafana state timeline](https://grafana.com/docs/grafana/latest/visualizations/panels-visualizations/visualizations/state-timeline/)
and [W3C seek slider](https://www.w3.org/WAI/ARIA/apg/patterns/slider/examples/slider-seek/).
The Bluetooth chart labels the latest check and historical selections.
**Last reading** visits the most recent valid signal when the latest check
is empty. **Show latest** resumes live updates without filling the gap.
The [slider guidance](https://www.w3.org/WAI/ARIA/apg/patterns/slider/)
and [ONS line chart guidance](https://service-manual.ons.gov.uk/data-visualisation/chart-types/line-chart)
inform the keyboard and missing-data checks.
Wi-Fi busy time and noise link directly to their contributing adapters.
A single Wi-Fi source needs only a name. Keep the **Source** menu if the
selected radio disappears so the user can choose the remaining radio.
**Compare by band** keeps one zero-based count scale for Overview and
Sources, including when a filter hides the largest row. Bar length
shows the number of frequencies the driver lists. A [striped segment](https://www.w3.org/WAI/WCAG21/Techniques/general/G111)
marks disabled frequencies. The remaining axis stays blank. Radar and
transmission restrictions can overlap, so they stay outside the
[stacked bars](https://service-manual.ons.gov.uk/data-visualisation/chart-types/stacked-bar-charts).

**Browse Wi-Fi bands.** The first-use capture at `3e4508e` described
two adapters as one. Count distinct [Linux wireless devices](https://docs.kernel.org/driver-api/80211/cfg80211.html)
across the same inventory used by Sources. Keep the three-row
preview and [page controls](https://design-system.service.gov.uk/components/pagination/)
for longer lists. Like [WiFi Explorer’s band filter](https://www.intuitibits.com/2018/04/08/filtering-results-wifi-explorer/),
the band shortcut narrows the results. Use the existing comparison and
keep the common scale across pages. [Panel tests](../tests/panel.test.mjs)
check all 128 rows, reordered shortcuts, removed adapters and viewer
changes. The [phone exercise](../tests/sidebar_browser.py) opens both
5 GHz rows from the second page by keyboard at 320 CSS pixels.
At `27247a2` the adapter number wrapped onto a line of its own in Radio
sources. Narrow panels now put each bar below its label and count. The
390-pixel exercise [measures the text](https://developer.mozilla.org/en-US/docs/Web/API/Range/getClientRects)
and checks that each bar spans the row. Keep the [legend](https://service-manual.ons.gov.uk/data-visualisation/guidance/chart-text)
specific to the visible rows. In the seven-row test, only page two has
stripes, and all three pages use the same 24-frequency scale.
[First-use observation](evidence/ux-1/README.md) remains open.

The [Wi-Fi limits](observation-continuity.md#wi-fi-transmit-limits) show
which frequency has the lowest and highest limit, or how many share it.
Core checks a 60 GHz pair whose higher frequency has the lower limit.
The phone exercise covers a fractional MHz center and a tie.
**Power limits by frequency** shows the intermediate values and gaps.
The Core exercise checks the frequency order in the snapshot. The phone
exercise opens both the 6 GHz power table and the 5 GHz radar table with
a keyboard. It checks focus, row and column headers, each value and the
available width. It also checks that words and numbers stay intact at
320 pixels. The panel builds each table only when someone opens it.

Each radio’s [summary list](https://design-system.service.gov.uk/components/summary-list/)
pairs restrictions with counts and power limits with the number of frequencies
covered. This keeps details together on [small screens](https://www.w3.org/WAI/tutorials/tables/tips/).
If several bands are available, selecting a radio’s band on Overview
opens the matching comparison. Keyboard focus follows the same radio and
frequency when a refresh reorders the list. The chart comes before the antenna table so the Overview shortcut reveals the first
reading alongside the focused heading. The UI
distinguishes individual unmapped centers even if driver band IDs match.
See the [ONS scale guidance](https://service-manual.ons.gov.uk/data-visualisation/guidance/axes-and-gridlines#consistent-axis-scales)
and [Linux channel flags](https://docs.kernel.org/driver-api/80211/cfg80211.html).
Check the DOM tests and the hosted activity cursor exercise at both widths.
Spectrum compares the selected mean with the baseline for that bin.
The hosted keyboard exercise returns to the peak frequency while keeping
the historical report pinned. No comparison is applied to an older report.
The receiver warning opens the exact missing or overdue ID from any tab.
Spectrum keeps shortcuts for other affected receivers only.
The hosted keyboard check opens **Studio** while **studio** is reporting,
then switches to an overdue receiver without leaving **Spectrum**.
The [status message](https://www.w3.org/WAI/WCAG22/Understanding/status-messages.html)
names unavailable IDs separately from the action buttons.
The receiver view distinguishes first setup, waiting for a first report,
interrupted readings and loss of administrator access.
Events stacks the fields for each reading on small screens. Like
[Home Assistant Activity](https://www.home-assistant.io/integrations/logbook/),
it lets people narrow a list to one source. **Receiver** filters the
retained events by exact ID. **Show all** restores the list. Switching
receivers closes an excluded review, revokes its download and retires any
pending reply. The [page controls](https://carbondesignsystem.com/components/data-table/usage/)
show four events at a time. Filtering and paging use the current snapshot.
Check the full 24-event history in `event-pages-phone.png` and
`event-pages-desktop.png`. A keyboard user can page from either end of
the list, then close a review and return to the same event after an arrival.
The [panel tests](../tests/panel/events.mjs) check that **File prepared**
follows the available download through a timeout and a later successful
refresh. Review `review-refresh-phone.png` for the event and file times.
When both page controls fit on screen, changing pages keeps the scroll
position. Compare the band and duration in **Related reports** with the
saved review. Include a 1 Hz channel and a 1.04 s window. See the
[selection tests](../tests/test_radio_context.py) for an earlier report
with a shorter matching window and ties resolved by the earliest end.
The [browser test](../tests/sidebar_browser.py) checks keyboard selection
between two 32-character IDs at 320 px with enlarged text. See
`event-filter-phone.png` and the [review guide](incident-review.md).
In UX-1, show a new user events from two similarly named receivers. Ask
them to review the older event, then show all events without replacing
the file.

**Close review** revokes the local download link and returns to the same
event after a refresh.
It appears beside **Save JSON** and below the review. While a request is
pending, the selected row says **Opening review**. A failed request leaves
the [message](https://www.w3.org/WAI/WCAG22/Understanding/status-messages.html)
beside that event. A late reply cannot take focus back from another control.
The 320 px fixture at 125% text checks a failed request, Enter to retry,
Shift+Tab from the download and Enter to close. See
[review references](evidence/event-actions/receipts.json).

An open review places the saved trace beside the radio reports once the
[review itself](https://developer.mozilla.org/en-US/docs/Web/CSS/Guides/Containment/Container_size_and_style_queries)
has 56 rem available. Narrower reviews keep the chart first in the same
[reading order](https://www.w3.org/WAI/WCAG22/Understanding/meaningful-sequence.html).
An event without a valid saved trace still shows its reports at full width.
The browser checks the open review at 14 panel widths and two type scales
in addition to the five main views. Each of the 28 extra cases checks
that the selected frequency retains focus and UTC timestamps stay open.

The panel follows the [Home Assistant profile](https://www.home-assistant.io/docs/configuration/user-configuration/)
for local or server time and 12/24-hour display. As in the
[frontend time zone resolver](https://github.com/home-assistant/frontend/blob/d9abfed1477585610483fc77f96560705a6c6747/src/common/datetime/resolve-time-zone.ts#L25-L28),
the server zone is the fallback when the device reports only an offset.
The panel follows the [profile’s date order](https://github.com/home-assistant/frontend/blob/fdda759a62a4231de9ece48ba06c7b2d26546ecc/src/common/datetime/format_date.ts#L60-L114).
Where the frontend supplies a [custom date pattern](https://github.com/home-assistant/frontend/blob/d9abfed1477585610483fc77f96560705a6c6747/src/common/datetime/format_date.ts#L58-L137),
it accepts one year, month and day with optional spaces, dots, slashes or
hyphens. Invalid patterns and patterns longer than 64 characters fall back
to the language’s date format. An unsupported server zone falls back to UTC.
Event timestamps show
the offset at the time of each reading so a repeated hour stays distinct.
Expand **Timestamps in UTC** to compare milliseconds with logs. Changing
the clock leaves the saved file, selected frequency and snapshot age intact.

Measurements follow the [Home Assistant number format](https://github.com/home-assistant/frontend/blob/fdda759a62a4231de9ece48ba06c7b2d26546ecc/src/common/number/format_number.ts#L21-L38)
for decimal and grouping separators. For example, the same frequency can
appear as **2,436.5 MHz** or **2.436,5 MHz**. Changing the profile updates
the saved chart and its readout without changing the selected bin, the
Wi-Fi band filter or the JSON download. Radio IDs and chart coordinates
retain their original values.

An empty Events list explains whether readings are missing, the receiver
is learning a baseline or monitoring is active. With external reports off,
**View radio sources** opens the existing summary without requesting new
measurements. Otherwise **Open spectrum** requests receiver details
on demand. A missing event list is shown
as unavailable. See the [PatternFly empty state guidelines](https://www.patternfly.org/components/empty-state/design-guidelines/).

**Review event** keeps the event frequency fixed while you select another
point by touch, mouse or keyboard. The distance from the event is in frequency
units, while the power difference uses the saved baseline at the selected point.
This follows the [reference marker convention](https://helpfiles.keysight.com/csg/89600B/Webhelp/Subsystems/gui/content/markers_position_markertype.htm).
**Back to event frequency** resets the cursor. Escape inside the review closes
it and returns focus to the originating row, following the [WAI disclosure example](https://www.w3.org/WAI/ARIA/apg/patterns/disclosure/examples/disclosure-navigation/).
The phone capture also checks that the time controls fit on the first screen.
When external reports are off, Surveys names the switch for administrators
and clears setup instructions if the viewer loses admin access. Losing a selected receiver keeps
the selection until the user chooses another survey.

**Development status, 18 December 2026.** The [initial dashboard run](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/50244596565)
and [coverage redesign](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/50246977144)
exercise synthetic reports. The overview now routes individual measurements
to their source. Where there is no activity history or sensor preview,
the dashboard shows up to three usable cached diagnostic reports and links
to the first matching source. Multiple transports from one server count
as reports, not separate caches. The [Z-Wave cache check](evidence/zwave-cache/README.md)
exercises all 256 signed RSSI codes and separates estimates, driver updates
and controller link counters. [Integration status](evidence/mesh-setup/README.md)
distinguishes scheduled retries, failures and transitions across four
companions without opening a Thread network. [Cache limits](evidence/mesh-setup/README.md#when-a-cache-check-is-skipped)
now identify the affected provider or server from Overview, even when
another source has a current reading. [Server connections](evidence/mesh-setup/README.md#when-a-cache-is-unavailable)
distinguish missing Matter and Z-Wave JS server connections from generic
cache failures. [Wi-Fi cache coverage](evidence/ux-1/README.md#multiple-wi-fi-adapters)
links to affected interfaces while preserving the working observer's chart.
A single missing result list names the interface and includes the source
when names repeat. The report limit appears on a separate line.
When another adapter supplies whole-radio timing, Overview links directly
to it. A separate [shortcut](https://www.w3.org/WAI/WCAG22/Understanding/link-purpose-in-context.html)
names the frequency for one channel or opens **Airtime by channel** for several.
The [Linux survey API](https://docs.kernel.org/driver-api/80211/cfg80211.html#c.survey_info)
distinguishes per-channel measurements from whole-radio statistics.
Each chart keeps its own time interval.
[Observer recovery](evidence/ux-1/README.md#multiple-wi-fi-adapters) keeps a
missing selection separate from other interfaces during refresh.
If the selected interface is absent from a partial report, the
[status message](https://www.w3.org/WAI/WCAG22/Techniques/aria/ARIA22.html)
names it and the panel shows the source's coverage. Its readings resume
when the same source and interface name return. Those names do not prove
physical identity. Overview shortcuts keep their targets through reordering.
If a target disappears, focus leaves its shortcut before reassignment.
A disappearing Wi-Fi table moves keyboard focus to its status or heading.
The hosted browser checks recovery at 320 and 1360 CSS pixels. Expired
Wi-Fi sources remain visible beside healthy adapters. The inspector uses
the source status while waiting for an explicitly selected interface.
If another adapter has channel results, the [empty state](https://v10.carbondesignsystem.com/patterns/empty-states-pattern/)
offers a shortcut naming that adapter. Only choosing it changes the selection.
The shortcut keeps its destination when reports arrive in a different order.
When all adapters share a source, the menu names an available reading
such as noise or airtime. The selected adapter still reports missing
access point lists separately.

At `4d1f67d`, **Check missing results** showed all 36 interfaces for
three failures. Two stale hosts produced four menu entries, including a
healthy one and two rows from the same expired report. Both shortcuts now
reuse Overview’s affected rows for the **Source** menu while keeping other
measurements and channel shortcuts available. The [keyboard checks](evidence/ux-1/README.md#multiple-wi-fi-adapters)
cover selection and clearing the filter. The action follows
[Home Assistant’s filter wording](https://www.home-assistant.io/docs/organizing/tables/)
and [device filter](https://github.com/home-assistant/frontend/blob/fdda759a62a4231de9ece48ba06c7b2d26546ecc/src/components/ha-filter-devices.ts#L116).
The [Meraki access point list](https://documentation.meraki.com/Wireless/Operate_and_Maintain/User_Guides/Monitoring_and_Reporting/Access_Point_List_Page)
also supports inspecting a subset by status. Native
[option groups](https://www.w3.org/WAI/WCAG22/Techniques/html/H85.html)
keep repeated interface names under their hosts. A poll can clear the
filter without moving the user to a different failing interface.

The [first captures](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52142176459)
showed the **Clear filter** outline extending five pixels beyond the bar,
with the action on a separate line at 320 CSS pixels and 125% text.
The label now wraps beside the action when space permits. The hosted check
measures alignment, space for the [focus outline](https://www.w3.org/WAI/WCAG22/Understanding/focus-appearance.html)
and a [44-pixel target](https://www.w3.org/WAI/WCAG22/Understanding/target-size-enhanced.html)
at both test widths.

The [hosted layout check](verification.md)
records browser startup separately from fixture execution after an initial
session timeout. [External radio telemetry](evidence/external-radio/README.md)
now takes precedence over cached mesh diagnostics when no activity chart
or signal sensor takes priority. **Radio readings** keeps the sender’s label
and pairs each field with its heading on [narrow screens](https://designsystem.digital.gov/components/table/).
The [expandable guide](https://design-system.service.gov.uk/components/details/)
uses the same validated metrics as the table. It explains the reported
units and avoids treating [link quality](https://docs.silabs.com/zigbee/8.2.2/zigbee-fundamentals/04-zigbee-routing-concepts)
as a universal score. The hosted check opens it by keyboard at 320 CSS
pixels and 125% text. The Overview [disclosure](https://www.w3.org/WAI/ARIA/apg/patterns/disclosure/)
expands three current sources to at most eight. Each [button](https://www.w3.org/WAI/ARIA/apg/patterns/button/)
moves focus to the matching row by source and radio label. The panel
keeps focus through refreshes and directs it to the table if the source
changes labels. Duplicate source IDs are ambiguous and excluded. The
hosted keyboard check expands the list and opens the fourth current
report after a stale row. Main push verification prepares six
self-contained synthetic exercises and tests navigation in hosted Chrome.
[First actions](evidence/ux-1/README.md#checking-the-first-action) now lead
to the reported bands or failed entry where relevant. The hosted check
also exercises Tab and Enter in each file. [Multi-adapter navigation](evidence/ux-1/README.md#multiple-wi-fi-adapters)
keeps the Wi-Fi chart and its shortcut on the same reporting interface.
The interface comparison on Overview splits the total into saved Wi-Fi results
per interface. Two adapters can see the same access point. A single access
point can also [advertise several network names](https://documentation.meraki.com/Wireless/Design_and_Configure/Architecture_and_Best_Practices/Calculating_Cisco_Meraki_BSSID_MAC_Addresses).
Each row opens that interface's channels. If the channel counts disagree
with any host's total, only the reported total remains. The hosted keyboard
check opens the second radio at 320 CSS pixels and 125% text.

[Comparing Wi-Fi radios](observation-continuity.md#comparing-wi-fi-radios)
shows which center frequencies overlap across PHYs using exact kHz counts
and excludes disabled entries without another driver request.
[Noise-only reports](evidence/ux-1/README.md#operating-channel-noise) now
show the frequency and dBm value with a shortcut for each displayed radio.
The survey inspector now scopes the displayed measurements to the chosen
range and pairs striped gaps with text. See the [keyboard and visual checks](evidence/ux-1/README.md#survey-inspection).
An explicit survey source remains selected through expiry and removal.
[Recovery checks](evidence/ux-1/README.md#survey-source-recovery) exercise
a returning source, keyboard switching and viewer isolation.
**View** keeps the named survey receiver selected. **Follow latest** allows
the receiver to change. The shortcut uses the same measurement time and
case-sensitive ID ordering as `SweepFeed.detail`. The two recovery views
share [focus handling](https://www.w3.org/WAI/ARIA/apg/practices/keyboard-interface/)
when a report replaces a shortcut. Survey times include dates and
[UTC offsets](https://developer.mozilla.org/en-US/docs/Web/JavaScript/Reference/Global_Objects/Intl/DateTimeFormat/DateTimeFormat#timezonename)
when the visible measurements cross a local day or offset boundary, or
when the current check is on the other side of one. The cursor and
keyboard readout use the same clock as the selected range. On phones the
survey source, measurement period and age each start on a separate line.
**Full span** includes gaps. **Measured** counts only the covered bandwidth.
The phone check measures the separation between peak power and bin count
at 125% text size and keeps the peak frequency below the power reading.
[Live receiver recovery](evidence/ux-1/README.md#live-receiver-recovery)
keeps the selected trace separate from the overall rise indication. Overview
prioritizes the same power source as the automatic Core selection.
When readings stop, the [named action](https://design-system.service.gov.uk/components/button/)
opens one receiver. **Select automatically** lets the panel follow future rises.
If a refresh replaces the named action while it has focus, [keyboard focus](https://www.w3.org/WAI/WCAG22/Understanding/focus-order.html)
returns to the receiver picker. The next keypress cannot activate the replacement.
[Baseline learning](evidence/ux-1/README.md#baseline-learning) explains why
the selected receiver needs comparable reports before checking for rises.
Spectrum and Overview share a labelled progress bar. At narrow widths,
the [measurement summary](https://design-system.service.gov.uk/components/summary-list/)
places each value opposite its label. The phone fixture checks the right
edges, unbroken readings and the keyboard shortcut to the peak. See
[design sources](evidence/live-metrics/receipts.json).

The trace, waterfall, survey, event review, example and history plots now
[measure formatted labels](https://developer.mozilla.org/en-US/docs/Web/API/SVGTextContentElement/getComputedTextLength)
at the panel caption size. They [reduce tick density](https://service-manual.ons.gov.uk/data-visualisation/guidance/axes-and-gridlines)
before separating long endpoints onto two lines. The embedded panel checks
look for overlapping or clipped text. The 320 px fixture at 125% text
(`precision-phone.png`) checks both ends of a 191 Hz span near 60 GHz and
selects the final bin. DOM tests cover decimal commas, one-hertz steps,
a lone timestamp and preserving the selection as space changes.
At [200% text](https://www.w3.org/WAI/WCAG22/Understanding/resize-text.html)
the same phone test checks the scale, the report picker and **Show latest**
(`waterfall-large-text-phone.png`). Narrow plots [wrap the time labels](https://developer.mozilla.org/en-US/docs/Web/SVG/Reference/Element/tspan)
and keep at least half the chart width for the signal in both phone fixtures.
See the [chart references](evidence/chart-labels/receipts.json).

[Receiver coverage](evidence/ux-1/README.md#receiver-coverage) distinguishes
a possible rise from a sustained one. Each receiver shows its own learning
progress or the age of its last reading if overdue, even on a single-receiver
setup. The overview uses the summary alone.
Expected IDs remain selectable during startup, after a missed first report
and while input is paused. The watch alone supplies no frequency range.
[Receiver ID guidance](evidence/ux-1/README.md#receiver-id-guidance) covers
setup, options and a case-only difference after the startup grace period.
The phone check verifies the compact selector and single-receiver watch text.
[Watch removal and input revocation](evidence/ux-1/README.md#watch-removal-and-input-revocation)
use separate options. A malformed watch edit cannot veto disabling active input.
[Concurrent options](evidence/ux-1/README.md#concurrent-options) reject
older forms after another change, including while reload is pending.
The [live marker](evidence/ux-1/README.md#live-frequency-comparison)
compares two mean values on one receiver grid. It needs no new request
and leaves a pinned waterfall report in place. Selecting the marked
frequency returns the cursor and keyboard focus to that bin. When a
grid change clears a focused marker, focus returns to the slider. An
expired report directs focus to the receiver picker when available.
Phone checks cover the label and comparison at 125% and the stacked
action at 200% text size. The full-history DOM test checks all 6,144
displayed cells after combining adjacent fills.
The [waterfall inspector](evidence/ux-1/README.md#waterfall-inspector)
exposes earlier bin readings, grouped maxima and missing windows by keyboard.
**Show gap** pins the first report after a break at the chosen frequency.
**Next gap** cycles through retained breaks, newest first. The comparison
marks any intervening gaps. Only explicit sequence counts qualify.
Tap a color to pin the report and select the frequency that produced it.
While an older report is pinned, the inspector compares its mean with
the latest mean in that bin. A missing or mismatched reading clears the
comparison. **Show latest** follows new reports at that frequency. The picker and
selected reading share the survey clock rules across midnight and offset
changes. [Keyboard focus](https://www.w3.org/WAI/ARIA/apg/patterns/button/)
returns to the report picker when the shortcut becomes unavailable.
When bins tie, the lower frequency wins. A grouped column shows the maximum
separately only if it differs at the displayed precision. Smaller differences
are labeled as less than 0.1 dB. Selecting a frequency on the live
trace keeps that report pinned. **Follow latest** resumes live updates.
The [browser test](../tests/sidebar_browser.py) checks a two-bin column with
touch and mouse input. See [Keysight’s trace time markers](https://helpfiles.keysight.com/csg/89600B/Webhelp/Subsystems/gui/content/markers_position_tracetime.htm).
[Power references and bin widths](evidence/ux-1/README.md#power-references-and-bin-widths)
now distinguish narrow live spacing and mixed survey grids.
[Survey segment isolation](evidence/ux-1/README.md#overlapping-survey-segments)
preserves coincident readings through keyboard zoom and return.
Select a survey trace to inspect a measured frequency. The panel first
checks which bins cover the frequency, then chooses the closest power
level where segments overlap. Equal distances favor the current bin.
Selecting a striped gap names the unmeasured range and leaves the cursor
in place. **Show gap** outlines the first gap. **Next gap** moves through
additional gaps. **Clear gap** removes the outline. Returning to the frequency
slider and moving it also clears the highlight.

**Peak in view** selects the strongest visible bin and offers a return
to the exact reading, including its original segment. Both actions reuse
the drawn survey. [Survey peak checks](evidence/ux-1/README.md#survey-peak-and-return)
cover stale measurements, ties and the full bin limit. The DOM suite also
checks that summary polls leave the contents of cleared power and survey
charts untouched. A shared document cleanup hook also reduces retained
[test fixture memory](verification.md#panel-test-memory) on a shared desktop.
The [browser checks](../tests/sidebar_browser.py) cover unequal
bin widths, gaps and two different readings at 91.5 MHz. See
[Highcharts on matching overlapping points](https://api.highcharts.com/highcharts/series.line.findNearestPointBy)
and [ONS guidance on missing data](https://service-manual.ons.gov.uk/data-visualisation/chart-types/line-chart).
Keep UX-1 open for the
[first-use observation exercise](evidence/ux-1/README.md) with a new user.
Use the [hardware review](evidence/competitive-review/README.md) to scope
future acquisition work. RX-3 remains gated.

**Frontend and onboarding, after PATH-1.** In `config_flow.py`, translations
and the sidebar, start with what is already observable. Explain missing
coverage in one sentence and show a useful passive chart first. Advanced
receiver setup stays collapsed unless selected. Keep a synthetic example
visibly labeled, with no path into events or stored measurements.

**In development.** Without a receiver, Spectrum now leads to the
section list in Sources. An optional simulated trace shows how
to read a peak and its baseline. Opening it or expanding setup makes no
request. The [Home Assistant empty state guidance](https://contributors.home-assistant.io/design/patterns/empty-states/)
informed the primary action. The [slider pattern](https://www.w3.org/WAI/ARIA/apg/patterns/slider/)
and [alternatives to dragging](https://www.w3.org/WAI/WCAG22/Understanding/dragging-movements.html)
informed the keyboard and point controls. See the [nine source receipts](evidence/sample-spectrum/receipts.json).
[DOM checks](../tests/panel.test.mjs) cover local interaction, formatting,
access loss and replacement by a live frame. The [browser fixture](../tests/sidebar_browser.py)
adds the expanded sample and setup at 14 panel widths and two text sizes.
At 320 px with 125% text, it checks Home, End, Back to peak, setting and
returning to a sample marker, Escape and the trip to Sources.
The sample and live chart use separate instances of the same marker
control. Routine polls leave the illustration intact. Returning from a
hidden panel redraws it with the current number format. See
`sample-marker-phone.png` in the matching browser run. Keep the human
observation gate open.

**Short workspaces.** On `ac12f5c` the sample cursor could receive focus
without scrolling into view. Its visible reading also omitted the
simulation label carried by the accessible value. Keep the [focused
control visible](https://www.w3.org/WAI/WCAG22/Understanding/focus-not-obscured-enhanced.html)
after a chart action. Use [nearest-edge scrolling](https://developer.mozilla.org/en-US/docs/Web/API/Element/scrollIntoView)
as in [Home Assistant's trace graph](https://github.com/home-assistant/frontend/blob/fdda759a62a4231de9ece48ba06c7b2d26546ecc/src/components/trace/hat-script-graph.ts#L670).
The [DOM tests](../tests/panel.test.mjs) cover sample, live, survey and
event controls. At 320 × 320 with 125% text, the [browser check](../tests/sidebar_browser.py)
starts with the slider outside the viewport in each direction. After
a tap and after **Back to peak**, check the focus target and the full
reading before any manual scrolling. Inspect `sample-short.png` with
the original chart caption out of view. [The first capture](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52255324344)
showed the header overlapping the marker action. Leave room for both
the frequency label and that action above the focus outline.

The enlarged phone capture exposed trailing separators when readings
wrapped. Live, sample, waterfall and survey readouts now group complete
measurements with [flex gaps](https://developer.mozilla.org/en-US/docs/Web/CSS/Guides/Flexible_box_layout/Wrapping_items)
and highlight the selected frequency. The text equivalent keeps its
separators. The embedded tests check each group inside its own output,
including [320 px reflow](https://www.w3.org/WAI/WCAG22/Understanding/reflow.html).
Compare `sample-phone.png` with `sample-desktop.png` from the same run.

The [desktop sample](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52082802263)
could capture both tab underlines during a transition. The
[capture check](verification.md) now waits for panel animations before
requesting pixels. Keep the existing paint comparisons and script timeout.
Inspect the sample after the change for one selected tab.

- Test no receiver, reporting, delayed reports, wrong configuration,
  rotation, quiet receiver, revoked access, restart and removal. Preserve
  opt-outs across upgrades and unchanged form submissions. Make it clear
  when an action would involve a different host or another service.
- If a supported service exists later, design explicit pairing, validation,
  revoke and uninstall as separate steps. Require RX-2, RX-3, PKG-1 and a
  separate authorization review before live controls. Never enumerate or
  activate devices simply because the settings panel was opened.

**Accept:** a new user can tell what is working, what is missing and where
to inspect a real observation without a collector or terminal. Run an
observed usability exercise before claiming that users can reliably do so;
DOM tests alone cannot establish comprehension. **Rollback:** retain the
current passive setup and manual documented collector route.

## Evaluation and claims

### EVAL-1: Reproduce detector limits before tuning

**Signal-processing reviewer, offline only.** The current
[RF replay](rf-alert-replay.md) found four of nine labeled synthetic events,
five misses and one unmatched advisory. Controlled digital additions on
two measured backgrounds gave two detections and four misses. Two short
unmodified recordings were unlabeled, not evidence of a zero field false
alarm rate. A legitimate power change can be an unwanted alert for a
particular application. No inference about intent follows from it.

1. Reproduce the
   [recorded result](../benchmarks/results/rf_alert_replay_wss24.json)
   through `benchmarks/rf_alerts.py` and the real parser and detector. Add
   labeled tests for onset during learning, changing gain, isolated and
   adjacent bins, short bursts, dropped windows, reset and slow drift.
   Keep separate expected outcomes for receipt time and measurement time.
2. Before evaluating a new threshold, freeze a protocol: independent
   recording-level splits, operating points, units, matching tolerance,
   minimum exposure, baseline, confidence method and acceptable trade-off.
   Keep a recording and all its derived additions in the same split.
   Match events one-to-one in time and frequency. Report false advisories
   per observed hour only on labeled exposure, recall, precision, detection
   delay, abstentions, gaps and support by profile. Report unscored time.
3. Run a candidate in replay only. Compare the same eligible windows and
   also report all windows. Keep the original result, failures and input
   hashes. If no independent labeled data exist, defer a field claim.

**Accept:** reproduce old counts and negative controls first. Promote only
if the predeclared gates pass on independent inputs, resource budgets hold
and a separate review accepts the change. **Rollback:** preserve the
existing detector and event schema. Do not tune against the test set.

### EVAL-2: Keep prediction experimental

**Research maintainer.** The [loss benchmark](offline-loss-benchmark.md)
did not beat persistence. The [multi-radio pilot](offline-multi-radio-pilot.md)
compared 675 common windows with only ten positives. Additional signals did
not establish a reliable benefit. Do not add a prediction sensor or change
alarm policy on these results. The [matched five-second control](offline-loss-benchmark.md#five-second-forecast-control)
reuses the cabled NIST study. It leaves independent qualification open.

- Extend `benchmarks/link_loss.py`, `nist_loss.py` and `vehicle_fusion.py`
  with independently licensed data from other topologies and days where
  available. Pin source versions, hashes, extraction bounds, provenance
  and missingness. Keep training and scoring windows disjoint. Reject any
  feature whose timestamp cannot be shown to precede the target.
- Re-run persistence, local-only, aligned and past-only controls on the
  same cases. Perturb held-out labels and verify learned parameters and
  cutoffs do not change. Publish Brier error, lead time, false alerts,
  support and abstention by split. Retain the original promotion criteria.

**Accept:** independent splits meet the registered criteria without a
leakage or coverage regression. Otherwise record a negative result and
keep the experiment offline. **Rollback:** remove the new experimental
scorer; no running HA behavior should have changed in this phase.

### EVAL-3: Make only matched comparisons

**Benchmark owner, after EVAL-1 and EVAL-2 for corresponding claims.** The
[existing comparison](comparative-evidence.md) asks a narrow Bluetooth
question about selected records per scanner, how many include signal
strength, and the age and signal of the newest match.
At 2,048 synthetic records the compact Core response was 477,185 bytes
versus 1,505 bytes for receiver paths, 317.07× in that workload.
The compressed sizes were 14,247 and 308 bytes.
This is not the whole snapshot, an accuracy improvement or a ranking of
projects. A narrower answer than either response could be smaller still.

1. Repeat `python -B -m benchmarks.bluetooth_payload` in the workflow's
   isolated Core environment. Match all five fixture sizes, scanner
   answers and privacy assertions to the
   [reference result][payload].
2. Make a separate comparison per task: effort to get the first useful
   observation, passive coverage under the same permissions, detection
   quality on shared recordings, matched summary size and sustained UI
   cost. Pin comparator versions, permissions, hardware assumptions and
   output fidelity. Exclude unmatched hardware tasks rather than assigning
   competitors a zero. Do not run tools that take over shared adapters.
3. Publish raw and compressed sizes, latency distribution, peak memory,
   missing cases, sample count, uncertainty and regressions. Use identical
   input hashes and a fixed runner class. A two-order claim needs at least
   a 100× measured effect on that exact metric with equivalent answers;
   publish slower or larger results too. Repeat after any schema change.

**Accept:** independent reproduction from committed code and shareable
inputs. If a comparator or dataset is inaccessible, name the gap and make
no comparative claim. **Rollback:** retract the unsupported claim and keep
the measured numbers with their scope.

## Closing a work item

Use this record in a subsequent repository change. Keep proposals separate
from outcomes. Do not edit historical receipts to make a later run pass.

| Record | Evidence to keep |
| --- | --- |
| Scope | Work ID, role, before/after commits, components and policy |
| Behavior | Reproducer, prior failure, new result, rollback controls |
| Compatibility | Versions, profiles and architectures tested; exclusions |
| Tests | Commands, pass/skip counts, reasons, job links, bundle digest |
| Cost and privacy | Inputs, paired results, caps and redaction checks |
| Decision | Outcome, residual risk, next ID and any approval needed |

Before handoff, check the exact pushed commit and file list in GitHub, not
just the local log. Require applicable Actions on that commit. Rebuild the
receipts from a fresh clone using the [archive guide][evidence]. Confirm
there is no unpushed branch, stash or untracked project work. Preserve
unrelated user files; never solve a dirty tree by deleting it. Keep private
device inventories, raw captures and credentials out of Git. Where a
measurement depends on private input, retain a safe synthetic reproducer
and label any difference in scope. A temporary download URL, local archive
or chat transcript is not a handoff.

[ui1]: #ui-1-stop-hidden-polls
[rel1]: #rel-1-qualify-one-release-commit
[base]: https://github.com/strmt7/ha-spectrum-sentinel/commit/f42a98635504deceba9b4b808af879b863180221
[stable]: https://github.com/strmt7/ha-spectrum-sentinel/releases/tag/v0.16.0
[candidate]: evidence/2026-12-17/v0.17.0-candidate/verification.json
[catalog]: https://github.com/hacs/default/pull/16607
[delta]: https://github.com/strmt7/ha-spectrum-sentinel/compare/c7cfe54354ce7ba5005a74ff866dab6e676af640...f42a98635504deceba9b4b808af879b863180221
[verify]: https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/50132199800
[validate]: https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/50132199846
[soapy]: https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/50132302520
[workflow]: ../.github/workflows/verification.yml
[marketflow]: ../.github/workflows/marketplace-validation.yml
[payload]: ../benchmarks/results/bluetooth_payload_core_2026_12_2.json
[ble-load]: evidence/2026-12-17/README.md#reproduce-the-bluetooth-history-workload
[probes]: evidence/2026-12-17/README.md#reproduce-the-three-findings
[evidence]: evidence/2026-12-17/README.md
