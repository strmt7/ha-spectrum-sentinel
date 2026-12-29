# Five simulated Linux Wi-Fi radios

29 December 2026 · Read-only collection in a disposable AMD64 guest

Linux [mac80211_hwsim](https://docs.kernel.org/networking/mac80211_hwsim/mac80211_hwsim.html)
lets the same kernel answer real Netlink and `iw` requests for simulated
radios. Five interfaces exceed the integration’s limit of four per check.
With no access points, the network count should stay unavailable even
when the driver returns other information.

## What we observed

| Check | Result in this guest |
| --- | --- |
| Interface state | Three administratively up, two down. All five reported managed mode and no association. |
| Frequencies | Each radio listed 51 sub-GHz, 14 at 2.4 GHz, 39 at 5 GHz and 60 at 6 GHz. Respectively 51, 0, 15 and 60 were disabled. Across all radios, 630 of 820 entries were disabled. Several radios list the same center. |
| Transmit setting | Both readers returned 20 dBm on the three enabled interfaces and 0 dBm on both disabled interfaces. Neither value establishes actual output. |
| Cached observations | No access points, no survey readings, no busy-time estimate. Zero queued packets and zero queued bytes were valid. |
| Rotation | Each reader held its first group for two checks and the second for two checks. They omitted different radios on the first check. Every setting matched the same interface index, wireless device and PHY on both paths. |

Originally only the native path showed the queue. The guest’s `iw dev`
reply already included a multicast queue for each interface. After the
change the [guest check](../../../tests/hwsim_guest.py) read the same
backlog on both paths. The local fallback needs no additional commands.
The [ordinary tests](../../../tests/test_nl80211.py) also change counters,
reset them, replace the owner and remove individual fields. Those changes
are synthetic. This experiment provides no evidence about physical RF,
real packet delivery, firmware behavior, host permissions or coexistence.

## Replay without hardware

Run `python -B -m unittest discover -s tests -p test_nl80211.py -v` in
the test environment. The [fixture](../../../tests/wifi_hwsim.py) rebuilds
the selected public attributes in local byte order and preserves the
guest’s table layout. It omits addresses, raw kernel payloads and private
names. The test substitutes both transports. No VM is required.

For an independent check, use a throwaway VM with only a loopback device
at boot. Keep setup inside its RAM disk. Never load a test module into a
Home Assistant host or its container kernel.

1. Use a matching kernel and module set from the signed Debian archive.
   The test used [Linux](https://packages.debian.org/trixie/linux-image-amd64)
   `6.12.122+deb13-amd64`, [iw](https://packages.debian.org/trixie/iw)
   `6.9-1`, iproute2 `6.15.0-1` and Python 3.14.8. Copy the component’s
   Python sources under `/app/custom_components/spectrum_observatory/` and
   `hwsim_guest.py`, `wifi_hwsim.py` and `wifi_station_fixture.py` under
   `/app/tests/`. Include an empty `/guest-only` marker.
2. Use [direct Linux boot](https://www.qemu.org/docs/master/system/linuxboot.html)
   with one software-emulated CPU, 288 MiB, `-nodefaults -nic none
   -monitor none -display none -serial stdio -no-reboot`, an initramfs
   and `sentinel_simulation` on the kernel command line. Supply no host
   devices, drives, shares or credentials. The emulator ran as an
   unprivileged user in a separate offline, read-only container.
3. Guest init mounts procfs, sysfs and devtmpfs, checks the marker,
   command line and loopback-only roster, then loads the matching
   `mac80211_hwsim` and its dependencies with five radios. After verifying
   every PHY belongs to that driver, enable the first, third and fifth
   simulated network interfaces in name order. Leave the other two down.
   Start no wireless services.
4. Drop all groups and switch to UID and GID 65534 with no effective
   capabilities. Run `python3 -I -S -B /app/tests/hwsim_guest.py`, require
   its final pass line and a successful exit, then power off. The checker
   refuses to proceed without the guest markers and simulated driver.
   Compare any different kernel’s output with its own independently
   reviewed fixture before making compatibility claims.

The Debian package SHA-256 values were checked against the APT indexes.

| Package | SHA-256 |
| --- | --- |
| linux-image-6.12.122+deb13-amd64 6.12.122-1 | `0a8bcdd2e6177a15a3226a1e0e51b9b2d1d7b8f7a4c803fbcf934534f94350f1` |
| iw 6.9-1 | `61c0848fe4c98718f1f1ad7526ae4858d91f85e3139f0e723bed4bc2aa729422` |
| qemu-system-x86 1:10.0.13+ds-0+deb13u1 | `5e841d0723a657fd8bc2e9e1a085d24f47fcb3e4a0f94762e6c38b429f22fbb1` |

## Interpreting the queue

We compared `interface.c` and the `parse_txq_stats` function in `station.c`
from [upstream iw](https://www.kernel.org/pub/software/network/iw/) 5.4,
5.9, 5.19, 6.7, 6.9 and 6.17 after matching each archive to the
[published checksums](https://www.kernel.org/pub/software/network/iw/sha256sums.asc).
The six functions matched byte for byte. All six interface printers used
a 150-byte buffer. Only 6.9 was run in the VM.

An empty cell occupies its own column. The last column also has an
extra tab before it. Splitting on whitespace can shift a drop count into
another field. Require the exact header and column layout and ignore
tables that reach the buffer’s last printable byte. A shortened number
can still look valid. Keep [queue counters](../../observation-continuity.md#wi-fi-transmit-queues)
separate from channel activity.
