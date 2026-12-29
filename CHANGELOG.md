# Changelog

## 0.17.0 (unreleased)

**Before updating**, save any events you need to keep. Restart Home
Assistant when prompted. A restart or a change to data sources clears
the panel’s in-memory history and restarts baseline learning. Renaming
the integration or saving unchanged settings keeps your events.

- Overview shows the latest recorded power rise, its receiver and the
  time it happened. Open it in **Events** without losing a file you’ve
  already prepared.
- After setup, Home Assistant no longer offers to add a second hub.
  Use the gear next to Spectrum Observatory to change its settings.
- When you reopen settings, **External receivers** and **Signal sensors**
  show the saved choices. A collapsed section could previously look empty
  even when the integration was using your settings.
- If the integration stops while you’re viewing the panel, it explains
  when to wait for a restart. If Home Assistant denies access, the panel
  hides the workspace and removes prepared downloads until access returns.
- If you open the new panel before Home Assistant finishes updating
  from v0.16.0, it can read the older integration until restart.
  Reload the page after restart if you still see the previous menus.
  Future updates keep the running panel available while files change.
- Mesh diagnostics now use Home Assistant's Matter and Z-Wave JS helpers.
  With several Matter servers, readings come from the first loaded server.
  Source status explains this limit. Z-Wave JS keeps its controller
  statistics without requiring extra sensors.
- Large Z-Wave networks can find a controller through a linked device.
  If the driver isn’t ready, the panel links to Z-Wave JS and keeps
  showing readings from other controllers.
  Matter reports now distinguish an unreadable device list from a lost
  server connection. Readings return after a successful check.
  When mesh reports are the main reading and one source is unavailable,
  **View issue** opens that source. It won’t switch to a different
  controller while you read.
- When you change data sources, the integration stops accepting sensor
  updates under the old settings and cancels pending Wi-Fi tasks.
  A driver request already in progress can finish. The integration
  discards its reply and skips follow-up requests. All five automation
  entities report **unavailable** until they have current readings.
- Disabling or removing Spectrum Observatory stops its observers even
  if a Home Assistant platform fails to unload. If Home Assistant asks
  you to restart, do so before setting up the integration again.

- **Radio sources** is now **Sources**, and **Live spectrum** is now
  **Spectrum**. Use **All views** on a narrow screen. The panel uses a
  dark theme regardless of the Home Assistant theme.
- **Sources → Source status** lists checks even before a reading arrives.
  With one signal sensor, select its name to see the report or expand
  **About these readings** to find **Measurements**.
- When a Bluetooth scanner is available but hasn’t reported any recent
  addresses, **Overview** shows zero. Select the count to check the
  scanner. If the last scanner disconnects, the count disappears.
- **Refresh** keeps keyboard focus during updates. Shortcuts that use
  Escape leave your filters and chart markers in place.
- **Overview** opens the selected report first. On wider screens,
  **View Bluetooth** puts the signal chart beside the scanner summary.
  When monitoring is off,
  **Choose data sources** takes you to the integration page. Select
  **Configure** to change what you monitor.
- **Sources** shows how Bluetooth signal strength changes over time.
  Addresses without a usable signal still count. The chart leaves a gap
  when a check is missed or no new reports arrive.
- When a Bluetooth scanner changes type, its row waits for a new report.
  Older readings still count toward nearby activity and won’t appear
  under the replacement adapter.
- Compare Wi-Fi channels and adapter reports where the driver provides
  them. Saved results, link readings and radio settings stay separate.
  Refreshing the panel does not start a scan.
- When there are no saved networks, **View Wi-Fi** still shows current
  busy time and noise before the transmit power setting. If only settings
  and queue details are available, the main shortcut gives priority to
  readings from other sources.
- On systems that use `iw` for local Wi-Fi, **Sources → Wi-Fi channels**
  can also show packets waiting and changes in queue counters when
  the driver supplies them.
- If a Wi-Fi report gives conflicting radio IDs, you can still see the
  latest signal and noise. Changes in counters and channel use return
  after two comparable readings.
- **Wi-Fi links** can now recognize a multi-link connection even when
  the access point cache omits that detail. The panel leaves out
  readings it can’t attribute to one link.
- If a Wi-Fi link drops out of a comparison and its radio number
  returns, you may need to select it again. This keeps a replacement
  adapter from taking over the old comparison.
- Choose up to eight Home Assistant signal sensors and set their order.
  See when Zigbee, Z-Wave, Thread or Matter reports cover only part of
  the installation.
- Explore the simulated chart with **Show sample**, compare frequencies
  with a marker and review an event before saving its JSON file. Live
  power still requires a separate receiver. Keep exports private.
- The panel pauses polling while hidden and requests detailed charts
  when you open them. Home Assistant continues collecting observations
  for automations.

## 0.16.0

- Rebuild the sidebar around charts for nearby activity, Wi-Fi channels, live
  spectrum and surveys. Put receiver details and event history in their own
  views. Explain missing readings instead of drawing an empty instrument.
- Enable passive local Wi-Fi by default for new Linux setups, without changing
  existing choices. Move external receivers into an optional setup section.
- Inspect existing Atheros chipset FFT captures and show recent samples as
  recorded surveys. Keep peak-relative bins out of live RF alerts.

## 0.15.0

- Read shared Zigbee and Z-Wave diagnostics and Matter's cached Thread,
  Wi-Fi, and wired reports. Show Thread border-router integration status.
  Keep cache checks separate from sample time and measured RF power.
- Add all-check Marketplace validation and a repeatable evaluation of RF-rise
  advisories, including measured backgrounds and documented misses.
