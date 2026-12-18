# Sidebar design

Spectrum Observatory extends Home Assistant. It inherits the application’s
font, surface and text tokens, honors its light or dark preference, uses the
native menu, and loads no third-party resources.

## Workspaces

| View | Primary question | Primary output |
| --- | --- | --- |
| Overview | What's reporting? | Nearby activity, signal readings and a shortcut to the source |
| Live spectrum | What's being measured? | Trace, baseline and waterfall |
| Surveys | What did we record? | Measured bins, times and gaps |
| Radio sources | What's available? | Wi-Fi and Bluetooth charts |
| Events | What changed? | Measured rises and related reports |

The tab list is a single keyboard stop with arrow, Home and End navigation.
Overview, Radio sources and Events share a summary. Moving between them
reuses that snapshot. Entering Live spectrum or Surveys requests only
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

## Honest charts

- The overview uses exact observed counts. Missing samples break the trace;
  zero is used only when reported. The cursor reads a real sample in both
  series. Wi-Fi totals count reports, not unique access points across sources.
- The first screen also shows the selected observer's top three cached
  channel counts. Without those it can show reported busy time, then local
  adapter inventory. These are separate scales. No graph appears when none
  of these sources provides evidence. A live RF advisory takes precedence
  over passive status, even when other sources are still reporting.
- Bluetooth signal history has its own dBm axis, distinct from advertiser
  counts. A solid plum median and dashed strongest signal show only new
  selected reports at each check. Isolated readings are dots. The keyboard
  cursor follows its selected timestamp until that check leaves the window.
- **Radio sources** shows a ranked channel-count view and a separate meter for
  driver-reported busy time. If there is no cached access-point observation,
  any valid local driver inventory still shows as a separate chart. Its meter
  is the share of listed centers not marked disabled, not airtime or measured
  coverage. Exact channel and inventory details remain available in tables.
- Mean power, dashed baseline and optional peak hold share the selected
  receiver's scale. The frequency cursor and waterfall use the same bins.
  The waterfall labels time direction and known capture gaps.
- Surveys keep each segment's measurement time. Striped gaps carry no
  trace. The range selector scopes bandwidth, peak, time and bin count to
  the visible segments. The slider follows measured bin centers in frequency
  order, retaining overlapping readings and skipping gaps. Chipset FFT
  surveys use a relative scale. Each ath9k HT40 half has its own reference.
- No receiver is needed for passive observations. An explicitly requested
  example is labeled simulated, never uses the measurement channel, and
  never reaches Events. Losing the real connection clears outdated plots.

## Setup and safeguards

New Linux installations default to passive Wi-Fi; existing source choices
survive upgrades. External receivers are optional and collapsed in the setup
form. Receiver-path details distinguish a valid zero, missing observation,
metadata, stale data, and inaccessible hardware. Related event diagnostics
show time overlap without claiming cause. Exports keep the existing admin and
viewer scope; preparation and saving remain distinct actions.
