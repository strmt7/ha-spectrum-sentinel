# RF incident review

OBS-3 development record for the telemetry maintainer, 18 December 2026.
[Changes from 7e0d29c through 1315a52](https://github.com/strmt7/ha-spectrum-sentinel/compare/7e0d29c...1315a52).

Open **Events**. When the history includes several receivers, choose a
**Receiver** to see its events. The count shows how many are still in the
list. If the last match drops out while other events remain, the filter
stays in place. Choose **Show all** to see all receivers again.

The newest events appear first. Use the arrows above or below the list
to move through four events at a time. Switching pages keeps your review
open. Closing the review takes you back to its event, even if a new
arrival moved it onto another page.

If Home Assistant is slow to update the list, you can still save a
file you’ve already prepared. The receiver menu, page arrows and new
reviews pause until the list updates.

If the request fails or Home Assistant disconnects, the panel clears
the list and closes the file. When the same session reconnects, Events
uses your last confirmed receiver. A new session, a change of access or
an empty history clears the filter.

Choose **Review event** for one rise. The review describes the prepared
file even if the table refreshes. **Back to review** returns to the file
without requesting it again. **Refresh review** asks Home Assistant to
check for related reports again. The chart keeps your selected frequency
if it is still available. **Last checked** shows when Home Assistant
prepared the file currently available under **Save JSON**. The same
time appears beside the download as **File prepared**. If a refresh
times out, that time stays with the earlier file.

**At detection** describes what Home Assistant could use when it
detected the rise. **Received before detection** means the report had
already arrived. The radio supplies its own end time. If its clock
is ahead, that time can still be in the future. Once the end time
passes, **Last checked** may show a match or another reason the
report couldn’t be used. The original decision stays on screen.

**Unknown status** means the panel doesn’t recognize the result of a
radio check. The report still counts. You can save the original JSON
and read the results the panel recognizes. **No saved radio reports**
means there were no reports at that check.

If opening a review fails, look under the event’s button for the next step.
If a refresh times out or the request is interrupted, the earlier file
remains available while the panel stays connected and the event and your
access are still current. Home Assistant can still report that access was
denied, the integration unloaded or the event disappeared after a timeout.
That removes the affected link. A late reply cannot replace a newer file.

The panel checks the recorded power, baseline, frequency range, timestamps,
capture details and receiver status against the selected event. A mismatch
removes the link. Related radio reports can change between checks.

Select the count under **Related reports** to see the time window and channel.
**Overlap unconfirmed** means a report lacks those details or its
window or channel misses the rise. The reading alone can’t establish
what caused the increase.

When you prepare a file, the panel checks each match against the
reports in that file. A missing or repeated reference, a different
time window or a different channel stops the download and removes
the previous link. Refresh the event list and choose **Review event**
again. Files from v0.16.0 have no review section and still download.

You can close a review beside **Save JSON** or at the end of the report.
With the keyboard, press Escape from the review to return to the same event.
The browser makes one existing admin export request. It clears the review
and revokes the file link when you select **Close review**, the filter
excludes that event, the event leaves history, the session ends or the
viewer changes. Keep downloads private. Existing receiver labels
and timestamps remain in the file.

![Synthetic phone review with a late report and an unknown band](evidence/obs-3/review-phone.png)

## Reading the result

**Spectrum at detection** uses the saved mean and reference arrays. The
cursor starts at the reported event frequency. It moves independently of
Spectrum and never consults a newer reading. The chart is omitted
if the saved grid, units, event bin or power values disagree. Earlier files
without review data remain downloadable.

An exported version 1 file has an additional `context_review` object.
Older files still open for download without the review. The event payload,
historical spectrum, reference, current snapshot and alarm contract stay
unchanged. No additional device input or server-side file is required.

- `at_detection` freezes one reason per retained route at detection.
  Count the results without joining positions across time. The route set
  can change. No extra copies of telemetry values are kept with the event.
- `at_export` has up to eight checks. The reader chooses the shortest
  matching window per source, breaking ties by earliest end. If no report
  qualifies it explains the latest accepted report for that source.
  A match has a zero-based `context_index` into the same file's
  `radio_context`. Exclusions omit names, metrics and medium.
- `received_later` compares admission order with the decision. Equal wall
  timestamps do not erase a later receipt. A previously received report
  can become eligible as its end passes. Producer clocks are not corrected.
  RF measurement, receipt and export times are distinct. Missing sequence
  metadata leaves the window gap count unknown.

The first applicable outcome wins. The time comparison uses the rise's
measurement time t. The frequency comparison uses the strongest held
bin center f. A bin spacing is not an observed receiver bandwidth.

| Outcome | Meaning |
| --- | --- |
| expired | At least 180 monotonic seconds since admission or an observation clock break. Times and band detail are omitted. |
| future_end | The report ends after the review clock. |
| unknown_window | No aggregate duration was supplied. |
| unknown_band | The report lacks either center or bandwidth. |
| outside_window | t falls outside (end − window, end]. |
| outside_band | f falls outside [center − width/2, center + width/2). |
| matched | Both comparisons succeeded. |

The list and review show channel edges in Hz for widths below 1 kHz or
an odd number of hertz. For example, a 1 Hz channel centered on 900 Hz
runs from 899.5 Hz up to 900.5 Hz. The lower edge counts and the upper
one does not. Wider even widths use MHz. Touching only part of the bin
away from its center never qualifies. Missing measurement timestamps are
rejected at admission. When the report has a center frequency without
a width, the review shows the center alone. Percentage readings require
a valid time window. A missing arrival flag leaves the order unknown.
Each source retains at most 32 usable reports plus its latest reading.
A source replacement retires its previous context. A noisy route cannot
evict a different route's reports by filling its own queue. Routes can
share hardware. Neither overlaps nor exclusions establish causation,
independent corroboration or absence of interference.

## Host suspend

Consider a receiver that reported a sustained rise just before the Core
host went to sleep. The integration can no longer confirm the rise when
the host wakes. At the next check it marks that report stale. At the next
entity update the alarm becomes unavailable if no other receiver has a
usable baseline. A configured receiver with a stale report raises the
coverage fault independently. Neither transition emits another rise.

The [shared observation clock](local-wifi-links.md#timing-and-resume)
compares Linux boot time with monotonic time. The event loop also uses
monotonic scheduling, so its ordinary expiry timer alone can miss time
spent suspended. There is no wake lock. Without a readable suspend-aware
clock, existing monotonic deadlines still apply. This check covers the
Core host. Remote collector sleep and producer timestamps remain subject
to the existing cadence, sequence and measurement-age checks.

| Data | Result after a detected interruption |
| --- | --- |
| Fixed-band measurements | Hide peaks, bins and waterfall. Restart learning on the next valid frame. A pending candidate cannot complete its streak across the interruption. |
| Receiver watchdog | Remove stale deadlines. A valid frame restores reporting while the alarm is still learning. An expected ID that has never reported retains its ordinary startup grace. |
| Sweep | Keep the stale source summary. Hide survey segments and peaks until a new report arrives. |
| Radio telemetry | Hide live metrics and expire earlier context reports. A newer report can still qualify for historical review under the normal time and frequency rules. |
| Historical evidence | Preserve the original rise, spectrum, reference and reasons recorded at detection. Recompute export matches from eligible context only. |
| Upload in progress | If the clock changes while reading an authenticated body, return HTTP 408 before admission. Recheck receiver state. Source timestamp and sequence cutoffs are unchanged. |

An expired source can still occupy a slot until its measurement timestamp
is outside the replay window. This prevents a reused slot from making an
older frame eligible again. The integration exports no internal clock
marker.

The isolated Core test in `tests/ha_smoke.py` simulates an interruption
between the HTTP body's two clock checks with an active alarm. It checks
the HTTP response, binary sensors, timer, admin snapshot, evidence export
and event count. `tests/test_power.py`, `tests/test_feed_rotation.py` and
`tests/test_radio_telemetry.py` exercise recovery, replay, rotation and
late matching. These fixtures leave the host awake.

[Python's event loop](https://docs.python.org/3/library/asyncio-eventloop.html#scheduling-delayed-callbacks),
[Python clock definitions](https://docs.python.org/3/library/time.html#time.CLOCK_BOOTTIME)
and the [Linux manual](https://man7.org/linux/man-pages/man3/clock_gettime.3.html)
describe the timing assumptions. [Home Assistant binary sensors](https://www.home-assistant.io/integrations/binary_sensor/)
distinguish unavailability from a negative reading. See the [page receipts](evidence/rf-clock/receipts.json).

This product includes software developed by UncleCode (https://x.com/unclecode) as part of the Crawl4AI project (https://github.com/unclecode/crawl4ai).

## Cost and reproduction

Run the [workload](../benchmarks/radio_context.py) on stdin with Python
-B in both trees using the pinned [verification](../.github/workflows/verification.yml)
workload container, one CPU, 768 MiB, network disabled and read-only mounts.
Each process constructs eight routes with 32 reports each and evaluates
24 rises per repetition. Exclude 10 warmups and measure 200 repetitions.
The older set requires visiting all reports. The timing covers matching
and construction of the selected report dictionaries, excluding fixture
setup, transport, export and browser rendering.

The first implementation exceeded the 20% investigation threshold on
wrong-band queries. The final implementation precomputes doubled channel
edges and the time boundary on admission. Walking backward can stop
once an end predates the rise because admission requires increasing
report times per route. Equal-window ties are independently tested.

| p95 ms per 24 rises, baseline / updated | Baseline first | Updated first | Baseline first |
| --- | ---: | ---: | ---: |
| Recent, matching | 0.6258 / 0.3983 | 0.6241 / 0.3808 | 0.6281 / 0.3672 |
| Recent, wrong band | 0.4021 / 0.2185 | 0.4087 / 0.2240 | 0.4104 / 0.2165 |
| Older, matching | 1.0526 / 0.8254 | 1.0342 / 0.8183 | 1.0433 / 0.8116 |
| Older, wrong band | 0.6017 / 0.4632 | 0.5928 / 0.4668 | 0.5820 / 0.4709 |
| Process peak KiB | 13744 / 13852 | 13624 / 14012 | 13760 / 14012 |

The review object used 1,320 compact JSON bytes with all matches and
1,256 with all exclusions in this fixture. Those are examples, not
size limits. No physical radio or production installation was involved.

## Verification and rollback

At `1315a5207850354917a15ef7e021fcf7372ca608`,
[native verification](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/50239001214)
passed on amd64 and arm64 with 299 Python passes and the non-Linux guard
skipped on each. Windows passed that guard with 291 Python passes and
nine Linux-only skips. All three passed 84 DOM tests. The hosted
phone review and nine earlier synthetic captures matched the first
implementation. [Marketplace validation](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/50239001119)
passed ten checks with zero invalid integrations.

The [Core harness](../tests/ha_smoke.py) exercised non-admin denial,
watchdog expiry without panel polls, late context after grid replacement,
one-event export, 25th-event eviction and the [advisory example](../examples/corroborated_rf_advisory.yaml)
in isolated Core 2026.12.2. The example ignored RF alone. The local
and downloaded implementation archives matched SHA-256
`3a8686a0f1a4c348a3ea72759202d7eff0679295bb04c3ab6d1c6a1f07e929f7`.
[Rebuild](release-readiness.md) at the literal commit. The following
documentation change has different archive bytes.

To roll back the review, omit the extra export field and its panel
section. Keep the matching rules, summary, retained frame, original
event and access checks. No configuration or storage migration is needed.
The next development item is RX-1 software conformance.
