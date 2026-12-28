# Sidebar design

Spectrum Observatory has one dark interface. Home Assistant controls its
own sidebar, dialogs and integration settings. The panel keeps the native
menu, text scaling and keyboard navigation. It loads no external resources.

## Layout and typography

Keep the header, navigation and data aligned to the same [Home Assistant
content width](https://contributors.home-assistant.io/design/foundations/layout/).
At desktop size the content can span 1,280 px plus the host gutters.
The available panel width determines when columns stack. Within Radio
sources, each section also adapts to its own width. This matters when
a Wi-Fi table shares a large window with Bluetooth.

The [Home Assistant type scale](https://contributors.home-assistant.io/design/foundations/typography/)
sets the reference sizes. At default zoom use 24 px for page headings,
16 px for section titles, 14 px for body text and 12–13 px for captions,
timestamps and short guidance. Keep primary controls at least 44 px tall.
Use [contrast and focus cues](https://contributors.home-assistant.io/design/foundations/accessibility/)
on both dark surfaces, with distinct shapes and labels for chart series.
Preserve forced colors and reduced motion.

The [hosted browser test](tests/sidebar_browser.py) varies the panel
from 320 to 1,920 px in a fixed desktop viewport. It checks the five
workspaces at default and enlarged text sizes. The synthetic host
deliberately sets different browser and Home Assistant color preferences.
See the [source records](docs/evidence/dark-panel/receipts.json).

## Report navigation

**Jump to** lists visible reports on Sources. Enter moves
focus to the selected heading. Press Escape in the list to close it.
At a report heading, use **Sections** or Escape to reopen the list
at the original shortcut. A report opened from Overview has an **Overview**
button instead. Keep the return action in the page flow so it can wrap
at large text sizes without [covering a focused control](https://www.w3.org/WAI/WCAG22/Techniques/failures/F110).

Keep each report's return destination independent. For instance, a user
can follow a scanner report back to Bluetooth and then return to the
section list. When a measurement opens a table directly, Escape on
the table returns to the original value. Search, filters and comparisons
handle Escape first. If an adapter changes while a report is open, return to a
visible heading or the main action on Overview. See the guidance on
[in-page navigation](https://designsystem.digital.gov/components/in-page-navigation/)
and [keyboard focus](https://www.w3.org/WAI/ARIA/apg/practices/keyboard-interface/).

In Receiver reports, use the cell gutter for a visible focus outline
around unpadded links. Keep two pixels between the text and the ring.
Check both edges of the scroll area and the space below the sticky header.

## Workspaces

| View | Primary question | Primary output |
| --- | --- | --- |
| Overview | What's reporting? | Nearby activity, signal readings and a shortcut to the source |
| Sources | What's available? | Channel, link, Bluetooth, mesh and receiver reports |
| Spectrum | What's being measured? | Trace, baseline and waterfall |
| Surveys | What did we record? | Measured bins, times and gaps |
| Events | What changed? | Measured rises and related reports |

Keep Sources next to Overview so checking a device takes one step.
Use [manual tab activation](https://www.w3.org/WAI/ARIA/apg/patterns/tabs/examples/tabs-manual/)
because the receiver views can require a network request. Left, Right,
Home and End move focus. A light outline marks the focused choice and
the teal underline stays on the open view. Enter or Space opens the
focused view. Escape returns focus to the open tab. Keep one keyboard
stop when entering or leaving the list. Keep full labels when
space is tight. Remove icons and reduce padding before adding
[scroll buttons](https://ux.redhat.com/elements/tabs/guidelines/#overflow).
If a focused scroll button disappears on resize, focus follows the active
tab. Selecting the active tab again leaves the current report intact.

When tabs overflow, **All views** gives each destination a name and a
short description. Use the existing summary for live power availability,
recent surveys and the full event count. Never send another request to
fill the menu. Update the descriptions without replacing buttons or
moving focus. Hide counts when readings expire or the account changes.
The list sits below the tabs so it can grow with the
text without covering a report. Build the shortcuts from the tabs and
mark the current page with a check. Escape returns to **All views**.
Choosing a view moves focus to its tab. If all tabs fit after a resize,
close the list and move focus from a disappearing control to that tab.

Overview, Sources and Events share a summary. Moving between them
reuses that snapshot. Entering Spectrum or Surveys requests only
the matching detail. Returning to a summary requests no measurement arrays.
A scope change hides the previous chart until the new reply arrives.
Hidden documents stop polling. A server explicitly rejecting the view field
can use the legacy request for that connection. Status and the
refresh action remain reachable from every workspace. Side-by-side plots
and source information stack inside the available Home Assistant panel width.

## From snapshot to chart

A pure observation model selects current sources before rendering. The
Wi-Fi inspector and overview share adapter and survey interpretation.
Each reported field points to one supporting source, even if a different
adapter is selected. Keyboard focus survives refresh or returns to the
overview action when the reading expires. Bars share column tracks so
digit counts cannot change the comparison scale. No extra polling is needed.

Give the first available sensor, access point, Wi-Fi link and Bluetooth
scanner readings separate rows in **Measurements**. Each shortcut names
its source, value and unit. Name the statistic when it matters. Link to
the separate readings when showing a single number would combine channels,
scales or receive chains. If all four are absent, mention signal strength
once. Follow the [Home Assistant entities card](https://contributors.home-assistant.io/design/dashboards/entities-card/)
layout and include the [visible value in the button name](https://www.w3.org/WAI/WCAG22/Understanding/label-in-name.html).

Keep the first Wi-Fi busy time and noise shortcuts independent. When
there are more readings, group them by source and interface in **Compare
Wi-Fi readings**. Skip the extra control if the noise list already covers
them. Keep each frequency with its source as the panel narrows. A changed
frequency or interface revision retires that row, even if its name stays
the same.

The saved result counts and the busy time and noise comparison each
have their own page. Use the same three-row controls as the noise list
and offer **Show all** so users can compare distant rows. Derive totals
and shared labels from the complete report. A refresh follows the focused
row or the row that opened the inspector across page boundaries. If the
list shrinks to one page, move focus from a retired control to the
comparison heading.

When a Wi-Fi report leaves out interfaces, keep the total visible even
when the details are closed. Show one affected host per page so its four
reported interfaces stay together. The host name, fraction shown and
interface status must fit in the Sources column at enlarged text sizes.
Keep that page independent of the two measurement comparisons.

When the driver inventory is the only Wi-Fi evidence and no reading or
setup action takes priority, the overview leads to the band list. It keeps
configuration separate from channel activity. An unloaded mesh entry has
its own shortcut so it stays reachable alongside working sources. Only an
explicit setup error justifies the failed setup label.

## Visual language

Teal marks Wi-Fi counts or received power only within their separate scales,
plum marks Bluetooth and optionally displayed peak power, and amber marks a
sustained rise. Legends, line patterns, and status text never depend on color
alone. Tabular numbers, quiet rules and flat surfaces keep data readable.

## Event review

Show the saved spectrum and related radio reports together when the review
has enough space for both. The time of the measurement and the time it
arrived stay separate. Keep the report list after the chart in reading
order, including when a narrower panel stacks them. A report that arrived
later cannot explain what was known at detection.

Show the newest four events first. Keep the range and arrows at both
ends of the list so a phone user can continue from the last row. Filter
the entire history before paging. The prepared file keeps its receiver,
event time and preparation time beside **Save JSON** during a retry.

## Honest charts

- Use the panel caption size for axis labels. Measure the formatted values
  inside the chart, including decimal separators and the time of day.
  Leave space between labels by removing quarter marks first, then the
  midpoint. If even the two ends are too close, give them separate lines.
  Keep the original precision and the same drawing area for picking a bin.

- The overview uses exact observed counts. Missing samples break the trace.
  Use zero only when reported. Keep the cursor on the same recorded check
  when the reader changes which counts to show. Keep the
  full time window and a zero baseline. Scale the vertical axis to the
  visible counts. Wi-Fi totals can include duplicates across sources.
- Omit a line when the whole window lacks readings for it. Keep every
  timestamp on the axis. Count gaps separately from changes in Wi-Fi
  sources. Group adjacent checks only while the same counts are missing.
  Put gap navigation beside the slider and move focus back to the slider
  after a jump. Include the gap position in the visible and spoken time.
- When someone picks an earlier check, keep its time beside the chart
  counts. Mark where the latest reports begin and repeat the update time
  beside Sources in the other column. Hide both labels when the chart
  returns to the newest check. Preserve dates and offsets across a clock
  change so a repeated local hour stays unambiguous.
- Keep known Wi-Fi omissions with the selected time, below the slider
  and in its spoken value. Give each line its own short note. Stack
  the two notes when each would have less than 18 rem. Switching to
  Bluetooth alone hides the Wi-Fi note.
- Keep at most two lines in Nearby activity. In the Bluetooth view, show
  addresses with signal readings alongside the total if any check shows
  a difference. Draw the dashed total over the solid line so both patterns
  remain visible when counts match. Give each count its own text label
  and include both values in the slider's spoken description.
- When activity labels stack, keep the line keys at the start of each row
  and the counts at the end. Use tabular digits so the units stay aligned
  as values change. Let labels and missing readings wrap independently.
- Overview shows up to three saved channel counts. Keep each channel
  number with its label. Expand a row to compare signal readings at the
  exact frequency. Use separate columns for dBm and adapter scores when
  the chart has room, then stack those groups on a narrow panel. Opening
  a channel should leave the measurement list compact and usable.
- Without saved results, Overview can show reported busy time, then local
  adapter inventory. Each has its own scale. Omit the graph if all three
  are missing. A live RF advisory takes precedence over passive status.
- Bluetooth signal history has its own dBm axis, distinct from advertiser
  counts. A solid plum median and dashed strongest signal show only new
  selected reports at each check. Isolated readings are dots. The keyboard
  cursor follows its selected timestamp until that check leaves the window.
- History sliders visit every check. **Previous change** and **Next change**
  skip repeated checks. Keep the buttons in place at either end of the list
  and hide both when there are no changes. If the only change is the
  latest check, one button switches between **Before change** and
  **Show latest**. In mesh history, use a hollow
  mark when all we know is that Home Assistant loaded the integration.
- **Sources** shows a ranked channel-count view and a separate meter for
  driver-reported busy time. If there is no cached access-point observation,
  any valid local driver inventory still shows as a separate chart. Its meter
  is the share of listed centers not marked disabled, not airtime or measured
  coverage. Exact channel and inventory details remain available in tables.
- Mean power, dashed baseline and optional peak hold share the selected
  receiver's scale. The frequency cursor and waterfall use the same bins.
  The waterfall labels time direction and known capture gaps. A solid
  diamond marks the comparison frequency on the live mean. Keep this
  separate from the dashed baseline and the dot on an older report.
- Surveys keep each segment's measurement time. Striped gaps carry no
  trace. The range selector scopes bandwidth, peak, time and bin count to
  the visible segments. The slider follows measured bin centers in frequency
  order, retaining overlapping readings and skipping gaps. **Peak in view**
  moves the slider to the strongest visible bin. Keep the return action
  beside the readout and include the segment number for overlaps. Chipset FFT
  surveys use a relative scale. Each ath9k HT40 half has its own reference.
- With no spectrum receiver configured, lead with **View sources**
  and keep setup collapsed. **Show sample** draws a labeled simulation
  locally. It shares the live chart renderer and keeps its cursor separate.
  It never reaches Events. Live data replaces it, moving focus from the
  sample to the real frequency slider. Keep **Simulated** beside the
  selected value when the caption scrolls out of sight. Losing the
  connection clears plots.
- Reveal the time or frequency slider after a point selection or return
  action. Leave room for the label, focus outline and selected value in
  short panels. Keep the reader in place during ordinary updates.

## Setup and safeguards

New Linux installations default to passive Wi-Fi; existing source choices
survive upgrades. External receivers are optional and collapsed in the setup
form. Receiver-path details distinguish a valid zero, missing observation,
metadata, stale data, and inaccessible hardware. Related event diagnostics
show time overlap without claiming cause. Exports keep the existing admin and
viewer scope; preparation and saving remain distinct actions.
