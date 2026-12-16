# Installation modes and direct receiver access

The integration runs in Home Assistant Core. Its setup, sidebar and relay
protocol do not require Supervisor, an app store, a particular network mode,
a GPU, or access to a radio. This is separate from the requirements of a
particular receiver or capture backend. The integration never changes how
Home Assistant itself is installed.

## Install paths

- **Home Assistant OS** on an appliance, bare metal or a VM: install the Core
  integration via [Marketplace](marketplace-install.md). An optional capture
  service can run as an HA OS app or on another machine. HA OS app configuration
  supports mapping specific device paths; that is a separate permission from
  installing this integration.[1][3][5]
- **Home Assistant Container** in an OCI runtime: use the same Core integration
  and configuration flow. Container has no Home Assistant Apps. A collector
  can instead run in its own container or as a host-local or remote service.
  Device mapping, host drivers and permissions are properties of the chosen
  collector deployment, not of the Core integration.[1][4][5]
- **Existing manual Core or Supervised deployments**: their upstream support
  ended with Home Assistant 2025.12.[2] The [component directory](../README.md#manual-fallback)
  remains self-contained for a compatible Core runtime. This repository does
  not claim an older Core version, a 32-bit build, or a particular legacy host
  works until it has been tested. The verified minimum is documented in the
  [Marketplace guide](marketplace-install.md).

The CI matrix exercises the same integration and Core Marketplace installer
on native Linux `amd64` and `arm64` runners. Both select the correct variant
of one pinned Core image index and run without hardware, host networking, or
Supervisor. The installer uses offline fixture transport, not a live catalog,
**Add from link**, or OAuth. These checks exercise Core and the package, not a
physical HA OS appliance, hypervisor USB passthrough, or driver.[6]

## Prefer the most informative available path

1. Use existing HA Bluetooth and [managed signal reports](ha-signal-strength.md)
   when HA owns access. A restricted container can use these paths without
   directly seeing a radio used by a loaded integration or proxy.
2. When the Core process can read the Linux Wi-Fi driver, the optional local
   observer reads existing cache, inventory, and link counters. If that path
   is absent or denied, leave the installation intact and use a scoped relay
   where the interface is visible. Do not change the network to get a reading.
3. When a dedicated receiver can expose I/Q or measured bins, use its documented
   native receive interface on the host with access to it. Keep the capture and
   FFT in that collector and send measured bins, not a driver's identity as a
   substitute for data. Separately identified recordings and surveys are also
   valid inputs, but they cannot trigger the continuous RF alert.

Use capability and runtime probes for each documented operation. A device
visible to Core may not expose measurements, and a receiver invisible to Core
may still work through an app, a sidecar, a VM device mapping, or a remote
collector. Keep those outcomes distinct. Unknown is a test status, not a verdict
about the device.

## Provisioning direct collectors

The Core package needs no radio library at install time. The optional
[SoapySDR OCI package](soapy-collector-container.md) supplies the native
dependencies for a separate Linux collector. Its default is a software-only
check; acquisition is a separate one-shot command for an explicitly dedicated
receiver. It does not install an HA OS app or replace the standalone collector.

For other installation modes, qualify a dedicated app image for HA OS or
an isolated host service separately. Keep device mapping and acquisition
opt-in. Do not replace a working host driver, broaden Core's privilege, or
enable a shared radio to make a probe pass.[3][4] `rtl-haos` provides a
comparable native-versus-HA-app example for RTL-SDR telemetry; it is not
evidence that the same hardware receives every band or that either
implementation is faster.[7]

The Marketplace package installs the integration, not the separate collector
or a driver. Qualify physical support separately with exact image and
architecture checks, clean install and removal, non-invasive discovery and
bounded RX on dedicated hardware. Record affected interfaces, dropped windows,
report cadence, and CPU/memory cost. A comparison against another project must
use the same hardware and evidence, or state why its numbers are not comparable.
See [diagnostic benchmarks](diagnostics-quality.md).

## Sources

[1] <https://www.home-assistant.io/installation/>

[2] <https://www.home-assistant.io/blog/2025/05/22/deprecating-core-and-supervised-installation-methods-and-32-bit-systems/>

[3] <https://contributors.home-assistant.io/apps/reference/configuration/>

[4] <https://www.home-assistant.io/installation/linux>

[5] <https://www.home-assistant.io/integrations/marketplace/>

[6] <https://docs.github.com/en/actions/reference/runners/github-hosted-runners>

[7] <https://raw.githubusercontent.com/jaronmcd/rtl-haos/main/README.md>
