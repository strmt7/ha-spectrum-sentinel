# Portable SoapySDR receiver package

The [Dockerfile](../deploy/soapy/Dockerfile) packages the dedicated receiver
collector for Linux OCI runtimes. It keeps SoapySDR, NumPy and the Debian
SoapySDR 0.8 plugin family on the collector host, outside Home Assistant
Core.[1][5] The base is pinned to the Docker Official Images Debian index
on Amazon Public ECR. The index and both native image manifests were checked
against the same Docker Hub digests.[6] The build resolves packages from
the configured Debian stable repositories at build time, so their exact
versions can change between builds. No package install is needed at runtime.

**The default is a software check, not a radio check.** `check` prints a
versioned `software_only` JSON report containing the Soapy ABI and library
version and the installed module basenames. It neither loads plugins nor
invokes device enumeration, opens a radio, captures samples, or contacts a
Home Assistant server. Soapy's module-list API searches filesystem paths;
the device enumeration API instead initiates module loading.[2][3]

## Package verification without hardware

```sh
docker build --file deploy/soapy/Dockerfile \
  --tag spectrum-sentinel-soapy:test .
docker run --rm --network none --read-only --cap-drop ALL \
  --security-opt no-new-privileges --memory 256m --cpus 1 \
  spectrum-sentinel-soapy:test
```

Native amd64 and arm64 CI builds verify the image architecture and
non-root user, check the real Python/Soapy ABI and installed module inventory,
and load the packaged plugins in an isolated test. The ordinary Python tests
exercise a driver double. A separate CI-only C++ module exercises the real
SoapySDR loader, Python binding, and packaged `snapshot` command in five I/Q
formats. It tests short reads, mean power, peak hold, refusal of packed-only
samples, and cleanup after an early burst. It also checks the standalone
continuous collector's recovery after an overflow and a timestamp jump. The
[conformance profiles](receiver-compatibility-testing.md) describe which
checks passed through the native I/Q and element-count contract.[7]

The test module is built separately, then mounted as one read-only file. No
compiler or test module is installed in the receiver image. These receiver
tests have no radio mappings or network and a read-only root filesystem.
They do not qualify a physical adapter, firmware, or RF performance.[4]

## One authorized receive snapshot

The `snapshot` command requires `--dedicated` and exactly one `--device`
option with one nonempty `driver` and no duplicate fields. A capture request
rejects repeated options rather than silently replacing a selection. Fields
are passed as structured data; the collector refuses zero or multiple matches.
The driver filter scopes lookup, not plug-in initialization, and does not prove
that hardware is dedicated. A snapshot configures and reserves a receiver;
it is **not** passive inventory and must not be run against a shared adapter.[3]

For an explicitly dedicated **local test receiver**, supply its driver's
selector and compatible tuning and gain settings. If a device node is
needed, pass only that node, with permissions already arranged for the
non-root process (for example, a supplementary group for the selected node).
Do not run privileged or map an entire USB bus. Keep networking disabled for
local `--stdout` capture.[4]

The following example uses values supplied by that test deployment, not
hardware defaults:

```sh
docker run --rm --init --network none --read-only --cap-drop ALL \
  --security-opt no-new-privileges --memory 256m --cpus 1 \
  --device "$DEVICE_NODE:$DEVICE_NODE:rw" --group-add "$DEVICE_GROUP" \
  spectrum-sentinel-soapy:test snapshot --dedicated \
  --device "$SOAPY_SELECTOR" --source "$RECEIVER_ALIAS" \
  --center-hz "$CENTER_HZ" --rate-hz "$RATE_HZ" --gain-db "$GAIN_DB" \
  --stdout
```

The package attempts one RX burst, with at most 32,768 samples and a 32 MS/s
rate ceiling, including a check on the rate returned by the driver. The
collector supplies bounded read timeouts, deactivates and closes the stream,
and exits after the attempt. Normal interruption returns exit 130; native
startup or shutdown calls that do not return still need container-level
supervision. There is no automatic restart or continuous mode in this image.
The standalone `collectors.soapy_rx` command retains its original modes.

`--ha-url` is an alternative to `--stdout` only when the collector has
explicit network access to the configured HTTPS origin. Use the scoped
collector credential, not a Home Assistant user token. No Core permissions,
Supervisor settings, or host radio drivers are changed by the package.

The recipe does not install itself on HA OS or publish a registry image. A
physical receiver still needs separate qualification: device access and
ownership, driver/firmware behavior and sample integrity, and runtime impact.
Keep availability unknown until those checks have observed it.

## Sources

[1] <https://packages.debian.org/trixie/soapysdr0.8-module-all>

[2] <https://raw.githubusercontent.com/pothosware/SoapySDR/soapy-sdr-0.8.1/lib/Modules.in.cpp>

[3] <https://raw.githubusercontent.com/pothosware/SoapySDR/soapy-sdr-0.8.1/lib/Factory.cpp>

[4] <https://docs.docker.com/engine/containers/run/>

[5] <https://raw.githubusercontent.com/pothosware/SoapySDR/soapy-sdr-0.8.1/python/SoapySDR.in.i>

[6] <https://raw.githubusercontent.com/docker-library/repo-info/master/repos/debian/remote/trixie-slim.md>

[7] <https://raw.githubusercontent.com/pothosware/SoapySDR/soapy-sdr-0.8.1/include/SoapySDR/Device.hpp>
