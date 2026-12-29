# Scoped snapshots and receiver coverage

Development record for 17 December 2026. Start at `1c26104` with UI-1
already present. The installable version remains unreleased. The public
release is v0.16.0 and the catalog PR still requires review.

## Request contract

Only an administrator can use `spectrum_observatory/snapshot`. Omitting
`view` preserves the old full answer and permits both selectors. With an
explicit view the answer echoes it. A missing detail key means it was
not requested. A requested detail with value null means there is no
current match. Unknown views and mismatched selectors are rejected.

| Workspace | View | Optional selector | Detail key |
| --- | --- | --- | --- |
| Overview, Sources, Events | summary | None | Neither |
| Spectrum | power | source | power |
| Surveys | survey | sweep_source | sweep |

API-1 (`b3d9143`) projects existing caches at one clock pair. All views
retain the alarm, receiver health, source summaries, passive histories,
receiver paths and recent rise summaries. No view initiates acquisition.
Event evidence still requires its own authorized request. The transport
rejects snapshots from a superseded options mapping during reload.

While a power source is learning, its summary includes `baseline_target`,
the number of comparable reports needed. `baseline_frames` counts reports
toward that target. Older summaries can omit the target. The reset reason
stays in the selected power detail.

UI-2 (`fcb5b03`) shares one summary across three workspaces. A change of
view retires the previous UI request while it still counts against the
transport limit. A selection revision prevents the first reply winning
after a round trip through another selection. Only an explicit
`invalid_format` response naming the extra `view` field enables legacy
requests for that connection. This fallback was exercised with a mock
error in the first test. The upgrade rehearsal below now exercises a real
older installation. Roll back the client first if removing the extension.

### Across a Marketplace update

