# Home Assistant signal-strength reports

**HA signal strength** in Receiver paths shows values already reported to
Home Assistant. It is enabled by default and can be turned off with **Read
existing Home Assistant signal-strength sensors** in the integration options.
It makes no service calls or device, network, driver, or radio requests.

Any loaded integration can supply an eligible report. The source must be an
existing, enabled HA registry sensor with `signal_strength` as its device class,
a finite reading in `dBm` from −200 to +100, and a valid report time.[1][2]
Disabled sources, restored placeholders, and writes that predate registration
are excluded.
It also requires a newer write when a tracked ID changes registry owner.
An unrelated registry edit does not invalidate a report. No brand or model
match is required. `dB`, percentages, and other quantities are not relabeled as
dBm. No new native sensor is created by this view.

**HA reported** is HA's `last_reported` time. It is not necessarily the time
of a new physical measurement. An unchanged value can be written again and
have a later report time; merely reading it does not renew it.[1] An admitted
value expires after 120 seconds of report age, anchored on the monotonic clock.
Outdated or unavailable rows do not display a current value. Within one loaded
observer, a retained report or recently removed source cannot regain freshness
from the same write after a clock correction. When the bounded record of removed
sources fills, its oldest cutoff becomes a shared minimum report time for new
sources. After a backward clock correction this can delay their admission.

The observer keeps up to eight reports with local aliases. It refreshes those
cached states on the existing ten-second tick. When space is available it walks
a registry values view in batches of 128, without copying every state or
storing a separate entity inventory.[3] Discovery pauses for 60 seconds after a
complete pass. If registry changes invalidate the cursor, it resumes on the
next tick by skipping up to 4,096 previously examined entries, or restarts if
the skip would be larger. The state-added callback checks at most 32 additions
per tick interval; subsequent discovery can pick up others. It preserves slots
with current readings before reclaiming stale or unavailable slots. This is a
bounded view, not a count of all detectors.

The admin-only snapshot exposes an alias, report time, state and current dBm
only. It does not expose entity names, registry IDs, source locations or raw
attributes. It does not infer a Wi-Fi or Bluetooth channel, RF spectrum,
frequency coverage, a transmitter, interference, or intent. These reports are
not fed into the live RF alarm or RF evidence. See
[installation modes](installation-modes.md) for routing other receivers.

## Sources

[1] <https://contributors.home-assistant.io/core/internals/states/>

[2] <https://raw.githubusercontent.com/home-assistant/core/2026.12.2/homeassistant/components/sensor/const.py>

[3] <https://raw.githubusercontent.com/home-assistant/core/2026.12.2/homeassistant/helpers/registry.py>
