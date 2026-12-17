# Import Wi-Fi chipset FFT recordings

Spectrum Sentinel can inspect raw power-bin records exported by some Atheros
Wi-Fi drivers. This is different from Wi-Fi channel counters or a list of
nearby access points. The importer reads a file already made by a receiver;
it does not start discovery, open a live radio, change channels, or configure
debugfs. A visible Wi-Fi interface does not guarantee FFT support.

## Supported layouts

The kernel defines a big-endian TLV header, with different bodies for each FFT
sample type.[1] The importer accepts:

| Driver record | Supported geometries |
| --- | --- |
| `ath9k` HT20 (type 1) | 56 recorded bins from a 64-point, 22 MHz FFT |
| `ath10k` (type 3) | 64, 128 or 256 bins for 22/44 MHz reported FFT bandwidth |
| `ath10k` (type 3) | 128 or 256 bins for 88 MHz reported FFT bandwidth |

The `ath10k` driver reports **FFT bandwidth**, not the nominal 20/40/80 MHz
channel label, and discards the 88 MHz/64-bin combination.[3]
Split `ath10k` channels, `ath9k` HT40 and `ath11k` records are not supported
by this importer. The two halves of `ath9k` HT40 have separate RSSI scales;
this importer does not combine them into one apparent measurement.[2]

## Inspect a file or import a recent sample

On Linux, pass an existing capture file and choose the zero-based record number:

```sh
python -B -m collectors.ath_fft inspect --capture recording.dump --index 0
```

On other platforms, the importer does not open a capture path. Pass an already
opened regular file on standard input with `--capture -`. For example, in a
shell that supports file redirection (including Windows Command Prompt):

```sh
python -B -m collectors.ath_fft inspect --capture - --index 0 < recording.dump
```

Use regular recording files only, not pipes or live device interfaces.

This prints the nominal frequency axis and bin values. The strongest reported
bin is 0 dB for that sample only. Zero magnitude codes are plotted at a
−120 dB display floor, not measured at that level. Neither the values nor peak
heights are comparable as absolute power across recordings. The output has no
wall-clock timestamp; the driver's internal counter is not UTC.

To show a recent sample in Home Assistant under **Measured surveys**, provide
that selected record's independently known UTC time. Use the scoped collector
key and an HTTPS Home Assistant origin to upload:

```sh
python -B -m collectors.ath_fft survey --capture recording.dump --index 0 \
  --source chipset-fft --recorded-at "$CAPTURE_UTC" --ha-url "$HA_ORIGIN"
```

The usual 120-second survey window applies. Without a known recent timestamp,
use `inspect` instead of supplying the current time. On uploads, only the
selected bins, time, band, backend and alias are sent. This path never creates
a live fixed-band frame or an alert. The importer limits work to 1 MiB, 4,096
records and 4 KiB per TLV body; an incomplete recording is rejected before a
result is emitted. On Linux it verifies the file's actual mount before reading.
It refuses kernel and unknown filesystems, even if mounted elsewhere. Use an
ordinary file on a supported filesystem such as ext4, XFS, Btrfs, or tmpfs.

## Verification on physical recordings

The FFT_eval sample corpus contains known tone offsets acquired by real Wi-Fi
chipsets at several configurations.[2] The production decoder located all 92
median peak positions within one FFT bin of their independently labeled tone
frequencies, across 200 records and 10 file/resolution combinations. An
additional 88 MHz capture (16 records, no tone labels) checks compatibility,
not accuracy. These results validate the nominal bin mapping on the tested
recordings, not power calibration, real-time coverage or detection accuracy.
See the [per-profile results](../benchmarks/results/ath_fft_reference.json).

To reproduce the labeled check on Linux, use the four `.dump` files in the
[reference cases](../benchmarks/ath_fft_reference.py). Obtain them from
`FFT_eval/samples` at the pinned `SOURCE_REF` with Git LFS, or download the
corresponding files from `media.githubusercontent.com`. The benchmark rejects
any file whose SHA-256 differs from the pinned value. No recordings are
included in Spectrum Sentinel.

```sh
python -B -m benchmarks.ath_fft_reference /path/to/captures
```

Unit and DOM tests also exercise unsupported geometries, malformed inputs,
separate survey labels and the sample-relative scale. Isolated Home Assistant
checks the actual upload, chart data and unchanged alert state.

## Sources

[1] <https://raw.githubusercontent.com/torvalds/linux/v6.18/drivers/net/wireless/ath/spectral_common.h>

[2] <https://raw.githubusercontent.com/simonwunderlich/FFT_eval/93eb01e6a653917819a2e46e8561b3026625016a/README.rst>

[3] <https://raw.githubusercontent.com/torvalds/linux/v6.18/drivers/net/wireless/ath/ath10k/spectral.c>