On 29 December the pinned Core 2026.12.2 upgrade reproduced a gap in
that first test. While waiting for restart, [v0.16.0](https://github.com/strmt7/ha-spectrum-sentinel/blob/v0.16.0/custom_components/spectrum_observatory/integration.py)
served the new file at the previous URL. Its WebSocket still spoke the
old protocol. [Core](https://github.com/home-assistant/core/blob/2026.12.2/homeassistant/components/websocket_api/connection.py)
returned `invalid_format` with `not a valid option at 'view'. Got 'summary'`.
The mock used `extra keys not allowed @ data['view']`. The client stopped
before requesting the full snapshot.

Recognize the two specific messages. When the error names a rejected
value, it must match the view actually requested. A permission failure,
unrelated validation error or malformed response never enables the
fallback. The [Home Assistant client](https://github.com/home-assistant/home-assistant-js-websocket/blob/9.9.0/lib/connection.ts)
can reuse one Connection across different sockets. Track compatibility
by socket and keep the two-call limit on the Connection. Retire a late
reply on socket replacement. If the host exposes no socket, clear the
fallback on disconnect.

The [upgrade check](../tests/marketplace_release_smoke.py) supplies the
actual error, full response and post-restart summaries to the
[installed panel](../tests/installed_panel.mjs). The panel must read the
old server, resume scoped requests on the new socket and keep local
Wi-Fi and Bluetooth off. The DOM simulates reconnect. This does not
test a browser left open with v0.16.0 JavaScript after restart.

## Returning to the panel

Switching apps, hiding a tab or leaving the page stops the four-second
poll. The panel retires its pending snapshot and hides the alarm, receiver
watch, update time and four workspaces with current measurements. On return
the status reads **Updating readings…** while waiting for the
next snapshot. An error shows the unavailable state. Receiver and survey
choices survive, and keyboard focus moves to the selected tab if its
control would disappear. The historical Events workspace remains available
to the same authorized viewer. Switching apps alone does not revoke a file
or cancel a pending export. Connection, identity and access changes still
clear that evidence.

A page can be frozen or stored for navigation. The panel listens for
document visibility, freeze and resume, plus the owning window's page
hide, page show and focus events. It removes those listeners on detach.
A resume before page show cannot issue a request while the page is away.
A page show while hidden waits for visibility. Repeated notifications
share one interval and one return request. An old timer callback cannot
start another poll. Retired WebSocket calls still occupy their transport
slots until they settle. The two-call ceiling and selection checks remain
in force.

Some browsers stop advancing the performance clock during sleep. Each
snapshot and export has an eight-second deadline checked against both
performance and wall time. Neither clock can extend the other's budget.
A backward wall adjustment of more than one second relative to the start
also retires the request. This conservative policy can require a retry
after a manual clock change.

The last successful render has its own eight-second timer. A reply
arriving 250 ms after opening the panel expires at 8.25 seconds, even
if the next poll is still pending. That request can finish normally.
Changing the display language doesn’t reset the timer. A newer reply
replaces it. A failed request, hiding the page, losing access or
removing the panel cancels it. Refresh, window focus and tab activation
also check the age in case the browser delayed the timer. Overview, Sources and
Events share one summary. Switching between them can reuse a current
request, even if the previous reading has expired. Entering Spectrum
or Surveys requests only the selected detail. A suspended browser cannot run code,
so these checks take effect when the browser next delivers an event,
timer or response. The Core detector and entity timers run independently.

The DOM tests use controlled time and pending promises. They cover
backgrounding an active alarm, focus, hidden selection, overlapping
lifecycle events, late replies, a stalled performance clock, role loss,
export retention and transport pressure. The hosted Chrome test dispatches
synthetic lifecycle events and checks the live panel's layout boxes before,
during and after a delayed return request. It invokes the display timer
while a second update is pending at 320 and 1360 pixels. Check the
`updating-phone` and `updating-desktop` captures for a clock, a short
waiting message and no previous alarm. It does not exercise OS sleep
or force the browser to put a real navigation into its back/forward cache.

Sources include MDN on [visibility](https://developer.mozilla.org/en-US/docs/Web/API/Document/visibilitychange_event),
[page hide](https://developer.mozilla.org/en-US/docs/Web/API/Window/pagehide_event),
[page show](https://developer.mozilla.org/en-US/docs/Web/API/Window/pageshow_event)
and [clock behavior during sleep](https://developer.mozilla.org/en-US/docs/Web/API/Performance/now#ticking_during_sleep),
plus [Chrome's page lifecycle guide](https://developer.chrome.com/docs/web-platform/page-lifecycle-api).
See the [page receipts](evidence/panel-wake/receipts.json).

This product includes software developed by UncleCode (https://x.com/unclecode) as part of the Crawl4AI project (https://github.com/unclecode/crawl4ai).

## Frozen measurements

Run `python -B -m tests.test_snapshot_views` from the root with Python
3.14.10. Each output tuple contains compact UTF-8 bytes, zlib level 6
bytes, power detail calls and survey detail calls. The table shows the
first two values on Windows. The calls are always 1/1 for legacy,
0/0 for summary, 1/0 for power and 0/1 for survey.

| Synthetic input | Legacy | Summary | Power | Survey |
| --- | ---: | ---: | ---: | ---: |
| Empty | 1208 / 349 | 1199 / 352 | 1210 / 353 | 1211 / 355 |
| Passive history | 13750 / 1221 | 13741 / 1225 | 13752 / 1226 | 13753 / 1228 |
| One full track | 157990 / 1248 | 1539 / 499 | 157992 / 1255 | 1551 / 502 |
| Two tracks | 158421 / 1268 | 1970 / 515 | 158423 / 1276 | 1982 / 517 |
| Full survey | 26494 / 659 | 1572 / 495 | 1583 / 497 | 26497 / 660 |
| Combined | 195818 / 2498 | 14454 / 1487 | 170907 / 2355 | 39379 / 1722 |

For the combined case, opening Overview, switching to Spectrum, then
Surveys, then Events requests 14,454, 170,907, 39,379 and 14,454 bytes
respectively. Moving from Events to Sources before the next poll
adds zero requests. These are fixture payloads without protocol framing.
A single 512-bin track with 48 constant rows shrinks by 99.0% uncompressed
in summary. Repetition compresses exceptionally well. Empty and passive
responses can grow slightly after compression. No wire or latency claim
is inferred.

## Companion and receiver handling

MESH-1 (`22846f5`, UTF-8 correction `4a8e017`) keeps loaded Zigbee,
Z-Wave JS, Matter and Thread router cache rows visible alongside partial
configuration coverage. PATH-1 (`cebd463`) adds local guidance for each
path and separates survey availability by scope. See the [row
semantics](receiver-paths.md). Revert presentation and projection together
if needed. No new polling, driver operation or hardware claim follows.

The [offline training comparison](offline-loss-benchmark.md) in `17817f9`
and [virtual scheduler](../receiver_broker/scheduler.py) in `2e17566`
are independent experiments. Neither is imported by Core. The scheduler
accepts only ready, exclusively granted receive offers with evidence valid
through the requested budget. Aliases share a physical domain. Each domain
has a 5,000 ms cooldown and a conservative budget of 1,000 ms per rolling
60,000 ms. It charges full reservations, rejects active discovery and wake,
and quarantines an unverified or overdue reservation when virtual time
advances. These limits are simulation inputs. There is no live executor,
crash recovery, physical ownership proof or automatic hardware retry.
RX-1, RX-2 and RX-3 stay open. Remove either experiment independently.

## Verification scope

The Windows handoff checks used Node 24.22.3 and Python 3.14.10 with the
same process-local Git environment adjustment as UI-1. Ruff, syntax and
diff checks passed, along with 75 DOM and 274 Python tests. Eight Linux-only
tests skipped. The non-Linux file-access guard passed.

An unprivileged ARM64 Linux process with Python 3.13.5 ran 42 synthetic
tests from the snapshot, mesh, receiver paths, broker, scheduler and
compact model suites. Source modules were staged only in memory. Limits
were 10 CPU seconds, 25 seconds elapsed and 160,000,000 bytes of address
space. Compact byte counts matched Windows. Compressed bytes differed,
for example 1,254 to 496 for the one-track legacy and summary pair.
No live HA configuration, radio, raw samples or customer data were used.

For [cebd463](https://github.com/strmt7/ha-spectrum-sentinel/commit/cebd463702260e8d041cccdadd3569a1aa2df141),
[Verification](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/50151593002)
passed on native Linux amd64 and arm64. Each ran 281 Python passes with
one non-Linux guard skipped, 75 DOM passes, the isolated Core WebSocket
and mixed companion checks and the Marketplace installer and upgrade
rehearsals. All seven hosted PNGs matched the archived candidate hashes.
The captures cover the existing viewports. Row guidance and mixed states
were checked in DOM tests, not by a human assistive-technology study.
[Validation](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/50151593205)
passed all ten HACS checks with zero invalid integrations in hassfest.
Both native builds and the local candidate packer produced source ZIP
SHA-256 `f7d73f066b778f6636d50762ec832f6a2affc36f10ce5eacd1a7707aff2fa6d0`.
Use the linked literal commit when rebuilding. Later documentation changes
alter the source ZIP. Next work is the CORE-1 compatibility matrix and
QA-1 workload, resource and accessibility checks.
