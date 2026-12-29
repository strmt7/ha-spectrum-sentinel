# Spectrum Sentinel for Home Assistant

**Spectrum Observatory** is the name you’ll see in Home Assistant. Open it
to check which radios are reporting, when a signal changed and where a
reading came from. You can start with the Wi-Fi, Bluetooth, sensor and
mesh reports Home Assistant already has. No extra receiver is required.

**Want to measure power across a band?** You’ll need a compatible receiver.
An empty Wi-Fi list can mean the adapter has no recent results. It can’t
tell you that the channel is quiet.

## Install on a test instance first

Use an administrator account on **Home Assistant Core 2026.12.2 or newer**.
Back up your configuration before making changes to a working home.

1. Open **Settings → Marketplace → Add from link**. Paste this address
   and choose **Integration** if prompted.

   ```text
   https://github.com/strmt7/ha-spectrum-sentinel
   ```

2. Open **Spectrum Sentinel**, check the version and choose **Install**.
   Follow any restart prompt.
3. Set up **Spectrum Observatory**. If you closed the prompt, open
   **Settings → Devices & services → Add integration** and search for
   that name. Keep the defaults and leave **External receivers** off
   unless you already run a sender.
4. Open **Spectrum Observatory → Overview** in the sidebar. Look for a
   recent reading, then open the source list to check when it last reported.

Use the [custom link](docs/marketplace-install.md) while the
[default catalog submission](https://github.com/hacs/default/pull/16607)
is under review. See [installation options](docs/installation-modes.md)
for Home Assistant OS, Container and device visibility.

## Which version do I have?

Check the version in Marketplace. The [latest release](https://github.com/strmt7/ha-spectrum-sentinel/releases/latest)
and the code on `main` can have different menus.

| Task | [v0.16.0](https://github.com/strmt7/ha-spectrum-sentinel/tree/v0.16.0#readme) | [v0.17.0 in development](docs/panel-guide.md) |
| --- | --- | --- |
| Choose inputs during setup | Choose what to observe | Choose data sources |
| Find a missing reading | Radio sources → Receiver paths | Sources → Receiver reports |
| View measured power | Live spectrum | Spectrum |

See [the released overview](docs/evidence/2026-12-17/v0.16.0/overview-desktop.png)
with synthetic data or [read the changes](CHANGELOG.md). Save any events
you need before restarting Home Assistant or changing data sources.
Panel history and the learned power baseline live in memory.

## If you don’t see readings

| What you see | What to check |
| --- | --- |
| No sidebar entry | Sign in as an administrator. Check that **Spectrum Observatory** has a configured entry under **Devices & services**. |
| Wi-Fi adapter, no results | Check **Nearby Wi-Fi** in the integration settings. The adapter may report noise or busy time even with an empty cache. Refresh won’t start a scan. |
| No Bluetooth activity | Check the Bluetooth integration for a working adapter or proxy. A count of zero means no addresses were seen in the observation window. A missing count means the check couldn’t establish a value. |
| Only some mesh devices report | Check the affected integration in **Devices & services**. Available diagnostics depend on the controller, device and transport. |
| No live spectrum | Check whether a dedicated receiver is sending fresh measurements. Wi-Fi counts and Bluetooth signal levels can’t supply a spectrum trace. |

Leave the network adapter that runs Home Assistant connected. The
integration reads existing reports without starting scans, installing
drivers or changing channels. [Check what different sources can measure](docs/receiver-guide.md#what-each-source-can-measure).

## Using the panel

The [panel guide](docs/panel-guide.md) follows the development version.

- [Read an activity chart and find gaps](docs/panel-guide.md#nearby-activity)
- [Compare Wi-Fi links](docs/local-wifi-links.md) or [check Bluetooth scanners](docs/bluetooth-scanner-paths.md)
- [Choose signal sensors](docs/ha-signal-strength.md) or [review Zigbee, Z-Wave, Thread and Matter](docs/mesh-diagnostics.md)
- [Review and save a power event](docs/panel-guide.md#export-one-rf-rise) or [use it in an automation](docs/panel-guide.md#automations-with-measurement-evidence)

**Spectrum Observatory can’t detect intruders or confirm jamming.**
A rise in received power can’t identify a transmitter. Coverage can drop
out. Never use these readings alone for a security decision.

## Passive telemetry from other radios

If a trusted receiver already sends measurements, see the
[receiver guide](docs/receiver-guide.md) for [telemetry](docs/receiver-guide.md#passive-telemetry-from-other-radios),
[surveys](docs/receiver-guide.md#wideband-surveys) and [collector payloads](docs/receiver-guide.md#collector-payloads).
Keep receiver keys and exported evidence private.

## Manual fallback

For a disposable instance, download the [release source](https://github.com/strmt7/ha-spectrum-sentinel/releases/latest)
and copy only `custom_components/spectrum_observatory/` into your
configuration directory under `custom_components/`. Keep other integrations
intact. Restart the test instance and follow [steps 3 and 4](#install-on-a-test-instance-first).
The integration [registers its own panel](https://raw.githubusercontent.com/home-assistant/core/2026.12.2/homeassistant/components/panel_custom/__init__.py).
No YAML changes are needed. To uninstall, remove the integration entry first,
then its directory and restart. For Marketplace installs, use
[Marketplace removal](docs/marketplace-install.md#payload-and-compatibility).

## Verification

The [test guide](docs/verification.md) covers the pinned Python and Node.js
versions, local commands and isolated Home Assistant checks. See the
[RF replay results](docs/rf-alert-replay.md) for detected events and misses.

[Catalog review](docs/hacs-readiness.md) · [Verification archive](docs/evidence/2026-12-17/README.md) · [Hardware coverage](docs/evidence/device-compatibility/README.md) ·
[Release checks](docs/release-readiness.md) · [Implementation plan](docs/implementation-plan.md) ·
[Developer handoff](AGENTS.md) · [Report a security issue](SECURITY.md) · [MIT license](LICENSE)
