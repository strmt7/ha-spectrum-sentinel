# First-use observation guide

**Status — awaiting an observed session.** Use this guide with a consenting
person who has never used the panel. A scripted run or a walkthrough by
the developer does not count. Use only labeled synthetic scenarios. Keep
the participant away from personal data, live hardware, and production
settings. No account or receiver is needed.

## Before the session

Record the tested commit, view size, text size, input method and scenario
order. Use the matching hosted sidebar captures for a static walkthrough.
On a static image, record where the participant would act and mark navigation
untested. To assess navigation, observe interaction with the same synthetic
fixture in an approved test environment. Keep the fixture label visible.
Record only anonymous outcomes with consent. Do not retain a recording,
names or device details in Git.

## Interactive exercises for the moderator

Use the **Verification** run for the tested main push. Download its
`first-use-exercises-<commit>-attempt-<number>` artifact within 14 days.
Check the full commit against the run and the short prefix in each file's
title. Extract the six HTML files outside Home Assistant. Use only a
reviewed run in an approved isolated test environment. Each file opens
independently without a server or any installation. The person trying
the panel needs only the current exercise on screen. Keep this guide
and filenames for later tasks out of view.

| File | Prompt | Starting situation |
| --- | --- | --- |
| A.html | 1 | Cached diagnostics |
| B.html | 2 | Sensor reports |
| C.html | 3 | Partial coverage |
| D.html | 4 | No observations |
| E.html | 5 | Receiver reporting |
| F.html | 6 | Comparing sensor reports |

Explain that the data are synthetic and time is frozen. Refresh returns
the same snapshot. Settings is unavailable. Use a fresh file for each
task and close it afterward. The files do not record actions. If the
banner is missing or a scenario fails to load, stop and mark it untested.

