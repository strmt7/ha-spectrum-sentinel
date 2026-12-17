# Install from Home Assistant Marketplace

**Spectrum Sentinel** is the repository. **Spectrum Observatory** is the
integration name in Home Assistant. The Marketplace entry is an opt-in custom
repository, not a listing in the default catalog.

Use Home Assistant Core **2026.12.2 or newer**. Start with a test instance or
back up your working configuration before installing.

1. As a Home Assistant administrator, open **Settings → Marketplace** and
   accept its warning if prompted. Choose **Add from link**.[1]
2. Enter `https://github.com/strmt7/ha-spectrum-sentinel`. If prompted, connect
   GitHub and choose **Integration**.[1]
3. Open **Spectrum Sentinel** and select **Install**.[1]

If there is no published GitHub Release, Marketplace offers the current
commit on `main`, displayed as a commit hash. A release tag is not required
for this custom-link install.[2]

Follow the setup prompt for **Spectrum Observatory**, or add it under **Settings
→ Devices & services** if you closed the prompt. Follow any restart notice
shown by Marketplace; installing a new integration and updating an already
loaded one are different.[1] Open **Spectrum Observatory** in the sidebar.
**Overview** charts existing Wi-Fi and Bluetooth reports; **Radio sources**
shows access points by channel and any driver inventory. New Linux installs
default to passive local Wi-Fi; an update preserves your saved choices.

Leave **External receivers (optional)** off unless you have a separate device
sending measurements. An external receiver is not needed for the nearby
activity charts. Nothing in Marketplace installs a receiver driver, retunes a
radio or makes an unknown device into a spectrum analyzer.

## Payload and compatibility

- The standard `custom_components/spectrum_observatory/` directory is the
  integration payload. The package contains the panel, translations and local
  icon; it does not install the repository's collectors or offline broker.
- The tested Core floor is 2026.12.2. Marketplace checks the `hacs.json`
  minimum for repositories with releases. On a commit-based install, check
  your Core version yourself rather than relying on the installer to enforce
  that floor.[2]
- CI exercises Core's actual Add-from-link and default-branch installation
  commands with a replay of the GitHub responses.[3] It verifies the install,
  setup, and uninstall of the exact source candidate in isolated Core.
- A separate disposable Core run used an already authorized GitHub account
  to add the custom link, download the actual default-branch ZIP, and verify
  exact installed bytes, setup, and uninstall. This was not a fresh OAuth
  consent flow, a default-catalog listing, a HACS test, or hardware testing.
  The [verification notes](verification.md) describe what the isolated
  Core installer test exercises.

Use a backup and a test instance before installing on a working system. The
[manual fallback](../README.md#manual-fallback) remains
available. To uninstall, remove the config entry before uninstalling the
repository in Marketplace. A custom install has the same antenna, driver,
visibility and measurement limits as the other install path.

## Sources

[1] <https://raw.githubusercontent.com/home-assistant/home-assistant.io/current/source/_integrations/marketplace.markdown>

[2] <https://contributors.home-assistant.io/marketplace/guides/releases/index.md>

[3] <https://github.com/home-assistant/core/blob/2026.12.2/homeassistant/components/marketplace/websocket/repositories.py>
