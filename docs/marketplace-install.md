# Install from Home Assistant Marketplace

**Spectrum Sentinel** is the repository. **Spectrum Observatory** is the
integration name in Home Assistant. The Marketplace entry is an opt-in custom
repository, not a listing in the default catalog.

On a disposable Home Assistant instance, open **Settings → Marketplace**, use
**Add from link**, and enter `https://github.com/strmt7/ha-spectrum-sentinel`.
Connect GitHub in Home Assistant when it asks, choose **Integration** if it
asks for a type, then open **Spectrum Sentinel** and select **Install**.[1]
Custom repositories use a public GitHub URL and root `hacs.json`.[1]

Follow the setup prompt for **Spectrum Observatory**, or add it under **Settings
→ Devices & services** if you closed the prompt. Follow any restart notice
shown by Marketplace; installing a new integration and updating an already
loaded one are different.[1] The sidebar is for administrators. It can start
with just the existing Bluetooth cache. Local Wi-Fi observation and external
receivers remain optional. Nothing in Marketplace installs a receiver driver,
retunes a radio or makes an unknown device into a spectrum analyzer.

## Payload and compatibility

- The standard `custom_components/spectrum_observatory/` directory is the
  integration payload. The package contains the panel, translations and local
  icon; it does not install the repository's collectors or offline broker.
- The `homeassistant` value in `hacs.json` declares the tested floor,
  Home Assistant Core 2026.12.2. The metadata reference describes release
  version checks.[2] Do not assume compatibility with an older checkout.
- The icon lives inside the integration's `brand/` directory, as documented
  for packaged custom integrations.[3]
- No default-catalog inclusion, older HACS client test, live GitHub connection
  test, or hardware qualification follows from the offline package checks.
  The [verification notes](verification.md) describe what the isolated
  Core installer test exercises.

Use a backup and a test instance before installing on a working system. The
[manual fallback](../README.md#manual-fallback) remains
available. To uninstall, remove the config entry before uninstalling the
repository in Marketplace. A custom install has the same antenna, driver,
visibility and measurement limits as the other install path.

## Sources

[1] <https://raw.githubusercontent.com/home-assistant/home-assistant.io/current/source/_integrations/marketplace.markdown>

[2] <https://contributors.home-assistant.io/marketplace/reference/hacs-json/>

[3] <https://contributors.home-assistant.io/core/integrations/brands/>