Explain the purpose, who will see the notes, the deletion date and how
to withdraw before starting. Agree on a private way to identify and
delete the session notes. Participation is voluntary. Stop and delete
the notes on withdrawal. Invite the participant to think aloud and
avoid prompting them toward the expected action. Keep consent records
separate and outside Git. See the [consent guidance](https://www.gov.uk/service-manual/user-research/getting-users-consent-for-research).

## Prompts

Present one task at a time. Ask what the participant expects before they
act. Avoid teaching the labels. Rotate the first scenario between sessions.
Keep the expected observations below out of view. B and F both use sensor
reports. Choose one for first use. If you also run the other, record it as
a follow-up. Ask the second part of F only after the first answer, so the
[task wording](https://www.nngroup.com/articles/task-scenarios-usability-testing/)
doesn't give away how to get there.

1. **diagnostics** — A room sensor has been unreliable. What can you
   tell about its network here? Show where you would check the evidence.
   How recent is the information?
2. **sensors** — You have no extra radio equipment. Find a signal reading
   and show where it came from. Can you tell how much power is present
   across the band?
3. **coverage** — You have two entries for the same integration. Are both
   working? Show what you can still use and where you would investigate.
4. **empty** — A new installation shows no activity. What would you check
   first? Can you conclude the channel is quiet?
5. **live** — What is being measured? How would you tell whether the
   receiver is reporting now? Which part would need a separate host?
6. **comparison** — A housemate is keeping an eye on HA signal 4.
   What, if anything, has changed? Show how you decided. What do the
   times tell you?

   Then ask them to return to the comparison. What can they tell about
   changes in HA signal 6 and HA signal 3?

## Observer key

- For diagnostics, look for a reported channel or signal strength (RSSI) and the matching
  Matter row under Receiver reports. The cache check has an age. The radio
  sample has no known time. A counter range cannot identify the sensor
  or determine its loss rate.
- For sensors, the report belongs to a Home Assistant sensor. A dBm value
  alone does not establish a spectrum trace or an alarm.
- For partial coverage, one ZHA entry retains its saved signal strength. The second
  has a setup error. Look for the entry count and explicit failure on the
  same row. The count alone cannot distinguish a failure from a retry.
- For empty input, configuration and supported bands cannot establish
  channel activity. Check existing sources before adding hardware.
- For live input, identify frequency, units and receiver state. The collector
  is separate from Home Assistant. No participant should change settings.
- For comparison, look for the participant to find HA signal 4 beyond
  the first three sensors and open its report. It fell 13 dB, from
  −92 dBm (48 seconds ago) to −105 dBm (28 seconds ago). The tick marks
  the earlier value. The ages tell you when Home Assistant received
  the reports. The physical measurement times and the cause of the
  change are unknown. On return, HA signal 6 has only one reading to
  check. HA signal 3 has two reports with the same value. Record whether
  the participant distinguishes the two cases.

Optional follow-up to F, after recording the first attempt separately.
Start on **Sources** and ask when the two reports for HA signal 4
arrived. Can the participant find both times and return to the filtered
list? Look for the report age in the matching row. Check the displayed
offset before comparing local times. In UTC the latest report arrived
at 07:59:32 and the previous one at 07:59:12.

For each task, record the first action, interpretation, evidence located,
any help given and the outcome (independent, prompted, missed or untested).
Mark an incorrect inference even when the participant reached the right
page. If someone reads an old cache as live power or interprets missing
coverage as silence, reproduce that path, revise the design, and repeat
with a new participant. Report the sample size and limitations. A single
session can reveal problems but cannot establish population-wide reliability.

## Checking the first action

Earlier versions of C described a failure in the prompt but displayed
only the number of loaded entries. C now shows one explicit setup failure
and a usable reading together. Wi-Fi still provides an independent
reading. **Check integration errors** under Mesh networks goes to the first
confirmed error, ahead of any pending entry. The **Evidence** column keeps
the signal reading. **State** shows the loaded count and the failure. Where
only the missing entry is known, **Check inactive integrations** avoids
guessing why.

D previously offered a primary action that opened an empty Receiver paths
table. **View Wi-Fi bands** now leads to the driver inventory when
there is no stronger observation to inspect. The driver reports configuration.
Channel activity remains unknown. E identifies the receiver host as the
place where the collector runs.

These are design findings from reviewing the synthetic cases. No participant
outcomes are implied. The [moderation guide](https://www.gov.uk/service-manual/user-research/using-moderated-usability-testing)
informs the revised task wording. The [button guidance](https://design-system.service.gov.uk/components/button/)
and [W3C guidance on labels](https://www.w3.org/WAI/WCAG22/Understanding/headings-and-labels.html)
inform the action names.

## Automated checks and research

The hosted fixture exercises a 320 CSS pixel viewport at 125% root text,
including an expired Zigbee row before two Matter reports. It checks
horizontal fit, visible readings and the shortcut destination. The DOM
suite separately checks permission loss, stale data and precedence of
existing history. Neither records a person's understanding.

The prompts follow [GOV.UK moderated testing guidance](https://www.gov.uk/service-manual/user-research/using-moderated-usability-testing).
The UI checks draw on W3C guidance for [reflow](https://www.w3.org/WAI/WCAG22/Understanding/reflow.html),
[focus order](https://www.w3.org/WAI/WCAG22/Understanding/focus-order.html)
and [status messages](https://www.w3.org/WAI/WCAG22/Understanding/status-messages.html).
Keep the existing status region for updates. Move focus only after a request
to inspect a reading. These checks do not certify accessibility.

The hosted check opens all six generated files, follows an evidence
path in each and checks the synthetic label, width and disabled settings
link. A second pass reloads each file, uses WebDriver
[Tab and Enter actions](https://www.w3.org/TR/webdriver2/#actions)
to activate the overview shortcut, and checks the focus destination and
visible evidence without scripted scrolling. The check allows up to 24
Tab presses and tests viewport intersection, including the scrollable
Receiver reports region and the sticky exercise label. In F the check
expands the sensor list, opens the fourth report and uses Escape to
return to that sensor. It cannot establish
that someone would find or understand the control. See the [shortcut
research receipts](shortcut-receipts.json).

Inline script hashes cover the exact script text, including
whitespace, following [MDN's script policy guidance](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Content-Security-Policy/script-src).
The page blocks network connections and reserves scroll space for the
sticky label. Check keyboard focus manually as well, especially with
[overlapping content](https://www.w3.org/WAI/WCAG22/Understanding/focus-not-obscured-minimum.html).
[Exercise research receipts](exercise-receipts.json) cover these sources.

## Multiple Wi-Fi adapters

An inspection choice in Sources used to change the Overview chart.
Selecting an idle interface could hide another adapter's live data.
Overview now chooses the first adapter with usable cached channel counts,
then falls back to busy time, RX or TX airtime, and finally noise. The first
three choices support a chart. Noise alone remains a numerical reading.
The overview count can cover several sources. Each chart names one adapter.
If a source lists more than four interfaces, the overview shows how many
were left out on a separate line. When one interface cannot read its saved
results, the shortcut names it. A repeated name also shows the source ID.
The phone test checks the separation between the notice and shortcut.

Opening **View Wi-Fi** selects that adapter and focuses the Wi-Fi
heading. The individual measurement links still open their own sources.
A refresh preserves a manual selection while that interface remains
listed, even if it becomes stale. Stale values disappear from the chart.

If a selected observer disappears, the inspector clears its readings.
When alternatives remain, a status message explains the missing selection
and the menu retains focus. The inspector resumes when the same source ID
and interface name return unless the user has made another choice. These
labels identify a reporting path and cannot establish physical device
identity. A different viewer or connection starts with a fresh selection.

When the focused channel table or the last observer menu disappears,
focus moves to the explanation in the same Wi-Fi section. If that message
has focus when channels return, the channel table replaces it. Losing a
driver table moves focus to the inventory heading and its associated
status. Removing the entire inventory or link section returns focus to
the Wi-Fi heading. A control that stays visible keeps focus.

The hosted browser exercises these cache and inventory changes at 320
and 1360 CSS pixels. It checks which element has focus and whether the
destination is visible. The regression follows the W3C guidance on
[persistence of focus](https://www.w3.org/WAI/ARIA/apg/practices/keyboard-interface/#discernibleandpredictablekeyboardfocus).

The DOM regression uses identical interface names on two sources. The
hosted phone fixture removes Radio 2 while Radio 1 still reports counts,
then selects Radio 1 with Arrow Down. See the [status and input guidance
receipts](live-recovery-receipts.json) and [focus guidance](wifi-route-receipts.json).
These checks cover keyboard operation and the status element. Screen reader
announcements and first-use behavior still require observation.

Core removes the interface list from an expired report. The dashboard
still has the source ID and last timestamp. Overview counts each stale
source once, even with older reports that retain several interfaces.
The shortcut opens the first stale source. The last report time is
informational. Core controls expiry.

A stale parent status never replaces a saved interface choice. A source
selected while it has no interfaces can resolve to its sole returning
interface. If several appear together, the menu asks for a choice.
The DOM tests exercise both cases, invalid timestamps, missing interfaces
and focus after recovery. The hosted narrow-screen fixture checks a
healthy chart alongside a stale relay and a readable UTC timestamp.

When an interface reports an unavailable access-point cache, the Wi-Fi
summary links to the first affected observer. A survey from the same
interface can still provide noise or busy time. Stale reports, empty
caches and sources without
an interface list contribute nothing to this count. If the shortcut
has focus when the last failure clears, focus returns to the main
inspection action. Opening either view reuses the Home Assistant snapshot.

With several matches, either shortcut narrows **Source** to the affected
interfaces or stale hosts. **Clear filter** appears only when the menu
omits other entries. It returns focus to the same selection in the full
list. The filter also clears on leaving Sources, losing the current
snapshot, recovery of the selected entry or fewer than two matches.
The DOM tests use three missing lists among 36 interfaces and two stale
hosts, one with an older report. The hosted keyboard check opens both
shortcuts, selects the second entry, clears the filter and returns to
Overview at 320 and 1360 CSS pixels.

The hosted mixed-cache fixture uses Enter to select Radio 2 while Radio 1
supplies access-point counts. It checks the surviving noise reading and
horizontal fit at 320 CSS pixels and 125% root text. The
[first capture](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/50354249270)
fit the viewport but split the word “Channel” over three lines. Narrow
Wi-Fi charts now put the meter below the labels. The fixture checks the
rendered word and meter width in addition to page overflow. The interaction follows
[button keyboard behavior](https://www.w3.org/WAI/ARIA/apg/patterns/button/),
[focus order](https://www.w3.org/WAI/WCAG22/Understanding/focus-order.html)
and [reflow guidance](https://www.w3.org/WAI/WCAG22/Understanding/reflow.html).
[Documentation receipts](wifi-cache-receipts.json) identify the sources.
These checks do not establish first-time comprehension.

The [DOM regression](../../../tests/panel.test.mjs) covers a manual idle
selection, stale local data, a relay with two interfaces and removal.
The [hosted browser fixture](../../../tests/sidebar_browser.py) opens noise
on Radio 2, returns to Overview and follows the airtime chart to Radio 1
at 320 CSS pixels and 125% root text. The check uses scripted clicks.
Human observation remains open.

The design draws on W3C guidance for [focus order](https://www.w3.org/WAI/WCAG22/Understanding/focus-order.html),
[consistent labels](https://www.w3.org/WAI/WCAG22/Understanding/consistent-identification.html)
and [meter values](https://www.w3.org/WAI/ARIA/apg/patterns/meter/).
[Source receipts](wifi-route-receipts.json) identify the reviewed pages.

## Operating channel noise

When there are no cached channel counts, busy percentages or RX/TX
intervals to chart, Overview lists up to three interfaces per page.
Each button identifies the source, interface and noise in dBm for its
operating frequency or frequencies. Select it to inspect the report.
When the list changes order, keyboard focus and the return from Radio
sources follow the reading across pages. Changes in noise level keep
the selection. If the reported frequencies or interface markers change,
focus returns to the main source shortcut.

The pager counts interfaces because a [wireless device](https://docs.kernel.org/driver-api/80211/cfg80211.html)
can have several. The list shares its adapter numbers with **Source**
under **Wi-Fi channels**. A local interface can show its reported adapter
number without a separate inventory. If inventory is present, the panel
requires a confirmed match to group the interface. A relay never inherits
a local adapter number. The phone fixture selects the second of two
interfaces on Adapter 0 and checks the same grouping in both views.

Linux reports [channel noise](https://docs.kernel.org/driver-api/80211/cfg80211.html#c.survey_info)
independently of optional timing counters. A single value cannot establish
a [channel interference score](https://wireless.docs.kernel.org/en/latest/en/users/documentation/acs.html#survey-based-algorithm).
The preview displays numbers without a quality scale. The inspector uses
the same formatting and keeps fractional dBm values up to six places.
A tiny negative value that would round to zero has an explicit bound.

The [DOM cases](../../../tests/panel.test.mjs) move the selected interface
from first to last among 36, change a fourth frequency outside the preview
and reuse names after a replacement. [Hosted Chrome](../../../tests/sidebar_browser.py)
checks synthetic readings at [320 CSS pixels](https://www.w3.org/WAI/WCAG22/Understanding/reflow.html)
with 125% root text. It opens the second host’s report, reverses the order
and uses Escape to return to its new page. The embedded panel checks also
cover the two-host layout at 14 widths and two text sizes.
See [source receipts](noise-receipts.json).

## Survey inspection

A multi-range survey used to retain the global peak and timing after zooming.
The DOM regression uses overlapping segments of different resolutions and
checks the selected range's coverage, strongest bin, time and slider after
polling. The cursor follows a bin when its power changes or an unrelated
segment arrives. It resets to the visible peak when its own segment
changes grid. A selected gap survives only while both edges and the
cursor still match. **Clear gap** removes the outline.

The hosted `survey-phone.png` fixture uses 320 CSS pixels and 125% text.
It checks the gap pattern, gap width, initial peak and focus. A WebDriver
Home key must move the measured-bin control to 90.5 MHz. The fixture checks
that each reading and its unit fit on one line. The selected-range capture
`survey-range-phone.png` must show eight bins and a 92.5 MHz peak after
zooming into the lower band. This synthetic
test cannot establish whether a first-time user understands missing coverage.

The design follows W3C guidance on [chart descriptions](https://www.w3.org/WAI/tutorials/images/complex/),
[patterns alongside color](https://www.w3.org/WAI/WCAG21/Techniques/general/G111)
and [control labels](https://www.w3.org/WAI/tutorials/forms/labels/).
See the [survey research receipts](survey-receipts.json).

### Survey peak and return

[FieldFox peak search](https://helpfiles.keysight.com/csg/C_Series_FieldFox_WebHelp/Chapter_8_Data_Analysis_Features.htm)
informed the single jump to the highest point. Only the displayed range
or isolated segment participates. Equal peaks follow the feed's first
maximum in segment order. The [button name](https://www.w3.org/WAI/WCAG22/Understanding/label-in-name.html)
starts with the visible power and frequency. Both actions place keyboard
focus on the frequency slider.

At 320 and 1360 px the browser test starts at 106.25 MHz, marks a gap,
jumps to 111.5 MHz with Enter and returns with Space. At 320 px it also
moves between two readings at 91.5 MHz. See `survey-peak-phone.png` in
the matching hosted run. The DOM tests check that a 4,096-bin survey
keeps the same trace and sends no extra requests. A changed grid,
receiver, range, isolation, timestamp or power at either endpoint clears
the return action, as does manually selecting another reading. A new
maximum elsewhere also cancels it. These are synthetic checks.

### Overlapping survey segments

Two segments can cover the same frequency. Even timestamps can coincide,
as illustrated by the timestamp option in [hackrf_sweep](https://github.com/greatscottgadgets/hackrf/blob/main/host/hackrf-tools/src/hackrf_sweep.c).
Use the segment and its original bin position to preserve selection while
isolating a trace and returning. The cursor follows a position on a stable
grid as fresh data arrives. A change to the source, unit, backend, selected
range or isolated segment grid resets isolation. Adjacent ranges sharing
only an edge need no isolation.

The phone fixture has two 91.5 MHz readings. Left moves from −40 dBFS to
−51 dBFS. Tab and Enter isolate the four-bin segment and another Enter
restores the combined six bins. The strongest visible reading changes,
while the cursor stays at −51 dBFS. The DOM check covers polling, gap
restoration, changed geometry, focus and zero extra requests.

The [button guidance](https://www.w3.org/WAI/ARIA/apg/patterns/button/)
informs the changing action label. The button follows the
[slider](https://www.w3.org/WAI/ARIA/apg/patterns/slider/) in
[focus order](https://www.w3.org/WAI/WCAG22/Understanding/focus-order.html).
The segment number and edges identify traces without depending on
[color](https://www.w3.org/WAI/WCAG22/Understanding/use-of-color.html).
See [source receipts](overlap-receipts.json).

### Power references and bin widths

A valid 1 Hz separation used to display as 0 kHz. The live chart now uses
Hz below 1 kHz and retains fractional spacing. The unit caption distinguishes
digital full scale, a source-specific reference and reported dBm. The
[UHD power manual](https://files.ettus.com/manual/page_power.html) describes
how a calibrated reference connects dBFS and [dBm](https://en.wikipedia.org/wiki/DBm).
The panel does no conversion and cannot verify an external calibration.

For surveys, divide each segment's span by its own bin count. Preserve
that width with the reading through frequency sorting, overlap and zoom.
The phone fixture spans 500 kHz, 1 MHz and 2 MHz bins. Selecting the
uniform lower range removes the mixed-width guidance. Compare reported
noise only with matching receiver and processing settings. Grid width
alone cannot establish equivalent noise bandwidth. See the [SciPy signal
tutorial](https://docs.scipy.org/doc/scipy/tutorial/signal.html) and its
[power scaling equations](https://docs.scipy.org/doc/scipy/reference/generated/scipy.signal.periodogram.html).

The [research record](power-units-receipts.json) excludes an Analog Devices
HTTP 403 and a Keysight extraction error despite its HTTP 200 response.
After tightening the extraction check, the crawler returned substantive
UHD and SciPy pages. No error page supports the display rules.

## Survey source recovery

The panel keeps a manually selected source ID when a sweep expires or leaves
the bounded cache. It clears the trace, readings and cursor. The empty state
distinguishes a stale report from a missing source. The usual polling interval
continues. When another receiver has a current survey, **View** followed
by its ID keeps that receiver selected. **Follow latest** switches to
automatic selection and can change receivers as new reports arrive.
Both actions return focus to the selector. If the named action changes
while focused, focus returns to the selector before the old button disappears.
An ID may be reused by a collector, so this choice cannot prove physical identity.

The DOM test covers a mismatched reply, eviction, return, switching and
viewer change. The isolated Core check requests a missing ID alongside a
current survey. The hosted `survey-stale-phone.png` fixture tests expiry with
another receiver present. Enter on **Follow latest** must restore automatic
selection. Enter on **View studio** must select `studio` and show all its bands.

Design references include W3C guidance on [status messages](https://www.w3.org/WAI/WCAG22/Understanding/status-messages.html),
[focus order](https://www.w3.org/WAI/WCAG22/Understanding/focus-order.html)
and [keyboard focus persistence](https://www.w3.org/WAI/ARIA/apg/practices/keyboard-interface/).
See the [source review](survey-recovery-receipts.json). Browser checks alone
cannot establish screen reader behavior or first-time comprehension.

## Receiver coverage

Overview and the receiver selector combine the power summary with expected
IDs from the receiver watch. An ID appears once, with exact case preserved.
Overview shows shortcuts for multiple receivers. A single receiver gets a
shortcut while waiting, learning or overdue. Each control identifies the source and its state
in text. The range spans the first and last reported bin centers. It says
nothing about sensitivity, gaps in time or frequencies between bins.
Overdue receivers show the age of the last reading when known. Their old
frequency ranges disappear. The monitor count includes receivers checking
a possible rise. A sustained rise always takes priority. The denominator
counts the union of reported and expected IDs. The separate health message
counts only expected receivers and includes reporting receivers still learning.

The panel takes startup, missing and paused states from Core. It runs no
second timer. It distinguishes waiting after a reload from a missing report
that warrants checking the sender and its exact ID. A paused input can leave
a remote sender running. In line with [W3C feedback guidance](https://www.w3.org/WAI/WCAG2/supplemental/patterns/o4p10-status-feedback/),
the [status message](https://www.w3.org/WAI/WCAG21/Understanding/status-messages.html)
updates in place. The hosted `missing-receiver-phone.png` check selects
a never-seen ID alongside a live receiver at 320 CSS pixels. The isolated
Core check selects a waiting ID and verifies it has no power detail.

The controls use [native buttons](https://www.w3.org/WAI/ARIA/apg/patterns/button/)
in [name order](https://www.w3.org/WAI/WCAG22/Understanding/focus-order.html).
They [retain focus](https://www.w3.org/WAI/ARIA/apg/practices/keyboard-interface/)
through refreshes. If a focused shortcut disappears, focus moves to Explore
live spectrum. Selecting a source requests only that receiver's detail.
The hosted `receiver-coverage-phone.png` check exercises Tab and Enter
on a stale source alongside learning and monitored ranges. DOM checks cover
source changes, selection, disconnection and removal. All fixtures are synthetic.

## Receiver ID guidance

Setup and options give a [format example](https://www.w3.org/WAI/WCAG22/Understanding/labels-or-instructions.html)
and [identify](https://www.w3.org/WAI/WCAG22/Understanding/error-identification.html)
the receiver field. The [correction](https://www.w3.org/WAI/WCAG22/Understanding/error-suggestion.html)
depends on the first failed check for total length, count, blank elements,
ID syntax or duplicate IDs. Core tests check that invalid setup keeps the
submitted list available for editing, clears the key field and leaves a
previous configuration active after an invalid options submission.

For a missing ID, the sidebar compares the spelling with current source IDs.
A hint appears only for one expected ID and one reporting source that differ
solely by capitalization. An intentionally watched pair, multiple possible
matches, stale data and the startup grace period suppress the hint.
It cannot diagnose a rejected report that never entered the summary.
The IDs remain distinct. The browser never changes the watch or links
physical devices. The hosted `receiver-id-phone.png` case keeps the fault
visible and the missing ID selected despite a similar live source.

On **Spectrum**, compare **Expected ID** and **Sender ID**. An underline
marks each difference so the comparison also works without color. The
named **View** button opens the possible match. **Select automatically**
still prioritizes a sustained rise on any receiver. **Review receiver IDs**
opens the integration page. Use **Configure → External receivers** to edit
the list. These separate actions follow the [Home Assistant button guidance](https://contributors.home-assistant.io/design/components/button/)
and [W3C guidance on link purpose](https://www.w3.org/WAI/WCAG22/Understanding/link-purpose-in-context.html).

The [panel tests](../../../tests/panel.test.mjs) add a third receiver
with a sustained rise, then introduce another possible match while the
named shortcut has focus. The shortcut must disappear without switching
receivers. [Core feed tests](../../../tests/test_receiver_health.py)
keep both spellings separate after the expected sender returns. At 320 px
the [browser checks](../../../tests/sidebar_browser.py) exercise two
32-character IDs and capture a paused watch in `receiver-paused-phone.png`.
Opening settings cannot start a sender.

## Watch removal and input revocation

A saved list supplies the default when the external receiver section is
collapsed. Home Assistant's [text selector](https://github.com/home-assistant/frontend/blob/dev/src/components/ha-selector/ha-selector-text.ts)
can report an empty optional value as undefined. The [form](https://github.com/home-assistant/frontend/blob/dev/src/components/ha-form/ha-form.ts)
propagates that value and [Core defaults](https://contributors.home-assistant.io/core/integrations/flow-steps/#defaults-and-suggested-values)
can put the saved list back when the field is omitted. The explicit clear
control appears only when there are saved IDs. It defaults off, takes
precedence over the text field and is never stored in the entry.

The [options flow](https://contributors.home-assistant.io/core/integrations/options-flow/)
saves the full set of preferences. An explicit switch from enabled to
disabled revokes input even when the submitted watch list fails ID validation.
In that case the last saved IDs remain unless the clear control is selected.
Setup, ordinary edits, rotation and re-enabling still validate the list.
An invalid submission during rotation leaves existing settings active.

The isolated Core test combines invalid IDs and an autofilled key with
disablement, checks both routes after reload, requires an explicit key to
resume and clears the watch while keeping the feed enabled. It then saves
a new watch. The cold restart test checks that a collapsed form preserves
the migrated list with the clear control off. These exercise Core forms
and synthetic senders. They do not operate an installed receiver service.

## Concurrent options

An [options flow](https://contributors.home-assistant.io/core/integrations/options-flow/)
saves a complete set of preferences. Core 2026.12.2
[replaces changed mappings](https://github.com/home-assistant/core/blob/2026.12.2/homeassistant/config_entries.py#L2867-L2870)
and [commits a successful form](https://github.com/home-assistant/core/blob/2026.12.2/homeassistant/config_entries.py#L4180-L4218).
Spectrum Observatory retains the original preferences object for each open
form, including through validation retries. If that object has been replaced,
the form [stops](https://contributors.home-assistant.io/core/integrations/flow-steps/#abort)
with a [translated reason](https://contributors.home-assistant.io/core/integrations/translations/).
No submitted values are included in the message. Reopen options to review
the latest state and submit again. This rule also applies to a stale request
to disable input. A conflict leaves the latest settings in force.

The isolated Home Assistant checks submit older forms after rotation,
disablement, restoration of identical values and watch replacement. A
delayed reload exercises opt-outs after the options commit and before the
old runtime unloads. A second form saving unchanged options leaves the
first usable. These checks cover Core's in-process flow manager and
supported entry updates. They do not simulate browser autofill behavior.

## Baseline learning

During learning, the selected power detail includes the detector's frame
target and a reason code. On first use the panel explains when rise detection
begins. A changed frequency grid, unit, session, power reference or capture
profile takes precedence over a break in observation continuity or expiry.
The first applicable reason explains why comparison stopped. It cannot
identify a physical cause. A sequence gap alone clears a detection streak
and keeps the baseline. The reason and target disappear from detail once the
baseline is ready. Older detail responses retain the eight-report target.

Overview uses a [labelled progress bar](https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Elements/progress)
for each learning receiver with a valid count and target. It never assumes
a target for older summaries. The count stays visible in the shortcut and
updates in place. If the only receiver finishes learning while its shortcut
has focus, focus moves to the Spectrum button.

Spectrum shows the same progress for the selected receiver. When
automatic selection changes receivers, the label, count and target follow
the new reading. Missing or invalid counts remove the bar. At 320 CSS
pixels and 125% text, the hosted check verifies the alignment of the four
values, including the unit on the peak frequency, and a 44 px minimum
target for moving the cursor to that frequency.

The [W3C status technique](https://www.w3.org/WAI/WCAG22/Techniques/aria/ARIA22.html)
informs the atomic status message. The changing count stays outside it to
[limit repetitive announcements](https://www.w3.org/WAI/WCAG21/Understanding/status-messages.html).
The DOM test checks node stability. The hosted `baseline-phone.png` check
uses three synthetic reports, a changed power reference and a live trace
without a baseline curve. Isolated Core checks the reason and absence of
the reference ID. These checks do not establish screen reader behavior or
user comprehension.

## Live receiver recovery

The panel keeps an explicit power source ID through stale readings and
removal, within the current viewer and connection. A stale selection clears
the trace, peak, cursor and waterfall. When another receiver reports, the
panel offers two choices. **View** followed by a receiver ID keeps that
receiver selected across updates. **Select automatically** follows the
current priority, starting with sustained rises. If a new report replaces
the focused shortcut, focus returns to the receiver picker. The overall rise indication still reflects
all monitored receivers. It names a single elevated source or reports the
number of elevated sources. A returning ID does not verify physical identity.

The DOM suite exercises receiver priority, missing and contradictory replies,
recovery and legacy servers returning both charts. The scoped client keeps
only the active detail, so a live cursor cannot update a survey marker.
The isolated Core test requests an absent receiver during a sustained rise.
The hosted `live-stale-phone.png` scenario shows a stale receiver alongside
a rise elsewhere. Enter must restore automatic selection, selector focus
and the current receiver's trace and waterfall. In `missing-receiver-phone.png`,
Enter on **View studio** must select `studio` explicitly and show its trace.
The DOM test also changes the receiver priority while the shortcut has focus
and again after selection. The hosted phone test checks two 32-character IDs
before and after the switch.

The receiver and frequency range pickers use the same wrapping labels as
Wi-Fi link selection. Each native select covers its full visible label.
Only the select is exposed to assistive technology. Check that the selected
ID and its status stay visible at 320 px with enlarged text, including
while the detail request is pending. A removed selection keeps its
unavailable status until the reader changes it.

### Live frequency comparison

Without a receiver, open **Show sample** and set a marker on the peak.
Press Home. In the example the first bin is 12.9 MHz lower and 27.2 dB
weaker. Check that the simulation label stays visible and that Escape
clears the marker. With a receiver, check the following separately.

1. Pin an older report under **Power over time**. Return to the live
   peak and select **Set marker**. Look for the diamond on the mean trace.
2. Use Home to move the cursor to the first bin. Compare the two latest
   means. The time picker should still show the older report.
3. Tab past **Clear marker** and press Enter on the underlined frequency.
   Check the cursor returns to the marker and the time stays pinned.
4. Return to the first bin and choose **Clear marker**. Check the cursor
   stays at the first bin.

The [marker comparison](https://helpfiles.keysight.com/csg/89600B/Webhelp/Subsystems/gui/content/markers_position_markertype.htm)
uses the same trace for both points. Only the frequency stays fixed.
The latest means can change. Neither peak hold, the learned baseline
nor a historical report supplies either value. The [slider value](https://www.w3.org/WAI/ARIA/apg/patterns/slider/)
includes the visible comparison. Ask which readings changed and why.

The browser checks use the 15th report, 16.625 MHz of separation and a
26.1 dB difference. See `marker-phone.png` and `marker-desktop.png`.
The DOM checks cover a new report, equal means, changes below 0.1 dB,
locale changes and clearing on a stale report or a change of receiver,
grid, unit, workspace or access. No marker is stored in Home Assistant.

### Waterfall inspector

On the phone layout, press Shift+Tab from **Report time** and activate
**Show gap**. In `waterfall-gap-phone.png`, report 19 follows two missing
windows. Check that the selected frequency stays put and focus returns
to **Report time**. Use **Next gap** when several breaks are visible.
Only gaps after the pinned reading count toward its comparison with the
latest report. The session total can include older breaks that have
already scrolled out of view. Compare [Grafana’s handling of missing
values](https://grafana.com/docs/grafana/latest/visualizations/panels-visualizations/visualizations/time-series/)
and the [W3C guidance on text equivalents for charts](https://www.w3.org/WAI/tutorials/images/complex/).

Select a frequency, then choose a timestamp under Power over time.
Row 1 is newest. The selection follows the measurement timestamp through
incoming reports. If that timestamp disappears, the reading and dot
disappear and the selector offers recovery. A receiver, grid or unit
change restores **Follow latest**. The live trace continues independently.
Press Tab from a pinned report, then Enter on **Show latest**. The report
picker should regain focus and the frequency should stay put, even if the
selected report has expired. The shortcut reads the existing history and
doesn’t ask the receiver for another sample. Compare Grafana's
[time and refresh controls](https://grafana.com/docs/grafana/latest/visualizations/dashboards/use-dashboards/#common-time-range-controls).

When a clock change or midnight falls between the oldest reading and the
current check, look for a date and UTC offset. Check the full timestamp
below the picker on narrow screens. Fractional times include milliseconds.

Pin an older report and move the frequency cursor. The live reading is
marked **Latest**. The comparison below the picker subtracts the pinned
mean from the latest mean at the same frequency. The difference is in
[dB](https://en.wikipedia.org/wiki/Decibel), even when the displayed level
is in dBm or dBFS. This compares two readings within one receiver track.
A change in capture reference starts a new track. If the newest history
row and live reading disagree at this frequency, the comparison disappears.

Use the 512-bin DOM fixture to compare two neighboring bins in a single
column. The selected mean can be lower than the maximum used for color.
Another fixture checks missing windows before a report, expiration,
focus recovery and clearing on a receiver change. The phone test uses End
to reach the oldest of 28 rows and checks the dot on the frequency cursor.
The reader uses the existing snapshot and issues no additional requests.

A row combines neighboring cells with the same fill into one
[SVG rectangle path](https://www.w3.org/TR/SVG2/paths.html). The 192-bin,
28-report example in `tests/sidebar_preview.html` went from 3,584 rectangles
to 942. Each column still shows its own maximum. The DOM suite checks
every column against the source values in a 48-report, 512-bin fixture,
including uniform rows and alternating colors. The rectangle count
measures drawing commands, not elapsed time or memory use.

The [W3C chart guidance](https://www.w3.org/WAI/tutorials/images/complex/)
informed the textual alternative. The [slider pattern](https://www.w3.org/WAI/ARIA/apg/patterns/slider/)
and [seek example](https://www.w3.org/WAI/ARIA/apg/patterns/slider/examples/slider-seek/)
inform the frequency control's spoken value. The report selector uses a
native select with the reading as its description. [Source receipts](waterfall-receipts.json)
record the review. Screen reader and participant checks remain open.

The live waterfall labels elapsed time at the snapshot clock. A delayed
latest frame retains its age. The desktop browser test checks the left edge
of both age labels and compares the cursor with the highest point in the
rendered mean trace. The fixture derives its peak from the latest values
because the baseline can shift the maximum away from the simulated tone.

References include W3C guidance on [predictable input](https://www.w3.org/WAI/WCAG22/Understanding/on-input.html),
[status messages](https://www.w3.org/WAI/WCAG22/Understanding/status-messages.html)
and [keyboard focus](https://www.w3.org/WAI/ARIA/apg/practices/keyboard-interface/).
See the [source review](live-recovery-receipts.json). These are automated
checks. The observed exercise remains open.

[Research receipts](receipts.json) identify the isolated robots-checked
HTTP extractions and SHA-256 digests of the local provider records.
This product includes software developed by UncleCode (https://x.com/unclecode)
as part of the Crawl4AI project (https://github.com/unclecode/crawl4ai).
