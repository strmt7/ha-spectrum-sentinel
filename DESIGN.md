# Sidebar design

The sidebar is an extension of Home Assistant, not a separate visual theme. It
inherits HA background, surface, text, accent and warning tokens and uses native
buttons, selects, tables, and the HA sidebar toggle. No fonts, icons, or scripts
are loaded from the internet.

A single status strip leads into the full-width spectrum sheet. Mean power, the
dashed reference and the optional dotted peak-hold trace share a scale. The
native peak-hold checkbox changes the plot, not the measurement or the alert.
The heat map uses an independent labeled 50 dB display scale and marks known
missing windows with horizontal dashed lines instead of inventing rows. The
keyboard-operable frequency cursor marks the same frequency in both plots and
exposes exact mean and peak values as text. Amber marks a sustained rise at a
frequency; text and line patterns carry meaning independently of color.

If expected receivers are configured, a separate coverage line under the RF
status shows the number reporting and names unreported sources. The coverage
table distinguishes a receiver that has never reported from one whose signal
feed has gone stale. The coverage text does not replace or announce a power-rise
status.

The recent-RF-rises table lists each episode's measurement time, receiver,
increase above baseline, frequency and coverage at receipt. Each row can
disclose bounded radio reports whose stated time and channel contain the RF
measurement. The disclosure preserves its open state while new context comes
in, and lists source, window and units. A lack of retained matches does not
imply a clear channel. This is history, not a cause or live alarm. A connection
failure explicitly hides it rather than suggesting an empty history.

Below the fixed-band trace, a separate survey sheet labels recorded I/Q-derived
power, Wi-Fi chipset FFT recordings, and sequential sweeps by source type.
Chipset recordings label power relative to the strongest bin in that sample.
Each segment has its own trace. The coverage strip shows the measured union
and leaves gaps blank. A selector
zooms to a measured band without changing the alert state. Total span and measured
bandwidth are labeled separately. Wi-Fi channels, BLE statistics, and
observation-count trends use their own units. The Wi-Fi sheet names the
cache-reading method for the selected observer and separates an empty cache from
an inaccessible one. A separate table under that sheet shows driver-reported
centers and disabled counts for the Home Assistant runtime. Its caption makes
clear that the inventory does not measure activity. The Receiver paths table
uses the same labeled scroll region to show evidence type, state and either
check or measurement age. The Wi-Fi interface row labels administrative state,
not reception, and drops numeric detail as soon as the check goes stale.
Bluetooth scanner rows distinguish registration, reported mode and type, and
the age of an HA-selected cache record from the age of the read. Missing
selected records are not labeled as scanner failures. Mesh rows label
cached diagnostics and check age; they leave spectra and alarm state alone.
Thread router visibility and wired Matter evidence get no RF units. The table
is not a device count. It preserves table focus during refresh and clears its
rows on connection loss or a viewer change.

The radio telemetry sheet shows existing external metrics by source and medium,
their units, reported channel and observation window. It never presents those
metrics as spectrum coverage. Stale rows keep only their identity and last
report information visible, not the older values.
On a narrow viewport sections stack; wide tables scroll inside their own labeled
regions. The empty view never substitutes demo readings for missing data. Traces
are removed if their receiver goes stale or a snapshot request fails.
