# Isolated verification

See the [lifecycle matrix and sidebar workload procedure](evidence/qa-1/README.md)
for the Core options race, synthetic cost measurements and large-text checks.

Run these in a fresh virtual environment in a full clone. Do not mount a live HA config,
publish a port, attach a physical receiver, or point the test clients at a
running Home Assistant instance. To match the [hosted checks](../.github/workflows/verification.yml),
use Python 3.15.3 and Node.js 26.15.1 with the checked-in dependency
versions. Each Core image runs its own Python interpreter.

```sh
python -m pip install -r requirements-test.txt
ruff check --select E4,E7,E9,F,I,B,ASYNC .
ruff format --check .
python -B -m unittest discover -s tests -v
npm ci --ignore-scripts --no-audit --no-fund
node --check custom_components/spectrum_observatory/panel.js
npm test  # isolated DOM, no browser launch
```

## Panel test memory

For a focused check, run `node --test tests/panel/spectrum.mjs`.
The [lifecycle](../tests/panel/lifecycle.mjs), [navigation](../tests/panel/navigation.mjs)
and [event review](../tests/panel/events.mjs) modules also run individually.
Use `npm test` for the full suite. Its [entry point](../tests/panel.test.mjs)
imports these modules once and shares [one DOM](../tests/panel/harness.mjs)
across them.

