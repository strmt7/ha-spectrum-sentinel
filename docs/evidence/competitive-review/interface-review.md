# Finding a reading and getting back to the latest sample

A person opening Overview should be able to answer three questions.
What can I see now? Which adapter supplied that value? Am I looking at a
past sample? The tests for these tasks use synthetic data.

## First use without a receiver

The [installed panel exercise at 552775b](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52561183719/job/162628542104)
followed a fresh install and an upgrade at 360 and 1360 CSS pixels.
Core supplied the responses. Chrome ran in a simulated shell. This
review used the captures, without a participant or physical radio.

| What the screen showed | Change and check |
| --- | --- |
| The overview had no readings, but the next page counted 11 reports. It described interface flags and mesh readings that weren’t there. | **Source status** counts entries, including inactive ones. Show guidance for interface counts and saved mesh readings only when those details are visible. Check the visible Bluetooth setup link. |
| One signal sensor appeared twice. A tall sidebar left most of the desktop empty. | Give the chart the available width. Put the alternate measurement link in **About these readings**. Move it back when a second source appears. Check focus and the return trip during both transitions. |
| **View signal sensors** led to a list that also included unrelated checks. | Show the sensor group directly. Keep a search that already finds the reading. Restore a displaced search on return, unless the reader has edited it. |