- Refresh inherited Debian packages during native collector builds and
  retain the evaluated package inventory for each architecture.

## 0.14.0

- Show anonymous diagnostics for registered HA Bluetooth scanners, including
  mode, type, and age of HA-selected advertisements when available. Do not
  infer RF coverage or scanner failure from a missing selection.
- Verify Marketplace Add from link and commit-based installation in isolated
  Core. Add a reproducible comparison of Bluetooth diagnostic payloads.
- Show anonymous Linux Wi-Fi interface up/down counts in Receiver paths,
  separately from reception, cached observations, and RF coverage.
- Roll back failed Core activation before a retry. Keep HTTP/WebSocket intake
  separate from entry ownership and stop scheduling new work while unloading.
- Age Wi-Fi and surveys on a monotonic clock and restart RF learning after
  a measurement gap that exceeds the receiver's cadence allowance.
- Validate burst deadlines and hardware timestamps. Close an SDR stream
  rather than trying to activate it again when deactivation fails.
- Keep viewer selections and downloads scoped to the current connection;
  align the waterfall cursor with displayed bin groups.
- Retain a source candidate only when both native verification jobs agree on
  its ZIP bytes. Reject paths that cannot be extracted portably.
- Keep pilot provenance tied to the exact verified dataset and require every
  first drop to be scored before considering model promotion.
- Discover existing enabled Home Assistant signal-strength sensors that report
  dBm. Show anonymous reports and age separately from RF spectrum and alerts.
  Keep discovery and retained reports bounded, with no device polling.
- Verify Core integration and Marketplace install and reinstall on amd64 and
  arm64 CI. Document installation modes and opt-in direct receiver provisioning.
- Bind the sidebar module address to the shipped JavaScript instead of a
  hard-coded version. Pause collector intake as soon as saved options change;
  resume only when the matching runtime is loaded.
- Build exact Git source candidates with SHA-256 receipts. Rehearse a stable
  Marketplace upgrade from 0.13.0, failed-install restoration, and preservation
  of configuration after a cold restart, without publishing a release.

## 0.13.0

- Add a vendor-neutral receiver architecture and an offline capability and
  permission planner. It can simulate an approved wake and receive sequence
  but cannot operate a radio. It is not part of the Home Assistant runtime.
- Add an admin-only Receiver paths view for Wi-Fi inventory and counters,
  Bluetooth cache, live RF, surveys, and any admitted radio telemetry.
  Distinguish reported data from absent, stale, and inaccessible inputs
  without new radio queries. Expire overdue Bluetooth cache checks.
- Package the integration for opt-in Home Assistant Marketplace installation.
  Verify the packaged files, configuration flow, removal and file reinstall
  with the real Core installer and an isolated download fixture.

## 0.12.0

- Read Linux Wi-Fi station signal and transmit counters for a confirmed local
  association, without asking the radio to scan or retune. Show counter deltas
  only across comparable polls, separately from RF power and alarms.

## 0.11.0

- Export a retained RF rise as admin-only JSON with its original triggering
  power bins, reference, and any currently retained time-and-band context.
  No additional capture or server-side export file is created.
- Add an offline link-loss benchmark with a real held-out NIST topology.
  The learned baseline did not improve on persistence and is not deployed.

## 0.10.0

- Show radio reports alongside a recent RF rise only when their reported band
  and time window include the rise's peak bin and timestamp.
- Bound per-source context without changing alarm state or automation events.

## 0.9.0

- Accept bounded, versioned telemetry from existing radio receivers that the
  integration does not control, independently of spectrum and RF alerts.
- Show source, medium, units and freshness in a dedicated sidebar section.
- Define comparative benchmarks for receiver impact and diagnostic confidence.

## 0.8.0

- Show driver-reported Wi-Fi channel centers and disabled counts directly
  from the Linux kernel, without `iw` or an active scan.
- Group driver entries by actual frequency and keep the hardware inventory
  separate from Wi-Fi observations and live RF alerts.

## 0.7.0

- Add receiver-independent SigMF import for 14 complex sample encodings, with
  capture and channel selection, FFT power, and original acquisition time.
- Accept advertised SoapySDR `CF64`, `CS8`, `CS16`, and `CS32` live RX buffers
  when `CF32` is not offered. Use native full scale when it is exposed.
- Check receive timestamps against cumulative samples, bound lag between
  windows, and use actual complete-FFT window duration for receiver cadence.
- Label recording and sweep sources in the sidebar without treating them as
  live alert input.

## 0.6.0

- Emit a Home Assistant event for each receiver's sustained RF power rise,
  containing baseline, delta, frequency and coverage evidence.
- Show recent RF events in the sidebar and include an optional
  contact-correlated notification example.
- Run Python, sidebar and isolated Home Assistant verification in GitHub
  Actions.

## 0.5.0

- Read the Linux Wi-Fi cache directly through `nl80211` when `iw` is not
  installed. Label the collection method and distinguish an empty cache from
  inaccessible data.

## 0.4.0

- Add cadence-aware freshness checks, expected receiver monitoring and a
  separate coverage diagnostic in Home Assistant.

## 0.3.0

- Import RTL-SDR and HackRF wideband CSV surveys. Show measured frequency ranges
  and actual gaps without using sweeps as live alert input.

## 0.2.0

- Add continuous SoapySDR receive windows, per-bin peak hold and visible capture
  gaps. Reset the sustained-rise streak after a gap.

## 0.1.0

- Initial native sidebar, Home Assistant Bluetooth observations, read-only Linux
  Wi-Fi cache, fixed-band RF data ingestion and sustained-rise entity.
