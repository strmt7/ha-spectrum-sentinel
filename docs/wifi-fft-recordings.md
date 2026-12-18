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
| `ath9k` HT40 (type 2) | Lower 63 or upper 62 usable bins from a 128-point, 44 MHz FFT |
| `ath10k` (type 3) | 64, 128 or 256 bins for 22/44 MHz reported FFT bandwidth |
| `ath10k` (type 3) | 128 or 256 bins for 88 MHz reported FFT bandwidth |

The `ath10k` driver reports **FFT bandwidth**, not the nominal 20/40/80 MHz
channel label, and discards the 88 MHz/64-bin combination.[3]
Split `ath10k` channels and `ath11k` records remain unsupported.

### Choosing an ath9k HT40 half

For type 2 only, add `--half lower` or `--half upper` to either command.
For example, to examine frequencies below the bonded center on Linux, run

```sh
python -B -m collectors.ath_fft inspect --capture recording.dump --index 0 --half lower
```

The [Linux driver](https://github.com/torvalds/linux/blob/v6.18/drivers/net/wireless/ath/ath9k/common-spectral.c#L262-L335)
reports the primary frequency. The bonded center is 10 MHz higher for
[HT40+ and 10 MHz lower for HT40−](https://github.com/torvalds/linux/blob/v6.18/include/uapi/linux/nl80211.h#L5184-L5189).
Each bin is 343,750 Hz wide. Linux interpolates index 64. We also exclude
its two immediate neighbors because they frequently dominate the reference
recordings. This leaves indices 0–62 and 66–127, with a 1.03125 MHz gap.
A signal inside that gap can be missed.

The [halves have independent scales](https://wireless.docs.kernel.org/en/latest/en/users/drivers/ath9k/spectral_scan.html).
Each half uses its own strongest retained bin as 0 dB. Inspect both separately
when the signal location is unknown. Use distinct survey source IDs to keep
both visible. Comparing their peak heights cannot identify the stronger half.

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

### Full tone corpus

For the more extensive check, obtain all twelve `*_tones.dump` files at the
same pinned revision and run on Linux

```sh
python -B -m benchmarks.ath_fft_reference --all-tones /path/to/captures
```

The [complete report](../benchmarks/results/ath_all_tones.json) keeps two
experiments separate.

| Peak search | Files | Individual peaks within one bin | Group medians within one bin |
| --- | ---: | ---: | ---: |
| Entire recorded spectrum, AR9287 NOHT and HT20 plus QCA988x NOHT, HT20 and HT40 | 10 | 544/544 | 256/256 |
| Known AR9287 HT40 half after center exclusion | 2 | 93/96 | 24/24 |

For each record the check serializes the production survey to JSON and decodes
it through the integration. It compares all values, segment edges, backend,
unit and peak using a fixed offline clock. No sample is uploaded. An unexpected
digest, record count, geometry or wire mismatch stops the run. The full check
fails on any median miss, any full-spectrum individual miss, or a new loss
within an HT40 half group, even when another group improves.

The maximum full-spectrum error was 0.90909 bins. The six additional files
cover NOHT on both chipsets and QCA988x HT40− at 2.4 and 5 GHz and HT40+
at 2.4 GHz. The [Linux ath10k documentation](https://wireless.docs.kernel.org/en/latest/en/users/drivers/ath10k/spectral.html)
describes the binary sample interface. See the [source review](evidence/ht40/full-corpus-receipts.json).
All twelve files come from one public experiment. Neither the number of records
nor the number of channel settings is a count of independently tested radios.

### AR9287 HT40 replay

Use the same pinned [sample directory](https://github.com/simonwunderlich/FFT_eval/tree/93eb01e6a653917819a2e46e8561b3026625016a/samples)
and the two files named in the [HT40 results](../benchmarks/results/ath_ht40_reference.json).

```sh
python -B -m benchmarks.ath_ht40_reference /path/to/captures
```

The replay uses the labeled tone to choose the half, including the −14.5 MHz
tone for channel 11 and −15 MHz for channel 7. Within that half, 45 of 96
untrimmed peaks and 93 of 96 retained peaks fell within one bin of the label.
The three misses were at −7, +3 and +15 MHz on HT40+. The largest error was
40.64 bins (about 14 MHz). All 24 medians of four peak frequencies passed.
The center exclusion was chosen after reviewing these recordings. These
in-sample results check frequency placement with a known half. They cannot
establish blind detection accuracy, generalization to other radios or live
driver compatibility.

[Research receipts](evidence/ht40/receipts.json) cover the kernel documentation,
project overview and analysis. This product includes software developed by UncleCode (https://x.com/unclecode) as part of the Crawl4AI project (https://github.com/unclecode/crawl4ai).

## Sources

[1] <https://raw.githubusercontent.com/torvalds/linux/v6.18/drivers/net/wireless/ath/spectral_common.h>

[2] <https://raw.githubusercontent.com/simonwunderlich/FFT_eval/93eb01e6a653917819a2e46e8561b3026625016a/README.rst>

[3] <https://raw.githubusercontent.com/torvalds/linux/v6.18/drivers/net/wireless/ath/ath10k/spectral.c>