Home Assistant’s [empty states](https://contributors.home-assistant.io/design/patterns/empty-states/)
and [UI text](https://contributors.home-assistant.io/design/ui-text/)
guide the distinction between setup, missing readings and no matches.
We checked the [frontend version packaged with Core 2026.12.4](https://github.com/home-assistant/core/blob/2026.12.4/homeassistant/components/frontend/manifest.json)
and compared the integration search, combo box and table counts in
[its English strings](https://github.com/home-assistant/frontend/blob/20261125.7/src/translations/en.json).
The table count describes entries. The counts on Overview describe
the data for each source. Check both at narrow and wide
[workspace widths](https://contributors.home-assistant.io/design/foundations/layout/).

## From a power reading to its history

The [installed panel](https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/52597379459/job/162754120857)
showed a sustained rise beside a signal sensor, with no way to tell
which receiver saw the rise. [Home Assistant Activity](https://www.home-assistant.io/integrations/logbook/)
puts new events first and remembers filters. [Google Home Activity](https://support.google.com/googlehome/answer/9691801)
also makes clearing filters a deliberate choice. Home Assistant’s
[Event entity](https://www.home-assistant.io/integrations/event/) gives an
event a time, which matters when a measurement has since changed.

Keep the recorded rise, frequency, receiver and time together. The
current alert can clear independently. Follow the newest arrival by
its event ID and name the filter change before it happens. Keep any
prepared download. Check [focus order](https://www.w3.org/WAI/WCAG22/Understanding/focus-order.html)
and [cancellation](https://www.w3.org/WAI/WCAG22/Understanding/pointer-cancellation.html)
when the next arrival replaces a pressed button. Omit the shortcut
when the latest event has no unique ID.

## Setup and navigation

The [Home Assistant table controls](https://www.home-assistant.io/docs/organizing/tables/)
keep filtering beside the table. On a phone, the first signal in our
80cc2f2 replay appeared below unrelated setup instructions. Following a
shortcut now puts the requested report first and keeps its filters and
return control together. [W3C guidance on reading order](https://www.w3.org/WAI/WCAG22/Techniques/css/C27)
informed the choice to move the section itself before focusing it.
Do this on entry only. A change to radio availability must never move
the section while someone is pressing a button.


In an isolated Home Assistant Core 2026.12.2 installation, 990 integrations
had English setup text across 2,436 steps. Count each key under
`config.step` in the packaged `components/*/translations/en.json` once.
Of those integrations, 881 included a `user` step. A separate exercise
opened initial forms or menus for 21 built-in integrations via Core's
config flow API with networking disabled. For example, Group first asks
for a type. Its binary sensor form then asks for the name and members.
Filter puts the entity and filter on one form. That distinction matters
here. A user can choose existing data sources in one step and leave
sender credentials inside a collapsed section.

The comparison also covered these installed files in a disposable workspace.
Third-party code was inspected without activating integrations or pairing
devices. The counts above exclude these packages.

* **Integration forms and panels.** Bermuda 0.8.7, BLE Monitor 14.13.0,
  Adaptive Lighting 1.35.1, Browser Mod 3.6.0, Pyscript 3.0.1, Places 3.1.1,
  LocalTuya 5.2.5, HACS 2.0.5, [HA-SDR 0.3.0](https://github.com/8408323/ha-sdr/tree/v0.3.0)
  and [hasdr 0.3.2](https://github.com/gigabytegrove/hasdr/tree/0.3.2).
  HA-SDR names the operation in **Start sweep**. Our sample only reveals
  a simulated chart, so the button says **Show sample**.
* **Editor and device menus.** Installed [Node-RED editor](https://nodered.org/docs/user-guide/editor/sidebar/)
  5.0.12 and [Zigbee2MQTT frontend](https://www.zigbee2mqtt.io/guide/configuration/all-settings.html)
  0.9.21. Also inspected unpacked WindFront 2.15.6, Node-RED Dashboard 3.6.6,
  FlowFuse Dashboard 1.41.0 and Z-Wave JS UI 11.28.1. Short destinations
  such as Devices and Groups leave space for the task below the tab.
  **Spectrum** and **Sources** keep the subject visible on narrow screens.

Home Assistant's [UI text](https://contributors.home-assistant.io/design/ui-text/),
[buttons](https://contributors.home-assistant.io/design/components/button/)
and [empty states](https://contributors.home-assistant.io/design/patterns/empty-states/)
guidance informed the change to Events. Keep one reason and a way forward.
When reports are off, **View sources** works with existing devices.
**Receiver settings** opens the integration page for administrators.
When reports resume, keyboard focus moves from the disappearing link to
**Open spectrum** or to the event list if readings arrived with an event.
These checks do not establish how easily a new user will find the right action.

## Decisions

* **Start with the reading.** On Overview, Wi-Fi busy time and noise link
  directly to the adapter behind each value. The two values can come from
  different adapters. A valid 0% remains a link. An absent value has no
  link. A signal or spectrum link opens the relevant source because a
  single number would hide which sensor or frequency it represents.
* **Open a channel in place.** [WiFiAnalyzer](https://vremsoftwaredevelopment.github.io/WiFiAnalyzer/USER_MANUAL.html)
  separates channel distribution and signal history. [NetSpot Inspector](https://www.netspotapp.com/help/what-is-inspector-mode/)
  pairs the signal indicator with a number. For saved results, keep the
  count on the bar and put the frequency and signal statistics in a
  [disclosure](https://www.w3.org/WAI/ARIA/apg/patterns/disclosure/).
  Only a request for the full report changes workspaces. This lets a
  user check the channel with the most results while keeping another
  adapter selected in Sources.
* **Keep time next to the values.** Nearby activity labels the latest or
  selected sample and shows both counts above the plot. A gap in one line
  leaves the other count intact. Select **Show latest** to resume following
  new readings. The slider keeps keyboard focus and the chart uses the
  same observations already in the panel.
* **Leave room for the chart.** The first phone capture put Settings and
  Refresh on a second row. At narrow widths both keep their accessible names
  and 44 px targets, with icons in the title row. The desktop legend gives
  each series half the available width. Empty charts omit time instructions.
* **Keep setup optional.** Setup explains what each source contributes.
  The external receiver section says when to skip it. The options form
  distinguishes revoking a key from shutting down a sender.
* **Use the destination as the label.** For example, **View Wi-Fi** opens
  the relevant adapter. **Check setup** leads to the integration that
  needs attention. These are navigation actions. Neither starts a scan.

## What other interfaces do

The links below pin source files. A route is evidence that a view exists.
A translation file establishes wording only. No competing app was run.
Versions, hardware and permissions can change which controls appear.

| Project | Specific control or path reviewed |
| --- | --- |
| SDR Hub | [Discover devices](https://github.com/8408323/ha-sdr/blob/a10bb5662987df3fea6a46c28431d929948d1186/custom_components/sdr_hub/frontend/panel.js#L3310) puts frequency dwell time behind [Advanced options](https://github.com/8408323/ha-sdr/blob/a10bb5662987df3fea6a46c28431d929948d1186/custom_components/sdr_hub/frontend/panel.js#L3341). |
| HASDR | [Setup](https://github.com/gigabytegrove/hasdr/blob/42b4154e74726f30e5a7c2fd9f189322c8364ccc/custom_components/rtl_sdr/strings.json#L6) separates attached hardware from a remote host before asking for remote credentials. |
| RTL-Pulse | [Navigation](https://github.com/brandontict/rtl-pulse/blob/ea671901ec1e43a2d65d9f54de1161a54b382502/dashboard/src/App.tsx#L17) separates [spectrum presets and scan parameters](https://github.com/brandontict/rtl-pulse/blob/ea671901ec1e43a2d65d9f54de1161a54b382502/dashboard/src/pages/SpectrumScanner.tsx#L816) from [sender and Home Assistant settings](https://github.com/brandontict/rtl-pulse/blob/ea671901ec1e43a2d65d9f54de1161a54b382502/dashboard/src/pages/Settings.tsx#L70). |
| Home Assistant | The [Bluetooth router](https://github.com/home-assistant/frontend/blob/d9abfed1477585610483fc77f96560705a6c6747/src/panels/config/integrations/integration-panels/bluetooth/bluetooth-config-dashboard-router.ts#L18) separates adapter details, advertisements, connections and network visualization. The [advertisement table](https://github.com/home-assistant/frontend/blob/d9abfed1477585610483fc77f96560705a6c6747/src/panels/config/integrations/integration-panels/bluetooth/bluetooth-advertisement-monitor.ts#L174) labels signal strength. |
| Bermuda | [Options](https://github.com/agittins/bermuda/blob/cc780eaf0c48e099809eb4e02aba0764f243439f/custom_components/bermuda/translations/en.json#L28) separate general settings, device selection and two stages of calibration. |
| ESPresense Companion | [Devices](https://github.com/ESPresense/ESPresense-companion/blob/4d1b74b36316e93d2af0042fac47ab12dfd52c0d/src/ui/src/routes/devices/%2Bpage.svelte#L44) and [device details](https://github.com/ESPresense/ESPresense-companion/blob/4d1b74b36316e93d2af0042fac47ab12dfd52c0d/src/ui/src/routes/devices/%5Bid%5D/%2Bpage.svelte#L1) have distinct routes, as do [nodes](https://github.com/ESPresense/ESPresense-companion/blob/4d1b74b36316e93d2af0042fac47ab12dfd52c0d/src/ui/src/routes/nodes/%2Bpage.svelte#L1) and [individual nodes](https://github.com/ESPresense/ESPresense-companion/blob/4d1b74b36316e93d2af0042fac47ab12dfd52c0d/src/ui/src/routes/nodes/%5Bid%5D/%2Bpage.svelte#L1). |
| WiFiAnalyzer | The [drawer](https://github.com/VREMSoftwareDevelopment/WiFiAnalyzer/blob/e37a64bafb3fe3c4c77280eaeb1588bbd8bd83fc/app/src/main/res/menu/nav_drawer_menu.xml#L25) separates channel ratings, channel graphs and history. [Settings](https://github.com/VREMSoftwareDevelopment/WiFiAnalyzer/blob/e37a64bafb3fe3c4c77280eaeb1588bbd8bd83fc/app/src/main/res/xml/settings.xml#L30) include sorting, grouping and graph scale. |
| Z-Wave JS UI | [Navigation](https://github.com/zwave-js/zwave-js-ui/blob/674072dc1f0ebb535065d4ef87d7826741168e75/src/App.vue#L510) separates node management from settings. [Settings sections](https://github.com/zwave-js/zwave-js-ui/blob/674072dc1f0ebb535065d4ef87d7826741168e75/src/views/Settings.vue#L17) include their own help actions. |
| Zigbee2MQTT frontend | The [settings dropdown](https://github.com/nurikk/zigbee2mqtt-frontend/blob/4a21fb2780a3a26847ee96a98c49dc3f793c2998/src/components/navbar/SettingsDropdown.tsx#L12) uses the settings tabs as its link source. [Labels](https://github.com/nurikk/zigbee2mqtt-frontend/blob/4a21fb2780a3a26847ee96a98c49dc3f793c2998/src/i18n/locales/en.json#L16) distinguish devices from groups. |
| SDR++ | [Display](https://github.com/AlexandreRouma/SDRPlusPlus/blob/cd06c7d19214b6c5250d9d46c21d5294f8d89fa0/core/src/gui/main_window.cpp#L73) groups [waterfall and FFT options](https://github.com/AlexandreRouma/SDRPlusPlus/blob/cd06c7d19214b6c5250d9d46c21d5294f8d89fa0/core/src/gui/menus/display.cpp#L131). Hiding a plot and changing how it updates are separate choices. |
| OpenWebRX | The [receiver](https://github.com/jketterl/openwebrx/blob/640c5b0b3e19b10d823a7ee703f2a683ec848eac/htdocs/index.html#L218) has local zoom controls. [General settings](https://github.com/jketterl/openwebrx/blob/640c5b0b3e19b10d823a7ee703f2a683ec848eac/owrx/controllers/settings/general.py#L40) group receiver details and imagery. |
| Gqrx | [File](https://github.com/gqrx-sdr/gqrx/blob/5f5c9afc6f4d27eabdc45dcf2d9c050781de5555/src/applications/gqrx/mainwindow.ui#L371) contains recent configurations. A separate [FFT dock](https://github.com/gqrx-sdr/gqrx/blob/5f5c9afc6f4d27eabdc45dcf2d9c050781de5555/src/qtgui/dockfft.ui#L157) contains smoothing and zoom controls. |
| welle.io | The [drawer](https://github.com/AlbrechtL/welle.io/blob/13563f4c022ed515ef0587927ca7d89d77ab5ca2/src/welle-gui/QML/app/NavDrawer.qml#L112) separates stations and favorites. [Settings](https://github.com/AlbrechtL/welle.io/blob/13563f4c022ed515ef0587927ca7d89d77ab5ca2/src/welle-gui/QML/pages/SettingsPage.qml#L47) split receiver choices from appearance. |
| LuCI | [Channel analysis](https://github.com/openwrt/luci/blob/e1f0fb3912d78784c8d2cb8007808bdc4a141722/modules/luci-mod-status/htdocs/luci-static/resources/view/status/channel_analysis.js#L431) pairs a signal indicator with named columns and a [numerical unit](https://github.com/openwrt/luci/blob/e1f0fb3912d78784c8d2cb8007808bdc4a141722/modules/luci-mod-status/htdocs/luci-static/resources/view/status/channel_analysis.js#L42). |
| tar1090 | [History](https://github.com/wiedehopf/tar1090/blob/dee77cdc37cb9493bdb928319255ddf4f426d245/html/index.html#L248) exposes previous and next controls at the point of review. |
| Uptime Kuma | [Settings](https://github.com/louislam/uptime-kuma/blob/40e3957cdcfda5ae4e32750d8f723bfa664123d3/src/pages/Settings.vue#L85) groups appearance and notifications separately from general preferences. |
| Mini Graph Card | Its [render path](https://github.com/kalkih/mini-graph-card/blob/f203f4883a99cf930c86a35f2f0b3e655e444651/src/main.js#L197) separates values and graph, with a [legend](https://github.com/kalkih/mini-graph-card/blob/f203f4883a99cf930c86a35f2f0b3e655e444651/src/main.js#L370) for series. |
| ApexCharts Card | The [period picker](https://github.com/RomRider/apexcharts-card/blob/42d0de7336ef2b7c62e74ab562d2fe692047c1bb/src/i18n/translations/card/en.json#L37) and [editor header controls](https://github.com/RomRider/apexcharts-card/blob/42d0de7336ef2b7c62e74ab562d2fe692047c1bb/src/i18n/translations/editor/en.json#L9) use different terms for viewing and configuring a chart. |
| Mushroom | [Editor labels](https://github.com/piitaya/lovelace-mushroom/blob/6f8d558619137cfcc04ddcb34580704523969a06/src/translations/en.json#L84) distinguish primary and secondary information and allow wrapping the latter. |
| Grafana | [Time range labels](https://github.com/grafana/grafana/blob/245bff35ca89776c537c1ed55b659210c4298789/public/locales/en-US/grafana.json#L14176) distinguish a locked interval from the action to remove the lock. |

The [NetSpot desktop guide](https://www.netspotapp.com/help/what-is-inspector-mode/)
describes moving from a network list to its signal and noise charts. The
[Android guide](https://www.netspotapp.com/help/netspot-android-manual/)
also distinguishes recently detected networks from older entries.
These examples informed the separation of current values, historical
selection and stale sources. The wording review used the
[Home Assistant style guide](https://contributors.home-assistant.io/writing/reference/style/),
[GOV.UK interface guidance](https://www.gov.uk/service-manual/design/writing-for-user-interfaces)
and [Microsoft writing guidance](https://learn.microsoft.com/en-us/windows/apps/design/style/writing-style).

## Scope

The source pass selected 297 paths across 20 projects. It checked the
length and Git blob ID of each downloaded file (296 distinct blobs).
The table records the controls examined in detail. It is a sample, not
an exhaustive menu inventory, a benchmark or evidence of better usability.
The wider web pass included repository overviews, which alone cannot
establish submenu behavior. One outdated welle.io URL returned HTTP 404.
The corrected [project](https://github.com/AlbrechtL/welle.io) was accessible.

The [web receipts](interface-receipts.json) identify local Crawl4AI HTTP
result envelopes, including the failed attempt. TLS and robots checks were
enabled, redirects disabled and request time bounded. No external model
was used by the crawler. The raw responses stay outside the release.
Home Assistant's hosted Chrome fixture checks the activity slider at 320
and 1360 CSS pixels. Observed first use and screen reader testing remain open.

This product includes software developed by UncleCode (https://x.com/unclecode)
as part of the Crawl4AI project (https://github.com/unclecode/crawl4ai).