Run `node --test tests/panel/review-lifetime.mjs` to check event files.
The [test](../tests/panel/review-lifetime.mjs) connects the JavaScript
client to an in-memory socket. It exercises both orders of the interrupted
request and the panel disconnect. Core [2026.12.2](https://github.com/home-assistant/core/blob/2026.12.2/homeassistant/components/frontend/manifest.json)
and [2026.12.4](https://github.com/home-assistant/core/blob/2026.12.4/homeassistant/components/frontend/manifest.json)
pin frontends [20261125.5](https://github.com/home-assistant/frontend/blob/20261125.5/package.json)
and [20261125.7](https://github.com/home-assistant/frontend/blob/20261125.7/package.json).
Both use [client 9.9.0](https://github.com/home-assistant/home-assistant-js-websocket/blob/9.9.0/lib/errors.ts).
To compare the two client versions in a disposable clone, run the focused
suite after `npm ci`. Then run
`npm install --no-save --ignore-scripts --no-audit --no-fund home-assistant-js-websocket@9.9.0`
and repeat the suite. No client package ships with
the integration. The [browser checks](../tests/sidebar_browser.py) read
the local JSON after an interrupted refresh.

In the same suite, change one report’s duration from 10 to 9 seconds
without changing the corresponding check. Both windows still cover
the rise. The panel must reject the mismatch, remove the old link and
return focus to **Review event**. At 320 pixels with 125% text, inspect
`review-conflict-phone.png` and press Enter to recover the 10-second
report. The [DOM cases](../tests/panel/review-lifetime.mjs) also cover
duplicate references, a different report at the same index, exact
time and half-hertz boundaries, and a retry with a legacy export.
Compare the intervals with the [radio reader](../tests/test_radio_context.py).

Check `review-status-phone.png` at the same size. Two known checks
stay visible alongside one unrecognized status. The raw code stays
out of the panel. Refresh the review with only the known checks and
confirm the notice clears. The DOM cases also cover a file containing
only unfamiliar statuses and a refresh with no saved reports.

The first-use exercise with no visible interfaces checks the links to
[Bluetooth adapters and proxies](https://www.home-assistant.io/integrations/bluetooth/)
and integration settings without opening either page. The hosted browser
checks the focus outline on the trip from Overview to Source status
and back at 1280 × 800 and at 320 × 568 with 125% text. See the
[reflow](https://www.w3.org/WAI/WCAG22/Understanding/reflow.html) and
[focus visibility](https://www.w3.org/WAI/WCAG22/Understanding/focus-not-obscured-minimum.html)
criteria. These synthetic checks do not establish accessibility conformance.

The serial DOM suite mounts a fresh panel for each fixture. Its shared
[cleanup hook](https://nodejs.org/docs/latest-v26.x/api/test.html#contextafterfn-options)
removes mounted elements and clears visibility and download overrides.
Avoid capturing each panel in a cleanup closure. The suite still exercises
disconnect and remount on the same element within a test.

A local diagnostic on Windows used Node 24.22.3, jsdom 27.4.0
and the 42 tests matching `^Wi-Fi`. With a 480 MiB old-space limit, the
probe waited one event-loop turn after every tenth test, requested garbage
collection and sampled `process.memoryUsage().heapUsed`. At test 40 the
per-mount closure retained 211 MiB and the shared hook retained 98 MiB,
rounded to the nearest MiB. Both versions passed the same 42 tests.
These are test-process observations on one machine. They do not measure
Home Assistant memory, peak resident memory or the whole suite.
Regular checks need no forced collection or extra Node flags.

## Receiver report search

The [synthetic input](../benchmarks/report_search.py) uses the integration’s
report builder. Six local rows, 17 Bluetooth rows including a group marker,
18 mesh rows, 16 remote Wi-Fi rows, eight each for power, surveys and radio
links, and eight selected sensors give 89 rows. This exercises the source
limits together. Other parts of the snapshot, such as Wi-Fi charts, stay
empty to isolate the table. Physical device counts can differ from
report counts.

Use the [verification workflow](../.github/workflows/verification.yml) on
both native architectures. For a local comparison, use disposable checkouts
with the same locked test dependencies. Feed both panels the same input
and use the same [driver](../benchmarks/report_search.mjs) and test harness.
Only change the panel asset. Keep the fixture outside the checkout.

```sh
python -B -m benchmarks.sidebar_load --mode reports > ../reports.json
node --max-old-space-size=384 benchmarks/report_search.mjs < ../reports.json
node --expose-gc --max-old-space-size=384 benchmarks/report_search.mjs < ../reports.json
```

The first Node command times synchronous input dispatch and polls through
the next event-loop turn. Each process measures 21 first text edits, 231
subsequent edits including clears, and 21 refreshes. The last query before
each refresh alternates between a hit and a miss as one scanner changes
level. Expect 22 snapshot requests including the initial load and no
additional requests while typing. The second command separately samples
heap after collection with the search active at cycles 7, 14 and 21.

Windows, Node 26.15.1 and jsdom 31.3.0, four pairs in AB, BA, AB, BA
order. A used the panel from `57267bf` and B used Git blob `3ee26ac`.
Each entry is the median of four process percentiles, in milliseconds.

| Operation | A p50 | B p50 | A p95 | B p95 |
| --- | ---: | ---: | ---: | ---: |
| First text edit | 7.49 | 5.26 | 12.55 | 10.41 |
| Subsequent edits | 5.52 | 3.51 | 8.75 | 6.14 |
| Refresh | 52.58 | 50.42 | 62.43 | 59.60 |

Edit medians improved in all four pairs. Refresh times overlapped.
Peak process RSS ranged from 200–207 MiB for A and 199–228 MiB for B.
In two separate pairs with collection, both retained 51–54 MiB across
the three samples. The text index uses [weak keys](https://developer.mozilla.org/en-US/docs/Web/JavaScript/Reference/Global_Objects/WeakMap)
and never stores search terms. At this checkpoint each refresh created
new rows. [jsdom excludes layout and paint](https://github.com/jsdom/jsdom#pretending-to-be-a-visual-browser).
These measurements don’t establish browser latency or host memory use.

## Receiver report refresh

The [workload](../benchmarks/report_search.mjs) now checks that changing
one Bluetooth reading replaces that scanner’s row and leaves the other
88 connected and in order. The other rows keep their search indexes.
The [DOM tests](../tests/panel/report-refresh.mjs) advance report ages,
expire readings and comparisons, switch accounts and formats, and compare
the updated table with a fresh panel. The [browser checks](../tests/sidebar_browser.py)
watch for focus loss on a sensor’s Back button and a Matter link.

On the 89-row fixture, open report times on the last sensor. Removing
the 17 Bluetooth scanner rows used to disconnect all 66 reports below
them at 31f63ae. The second workload now checks both removal and return.
The sensor button must keep focus, and the same open times and all
66 reports must stay connected in order. The first workload still
measures edits and refreshes independently of this check.

The second workload also checks all 40 cells for eight radios. In
the [DOM suite](../tests/panel/report-refresh.mjs), observe one
unchanged radio’s shortcut and row with a [MutationObserver](https://developer.mozilla.org/en-US/docs/Web/API/MutationObserver).
At 7a26acf a single identical snapshot caused 22 mutation records.
Expect zero. Advancing time may change only the timing labels. A
changed signal must leave the time and channel alone. Clear obsolete
measurements on expiry and check the new units after recovery.
Reverse the list while a shortcut or its row has focus. Verify both
the older browser fallback and Chrome at 320 pixels. Restoring focus
after a blur would miss a keyboard interruption.

### Comparing hosted runners

The [comparison workflow](../.github/workflows/report-comparison.yml)
runs on request or when the workflow itself changes on main. Each
architecture uses one job for four pairs of revisions. Compare
[d613932](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52482839757)
and [31f63ae](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52485341682)
to investigate the change across ARM64 runners. Then compare
[7a26acf](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52494407400)
with the current panel. Repeat with the panels before
[warning extraction](https://github.com/strmt7/ha-spectrum-sentinel/commit/92571e2e998b331938f13e9cdb873043a4421224)
and before [filter and row extraction](https://github.com/strmt7/ha-spectrum-sentinel/commit/658247207d1b0434c22a3e5bda79c7b20ff00b72).
For each comparison, alternate AB, BA, AB, BA.
Only the panel changes in the trial directory. Each pair has its own
control. Keep the three sets of current panel samples separate.

All four pairs run the [search workload](../benchmarks/report_search.mjs).
The last two pairs also exercise warning recovery in separate Node processes.
Replace two controller reports in the same fixture with a disconnected
server and a driver that is starting. Focus the second controller’s link,
replace its controller on each of 21 polls and follow the change notice.
Require 22 total requests, the original sibling shortcut, 88 unchanged
rows, no inherited selection and one visible link on the reopened report.
Compare refresh time, time to reopen and peak RSS for this workload
separately. The regular Verification workflow runs both workloads and
the scanner removal case on the current panel.

Check all four pairs, the panel blob IDs, 22 requests, 88 unchanged
receiver rows per poll and the median of each set of four process
percentiles. Compare within each job. The fixture file includes
process memory on Linux, so its digest can differ between machines.
Keep the raw timings in the run log. No timing threshold determines
whether a build passes.

[Run 52497530122](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52497530122)
completed 16 processes per architecture. The original 36.7 to
99.8 ms change between ARM64 jobs did not recur on a single runner.
Its cause remains unknown. These are jsdom refresh times in milliseconds
on Node 26.15.1. The measurements exclude layout and paint.

| Panel | ARM64 p50 | ARM64 p95 | AMD64 p50 | AMD64 p95 |
| --- | ---: | ---: | ---: | ---: |
| d613932 | 96.55 | 99.82 | 49.71 | 53.29 |
| 31f63ae | 95.74 | 104.27 | 48.60 | 53.96 |
| 7a26acf | 96.07 | 101.93 | 48.35 | 53.33 |
| 6859600 | 73.27 | 79.48 | 34.97 | 38.12 |

In the second comparison refresh medians fell in all eight pairs.
Search edits took about 12 ms on ARM64 and 7 ms on AMD64 with both
panels. Do not extrapolate these timings to an installed Home Assistant
server. The browser does the work of rendering the panel.

On 29 December [run 52534733669](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52534733669)
repeated both comparisons on Node 26.15.1. All 32 processes completed
22 requests and retained 88 of 89 rows per refresh. The table gives
the median of four processes for each revision on each architecture.
Times are milliseconds. Peak RSS includes the Node process and test setup.

| Runner | Panel | Refresh p50 | Refresh p95 | Search edit p95 | Peak RSS (KiB) |
| --- | --- | ---: | ---: | ---: | ---: |
| AMD64 | 7a26acf | 59.52 | 65.07 | 11.52 | 235,352 |
| AMD64 | 92571e2 | 45.21 | 50.63 | 11.35 | 230,472 |
| ARM64 | 7a26acf | 89.21 | 98.23 | 14.88 | 229,326 |
| ARM64 | 92571e2 | 70.15 | 75.35 | 15.20 | 228,450 |

Every refresh p95 for 92571e2 was lower than its paired control.
Search edits were slightly faster on AMD64 and slightly slower on
ARM64. Treat this as a result for the simulated report list only.
Measure browser paint and installed host cost separately.

### Controller changes in the browser

[Run 52591162733](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52591162733)
kept 88 sibling rows across all 21 replacements per process. Compared
with 6582472, the median refresh p95 at d76e634 rose from 45.0 to
86.2 ms on AMD64 and 81.4 to 119.9 ms on ARM64. The increase also
appeared against 92571e2. Reopening the report and peak RSS stayed
within 3% of 6582472.

To isolate the effect of reading order, compare d76e634 with a temporary
copy that omits only `parent.insertBefore(section, first)` in
`SourceNavigation.leadWith`. Run the warning workload four times per
panel, alternating AB, BA, AB, BA. On Windows with Node 26.15.1, the
median refresh p95 was 31.8 ms without the move and 40.4 ms with it.
The control leaves the requested report below other sections and is
unsuitable for shipping.

Moving the table changes how many elements
[jsdom 31.3.0](https://github.com/jsdom/jsdom/blob/v31.3.0/lib/jsdom/living/nodes/DocumentFragment-impl.js)
visits to find later controls by ID.
[Chromium](https://github.com/chromium/chromium/blob/main/third_party/blink/renderer/core/dom/tree_scope.cc#L132-L138),
[WebKit](https://github.com/WebKit/WebKit/blob/main/Source/WebCore/dom/TreeScope.cpp#L167-L174)
and [Firefox](https://github.com/mozilla-firefox/firefox/blob/main/dom/base/DocumentOrShadowRoot.cpp#L242-L254)
maintain ID indexes.

The [comparison workflow](../.github/workflows/report-comparison.yml)
now follows the Node runs with [hosted Chrome](../tests/report_browser.py).
Compare 7d1884f, immediately before the order change, with the selected
commit in four alternating pairs at each width. Each page uses the
same synthetic input and the panel bytes from one Git revision.
The [workload](../tests/report_timing.js) drives the poll callback,
waits for the update, reads the notice bounds and reopens the report
on the next frame. It checks focus, request count, row retention and the
target of the settings link. Compare median and p95 within each width.
The samples include synchronous layout. They exclude paint, physical
input, connection latency and Home Assistant server time.

[Run 52595420836](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52595420836/job/162747389612)
used Chrome 158.0.8127.88 on hosted AMD64. All 336 changes and reopens
passed. Values below are medians of four page percentiles in ms.

| Width | Panel | Update p50 | Update p95 | Reopen p50 | Reopen p95 |
| --- | --- | ---: | ---: | ---: | ---: |
| 1360 | 7d1884f | 8.55 | 9.90 | 1.30 | 1.75 |
| 1360 | d69f9cb | 8.50 | 9.15 | 1.35 | 1.55 |
| 360 | 7d1884f | 9.70 | 11.85 | 1.15 | 1.35 |
| 360 | d69f9cb | 9.95 | 11.15 | 1.20 | 1.50 |

On the same run the jsdom update p95 again increased against 6582472,
by 26% on AMD64 and 49% on ARM64. Keep the two measurements separate.
Phone width here means an emulated viewport on the desktop runner.

### Radio readings on a phone

In the 320 pixel Chrome exercise with 125% text, check
`external-large-text-phone` for separate frequency, width, age and
window values. Each short value should fit on a single line. Open
**View radio details** and check the first live report. All five
values should start in the same column next to their labels. Open
**What do these readings mean?** and check that 0 dB stays together.
Test with the actual width of the value and generated label as well
as the table’s [column headers](https://www.w3.org/WAI/tutorials/tables/one-header/).

### Receiver row identity

The panel compares incoming reports with the rows still in the table.
Reuse requires one match in each snapshot. An alias alone is insufficient.
The check includes the display format, setup guidance, separate radio readings,
scanner coverage and sensor comparisons. Sensor and radio timestamps
can identify different readings. Changing those timestamps retires
their rows. A scanner age crossing the eligibility limit also changes
which readings the panel can display. Keep these conditions covered
when editing the row renderer. [Replacing all children](https://developer.mozilla.org/en-US/docs/Web/API/Element/replaceChildren)
would disconnect controls even during an otherwise unchanged refresh.
At both hosted browser widths, focus **View Matter** and add a Wi-Fi
survey above it. Remove the survey on the next refresh. Check for
blur, the focused link’s position below the header and its retirement
when the server changes. The DOM suite also disables
[`moveBefore`](https://developer.mozilla.org/en-US/docs/Web/API/Element/moveBefore)
and reverses the order while a sensor button has focus.

To repeat the scanner comparison between 31f63ae and 948fde6, use
the second workload’s two snapshots with the same test harness and
locked dependencies on each checkout. Alternate removal and return
24 times in one mount. Time each `timers.advance(1)` through its
completion, omitting the first four polls. Compare the last 66 nodes
in order after each poll and check for exactly 25 requests. For
the ordinary refresh comparison use the original 31f63ae driver.
Run four pairs in AB, BA, AB, BA order and take the median of the
per-process medians separately for each direction.

For comparison, repeat the commands above with the driver and fixture
from `5fbff60`, before the row identity assertions were added. Use that
commit’s panel for A and Git blob `0b5f66d` for B. The local Windows
comparison used Node 26.15.1, jsdom 31.3.0 and four pairs in AB, BA,
AB, BA order. Each process handled the same 21 polls and 22 requests.
Values are medians of the four process percentiles, in milliseconds.

| Operation | A p50 | B p50 | A p95 | B p95 |
| --- | ---: | ---: | ---: | ---: |
| First text edit | 8.20 | 5.40 | 17.59 | 9.79 |
| Subsequent edits | 5.19 | 4.95 | 9.52 | 8.56 |
| Refresh | 71.82 | 44.97 | 92.69 | 57.96 |

Refresh medians fell in all four pairs. Subsequent edit timings
overlapped. Peak process RSS ranged from 199.3–225.5 MiB for A and
184.7–185.4 MiB for B. In two separate pairs with collection the retained
heap ranged from 52–54 MiB across both versions. Compare within each
experiment. Host load varied between experiments. This synthetic
workload does not measure paint, production memory or a live radio.

## Wi-Fi inventory workload

Run `python -B -m unittest discover -s tests -p "test_wifi_cancellation.py" -v`.
The [fixtures](../tests/test_wifi_cancellation.py) pause an executor
thread during a synthetic read and wait for cancellation on the event
loop before releasing the reply. They wait for the worker itself to
finish before checking requests and cleanup. No host radios are needed.

The [worker](../custom_components/spectrum_observatory/wifi_worker.py)
shares a separate stop signal with each [thread call](https://docs.python.org/3.14/library/asyncio-task.html#asyncio.to_thread).
It checks for cancellation between kernel requests, on each socket
reply and before continuing through interface files. A system call
already in progress can finish. Core discards the result. Check that
cancelling a cache read leaves a concurrent link check intact and
that a reused thread can still make a new request.

The [worker test](../tests/test_wifi_hardware.py) checks that the same
worker reads and summarizes 4,096 frequency records. Both kernel reads
still share one deadline. Core checks for expiry and suspend before
publishing the result. See [Home Assistant's event loop guidance](https://developers.home-assistant.io/docs/asyncio_blocking_operations/).

Run the [QA-1 procedure](evidence/qa-1/README.md) with the current
[fixtures](../benchmarks/snapshot_fixtures.py). The original measurements
cover six inputs. The seventh simulates five dual-band adapters and one
HaLow adapter with 151 frequency records across 11 bands. Metadata alone
must leave power sources empty and the alarm unset.

The [sidebar workload](../benchmarks/sidebar_load.mjs) checks all 21
input and view pairs. Over 40 unchanged refreshes in each inventory view,
all 24 adapter detail rows and 11 band rows must stay connected and in
order. A [separate test](../tests/panel.test.mjs) changes a queue limit,
switches number formats and expires the inventory. Row identity checks
catch unnecessary DOM replacement. They do not measure
[browser layout cost](https://web.dev/articles/avoid-large-complex-layouts-and-layout-thrashing).

## Overview sensor focus

Run `node --test tests/panel/sensor-preview.mjs` after installing the test
dependencies. On Windows with Node 26.15.1 and jsdom 31.3.0, a
[MutationObserver](https://developer.mozilla.org/en-US/docs/Web/API/MutationObserver)
recorded 61 changes inside `sensor-readings` at 7d51492 and zero after
the update. The test repeats the same snapshot with fresh objects, four
dBm sensors and four dB sensors. This counts writes inside that list only.
When time advances, the visible age and accessible label must both
change. When a comparison expires, its marker and description must go.
Changing a collapsed reading can still change the scale of visible meters.

In the hosted Chrome check at 320px with enlarged text, focus sensor 7.
Remove sensor 8 and check for [blur](https://developer.mozilla.org/en-US/docs/Web/API/Element/blur_event)
as well as the final focus position. Open report 7 and focus Back.
Restore sensor 8, then return to the same visible shortcut. Finally,
focus sensor 8 and remove it again. The fallback must be visible.
Changing the settings revision still retires all old sensor shortcuts.

## Returning from radio measurements

Run `node --test tests/panel/measurement-return.mjs` to exercise the
route from Overview to a scanner or Wi-Fi link. When a table disappears,
[keep focus](https://www.w3.org/WAI/ARIA/apg/practices/keyboard-interface/)
on its status message. If the entire link section disappears while
the reader is there, Wi-Fi channels takes over its return action.
A background change must leave a separate trip from Sections alone.
Returning to Overview must never select a replacement measurement,
even when it has the same number. Check a displaced search separately.
One [held key](https://developer.mozilla.org/en-US/docs/Web/API/KeyboardEvent/repeat)
must not take the reader past the search box.

The [Chrome exercise](../tests/sidebar_browser.py) removes each source
in a synthetic snapshot. It checks which control has focus, its bounds
relative to the fixture banner, and the name of the return button.
Press Escape at 320px with enlarged text and at 1360px. The focus
indicator should be visible on Overview. The DOM tests separately
simulate scrolling away before an interruption and recovery.

## Event history refresh

Run `node --test tests/panel/event-refresh.mjs` after installing the test
dependencies. With a full list at bc304f2, inserting one event and
dropping the oldest disconnected all 24 rows. The new test counts
23 retained rows. The fourth event moves to page two with no writes to
its focused Review event button. This measures DOM changes only. Chrome
checks for blur and clipping as the same event crosses the page boundary.

An evidence ID alone cannot establish that an event is unchanged.
Check the recorded fields before restoring focus. Rebuild a row when
its related reports or display format change. A repeated legacy key
cannot identify which of two events was expanded. Neither row should
inherit the disclosure. Also test the [prepared file](incident-review.md)
across a delayed poll and the same ID under a different administrator.
Keep the [review lifetime checks](../tests/panel/review-lifetime.mjs)
for timeouts, denials, corrections and interrupted connections.

Run `node --test tests/panel/events.mjs` to check the receiver filter.
Use two names that differ only by case. Open a file, move the native
picker without confirming the choice and refresh. Repeat with a new
arrival, a hidden picker and an expired **Show all**. The displayed
label, event count, selected row and prepared file should still agree.
Switch to an excluded receiver or another administrator and check the
old file URL is revoked. In Chrome at 320px with 125% text, check the
count and reset action share a line under a long receiver ID. Confirm
that a [committed change](https://developer.mozilla.org/en-US/docs/Web/API/HTMLElement/change_event)
by keyboard closes the excluded review without downloading the file.

## Empty event list

Run `node --test --test-concurrency=1 tests/panel/events.mjs tests/panel/navigation.mjs`.
Start on Events with no saved events. Switch external reports on and
off. The button for the old destination must stop working. If the
button or Receiver settings had focus, the explanation should receive
it. A change to the explanation alone should leave the button focused.
Let the snapshot expire and try all three actions. The next valid
reply must restore the actions even if every field is unchanged.

The [Chrome exercise](../tests/sidebar_browser.py) separates
[key down and key up](https://www.w3.org/TR/webdriver2/#actions)
across a real panel refresh. Check both directions at 320px with
enlarged text and at 1360px. The press starts on a button and ends
on the explanation. Only summary requests may have run. Tab once
and press [Space](https://www.w3.org/WAI/ARIA/apg/patterns/button/)
to open the new destination. Also check the
[focus destination](https://www.w3.org/WAI/ARIA/apg/practices/keyboard-interface/)
when the setup link disappears.

## Overview shortcut

Run `node --test tests/panel/navigation.mjs` to check a different report,
a different Wi-Fi adapter, a reused interface name and a reconnected
link. An ordinary poll should leave the same button focused. A change
of destination should leave focus on the Overview heading if the
shortcut was focused. A hidden or overdue shortcut cannot open a report.

In the hosted Chrome check, hold Space on View Wi-Fi. Change only the
interface revision, then release Space. Overview should remain open
with its heading visible. Tab once and press Space again. With the
Wi-Fi heading focused, change the revision again. Back must return
to the current button. Check this at 320px with enlarged text and
at 1360px. The synthetic revision represents a replacement that
Home Assistant can distinguish. It cannot establish physical identity
when the driver provides no evidence of a change.

## Secondary Wi-Fi shortcuts

Use the [navigation tests](../tests/panel/navigation.mjs) to swap the
primary and secondary interfaces, reuse a name with a new interface
revision, and remove and restore the same radio. An ordinary timing
update must leave the button focused. Only the current, visible
shortcut may open the report. The timing label names the source and
interface so two adapters named alike remain distinguishable.

The [hosted check](../tests/sidebar_browser.py) separates
[pointer down and up](https://www.w3.org/TR/pointerevents3/#event-dispatch)
across a refresh. Press the timing shortcut for Radio 2. Swap the roles
of Radio 1 and Radio 2 and release at the original position. Overview
should stay open. Press the current shortcut for Radio 1 and check
the selected adapter and timing chart. Swap again, then use Back.
The main shortcut should be visible and point to Radio 1. Exercise
mouse input at 1360px and touch input at 320px with enlarged text.

## Wi-Fi shortcuts on Sources

Run `node --test tests/panel/wifi-shortcuts.mjs`. Change a channel
count while the operating channel button has focus. It should keep focus
and show the new count. Change the frequency or replace the channel
cache. Activating the original button must leave the new details closed.
Repeat with a different interface, another administrator and a missing
band that returns and disappears again.

In [hosted Chrome](../tests/sidebar_browser.py), hold Space on **View
Adapter 8**. Replace the interface with another one of the same name
and adapter number, then release. Verify that focus moves to Wi-Fi
channels and the adapter filter stays clear. Repeat with a mouse at
1360px and touch at 320px. Change to Adapter 0 before releasing over
the new button. Only a fresh press should open that adapter. Replace
the interface again, then press Escape. Check that the Wi-Fi channels
heading is visible and focused. These tests exercise native
[button activation](https://www.w3.org/WAI/ARIA/apg/patterns/button/)
and [pointer cancellation](https://www.w3.org/WAI/WCAG22/Understanding/pointer-cancellation.html)
in a synthetic panel. They don’t simulate a physical disconnect.

## Wi-Fi link navigation

Run `node --test tests/panel/link-navigation.mjs`. The [fixtures](../tests/panel/link-navigation.mjs)
give a local connection and a relay named `local` the same radio number
and revision. Check replacement, removal, return, a late update and
loss of the whole section. Escape from the table should return to the
original button when available. It should leave a native picker alone.

The full table contains four local links and four per relay on nine
relays. A new local check time alone must leave the table and open guide
untouched. Change one signal and check the other 39 rows stay connected.
Check the source, labels, units and guide after a reorder or a change
of fields. Never reuse rows across viewers, formats or duplicate aliases.
These checks count DOM changes. They do not measure elapsed time.

In [hosted Chrome](../tests/sidebar_browser.py), hold Space on the relay
shortcut while the same radio reconnects. [Releasing the key](https://developer.mozilla.org/en-US/docs/Web/API/Element/keyup_event)
must leave Overview open. Activate the new shortcut and use Escape to
return. Check the focus ring and full label at 1360px and at 320px with
enlarged text. Use an arrow key on the spectrum cursor before simulating
two disconnects separated by a successful update. Verify
[visible focus](https://www.w3.org/WAI/WCAG22/Understanding/focus-visible.html)
on both notices regardless of the previous test's input method.

## Comparing Wi-Fi links

Run `node --test tests/panel/link-comparison.mjs` to exercise the
[comparison controls](../tests/panel/link-comparison.mjs) from Sources.
Open a comparison, hold Link A, then choose Link B from a different
group. A held reading keeps its original check time. Changing the
viewer, replacing that connection or losing the source must clear it.
Try both pickers, radio details and Back while the next update is late.
The first action on an expired reading should hide it and move focus to
Sources. A rejected action must never carry over to the next update.

Give the local source and a relay named `local` the same radio number.
Omit one side for two partial updates. Keep the captured check until its
group returns. If the reader supplies no valid revision, require a new
selection for that side. Also check a lost association, a hidden tab
and a late refresh. The tests use the [Home Assistant client](https://github.com/home-assistant/home-assistant-js-websocket/blob/9.11.0/lib/connection.ts#L531-L596)
with two in-memory event targets. Replace its socket without first
reporting a disconnect to the panel. A poll, Home Assistant update or
control action must retire the old comparison.

The [phone check](../tests/sidebar_browser.py) uses the keyboard to hold
a reading and compare it with another group. Advance the fixture clock
by 8,001 ms while handling a new selection for Link B. Check the focus,
held time and comparison tables before refreshing. After recovery,
only radios from the latest group should appear. Repeat with no revision
for Link A. When it returns, verify that focus lands on the comparison
button and the reader can choose a link again.

## Traffic by ID

Run `node --test tests/panel/traffic.mjs`. The [fixtures](../tests/panel/traffic.mjs)
use the same radio number on the host and a relay named `local`.
Check a late choice after switching views, disabling an option and
replacing a radio. Check that expiry clears the rows and check time.
Repeat with another administrator. A missing count must remain
distinguishable from zero, including after a change of number format.

The largest fixture has four local links plus nine relays with four
links each. Each reports all 17 groups. Observe the disclosure subtree
during refresh. No rows or choices should be built while closed.
With a link selected, changing a count on another link should leave
the subtree untouched. Changing a single reported value on the selected
link should update the corresponding cell. These are DOM checks, not
measurements of adapter speed or browser paint time.

In [hosted Chrome](../tests/sidebar_browser.py), open the native
[disclosure](https://www.w3.org/WAI/ARIA/apg/patterns/disclosure/)
by keyboard. At 320px with enlarged text, select the relay and replace
its connection. Check focus returns to the link report. At 960px, scroll
partway through ID 6 before using End to reach Non-QoS. Keep the ID above
its counts. Check Escape from the table at all five sizes. A
[toggle event can be delayed](https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Elements/details#events),
so check the current open state when handling a choice.
Check the table’s [computed label](https://www.w3.org/TR/webdriver2/#get-computed-label)
with one link and with a picker. The name should contain the source,
radio and time even when the visible picker already names the link.
This tests Chrome’s accessible name calculation. Verify the spoken result
separately with assistive technology.

## Receiver and channel choices

Run `node --test tests/panel/selection.mjs`. Pick a receiver on Spectrum
and a different one on Surveys. If a request stalls, the latest visible
choice should survive the timeout. A hidden picker, a detached button or
an expired reading must leave the next request alone. Repeat after a
disconnect and a change of administrator. Only the original administrator
on the same connection should keep the pin.

Check the [selected option](https://developer.mozilla.org/en-US/docs/Web/API/HTMLSelectElement/selectedOptions)
before interpreting an empty value as Automatic. Test a removed option
and a [disabled group](https://developer.mozilla.org/en-US/docs/Web/API/HTMLOptionElement/disabled)
separately. Verify the selected label, request scope, chart and search
results as well as the native value.

At 320 CSS pixels and 125% text, use End in the airtime picker to reach
5,955 MHz. Check the focus outline clears the label and note. Arrow up
to 2,412 MHz, which has no reading. Send a late change from Overview,
then repeat after advancing the clock by eight seconds. After refresh,
the picker should still show 2,412 MHz with no bars.

On Sources, select Adapter 0 and 2.4 GHz. Check that the chart reads
“Not disabled” and “13 of 14” on a shared scale of 24. A restriction
can apply even when a frequency isn’t disabled. Switch to Adapter 8.
Verify that late changes from Overview and an unchanged refresh keep
the 11-frequency meter. The [DOM observer](https://developer.mozilla.org/en-US/docs/Web/API/MutationObserver)
checks that another adapter’s counts don’t disturb this chart unless
the maximum changes. It measures changes to the chart, not CPU time.

Remove the selected adapter for one report, then restore its number
with different counts. Check the filter stays on All adapters. The
[Linux wireless inventory](https://docs.kernel.org/driver-api/80211/cfg80211.html)
describes the radios currently registered. The number alone can’t
establish that a returning adapter is the same physical device.

## Receiver report search

The [receiver search tests](../tests/panel/reports.mjs) check that a
number in a channel or node count cannot select a different source. In
the hosted legacy Matter fixture, search for `Matter server 2 channel 11`
and press Enter. Only the Wi-Fi report from the second server should
remain. Channel 11 should be bold, with one node. The note above the
results should explain that the signal applies to the whole report.
At 320 pixels with enlarged text, compare the result in
`mesh-search-phone.png` with `matter-inventory-large-text-phone.png`.
Every line of the source name and type should start above the status
value. Guidance and readings use the full row.

The same tests replay the 26 paired Wi-Fi readings in the
[public Matter profiles](evidence/matter-replay/README.md) against
each of the five channels. In the browser fixture, type
`channel 6 -71 dBm`. Only channel 1 has that reading. Change the
value to −61 dBm and the Wi-Fi report should appear. Searching for
`channel 11 -53 dBm` should explain how to see channel 11 without
requiring a signal. Check that the message fits and the search
box keeps focus at both widths.

## Waterfall selection

The [waterfall tests](../tests/panel/waterfall.mjs) cover the selected
report, frequency, peak overlay and gap shortcuts. Reproduce a pending
edit by setting a control value without sending an event. As described
in the [input event reference](https://developer.mozilla.org/en-US/docs/Web/API/Element/input_event),
writing a value from a script does not fire that event. A refresh must
restore the displayed choice. Send input to move the slider and change
to commit a report. A missing option must never select **Follow latest**.

Turn off **Peak hold** and stop sending peak readings while the checkbox
has focus. The frequency slider should take focus at the same frequency.
Resume peak data. The choice should survive this gap and a reconnect on
the same connection. Switch to another administrator. Before the new
reply, the slider should have an empty range and no reading. When the
reply includes peaks, the line, checkbox, cursor and accessible text
should agree. Compare the hosted phone and desktop `peak-hold` captures.

With the oldest report selected, advance the clock beyond eight seconds.
Try the time picker, **Show latest**, **Show gap**, a chart click, the
frequency slider and **Peak hold** separately. The panel must hide old
readings, wait for a fresh snapshot and recover the same selection if
the receiver and frequency grid still match. A retained time outside
the history shows **Report expired** until the user chooses another.

At 320 CSS pixels and 125% text, the hosted browser presses End in
**Report time**. It compares the time, bin, marker position, reading,
comparison and [accessible slider value](https://www.w3.org/WAI/ARIA/apg/patterns/slider/)
through a refresh and a delayed reset. Follow with the peak shortcut,
a keyboard return to the latest report and a gap inspection. This
simulates delayed input without putting the runner to sleep.

## Survey refresh

The [survey tests](../tests/panel/surveys.mjs) start with two 91.5 MHz
readings at the same time. [HackRF Tools](https://hackrf.readthedocs.io/en/latest/hackrf_tools.html)
documents a shared timestamp across a sweep. Match the receiver, backend,
unit, segment edges, bin count and position. Insert a stronger range
below the current one. Check the original reading in both the full and
isolated chart, then change its grid and check the visible peak. A
change anywhere in the grid invalidates the return trip from the peak.
Check the receiver list when a segment is missing, empty or out of order.

At 320 and 1360 CSS pixels the [browser exercise](../tests/sidebar_browser.py)
selects 106.25 MHz and outlines the 98–106 MHz gap. Adding an 80–82 MHz
range changes the bin and gap numbers. Check the frequency, power,
[slider description](https://www.w3.org/WAI/ARIA/apg/patterns/slider/),
gap endpoints, focus and new peak. Simulate a delayed peak jump and
remove the extra range. The original reading and outline must return
after a fresh reply. Check the one-gap layout in `survey-gap-phone.png`
with 125% text. These tests use synthetic data.

Check that **Show gap** and **Clear gap** fit beside the text at both
widths and keep a 44-pixel target. Hold Space on **Peak in view** and
introduce the stronger 80.5 MHz peak before release. Repeat with
[pointer input](https://www.w3.org/TR/pointerevents3/) while removing
the range. Neither release should move the frequency or discard the gap.
Require a trusted release from the same pointer after the original button
leaves the document. Press Enter on the new peak and check **Back to
106.25 MHz**. Hold Space on **Show gap** while adding the earlier range.
Only a fresh press should mark 82–90 MHz. Check the subsequent 91.5 MHz
touches individually. The DOM suite also switches between overlapping
peaks with identical labels, changes the next gap and replaces a segment.
This tests the [button keyboard behavior](https://www.w3.org/WAI/ARIA/apg/patterns/button/)
separately from rendering the power and frequency.

## Core compatibility

The [stable Core release](https://github.com/home-assistant/core/releases/tag/2026.12.4)
published on 28 December 2026 keeps the same Bluetooth and frontend
manifests as [2026.12.3](https://github.com/home-assistant/core/compare/2026.12.3...2026.12.4).
The [Bluetooth test pins](https://github.com/home-assistant/core/pull/199302/files)
apply to the pytest package. Use the [Core manifest](https://github.com/home-assistant/core/blob/2026.12.4/homeassistant/components/bluetooth/manifest.json)
for runtime versions. The [previous update](https://github.com/home-assistant/core/compare/2026.12.2...2026.12.3)
changed Marketplace release selection, ZHA and Z-Wave.
The [workflow](../.github/workflows/verification.yml) tests each version
on native Linux runners. Each runs the integration, mesh cache, Marketplace
install, custom link and upgrade with cold restart. All four ZIP digests
must match before retention. Host Python and DOM checks run once per
architecture. The recorded workload comparisons stay on the floor.

Use `docker buildx imagetools inspect --raw ghcr.io/home-assistant/home-assistant:VERSION`
to verify the SHA-256 of the unmodified index bytes and the Linux platform
entries before changing a pin. Read each platform manifest again by digest.
Check its byte count and hash against the index, then check the OS,
architecture and `io.hass.version` in the image configuration. On 28
December the stable and 2026.12.4 tags returned the same index and both
platform labels matched the release. Update the workflow and the explicit
allowed versions in [core_target.py](../tests/core_target.py) together.

| Core | Linux AMD64 manifest SHA-256 | Linux ARM64 manifest SHA-256 |
| --- | --- | --- |
| 2026.12.2 | `43ce996bc9aa97a742da4b48b864875d2c8254cf2ff5836abbcb091ed9e629ac` | `4003b64579a9a0a585f141ae49a4213d92fa808af47813c8ea7f40bffeba824f` |
| 2026.12.4 | `5501371073e240d0577c82c5558e1020849de6b9d33547cdffd06983b68d5bdc` | `f69e2ed497d2b2254c7646ee985d04c1761a290b6224b03d41bdd62f48490276` |

Run the following checks for each target from a clean checkout. For Git
Bash with native Docker on Windows, use `$(pwd -W)` as the bind mount
source. Pull each pinned index before running the isolated containers.

```sh
for target in '2026.12.2@sha256:03c0f60f78b6957be16883a996aca11ba3b8bb9cdde4110e6f926a85cdcb2c6d' \
              '2026.12.4@sha256:c3df3045f5b54ba0d889fe0f584284fb0c0feb249e2cfd93c1908e831d6cbfea'; do
  export EXPECTED_CORE="${target%%@*}"
  HA_IMAGE="ghcr.io/home-assistant/home-assistant@${target#*@}"
  for test in ha_smoke.py mesh_ha_smoke.py marketplace_smoke.py; do
    docker run --pull=never --rm --network none --memory=1g --cpus=1.5 \
      --pids-limit=120 --cap-drop=ALL --security-opt no-new-privileges \
      --read-only --tmpfs /tmp:rw,nosuid,nodev,size=128m \
      --env PYTHONDONTWRITEBYTECODE=1 --env EXPECTED_CORE \
      --mount "type=bind,source=$(pwd),target=/src,readonly" \
      --entrypoint python3 "$HA_IMAGE" "/src/tests/$test" || exit
  done
done
unset EXPECTED_CORE
```

The integration smoke creates and removes its own disposable environment: its runtime
files are confined to the container's temporary filesystem, its users and
credentials are test-only, and its requests stay on the container's loopback.
The test checks the config flow, static module delivery, authorization, empty
and elevated snapshots, bounded input, replay protection, automation entity
state, Wi-Fi relay input, and unload. Because the container has no external
interface, built-in HA components such as Analytics and Marketplace may log
multicast/network initialization errors; the test does not turn on networking to
satisfy those unrelated components. HA also logs a denied WebSocket request when
the test checks its non-admin account.

The [lifecycle tests](../tests/ha_lifecycle.py) run as part of this smoke.
[Core calls update listeners](https://github.com/home-assistant/core/blob/2026.12.3/homeassistant/config_entries.py#L2897-L2907)
for a rename as well as a settings change. Check that the rename keeps
all 24 events. Hold the reload open across two edits and check the five
[entity states](https://github.com/home-assistant/core/blob/2026.12.3/homeassistant/helpers/entity.py#L1161-L1170)
in Home Assistant. All must be unavailable and all three expiry timers
must stop. A separate test simulates a platform refusing a manual unload
and checks that the readings and timers return with the same sensor
subscription.

For the opt-out test, pause the Wi-Fi cache, inventory and link tasks.
Queue a new sensor, save the change, then change and remove a tracked
sensor before yielding to the event loop. Add another sensor while
Core is waiting to reload. Require zero changes, removals or registry
lookups by the previous observer. All three tasks must be cancelled
before platform unload. A worker thread already reading a driver may
finish its current call. The [worker tests](#wi-fi-inventory-workload)
check where the underlying reads stop. Re-enable observation and check
that only the new sensor subscription is active.

For both power and telemetry, the test holds back the last byte of a
local upload. It changes the key or disables input, then finishes the
upload. Neither change may let the old report reach the new runtime.
These cases passed on isolated Core 2026.12.2 with synthetic readings.

The Marketplace smoke uses Core's real installer and a local catalog/download
fixture for a commit with no release. It rejects a missing repository manifest,
installs the exact component bytes, checks loader discovery, setup and admin
panel registration, then removes the entry, uninstalls and checks a clean file
reinstall. A second fixture uses Core's actual Marketplace WebSocket commands
to add the public repository URL and install the exact source candidate from
its default branch. It replays only public GitHub and catalog transport and
checks the admin, warning, GitHub-connection, and root-manifest gates. Neither
fixture uses live GitHub sign-in, a browser, or a physical receiver.

The [custom-link check](../tests/marketplace_custom_smoke.py) accepts
the setup defaults without any adapters. Wait for the first checks
to finish and verify setup help appears without a meter or power alert.
Remove the entry and repeat setup with one existing synthetic signal sensor.
The test checks the admin sidebar registration, fetches the served module and
reads three summary responses over Core’s WebSocket. A switch to
unavailable must clear the value before the next observation. Run one
observation after the sensor returns. The sensor name and entity ID must
stay private and there must be no power alarm or comparison across the gap.

For the [panel replay](../tests/installed_panel.mjs), use the custom-link
step from [Verification](../.github/workflows/verification.yml) after
`npm ci`. Keep the isolated container and candidate mounts. The step passes
`--panel-replay` output to Node and checks both exit codes.
It checks the served bytes against the panel under test, opens the sensor
report from Overview and follows the same readings through two refreshes
and back. The shell holds the synthetic replies in memory. This exercises the real custom
element in a simulated Home Assistant shell. It cannot verify layout,
sign-in, the live store or a person’s understanding.

The separate [release candidate rehearsal](release-readiness.md) installs two
exact source archives as stable versions, exercises Core's failed-install
restore path, and starts a new process to verify the prior entry still loads.
The live-integration smoke also checks that the served panel bytes match its
module URL and that both intake endpoints honor collector key changes.

CI runs the smoke tests on native amd64 and arm64 runners, verifies the
selected Core image architecture, and tests loading without Supervisor.
The mesh smoke injects real ZHA, Z-Wave JS, and Matter cache models with
synthetic readings and a Thread router config entry. It verifies the
admin-only projection and opt-out without setting up a companion or opening
a coordinator, Matter server connection, or network socket to a radio.
The [linked controller case](../tests/mesh_ha_smoke.py) places a device
at position 256 and its controller at 257. The controller must be found
through the link. Remove it and the check must be partial. For Matter,
return an empty list from a populated client. The admin view must show
**Device list unavailable** without measurements or a connection warning.
Restore the list and check all three transports. Inspect
`matter-inventory-large-text-phone.png` for the settings link.
The Marketplace setup fixture also disables optional observation paths,
independent of the main smoke test's default-on managed signal observer.
The main smoke checks bounded discovery, unchanged HA report freshness,
owner eligibility, and cleanup without touching a radio.

The Python suite checks the per-source model, FFT bin positioning and peak hold
with generated I/Q, and streaming control using a driver stand-in (partial
transfers, MTU limits, overflows, timestamp breaks, shutdown, and a blocked
uploader). It also checks channel handling, read-only command allowlisting, RSSI
and aging, survey counter resets, and remote validation. The frontend suite
exercises the sidebar in a DOM without a browser, including the peak toggle, gap
markers, receiver selection, keyboard cursor, Wi-Fi/Bluetooth statistics, stale
and error states, and safe rendering of source names. The HA smoke additionally
checks that a skipped report interrupts the sustained-rise streak and that a
later consecutive run switches the actual HA entity on. This is not a visual
browser pass, a live adapter test, or a real-world detection accuracy/latency
benchmark.

The wideband tests cover both stock CSV dialects, interleaving, bin geometry,
aging from the oldest segment, and bandwidth as a union rather than a span. The
DOM check verifies that the plot has no connecting segments across frequency
gaps and that range zoom works. The real HA smoke starts the bundled CSV bridge
as a child process and verifies the resulting report over the container's
authenticated WebSocket. It checks that even strong sweep data leaves the live
power alarm unavailable when no fixed-band source has reported. The CSV input is
a test fixture; it does not come from a connected RF receiver.

The SigMF suite generates complex tones in every supported encoding, including
both byte orders, and tests absolute offsets, multiple channels, retune
boundaries, malformed metadata, and stale-upload rejection. The isolated Core
test uploads a generated recording through the actual CLI, verifies its time,
peak frequency and power over the authenticated WebSocket, and checks that the
live detector remains unavailable. Separate driver-double tests verify real
DSP using native-sized Soapy buffers, partial reads, wrapper capability, and
reported scale. They do not establish compatibility with a physical receiver.
Clock and burst tests exercise repeated timestamps, missing timestamp flags,
premature burst endings, sustained lag, and non-integral FFT window requests.

The sidebar DOM suite checks navigation, the activity cursor, stale data,
and Wi-Fi charts for both cache readings and inventory-only states. The
Bluetooth fixtures test a new selected advertisement, a retained record,
missing signal values, gaps and expiry. The isolated Core smoke test uses
its actual Bluetooth manager with synthetic scanners. A
GitHub-hosted Chrome job checks desktop and phone layout without contacting
a real Home Assistant instance. The [first run with mesh limit checks](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/50278523980/job/155078548765)
timed out waiting for [New Session](https://www.w3.org/TR/webdriver2/#new-session)
after ChromeDriver was ready. No fixture had run. Only that request now
allows 60 seconds per [blocking operation](https://docs.python.org/3.13/library/urllib.request.html#urllib.request.urlopen)
to accommodate browser startup. It runs once. Other requests keep 15 seconds,
scripts and page loads keep eight seconds each, and the job keeps its
five-minute deadline. A startup timeout still fails the job.

The [desktop scanner filter capture on `69ec0f0`](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52168215883/job/161316883477)
found motion on the frame after the initial animations settled. A
[finished promise](https://developer.mozilla.org/en-US/docs/Web/API/Animation/finished)
only describes one animation. Before checking layout and again before
requesting pixels, the fixture reads the [shadow tree](https://developer.mozilla.org/en-US/docs/Web/API/ShadowRoot/getAnimations)
on each [frame](https://developer.mozilla.org/en-US/docs/Web/API/Window/requestAnimationFrame).
It requires two consecutive frames with no unfinished animation within
1.5 seconds. The browser check starts a second animation when the first
finishes and verifies that a paused animation still prevents capture.

The browser hides and restores each series once
before capturing two further hide-and-restore cycles. This gives both
masked captures the same preceding redraw. All three cycles must preserve
mark bounds and reach the expected visibility. In each comparison, at
least 32 pixels inside the marks must
change by 16 or more on an 8-bit channel and return exactly. No pixel there
may drift by that much on restoration. Small raster differences never count
as evidence of a mark. The browser also inspects a Bluetooth gap and
returns the cursor to the newest check on desktop and phone. Captures
contain only labeled synthetic fixtures. A sensor-only fixture checks
three signed dBm readings on desktop and phone, then follows the shortcut
to the corresponding receiver path and checks focus and visibility.
The mixed Measurements fixture adds 28 embedded layouts across 14 widths
and two text sizes. Check for seven visible rows, usable targets and space
before the next section. On phone and desktop the keyboard exercise
opens each signal report and returns to the value that opened it. Expand
**Compare Wi-Fi readings** and check column alignment across the same
widths. Use Tab, Enter and Escape to inspect the third interface and
return. Its frequency differs from the second by 1 kHz.
The 36-interface fixture adds 28 more embedded layouts. For each Wi-Fi
comparison, check the page range, [44-pixel controls](https://www.w3.org/WAI/WCAG22/Understanding/target-size-enhanced.html)
and row bounds. The keyboard exercise expands the full list, restores
page two and opens the same relay on phone and desktop. See
`wifi-count-pages-phone.png` and `wifi-survey-pages-phone.png`.
The job also verifies the fixture URL and title and checks Chrome's console
for warnings and errors. It opens the [six first-use exercises](evidence/ux-1/README.md#interactive-exercises-for-the-moderator)
as standalone files. The sensor comparison exercise checks that keyboard
focus returns to the same sensor in the expanded list after inspection.
Only main pushes retain the HTML artifact. No
browser test demonstrates participant comprehension.

The [upgrade rehearsal](../tests/marketplace_release_smoke.py) starts
from the released v0.16.0. Use the same two archive mounts and isolated
Core limits as the workflow. Pipe `--panel-replay` into
`node --max-old-space-size=256 tests/installed_panel.mjs --upgrade` with
shell failure propagation. The [panel checks](../tests/marketplace_panel.py)
compare the JavaScript digest for gzip and identity responses and require
an empty 304 on revalidation. Overwrite the panel file only in the
disposable configuration and confirm the registered URL still serves
the module that started with Core.

Verify the [restart transition](scoped-snapshots.md#across-a-marketplace-update),
including the real v0.16.0 rejection and the post-restart sensor gap.
Compare the five registry and entity IDs and device associations with
their pre-upgrade values. Check that a renamed entity keeps its new ID.
Send a synthetic power rise before and after restart, with no panel
connected. Expect a receiver count of zero and an unavailable rise sensor
at startup, then one reporting receiver, a rise and a healthy watch.
Local Wi-Fi and Bluetooth must remain disabled and their counts unavailable.
The sender key goes only through a private pipe to the second Core process.

The [Wi-Fi FFT importer](wifi-fft-recordings.md) is verified against pinned
physical tone recordings and by a separate synthetic upload to isolated Core.
Tests check supported driver grids, binary framing, Linux kernel-filesystem
refusal, peak-relative units in the sidebar, and isolation from live alerts.
None of these tests start a radio scan or configure the receiver.

The receiver-watch tests check never-seen startup grace, exact IDs, slot
reservations, older collector compatibility, delayed and future-dated samples,
and recovery. The isolated HA smoke supplies one-second-cadence test frames,
stops sending them, and waits for the real `state_changed` event before the
ten-second observation tick. It checks that lost coverage switches on without
reporting increased RF power, that a returning receiver clears the watchdog
while its new baseline warms, and that an active deadline is canceled on unload.
This is software timing evidence, not a measurement of over-the-air detection
latency.

The driver inventory tests validate split `GET_WIPHY` request framing and
synthetic multipart replies, including duplicate frequencies, disabled flags,
fractional MHz offsets and mixed driver band labels. The actual isolated HA
snapshot proves that an empty inventory stays empty and that driver metadata
cannot become activity or affect the RF alarm. A delayed inventory query
does not block subsequent Wi-Fi cache reads or re-date their results, and
unloading the entry cancels the pending inventory task. Fixture data is not
hardware evidence. A read-only comparison with `iw phy` can validate a
physical driver without installing or running the integration on that system.

The Wi-Fi link tests use synthetic Netlink data for signed dBm, cumulative
counters, exact station-lookup framing, and rejected mismatched or ambiguous
associations. They check that a roam, channel change, failed check, or counter
reset breaks comparison, and that zero readings remain visible. Isolated
Core exercises the no-interface state, admin snapshot, independent scheduler,
and cancellation on unload. No test drives a working adapter.

Passive relay fixtures use two distinct radio-medium labels. The HTTP and
admin WebSocket smoke prove that the payload reaches the sidebar snapshot,
that replay is rejected, and that it does not produce spectrum or an RF alert.
The smoke also checks the body limit with and without `Content-Length` and
shows that exhausting the telemetry budget does not exhaust the RF budget.
Unit tests cover expiry, rate windows and capacity. DOM tests verify per-metric
units, removal of stale values and the matching help text through expiry.
The hosted phone check uses Tab and Enter to open the guide after the
radio table and checks that only the five reported metrics have visible
explanations. These tests don’t certify the producing radios.

Radio-context tests verify open and closed interval edges, require explicit
bandwidth and a valid time window, suppress future observations and expire
bounded per-source history. The isolated HA smoke posts an in-band and an
out-of-band report after a real RF event; only the in-band window appears in
history, and neither changes the event or alarm. The DOM regression tests
the disclosure and its stability as context arrives. No receiver is opened
to perform the join.

Offline benchmark unit tests exercise whole-topology holdout, disjoint time
windows, gap rejection, unsupported-bin abstention, paired and full-cohort
baselines, and refusal of oversized or non-range archive responses. CI uses
synthetic fixtures for those invariants. See the
[offline loss benchmark](offline-loss-benchmark.md) for the separate
public-data execution and its limits.

The Wi-Fi fallback tests validate actual Netlink message framing against a real
unprivileged Linux control-family dump. Binary fixtures cover BSS signal units,
expiry, signed noise, survey counter deltas, interrupted dumps, denied requests,
and the read-only command allowlist. The isolated HA smoke enables the built-in
Wi-Fi observer on a Core image without `iw` and checks the authenticated
snapshot for the native backend, no invented observations, and relay
compatibility. These checks do not trigger a Wi-Fi scan or imply that the test
container has a physical adapter.

The RF evidence tests exercise the largest change above baseline, contiguous
frequency boundaries, separate simultaneous receiver episodes, rearming, and
rejection of interrupted or peak-only sequences as alert inputs. The isolated HA
test listens for the real event, checks its authenticated history entry, tests
the bundled example automation with and without a recent contact opening, and
confirms that expired telemetry and repeated reports do not emit duplicate RF
events. It uses test measurements and an in-memory contact state, not a
production system.

The evidence export test verifies access with a real admin and a non-admin
Home Assistant session. It compares the trigger's power bins, reference,
peak hold and acquisition metadata before and after the receiver returns on a
different grid. Only retained overlapping telemetry may change between exports;
neither the original automation event nor the detector state changes as a
result. Unload and reload make the old evidence ID unavailable. DOM tests
verify the local JSON blob, a separate save action, keyboard focus, and
discarding an obsolete response. They do not validate browser download UX.

### Failed shutdown

The [Core entry manager](https://github.com/home-assistant/core/blob/2026.12.4/homeassistant/config_entries.py#L1159-L1203)
marks an unload failure as `FAILED_UNLOAD`. The usual unload callbacks
do not run. [Removal](https://github.com/home-assistant/core/blob/2026.12.4/homeassistant/config_entries.py#L2421-L2438)
can still delete the entry. See the [config entry lifecycle](https://contributors.home-assistant.io/core/integrations/config-entries/).

Run the [lifecycle cases](../tests/ha_lifecycle.py) in separate disposable
Core processes. Keep the successful install and removal tests first.

- In the archive fixture, disable the entry while both platforms refuse
  to unload. In the custom-link fixture, remove the entry after unloading
  the binary sensors and declining the rest. Hold three Wi-Fi tasks
  open with five available entities and three active expiry timers.
- Check that observation stops before the platform returns. The panel
  and runtime must disappear, all three reads and timers must stop,
  and no entity may keep a reading. The previous admin connection
  must receive `not_loaded`. Core still requires a restart.
- The direct refusal test in the integration smoke covers a different
  outcome. If Core still has the same enabled entry in `LOADED`, all
  five readings, the existing sensor subscription and timers must resume.

### First-use screens

The [hosted replay](../tests/installed_browser.py) uses the same Core
responses on stable AMD64. It compares both panel digests with the
installer records and opens each version in its own temporary page.
Keep the PNGs for 14 days under `installed-captures`. Do not upload
WebSocket recordings, private settings or the temporary pages.

The [first 360 px check at 0690a3f](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52566530298/job/162647188476)
stopped at the single-sensor overview. Its combined assertion used
zero width as evidence that the measurement shortcut was hidden. A
closed disclosure can retain layout boxes. Check the native open state
and [rendered visibility](https://developer.mozilla.org/en-US/docs/Web/API/Element/checkVisibility)
separately. After expansion require a target at least 44 CSS pixels in
each direction and follow it. Save the failing screen before stopping.

| Journey | Check at 360 and 1360 CSS pixels |
| --- | --- |
| Fresh install | Without adapters, check the visible link to Devices & services, then open Source status. Count entries, including inactive ones. Keep explanations of interface counts and saved mesh data off screen when neither is present. |
| Bluetooth only | Open a zero address count. Confirm one address, a pause with a saved report, the adapter link on removal and new values after return. Go back to the same control. |
| Wi-Fi without saved networks | Start with adapter settings and an empty queue. Check 0%, then 24% busy. Clear both noise and busy time when the survey disappears. Wait for a second reading before showing 37%. Return to the updated Overview meter. |
| Partial mesh coverage | Open the unavailable controller. Let it recover as Matter stops reporting. Confirm that the selection clears. Follow the new issue explicitly and return after both recover. |
| Settings and Events | Preserve the prepared file on an unchanged save. On reload, remove the link, then show an empty history. Review a new event. On loss of access, clear the link and hide the workspace. Let the next successful poll restore the Events tab. |
| One signal sensor, fresh install and upgrade | Show the reading once. Open About these readings, follow the measurement and return to it. Verify that View signal sensors filters the list and Back restores it. Open the count, lose the reading, restore it and return. Check focus after each trip. |
| New tab before restart | Replay the released server’s rejected request and full response. Disconnect, replace the socket and check that scoped summaries resume. Verify both opt-outs and the same sensor journey. |
| Open v0.16.0 tab | Keep the released JavaScript loaded. Verify that unscoped requests show the new sensor value after restart, that the earlier event disappears and that a new power rise is visible. |

This tests Chrome with a simulated Home Assistant shell and transport.
It does not exercise the companion apps, a live account, a real store
download or a participant’s understanding. Never connect this test
to a home or launch it locally.

### Options as Home Assistant displays them

The [upgrade test](../tests/marketplace_release_smoke.py) uses the
[frontend’s options route](https://github.com/home-assistant/frontend/blob/20261125.7/src/data/options_flow.ts)
and the [Core HTTP handler](https://github.com/home-assistant/core/blob/2026.12.4/homeassistant/components/config/config_entries.py).
Check the English warning before submitting. Submit unchanged settings
both with the displayed fields and with whole sections omitted. The
five entity identities, saved receiver, key and event must survive.
Selecting a sensor and turning off its readings should cause one reload.
During that reload, snapshots and event reviews are unavailable. After
it, the old event is gone and the selected sensor remains in the form.
Cancel the reopened form and receive another rise without re-enabling
the disabled radios or signal sensors.

An empty default on an expandable section masked its nested values.
The [frontend initializer](https://github.com/home-assistant/frontend/blob/20261125.7/src/components/ha-form/compute-initial-ha-form-data.ts)
checks for a parent default before initializing children. Calling the
Python validator with an empty dictionary filled the children and missed
the defect. The [Core fixtures](../tests/ha_fixture.py) now inspect the
serialized controls, including suggestions after a validation error.
Keep suggestions distinct from server defaults. Omitting a checkbox
after a failed edit must never silently clear a receiver watch.

Run the [frontend cross-check](../tests/frontend_form.mjs) as in
[Verification](../.github/workflows/verification.yml). It uses the two
actual HTTP schemas in the synthetic upgrade replay, before and after the
edit. The AMD64 runs fetch only four TypeScript files from the pinned
[floor](https://github.com/home-assistant/frontend/tree/da96e343e71a4b6eebcff664a3e6b1eedcc91d48)
or [stable](https://github.com/home-assistant/frontend/tree/fdda759a62a4231de9ece48ba06c7b2d26546ecc)
frontend. Check all file hashes before import and match the installed
package version. The scripts run in Node with read access to those
files and the test. Core has no external network. The browser uses
the resulting WebSocket messages, including two event reviews, a
stopped integration and a refusal sent to a different test account.
This tests the initializer and the sidebar. It does not show how the
whole Home Assistant settings dialog renders on a particular device.

### Home Assistant sidebar and dialog

The [hosted browser test](../tests/frontend_browser.py) signs in to an
[isolated Home Assistant instance](../tests/ha_frontend.py). It uses the
stable AMD64 image and compares the installed component to the candidate
ZIP. The disposable home starts with one selected sensor, an active
receiver watch, a recorded power rise and both local radios disabled.
The [controls](../tests/frontend_controls.js) come from Home Assistant's
own [configuration page](https://github.com/home-assistant/frontend/blob/20261125.7/src/panels/config/integrations/ha-config-entry-row.ts)
and [options flow](https://github.com/home-assistant/frontend/blob/20261125.7/src/dialogs/config-flow/show-dialog-options-flow.ts).

1. Sign in at 1360 px. The [first test](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52589203993/job/162725967456)
   stopped because Home Assistant's [HTTP confirmation dialog](https://github.com/home-assistant/frontend/blob/20261125.7/src/dialogs/http-pending-config/dialog-http-pending-config.ts)
   covered the panel. Check that the only pending change is the new
   test home's listener going from unset to IPv4 loopback. Confirm that
   change in the dialog. Stop on any other configuration.
2. Open **Latest power event** from Overview. Verify the focused
   Events row matches the recorded ID and fits inside the viewport.
   Return to Overview. Open Settings. Require the existing entry's **Configure** button
   and no **Add hub** action. Home Assistant uses
   [`single_config_entry`](https://contributors.home-assistant.io/blog/2024/02/26/single-instance-only-manifest-option/)
   to hide the extra action. The [Core check](../tests/ha_fixture.py)
   also tries a second setup after a fresh install and after upgrade.
   Expect `single_instance_allowed` from Core and the same running entry.
   Open Configure. Check the history warning,
   expand both sections and verify the saved fields. Submit unchanged
   settings. Require the same runtime, event and five entity identities.
   Return to Overview through Home Assistant's sidebar.
3. Resize the same home to 360 px. Allow the desktop sidebar to collapse.
   Within the existing timeout require the phone viewport, visible menu
   button and panel inside the page without horizontal overflow. Open
   the drawer and check that Spectrum Observatory is selected. Home
   Assistant [closes the drawer on a route change](https://github.com/home-assistant/frontend/blob/20261125.7/src/layouts/home-assistant-main.ts#L145-L152).
   Visit Settings, reopen the drawer and return to the panel. Repeat
   the checks by touch. Disable signal strength and submit. Inspect the
   saved options and verify that only this switch changed. Check that
   the old event has gone and the selected sensor remains saved. Use
   Home Assistant’s [Back action](https://github.com/home-assistant/frontend/blob/20261125.7/src/common/navigate.ts#L284-L299)
   after the dialog closes. Require the panel without either the old
   signal or the event preview. Separately, hold Space across a new
   event at 320 px with large text. Only a fresh press should open it.

Run this only in the hosted job. Core runs as a non-root user with
[loopback only](https://docs.docker.com/engine/network/drivers/none/).
The only writable bind mount holds a temporary, owner-only socket for
ordinary HTTP and WebSocket traffic. The runner's [socket proxy](https://manpages.ubuntu.com/manpages/noble/man8/systemd-socket-proxyd.8.html)
listens on a temporary loopback port. The account, configuration, browser
profile and listener last for one test. Keep only synthetic screenshots
after sign-in. Never point either side at a real installation. This
exercise excludes onboarding, discovery, companion apps and hardware.

### Bluetooth on first use

The [isolated scanner fixture](../tests/ha_bluetooth.py) is shared by
the general Core checks and the [installed panel](../tests/marketplace_panel.py).
Core [2026.12.2](https://github.com/home-assistant/core/blob/2026.12.2/homeassistant/components/bluetooth/manifest.json)
and [2026.12.4](https://github.com/home-assistant/core/blob/2026.12.4/homeassistant/components/bluetooth/manifest.json)
both pin `habluetooth` 7.2.1. Its [manager](https://github.com/Bluetooth-Devices/habluetooth/blob/v7.2.1/src/habluetooth/manager.py#L1721-L1726)
selects records from synthetic advertisements. Only the fixture sets up
a scanner. The integration uses [Core’s read-only API](https://contributors.home-assistant.io/core/integrations/bluetooth/#inspect-scanners).
Reject calls to get a scanner, subscribe or look up individual devices.

Compare the entity, snapshot and last activity count at each step.
Expect 0, 1, 1, unavailable and 1. The first report has −42 dBm
received strength and 0 dBm advertised transmit power. Neither value
survives removal. The replacement reports −55 dBm and 8 dBm respectively.
No address or device name should appear in the response. A paused
scanner can still have a recent report. The test does not use a physical
proxy, assess received power accuracy or change any scan settings.

### Wi-Fi on first use

The [installed integration fixture](../tests/marketplace_panel.py)
replays the [five simulated interfaces](evidence/device-compatibility/hwsim.md)
after a fresh setup. It adds a **synthetic** inventory with a single
5,180 MHz channel per adapter and a 23 dBm limit. The operating channel
data on the first interface is also synthetic. The VM supplied no survey.
Use the real Netlink parser and WebSocket projection. Check that opening
the summary never triggers another read.

Keep the access point count unavailable in the history and the entity
throughout. Retain the selected interface as the group rotates. With
the first usable survey, expect −96 dBm noise and no busy percentage.
Two equal busy counters over 100 ms of active time give a valid 0%.
After losing a survey, clear the visible readings and accessible meter
value. Check the power **setting**, the **limit** and the **noise floor**
independently. None supplies a live spectrum reading or an alarm.

The [DOM replay](../tests/installed_panel.mjs) also selects the second
interface and checks its 0 dBm setting. The Core test independently
switches to the simulated local `iw` listing and requires the same
empty backlog without retaining an interval from another reader.

### Mesh networks on first use

The [installation test](../tests/marketplace_panel.py) seeds a disposable
registry with [library models](../tests/ha_mesh.py). No coordinator,
controller or server connects. Three checks, 30 seconds apart on the
integration’s test timeline, follow two Z-Wave JS controllers, ZHA,
an OpenThread Border Router entry and a Matter server.

| What changes | Expected result |
| --- | --- |
| Controller 1 has no driver | Five reports. **View issue** opens Controller 1. Controller 2 still has a zero message count and a saved −95 dBm background reading. |
| Controller 1 recovers and the Matter device list fails | Three reports. Clear the selection without moving focus to Matter. Return to Overview and open the new issue explicitly. |
| Matter recovers | Six reports. Thread, Wi-Fi and Ethernet return. The warning clears. **Overview** leads back to **View diagnostics**. |

Keep the ZHA signal at −68 dBm and its transmit setting at 0 dBm.
The border router entry gives integration status only. Check both
networks’ change histories. No step supplies a spectrum reading or
an alarm. The [browser replay](../tests/installed_browser.py) uses the
same responses at phone and desktop widths. The [refresh tests](../tests/panel/mesh-warnings.mjs)
also change the source, symptom and revision separately between actions.
