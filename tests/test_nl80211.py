"""Read-only Generic Netlink: wire layout, cache data and fallback behavior."""

import errno
import struct
import sys
import time
import unittest
from functools import partial
from itertools import permutations, product
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import wifi_hwsim

from custom_components.spectrum_observatory import nl80211, observations
from custom_components.spectrum_observatory.observations import read_wifi_cache, run_iw
from custom_components.spectrum_observatory.remote_wifi import RemoteWifiFeed

FAMILY = 42


def attr(kind, value=b""):
    length = len(value) + 4
    return struct.pack("=HH", length, kind) + value + bytes((-length) % 4)


def genl(command, *attrs):
    return struct.pack("=BBH", command, 1, 0) + b"".join(attrs)


def number(kind, value, fmt="I"):
    return attr(kind, struct.pack("=" + fmt, value))


def packet(kind, payload=b"", *, flags=0, seq=12):
    length = len(payload) + 16
    return (
        struct.pack("=IHHII", length, kind, flags, seq, 1234)
        + payload
        + bytes((-length) % 4)
    )


def bss(freq, dbm, age):
    return genl(
        34,
        attr(
            0x8000 | 47,
            b"".join(
                [
                    attr(1, bytes.fromhex("aabbccddeeff")),
                    number(2, freq),
                    number(7, dbm, "i"),
                    number(10, age),
                    attr(6, b"private_identifier"),
                ]
            ),
        ),
    )


class KernelFixture:
    def __init__(self):
        self.calls = []
        self.permitted = True
        self.wdev = 70
        self.active, self.busy = 1000, 400

    def dump(self, family, cmd, ifindex, _deadline, *, wdev=None):
        if wdev != (self.wdev if cmd in (32, 50) else None):
            raise AssertionError((cmd, wdev))
        self.calls.append((family, cmd, ifindex))
        if (family, cmd) == (16, 3):
            return [genl(1, number(1, FAMILY, "H"), attr(2, b"nl80211\0"))]
        if (family, cmd) == (FAMILY, 5):
            identity = number(153, self.wdev, "Q") if self.wdev is not None else b""
            return [genl(7, number(3, 8), attr(4, b"private_interface\0"), identity)]
        if (family, cmd, ifindex) == (FAMILY, 32, 8):
            if not self.permitted:
                raise PermissionError(errno.EPERM, "test: cache not accessible")
            return [
                bss(2412, -5400, 15),
                bss(2412, -6200, 42),
                bss(5955, -6000, 120_001),
            ]
        if (family, cmd, ifindex) == (FAMILY, 50, 8):
            values = b"".join(
                [
                    number(1, 2412),
                    number(2, -95, "b"),
                    attr(3),
                    number(4, self.active, "Q"),
                    number(5, self.busy, "Q"),
                ]
            )
            return [genl(51, attr(84, values))]
        raise AssertionError(self.calls)


class NetlinkTests(unittest.TestCase):
    def test_relative_units_round_trip_without_inventing_dbm(self):
        from custom_components.spectrum_observatory.observations import (
            _summarize_channels,
            parse_wifi_cache,
        )

        def entry(mhz, signal, age=10):
            return genl(34, attr(47, number(2, mhz) + signal + number(10, age)))

        def relative(value):
            return number(8, value, "B")

        records = nl80211._records(
            [
                entry(2412, relative(0)),
                entry(2412, relative(100)),
                bss(2412, -5300, 10),
                entry(5180, relative(72)),
                entry(5180, relative(101)),
                entry(5180, relative(20) + relative(70)),
                entry(5180, number(8, 1)),
                entry(5180, relative(72), 120001),
                entry(5180, relative(72) + number(7, -4200, "i")),
            ],
            8,
            None,
        )
        rows = _summarize_channels(records)
        self.assertEqual([r["count"] for r in rows], [3, 1])
        self.assertEqual(
            rows[0]["relative_signal"], {"count": 2, "median": 50, "strongest": 100}
        )
        self.assertEqual(rows[0]["median_dbm"], -53)
        self.assertIsNone(rows[1]["median_dbm"])
        self.assertIsNone(rows[1]["strongest_dbm"])
        text = "".join(
            f"BSS private\n freq: {freq}\n signal: {signal}\n last seen: 10 ms ago\n"
            for freq, signal in [
                (2412, "0/100"),
                (2412, "100/100"),
                (2412, "-53 dBm"),
                (5180, "72/100"),
                (5180, "101/100"),
                (5180, "72/10"),
                (5180, "72/100\n signal: -42 dBm"),
            ]
        )
        self.assertEqual(parse_wifi_cache(text), rows)
        feed = RemoteWifiFeed()

        def send(channels, at):
            feed.accept(
                dict(
                    source="relay",
                    measured_at=at,
                    state="fresh",
                    interfaces=[dict(name="wifi0", state="fresh", channels=channels)],
                ),
                at,
            )

        send(rows, 1000)
        self.assertEqual(feed.summary(1000)[0]["interfaces"][0]["channels"], rows)
        for bad in [
            None,
            {},
            {"count": True, "median": 0, "strongest": 0},
            {"count": 2, "median": 0, "strongest": 0},
            {"count": 1, "median": 73, "strongest": 72},
            {"count": 1, "median": 72, "strongest": 101},
        ]:
            with self.assertRaises(ValueError):
                send([dict(rows[1], relative_signal=bad)], 1001)
        with self.assertRaises(ValueError):
            send([dict(rows[1], median_dbm=-70, strongest_dbm=-65)], 1001)
        self.assertEqual(feed.summary(1001)[0]["count"], 4)
        self.assertFalse(feed.summary(1046)[0]["interfaces"])

    def test_kernel_and_iw_centers_keep_integer_khz_offsets(self):
        from custom_components.spectrum_observatory.observations import (
            _summarize_channels,
            parse_wifi_cache,
        )

        def entry(extra):
            fields = number(2, 2412) + number(7, -4200, "i") + number(10, 2)
            return genl(34, attr(47, fields + extra))

        records = nl80211._records(
            [entry(number(20, offset)) for offset in (0, 5, 50, 500, 1000)]
            + [entry(b""), entry(number(20, 2, "B")), entry(number(20, 1) * 2)],
            8,
            None,
        )
        rows = _summarize_channels(records)
        self.assertEqual(
            [(r["frequency_mhz"], r["channel"], r["count"]) for r in rows],
            [(2412, 1, 2), (2412.005, None, 1), (2412.05, None, 1), (2412.5, None, 1)],
        )
        self.assertIs(type(rows[0]["frequency_mhz"]), int)
        text = "".join(
            f"BSS private\n freq: {freq}\n signal: -42 dBm\n last seen: 2 ms ago\n"
            for freq in (
                "2412",
                "2412.0",
                "2412.5",
                "2412.50",
                "2412.500",
                "2412.1000",
                "2412.1\n freq: 2412.2",
            )
        )
        self.assertEqual(parse_wifi_cache(text), rows)

    def test_survey_without_operating_flag_cannot_supply_a_live_noise_value(self):
        def row(mhz, *fields):
            return genl(51, attr(84, number(1, mhz) + b"".join(fields)))

        default = row(2412, number(2, -96, "b"))
        historical = row(
            5180, number(2, -86, "b"), number(4, 100, "Q"), number(5, 12, "Q")
        )
        # Even a plausible center or complete counter pair cannot replace IN_USE.
        for records in ([default], [historical], [default, historical]):
            self.assertIsNone(nl80211._surveys(records, 8, None)[0])
        current = row(2412, attr(3), number(4, 250, "Q"), number(5, 120, "Q"))
        for records in ([default, current, historical], [current, historical, default]):
            self.assertEqual(
                nl80211._surveys(records, 8, None)[0],
                nl80211.SurveyCounters(2412, None, 250, 120),
            )

    def test_channel_scan_time_is_distinct_from_radio_scan_time(self):
        previous = None
        base = 2**40
        for now, freq, scanned, expected in (
            (1, 5180, 5, None),
            (2, 5180, 5, 0),
            (3, 5180, 35, 30),
            (4, 5180, 15, None),
            (5, 5180, 116, None),
            (6, 5200, 120, None),
            (7, 5200, None, None),
            (8, 5200, 122, None),
            (48, 5200, 123, None),
            (49, 5200, 124, 1),
        ):
            fields = (
                number(1, freq)
                + attr(3)
                + number(4, base + now * 100, "Q")
                + number(7, base + now, "Q")
            )
            if scanned is not None:
                fields += number(9, base + scanned, "Q")
            messages = [
                genl(51, number(3, 8), attr(84, fields)),
                genl(51, number(3, 8), attr(84, number(9, 9000 + now, "Q"))),
            ]
            with (
                self.subTest(now=now),
                patch.object(observations, "monotonic", return_value=now),
            ):
                channel, radio, levels = nl80211._surveys(messages, 8, 70)
                self.assertEqual(levels, ())
                self.assertEqual(radio, {"scan": 9000 + now})
                rows, previous = observations._survey_reading(channel, previous)
                [row] = rows
                self.assertIsNone(row["busy_pct"])
                self.assertEqual(
                    row.get("channel_scan_ms"),
                    None if expected is None else {"active": 100, "scan": expected},
                )
                if now in (4, 5, 7, 8):
                    self.assertEqual(row["airtime_ms"], {"active": 100, "rx": 1})

    def test_extension_and_local_network_counters_are_independent(self):
        from custom_components.spectrum_observatory import observations
        from custom_components.spectrum_observatory.remote_wifi import _survey as relay

        base = 2**40
        previous = fallback = None
        for now, extension, local, expected in (
            (1, 15, 20, {}),
            (2, 15, 42, {"ext_busy": 0, "bss_rx": 22}),
            (3, 5, 65, {"bss_rx": 23}),
            (4, 20, None, {"ext_busy": 15}),
            (5, 140, 70, {}),
            (6, 141, 71, {"ext_busy": 1, "bss_rx": 1}),
            (46, 142, 72, {}),
        ):
            active = base + now * 100
            fields = (
                number(1, 5180)
                + attr(3)
                + number(4, active, "Q")
                + number(6, base + extension, "Q")
            )
            if local is not None:
                fields += number(11, base + local, "Q")
            text = (
                f"frequency: 5180 MHz [in use]\nchannel active time: {active} ms\n"
                f"extension channel busy time: {base + extension} ms\n"
            )
            with (
                self.subTest(now=now),
                patch.object(observations, "monotonic", return_value=now),
            ):
                raw = nl80211._surveys([genl(51, attr(84, fields))], 8, None)[0]
                native, previous = observations._survey_reading(raw, previous)
                iw, fallback, levels = observations._survey(text, fallback)
                self.assertEqual(levels, ())
                for rows, keys in (
                    (native, expected),
                    (iw, {k: v for k, v in expected.items() if k == "ext_busy"}),
                ):
                    self.assertEqual(relay(rows), rows)
                    self.assertIsNone(rows[0]["busy_pct"])
                    self.assertNotIn("airtime_ms", rows[0])
                    self.assertEqual(
                        rows[0].get("channel_times_ms"),
                        {"active": 100, **keys} if keys else None,
                    )
        self.assertEqual(
            observations._survey(
                text + "extension channel busy time: 0 ms\n", fallback
            ),
            ([], None, ()),
        )
        for key in (6, 11):
            self.assertIsNone(
                nl80211._surveys(
                    [genl(51, attr(84, fields + number(key, 0, "Q")))], 8, None
                )[0]
            )
        raw = nl80211._surveys(
            [
                genl(
                    51,
                    attr(
                        84,
                        number(1, 5180) + attr(3) + number(11, 3) + number(6, 0, "Q"),
                    ),
                )
            ],
            8,
            None,
        )[0]
        self.assertIsNone(raw.bss_rx)
        self.assertEqual(raw.ext_busy, 0)

    def test_survey_airtime_matches_iw_and_drops_reset_or_missing_fields(self):
        from custom_components.spectrum_observatory import observations
        from custom_components.spectrum_observatory.remote_wifi import _survey as relay

        text_previous = raw_previous = None
        for index, (rx, tx, expected) in enumerate(
            (
                (10, 5, None),
                (10, 30, {"active": 100, "rx": 0, "tx": 25}),
                (2, 45, {"active": 100, "tx": 15}),
                (4, None, {"active": 100, "rx": 2}),
                (None, 48, None),
                (7, 51, {"active": 100, "tx": 3}),
                (120, 55, {"active": 100, "tx": 4}),
            )
        ):
            active = 100 * (index + 1)
            fields = number(1, 2412) + attr(3) + number(4, active, "Q")
            text = f"frequency: 2412 MHz [in use]\nchannel active time: {active} ms\n"
            for key, name, count in ((7, "receive", rx), (8, "transmit", tx)):
                if count is not None:
                    fields += number(key, count, "Q")
                    text += f"channel {name} time: {count} ms\n"
            with (
                self.subTest(index=index),
                patch.object(observations, "monotonic", return_value=index + 1),
            ):
                raw = nl80211._surveys([genl(51, attr(84, fields))], 8, None)[0]
                native, raw_previous = observations._survey_reading(raw, raw_previous)
                iw, text_previous, levels = observations._survey(text, text_previous)
                self.assertEqual(levels, ())
                self.assertEqual(native, iw)
                self.assertEqual(relay(iw), iw)
                if expected is not None:
                    self.assertEqual(len(iw), 1)
                    self.assertEqual(iw[0]["airtime_ms"], expected)
                    self.assertIsNone(iw[0]["busy_pct"])
                else:
                    self.assertFalse(any("airtime_ms" in row for row in iw))
        self.assertIsNone(
            nl80211._surveys([genl(51, attr(84, fields + number(7, 3, "Q")))], 8, None)[
                0
            ]
        )
        self.assertEqual(
            observations._survey(text + "channel transmit time: 0 ms\n", None),
            ([], None, ()),
        )

    def test_survey_offset_changes_reset_counter_baseline_and_survive_relay(self):
        from custom_components.spectrum_observatory.observations import _survey_reading

        def survey(extra, active=100):
            fields = (
                number(1, 915)
                + attr(3)
                + number(4, active, "Q")
                + number(5, active // 2, "Q")
            )
            return nl80211._surveys([genl(51, attr(84, fields + extra))], 8, None)[0]

        for invalid in [number(12, 1000), number(12, 1, "B"), number(12, 1) * 2]:
            self.assertIsNone(survey(invalid))
        with patch(
            "custom_components.spectrum_observatory.observations.monotonic",
            side_effect=[1, 2, 3],
        ):
            _, previous = _survey_reading(survey(number(12, 5)), None)
            changed, previous = _survey_reading(survey(number(12, 15), 200), previous)
            stable, _ = _survey_reading(survey(number(12, 15), 300), previous)
        self.assertIsNone(changed[0]["busy_pct"])
        self.assertEqual(stable[0]["busy_pct"], 50)
        self.assertEqual(stable[0]["frequency_mhz"], 915.015)
        feed = RemoteWifiFeed()

        def send(freq, at):
            channel = dict(
                frequency_mhz=freq, count=1, median_dbm=-50, strongest_dbm=-50
            )
            iface = dict(name="wifi0", state="fresh", channels=[channel], survey=stable)
            feed.accept(
                dict(source="relay", measured_at=at, state="fresh", interfaces=[iface]),
                at,
            )

        send(915.005, 100)
        for bad in (915.0001, float("nan"), True, "915.005", 100000.001):
            with self.assertRaises(ValueError):
                send(bad, 101)
        [iface] = feed.summary(101)[0]["interfaces"]
        self.assertEqual(iface["survey"], stable)
        self.assertEqual(iface["channels"][0]["frequency_mhz"], 915.005)

    def test_wire_selects_only_the_discovered_device_or_legacy_index(self):
        fake = MagicMock()
        fake.__enter__.return_value = fake
        fake.getsockname.return_value = (321, 0)
        fake.recvmsg.return_value = (
            packet(3, struct.pack("=i", 0), seq=1),
            [],
            0,
            (0, 0),
        )
        with (
            patch.object(nl80211.socket, "AF_NETLINK", 16, create=True),
            patch.object(nl80211.socket, "MSG_TRUNC", 0x20, create=True),
            patch.object(nl80211.socket, "socket", return_value=fake),
        ):
            for cmd in (32, 50):
                for identity in (None, 0, (0x12345678 << 32) | 70, 2**64 - 1):
                    with self.subTest(cmd=cmd, identity=identity):
                        fake.sendto.reset_mock()
                        nl80211._kernel_dump(
                            FAMILY, cmd, 8, time.monotonic() + 1, wdev=identity
                        )
                        fake.sendto.assert_called_once()
                        request, destination = fake.sendto.call_args.args
                        self.assertEqual(destination, (0, 0))
                        selector = (
                            number(3, 8)
                            if identity is None
                            else number(153, identity, "Q")
                        )
                        flags = attr(218) if cmd == 50 else b""
                        self.assertEqual(request[16:], genl(cmd, selector, flags))

    def test_device_selector_cannot_expand_the_command_allowlist(self):
        for command, index, identity in (
            (32, 8, True),
            (50, 8, -1),
            (32, 8, 2**64),
            (50, None, 70),
            (5, None, 70),
            (33, 8, 70),
            (1, None, 70),
        ):
            with (
                self.subTest(command=command, identity=identity),
                self.assertRaises(ValueError),
            ):
                nl80211._kernel_dump(
                    FAMILY, command, index, time.monotonic() + 1, wdev=identity
                )

    def test_malformed_identity_cannot_silently_switch_to_index(self):
        kernel = KernelFixture()
        kernel.wdev = None

        def dump(*args, **kwargs):
            rows = kernel.dump(*args, **kwargs)
            if args[1] == 5:
                return [rows[0] + number(153, 70)]
            return rows

        [row] = nl80211.read_snapshot(dump=dump).interfaces
        self.assertIsNone(row.records)
        self.assertIsNone(row.survey)
        self.assertEqual(row.survey_issue, "unavailable")
        self.assertEqual(len(kernel.calls), 2)

    def test_mixed_inventory_preserves_healthy_radio_and_query_limit(self):
        for broken, expected in (
            ([genl(7, number(3, 1), number(153, 90))], [1, 8]),
            ([genl(7, number(3, 1), number(153, 90, "Q"))] * 2, [1, 8]),
            (
                [genl(7, number(3, 1), number(153, 90, "Q"), number(153, 91, "Q"))],
                [1, 8],
            ),
            (
                [genl(7, number(3, i), number(153, 90, "Q")) for i in range(1, 7)],
                [1, 2, 3, 8],
            ),
            ([genl(7, number(3, 1), number(3, 2))], [1, 2, 8]),
        ):
            kernel = KernelFixture()

            def dump(*args, kernel=kernel, broken=broken, **kwargs):
                rows = kernel.dump(*args, **kwargs)
                return broken + rows if args[1] == 5 else rows

            with self.subTest(broken=broken):
                rows = nl80211.read_snapshot(dump=dump).interfaces
                self.assertEqual([row.index for row in rows], expected)
                self.assertEqual(rows[-1].index, 8)
                self.assertTrue(rows[-1].records)
                self.assertEqual(rows[-1].survey.busy, 400)
                for bad in rows[:-1]:
                    self.assertIsNone(bad.records)
                    self.assertIsNone(bad.survey)
                    self.assertEqual(bad.survey_issue, "unavailable")
                self.assertEqual(len(kernel.calls), 4)

    def test_duplicate_scope_invalidates_only_the_affected_reply(self):
        for cmd in (32, 50):
            kernel = KernelFixture()

            def dump(*args, kernel=kernel, cmd=cmd, **kwargs):
                rows = kernel.dump(*args, **kwargs)
                if args[1] == cmd:
                    return [rows[0] + number(3, 9) + number(3, 8)]
                return rows

            [row] = nl80211.read_snapshot(dump=dump).interfaces
            self.assertEqual(row.records is None, cmd == 32)
            self.assertEqual(row.survey is None, cmd == 50)

    def test_radio_and_channel_scopes_fail_independently(self):
        channel = KernelFixture().dump(FAMILY, 50, 8, None, wdev=70)[0]

        def row(extra=b""):
            return genl(
                51,
                number(3, 8),
                attr(84, number(7, 42, "Q") + number(9, 0, "Q") + extra),
            )

        unscoped = genl(51, attr(84, number(7, 42, "Q")))
        self.assertEqual(nl80211._surveys([unscoped], 8, 70), (None, None, ()))
        expected = {"rx": 42, "scan": 0}
        self.assertEqual(nl80211._surveys([row()], 8, 70), (None, expected, ()))
        for rows in (
            [row(), row()],
            [row(number(7, 10, "Q"))],
            [row(attr(3))],
            [row(number(12, 2))],
            [row(number(2, -90, "b"))],
        ):
            survey, radio, levels = nl80211._surveys([channel, *rows], 8, 70)
            self.assertEqual(levels, ())
            self.assertIsNotNone(survey)
            self.assertIsNone(radio)
        self.assertEqual(
            nl80211._surveys([channel, row(), channel], 8, 70), (None, expected, ())
        )

    def test_radio_intervals_round_trip_only_with_native_provenance(self):
        feed = RemoteWifiFeed()
        times = dict(elapsed=1000, rx=25, scan=0)
        iface = dict(
            name="radio",
            state="waiting",
            channels=[],
            radio_times_ms=times,
            survey_issue="no_reading",
        )
        data = dict(
            source="relay",
            measured_at=100,
            backend="nl80211",
            state="waiting",
            interfaces=[iface],
        )
        feed.accept(data, 100)
        self.assertEqual(feed.summary(0)[0]["interfaces"][0]["radio_times_ms"], times)
        data["measured_at"] = 101
        for change in (
            dict(elapsed=40000),
            dict(rx=1001),
            dict(rx=-1),
            dict(tx=True),
            dict(busy=0),
        ):
            iface["radio_times_ms"] = {**times, **change}
            with self.assertRaises(ValueError):
                feed.accept(data, 101)
        iface["radio_times_ms"] = times
        with self.assertRaises(ValueError):
            feed.accept({**data, "backend": "iw"}, 101)

    def test_multiple_operating_channels_are_not_one_survey(self):
        kernel = KernelFixture()

        def dump(*args, **kwargs):
            rows = kernel.dump(*args, **kwargs)
            if args[1] == nl80211.GET_SURVEY:
                rows.append(genl(51, attr(84, number(1, 5180) + attr(3))))
            return rows

        [snap] = nl80211.read_snapshot(dump=dump).interfaces
        self.assertIsNone(snap.survey)
        self.assertTrue(snap.records)
        self.assertEqual(
            snap.channel_group,
            (
                nl80211.SurveyCounters(2412, -95, 1000, 400),
                nl80211.SurveyCounters(5180, None, None, None),
            ),
        )

    def test_multi_channel_airtime_matches_across_linux_readers(self):
        # Each direction may be missing, unchanged, increasing or reset.
        base = 2**55
        names = {
            6: "extension channel busy",
            7: "channel receive",
            8: "channel transmit",
        }

        def read(deltas, step, native, old):
            records, lines = [], []
            for freq in (2412, 5180):
                active = base + step * (20 if freq == 2412 else 50)
                fields = number(1, freq) + attr(3) + number(4, active, "Q")
                text = f"frequency: {freq} MHz [in use]\nchannel active time: {active} ms\n"
                for (key, name), delta in zip(names.items(), deltas, strict=True):
                    if delta is None or freq == 5180:
                        continue
                    value = base - 100 + delta * step
                    fields += number(key, value, "Q")
                    text += f"{name} time: {value} ms\n"
                records.append(genl(51, attr(84, fields)))
                lines.append(text)
            if step:
                records.reverse()
            if native:
                group = nl80211._surveys(records, 8, None)[2]
            else:
                group = observations._survey("".join(lines), None)[2]
            current = {}
            with patch.object(observations, "monotonic", return_value=step + 1):
                output = observations._group_readings(group, old, current, (8, 70))
            return output, current

        for ext, rx, tx in product((None, -1, 0, 20, 21), repeat=3):
            values = ext, rx, tx
            row = {"frequency_mhz": 2412}
            if ext in (0, 20):
                row["channel_times_ms"] = {"active": 20, "ext_busy": ext}
            directions = {k: v for k, v in (("rx", rx), ("tx", tx)) if v in (0, 20)}
            if directions:
                row["airtime_ms"] = {"active": 20, **directions}
            expected = (
                {"airtime_by_channel": [row, {"frequency_mhz": 5180}]}
                if len(row) > 1
                else {}
            )
            for native in (True, False):
                with self.subTest(native=native, values=values):
                    initial, previous = read(values, 0, native, {})
                    self.assertEqual(initial, {})
                    result, _ = read(values, 1, native, previous)
                    self.assertEqual(result, expected)

    def test_native_airtime_follows_offsets_and_survives_busy_reset(self):
        def read(step, old, identity=(8, 70)):
            records = []
            for offset in (0, 5):
                active = 1000 + step * (50 if offset else 20)
                fields = (
                    number(1, 915)
                    + number(12, offset)
                    + attr(3)
                    + number(4, active, "Q")
                )
                fields += number(5, 100 - step if offset else 101 + step, "Q")
                fields += number(11, 10 + step * offset, "Q") + number(
                    9, 80 + step, "Q"
                )
                records.append(genl(51, attr(84, fields)))
            current = {}
            channels = nl80211._surveys(records, 8, None)[2]
            with patch.object(observations, "monotonic", return_value=step + 1):
                result = observations._group_readings(channels, old, current, identity)
            return result, current

        first, old = read(0, {})
        self.assertNotIn("airtime_by_channel", first)
        result, old = read(1, old)
        self.assertEqual(
            result["busy_by_channel"][1]["busy_issue"], "counters_decreased"
        )
        self.assertEqual(
            result["airtime_by_channel"],
            [
                {
                    "frequency_mhz": 915,
                    "channel_times_ms": {"active": 20, "bss_rx": 0},
                    "channel_scan_ms": {"active": 20, "scan": 1},
                },
                {
                    "frequency_mhz": 915.005,
                    "channel_times_ms": {"active": 50, "bss_rx": 5},
                    "channel_scan_ms": {"active": 50, "scan": 1},
                },
            ],
        )
        self.assertNotIn("airtime_by_channel", read(2, old, identity=None)[0])
        self.assertNotIn("airtime_by_channel", read(2, old, identity=(8, 71))[0])
        self.assertNotIn("airtime_by_channel", read(41, old)[0])

    def test_multi_channel_noise_agrees_across_linux_readers(self):
        frequencies = (2412, 5180, 5955)
        for levels in product((None, -127, -89, 0), repeat=3):
            values = tuple(zip(frequencies, levels, strict=True))
            expected = (
                tuple(nl80211.SurveyCounters(f, n, None, None) for f, n in values)
                if any(v is not None for v in levels)
                else ()
            )
            for records in permutations(values):
                native = [genl(51, attr(84, number(1, 2462) + number(2, -88, "b")))]
                text = "frequency: 2462 MHz\nnoise: -88 dBm\n"
                for frequency, noise in records:
                    fields = number(1, frequency) + attr(3)
                    text += (
                        f"Survey data from wifi0\nfrequency: {frequency} MHz [in use]\n"
                    )
                    if noise is not None:
                        fields += number(2, noise, "b")
                        text += f"noise: {noise} dBm\n"
                    native.append(genl(51, attr(84, fields)))
                with self.subTest(records=records):
                    self.assertEqual(
                        nl80211._surveys(native, 8, None), (None, None, expected)
                    )
                    self.assertEqual(
                        observations._survey(text, None, interface="wifi0"),
                        ([], None, expected),
                    )

    def test_in_use_noise_keeps_offsets_and_rejects_ambiguous_sets(self):
        def row(freq, noise, extra=b""):
            return genl(
                51,
                number(3, 8),
                attr(84, number(1, freq) + attr(3) + number(2, noise, "b") + extra),
            )

        radio = genl(51, number(3, 8), attr(84, number(7, 42, "Q")))
        history = genl(51, attr(84, number(1, 2412) + number(2, -71, "b")))
        a, b = row(915, -127), row(915, 0, number(12, 5))
        expected = tuple(
            nl80211.SurveyCounters(f, n, None, None)
            for f, n in ((915, -127), (915.005, 0), (5180, None))
        )
        for order in ([a, b], [b, a]):
            self.assertEqual(
                nl80211._surveys([*order, radio, history, row(5180, -128)], 8, 70),
                (None, {"rx": 42}, expected),
            )
        for extra in (
            a,
            row(915, -90),
            row(5180, -90, attr(3)),
            row(5180, -90, number(12, 1000)),
            row(5180, -90, number(2, -87, "b")),
        ):
            self.assertEqual(
                nl80211._surveys([a, b, extra, radio], 8, 70), (None, {"rx": 42}, ())
            )
        many = [row(5000 + i * 5, -90) for i in range(17)]
        self.assertEqual(len(nl80211._surveys(many[:16], 8, 70)[2]), 16)
        self.assertEqual(nl80211._surveys(many, 8, 70), (None, None, ()))

    def test_cache_deadline_includes_queue_time_and_stops_followup_dumps(self):
        kernel = KernelFixture()
        with patch.object(nl80211, "time") as clock:
            clock.monotonic.return_value = 40
            with self.assertRaises(TimeoutError):
                nl80211.read_snapshot(dump=kernel.dump, deadline=40)
            self.assertEqual(kernel.calls, [])
            clock.monotonic.return_value = 39.9

            def dump(family, cmd, index, deadline, **kwargs):
                self.assertEqual(deadline, 40)
                if cmd == 32:
                    clock.monotonic.return_value = 40
                return kernel.dump(family, cmd, index, deadline, **kwargs)

            [snap] = nl80211.read_snapshot(dump=dump, deadline=40).interfaces
            self.assertEqual([cmd for _, cmd, _ in kernel.calls], [3, 5, 32])
            self.assertEqual(snap.survey_issue, "timeout")

    def test_only_queries_registered_family_interfaces_and_cached_records(self):
        kernel = KernelFixture()
        snapshots = nl80211.read_snapshot(dump=kernel.dump).interfaces
        self.assertEqual(
            kernel.calls,
            [(16, 3, None), (FAMILY, 5, None), (FAMILY, 32, 8), (FAMILY, 50, 8)],
        )
        self.assertEqual(len(snapshots), 1)
        self.assertEqual(snapshots[0].index, 8)
        self.assertEqual(snapshots[0].records[0], (2412, -54, 15))
        self.assertEqual(
            snapshots[0].survey, nl80211.SurveyCounters(2412, -95, 1000, 400)
        )
        self.assertNotIn("private", repr(snapshots))

    def test_no_registered_family_returns_no_interfaces_without_probing_again(self):
        operations = []

        def dump(family, cmd, ifindex, _deadline):
            operations.append((family, cmd, ifindex))
            return [genl(1, number(1, 16, "H"), attr(2, b"nlctrl\0"))]

        self.assertEqual(nl80211.read_snapshot(dump=dump).interfaces, [])
        self.assertEqual(operations, [(16, 3, None)])

    def test_denied_scan_dump_does_not_hide_available_survey(self):
        kernel = KernelFixture()
        kernel.permitted = False
        snapshots = nl80211.read_snapshot(dump=kernel.dump).interfaces
        self.assertIsNone(snapshots[0].records)
        self.assertEqual(snapshots[0].survey[1], -95)

    def test_explicit_kernel_interface_scope_mismatch_cannot_be_reported(self):
        kernel = KernelFixture()

        def dump(family, cmd, ifindex, deadline, **kwargs):
            rows = kernel.dump(family, cmd, ifindex, deadline, **kwargs)
            if cmd == nl80211.GET_SCAN:
                return [row + number(nl80211.IFINDEX, 9) for row in rows]
            if cmd == nl80211.GET_SURVEY:
                return [*rows, rows[0] + number(nl80211.WDEV, 71, "Q")]
            return rows

        [reading] = nl80211.read_snapshot(dump=dump).interfaces
        self.assertIsNone(reading.records)
        self.assertIsNone(reading.survey)
        self.assertEqual(len(kernel.calls), 4)

    def test_multipart_only_accepts_matching_sequence_and_handles_done(self):
        raw = (
            packet(FAMILY, b"wrong", seq=11)
            + packet(FAMILY, b"first")
            + packet(FAMILY, b"second")
            + packet(3, struct.pack("=i", 0))
        )
        self.assertEqual(
            nl80211._dump_packet(raw, FAMILY, 12), ([b"first", b"second"], True)
        )

    def test_interrupted_failed_and_truncated_dumps_are_not_readings(self):
        for raw in (
            packet(FAMILY, b"data", flags=0x10),
            packet(3, struct.pack("=i", -5)),
            packet(2, struct.pack("=i", -1)),
            packet(4),
            packet(FAMILY, b"partial")[:18],
        ):
            with self.subTest(raw=raw), self.assertRaises(OSError):
                nl80211._dump_packet(raw, FAMILY, 12)

    def test_native_transport_refuses_commands_that_modify_radio_state(self):
        with self.assertRaises(ValueError):
            nl80211._kernel_dump(FAMILY, 33, 8, time.monotonic() + 1)
        with self.assertRaises(ValueError):
            nl80211._kernel_dump(FAMILY, 32, None, time.monotonic() + 1)
        with self.assertRaises(ValueError):
            nl80211._kernel_dump(16, 3, 8, time.monotonic() + 1)

    @unittest.skipUnless(
        sys.platform == "linux", "real Generic Netlink socket requires Linux"
    )
    def test_kernel_control_dump_completes_without_an_iw_binary(self):
        got = nl80211._kernel_dump(16, 3, None, time.monotonic() + 3)
        self.assertTrue(any(b"nlctrl\0" in msg for msg in got))


class FallbackTests(unittest.IsolatedAsyncioTestCase):
    async def test_hwsim_readers_rotate_different_windows_without_mixing_settings(self):
        with (
            patch.object(observations.sys, "platform", "linux"),
            patch.object(nl80211, "native_available", return_value=True),
            patch.object(
                nl80211,
                "read_snapshot",
                new=partial(nl80211.read_snapshot, dump=wifi_hwsim.dump),
            ),
        ):
            native = await wifi_hwsim.check_rotation(observations, run_iw, "nl80211")
        iw = await wifi_hwsim.check_rotation(observations, wifi_hwsim.iw, "iw")
        self.assertNotEqual(native[0], iw[0])

    def test_iw_queue_keeps_empty_columns_and_rejects_truncation(self):
        title, header, values = wifi_hwsim.listing().splitlines()[-3:]
        parse = observations._iw_queue
        self.assertEqual(
            parse([title, header, "\t\t\t0\t\t\t8\t\t\t\t55\t\t"], 0),
            {"backlog_bytes": 0, "drops": 8, "dequeued_bytes": 55},
        )
        self.assertEqual(
            parse([title, header, "\t\t\t\t4294967295\t\t\t\t\t\t\t\t0"], 0),
            {"backlog_packets": 0xFFFFFFFF, "dequeued_packets": 0},
        )
        full = "\t\t\t" + "\t".join(["1000000"] * 8 + ["", ""])
        remain = 149 - len(header) - len(full) - 2
        self.assertTrue(1 < remain <= 10)
        safe = full + "2" * (remain - 1)
        self.assertEqual(
            parse([title, header, safe], 0)["dequeued_packets"], int("2" * (remain - 1))
        )
        for malformed in (
            [title, header],
            [title, values, header],
            [title, header, safe + "1"],
            [title, header, values.replace("\t\t0", "\t9\t0")],
            [title, header, values[:-2]],
            [title, header.replace("qsz-byt", "unknown"), values],
            [title, header, values + "\t0"],
            [title, header, values.replace("0", "4294967296", 1)],
            [title, header, values.replace("0", "-1", 1)],
            [title, header, values.replace("\t", " ")],
        ):
            self.assertIsNone(parse(malformed, 0), malformed)

    async def test_iw_local_queue_restarts_after_a_gap_reset_or_owner_change(self):
        port, table = wifi_hwsim.listing().split("phy#3", 1)[0].split("\t\tmulticast")
        heading = "\t\tmulticast" + table.rsplit("\n", 2)[0] + "\n"
        previous = {}
        calls = []

        async def run(listing, *args):
            calls.append(args)
            if args == ("dev",):
                return listing
            return await wifi_hwsim.iw(*args)

        def block(start):
            return heading + f"\t\t\t0\t5\t{start}\t{start + 1}\t1\t2\t3\t4\t\t5\n"

        gauge = {"backlog_bytes": 0, "backlog_packets": 5}
        delta = {
            **gauge,
            "elapsed_ms": 1000,
            "flows": 1,
            "drops": 1,
            "ecn_marks": 0,
            "overlimit": 0,
            "collisions": 0,
            "dequeued_bytes": 0,
            "dequeued_packets": 0,
        }
        changed = port.replace("0x400000001", "0x400000002")
        no_device = port.replace("\t\twdev 0x400000001\n", "")
        for at, listing, expected in (
            (1, port + block(10), gauge),
            (2, port + block(11), delta),
            (3, port + block(0), gauge),
            (4, port + block(1), delta),
            (5, port + block(2) + block(2), None),
            (6, port + block(3), gauge),
            (7, port + block(4), delta),
            (8, changed + block(5), gauge),
            (9, changed + block(6), delta),
            (49, changed + block(7), gauge),
            (50, no_device + block(8), gauge),
            (51, no_device + block(9), gauge),
            (52, changed + block(10), gauge),
            (53, changed.replace("phy#4", "phy#3") + block(11), gauge),
            (54, changed.replace("phy#4", "phy#3") + block(12), delta),
            (55, port + heading + "bad\n", None),
            (56, port, None),
        ):
            calls.clear()
            with patch.object(observations, "monotonic", return_value=at):
                result = await read_wifi_cache(
                    partial(run, listing), previous, include_phy=True
                )
            [row] = result["interfaces"]
            self.assertEqual(row.get("tx_queue"), expected, at)
            self.assertEqual(row["tx_levels"], [{"mbm": 2000}])
            self.assertEqual(
                calls,
                [
                    ("dev",),
                    ("dev", "wlan4", "scan", "dump"),
                    ("dev", "wlan4", "survey", "dump"),
                ],
            )
        relay = await read_wifi_cache(wifi_hwsim.iw)
        self.assertTrue(relay["interfaces"])
        self.assertFalse(any("tx_queue" in row for row in relay["interfaces"]))

    def test_s1g_centers_require_precision_and_a_matching_control_subchannel(self):
        def read(code, extra, frequency=914, offset=0):
            fields = (
                number(38, frequency)
                + number(290, offset)
                + number(159, code)
                + number(160, 915)
                + extra
            )
            setting = nl80211._link_setting(None, nl80211._attr_items(fields))
            self.assertEqual(setting.width, nl80211.CHANNEL_WIDTHS[code])
            return observations._interface_result(
                "wifi0", "waiting", [], [], None, (setting,)
            )

        primary = attr(345, b"")
        half = number(291, 500)
        self.assertEqual(
            read(10, half + primary)["s1g_channels"],
            [{"center_khz": 915500, "primary_2mhz": True}],
        )
        self.assertEqual(
            read(10, primary, 913, 500)["s1g_channels"],
            [{"center_khz": 915000, "primary_2mhz": True}],
        )
        self.assertNotIn("s1g_channels", read(10, b"", 913, 500))
        for code, width in enumerate((1, 2, 4, 8, 16), 8):
            for i in range(width):
                khz = 915005 - width * 500 + i * 1000 + 500
                row = read(code, number(291, 5), *divmod(khz, 1000))
                self.assertEqual(row["s1g_channels"], [{"center_khz": 915005}])
        for extra in (
            half + half,
            number(291, 1000),
            half + number(161, 917),
            half + number(322, 1),
            number(291, 499),
        ):
            self.assertNotIn("s1g_channels", read(10, extra))
        self.assertNotIn("s1g_channels", read(8, half + primary, 915, 500))
        for bad in (primary + primary, attr(345, b"x")):
            self.assertEqual(
                read(10, half + bad)["s1g_channels"], [{"center_khz": 915500}]
            )

    def test_channel_centers_follow_control_block_and_ignore_ambiguous_values(self):
        for width in (40, 80, 160, 320):
            for i in range(width // 20):
                f = 6105 - width // 2 + 10 + i * 20
                self.assertEqual(nl80211.channel_centers(f, width, [6105]), (6105,))
                self.assertFalse(nl80211.channel_centers(f + 0.001, width, [6105]))
        base = number(38, 5745) + number(159, 4) + number(160, 5775)
        for extra, expected in (
            (number(161, 5210), (5775, 5210)),
            (b"", ()),
            (number(161, 5210) * 2, ()),
            (number(161, 5695), ()),
            (number(161, 5210) + number(160, 5775), ()),
        ):
            setting = nl80211._link_setting(None, nl80211._attr_items(base + extra))
            self.assertEqual(setting.centers, expected)
            self.assertEqual(setting.width, "80+80")

    def test_puncturing_requires_a_valid_pattern_and_an_enabled_primary(self):
        for code, width, mask in ((3, 80, 8), (5, 160, 192), (13, 320, 0xC000)):
            center = 5955 + width // 2 - 10
            base = number(38, 5955) + number(159, code) + number(160, center)
            pattern = number(322, mask)
            for extra in (
                pattern,
                pattern * 2,
                pattern + number(160, center),
                pattern + number(161, 6000),
                number(322, 1),
                number(322, 5),
                number(322, 65536),
                attr(322, b"x"),
            ):
                with self.subTest(width=width, extra=extra):
                    setting = nl80211._link_setting(
                        14, nl80211._attr_items(base + extra)
                    )
                    self.assertEqual(setting.width, width)
                    self.assertEqual(
                        setting.puncturing, (center, mask) if extra == pattern else None
                    )

    async def test_interface_control_channels_preserve_link_scope_offsets_and_widths(
        self,
    ):
        def link(i, fields):
            return attr(0x8000 | (i + 1), number(313, i, "B") + fields)

        level = number(98, -125, "i")
        channel = (
            number(38, 5180) + number(159, 4) + number(160, 5210) + number(161, 5775)
        )
        split = {"frequency_mhz": 5180, "width_mhz": "80+80"}
        precise = number(38, 915) + number(290, 5) + number(159, 8)
        mlo = attr(
            0x8000 | 312,
            link(14, channel + level)
            + link(1, precise)
            + link(7, attr(6, b"secret"))
            + link(0, number(98, 0)),
        )
        for fields, expected, power in (
            (
                mlo,
                [
                    {"link": 1, "frequency_mhz": 915.005, "width_mhz": 1},
                    {"link": 14, **split},
                ],
                [{"link": 0, "mbm": 0}, {"link": 14, "mbm": -125}],
            ),
            (channel, [split], None),
            (channel + number(159, 4), [{"frequency_mhz": 5180}], None),
            (channel + level + level, [split], None),
            (channel + number(38, 5180) + level, None, [{"mbm": -125}]),
            (precise + number(290, 2), None, None),
            (number(38, 5955) + number(159, 99), [{"frequency_mhz": 5955}], None),
            (channel + mlo, None, None),
            (attr(312, link(1, channel) + link(1, precise)), None, None),
        ):
            kernel = KernelFixture()

            def dump(*args, extra=fields, fixture=kernel, **kwargs):
                rows = fixture.dump(*args, **kwargs)
                return [rows[0] + extra] if args[1] == 5 else rows

            with (
                self.subTest(fields=fields),
                patch.object(
                    nl80211,
                    "read_snapshot",
                    side_effect=partial(nl80211.read_snapshot, dump=dump),
                ),
            ):
                reading = await observations._read_native_cache({})
                [row] = reading["interfaces"]
                self.assertEqual(row.get("operating_channels"), expected)
                self.assertEqual(
                    row.get("reported_links"), [0, 1, 7, 14] if fields == mlo else None
                )
                self.assertNotIn("secret", str(row))
                if fields == mlo:
                    self.assertEqual(
                        row["channel_centers"],
                        [{"link": 14, "centers_mhz": [5210, 5775]}],
                    )
                elif expected == [split]:
                    self.assertEqual(
                        row["channel_centers"], [{"centers_mhz": [5210, 5775]}]
                    )
                else:
                    self.assertNotIn("channel_centers", row)
                self.assertEqual(row.get("tx_levels"), power)
                self.assertEqual(row["survey"][0]["frequency_mhz"], 2412)
                self.assertEqual([cmd for _, cmd, _ in kernel.calls], [3, 5, 32, 50])
        for code, width in enumerate(
            (20, 20, 40, 80, "80+80", 160, 5, 10, 1, 2, 4, 8, 16, 320)
        ):
            fields = nl80211._attr_items(number(38, 5955) + number(159, code))
            self.assertEqual(nl80211._link_setting(None, fields).width, width)

    async def test_transmit_settings_use_only_the_existing_interface_reply(self):
        def link(i, value):
            data = number(313, i, "B") + attr(6, b"secret")
            if value is not None:
                data += number(98, value, "i")
            return attr(0x8000 | (i + 1), data)

        single = number(98, -125, "i")
        multi = attr(0x8000 | 312, link(14, 1775) + link(1, None) + link(0, 0))
        for fields, expected in (
            (single, [{"mbm": -125}]),
            (multi, [{"link": 0, "mbm": 0}, {"link": 14, "mbm": 1775}]),
            (single + multi, None),
            (single + single, None),
            (attr(98, b"x"), None),
            (number(98, 10001), None),
            (attr(312, link(2, 1) + link(2, 2)), None),
            (attr(312, link(15, 1)), None),
            (attr(312, b"x"), None),
            (attr(312, attr(2, number(313, 0, "B") + single)), None),
            (attr(312, attr(1, number(313, 0, "B") + single + single)), None),
        ):
            kernel = KernelFixture()
            kernel.permitted = False

            def dump(*args, extra=fields, fixture=kernel, **kwargs):
                rows = fixture.dump(*args, **kwargs)
                return [rows[0] + extra] if args[1] == 5 else rows

            with (
                self.subTest(fields=fields),
                patch.object(observations.sys, "platform", "linux"),
                patch.object(nl80211, "native_available", return_value=True),
                patch.object(
                    nl80211,
                    "read_snapshot",
                    side_effect=partial(nl80211.read_snapshot, dump=dump),
                ),
            ):
                reading = await read_wifi_cache(run_iw)
                [row] = reading["interfaces"]
                self.assertEqual(row.get("tx_levels"), expected)
                self.assertEqual(row["state"], "unavailable")
                self.assertEqual(row["survey"][0]["noise_dbm"], -95)
                self.assertNotIn("secret", repr(reading))
                self.assertEqual([cmd for _, cmd, _ in kernel.calls], [3, 5, 32, 50])

    async def test_interface_queue_separates_backlog_from_interval_counters(self):
        kernel = KernelFixture()
        kernel.permitted = False
        previous = {}

        def dump(*args, **kwargs):
            rows = kernel.dump(*args, **kwargs)
            if args[1] == 5:
                rows[0] += extra + number(98, 1500)
            return rows

        def queue(drops, packets):
            return attr(265, number(2, 0) + number(4, drops) + number(10, packets))

        with (
            patch.object(
                nl80211,
                "read_snapshot",
                side_effect=partial(nl80211.read_snapshot, dump=dump),
            ),
            patch.object(observations, "monotonic") as clock,
        ):
            for at, phy, identity, fields, expected in (
                (1, 0, 70, queue(1000, 5000), {"backlog_packets": 0}),
                (
                    2,
                    0,
                    70,
                    queue(1000, 5100),
                    {
                        "backlog_packets": 0,
                        "elapsed_ms": 1000,
                        "drops": 0,
                        "dequeued_packets": 100,
                    },
                ),
                (3, 0, 70, queue(1001, 1), {"backlog_packets": 0}),
                (
                    4,
                    0,
                    70,
                    queue(1002, 10),
                    {
                        "backlog_packets": 0,
                        "elapsed_ms": 1000,
                        "drops": 1,
                        "dequeued_packets": 9,
                    },
                ),
                (5, 1, 70, queue(1003, 12), {"backlog_packets": 0}),
                (6, 1, 71, queue(1004, 13), {"backlog_packets": 0}),
                (46, 1, 71, queue(1005, 14), {"backlog_packets": 0}),
                (
                    47,
                    1,
                    71,
                    attr(265, number(4, 1007)),
                    {"elapsed_ms": 1000, "drops": 2},
                ),
                (
                    48,
                    1,
                    71,
                    queue(1010, 20),
                    {"backlog_packets": 0, "elapsed_ms": 1000, "drops": 3},
                ),
                (49, 1, None, queue(1012, 40), {"backlog_packets": 0}),
                (50, 1, None, queue(1013, 50), {"backlog_packets": 0}),
                (51, 1, 71, attr(265, b"bad"), None),
                (52, 1, 71, queue(1015, 60), {"backlog_packets": 0}),
                (53, 1, 71, queue(1016, 70) * 2, None),
                (
                    54,
                    1,
                    71,
                    attr(
                        265,
                        number(1, 0xFFFFFFFF)
                        + number(2, 7) * 2
                        + attr(4, b"x")
                        + number(7, 88)
                        + number(11, 99),
                    ),
                    {"backlog_bytes": 0xFFFFFFFF},
                ),
            ):
                clock.return_value = at
                kernel.wdev = identity
                extra = number(1, phy) + fields
                reading = await observations._read_native_cache(previous)
                [row] = reading["interfaces"]
                self.assertEqual(row.get("tx_queue"), expected, at)
                self.assertEqual(row["tx_levels"], [{"mbm": 1500}])
                self.assertEqual(row["state"], "unavailable")
                self.assertEqual([cmd for _, cmd, _ in kernel.calls], [3, 5, 32, 50])
                kernel.calls.clear()

    def test_interface_queue_fields_do_not_include_phy_or_vendor_values(self):
        raw = b"".join(number(key, 100 + key) for key in range(1, 13))
        self.assertEqual(
            nl80211._interface_queue(raw),
            {
                "backlog_bytes": 101,
                "backlog_packets": 102,
                "flows": 103,
                "drops": 104,
                "ecn_marks": 105,
                "overlimit": 106,
                "collisions": 108,
                "dequeued_bytes": 109,
                "dequeued_packets": 110,
            },
        )

    def test_queue_relay_requires_native_scoped_unsigned_fields(self):
        stats = {
            "backlog_bytes": 0,
            "backlog_packets": 3,
            "elapsed_ms": 39999,
            "flows": 1,
            "drops": 2,
            "ecn_marks": 0,
            "overlimit": 1,
            "collisions": 0,
            "dequeued_bytes": 0xFFFFFFFF,
            "dequeued_packets": 500,
        }
        item = dict(name="radio", state="waiting", channels=[], tx_queue=stats)
        frame = dict(
            source="relay",
            measured_at=100,
            backend="nl80211",
            state="waiting",
            interfaces=[item],
        )
        feed = RemoteWifiFeed()
        feed.accept(frame, 100)
        self.assertEqual(feed.summary(100)[0]["interfaces"][0]["tx_queue"], stats)
        self.assertFalse(feed.summary(145)[0]["interfaces"])
        for bad in (
            None,
            {},
            [],
            {"backlog_bytes": False},
            {"backlog_packets": -1},
            {"elapsed_ms": 1000},
            {"drops": 0},
            {"elapsed_ms": 40000, "drops": 1},
            {"elapsed_ms": 0, "drops": 0},
            {"backlog_bytes": 2**32},
            {"elapsed_ms": 100, "drops": 1.0},
            {"ssid": "private"},
        ):
            with (
                self.subTest(bad=bad),
                self.assertRaisesRegex(ValueError, "transmit queue"),
            ):
                RemoteWifiFeed().accept(
                    dict(frame, interfaces=[dict(item, tx_queue=bad)]), 100
                )
        with self.assertRaisesRegex(ValueError, "transmit queue"):
            RemoteWifiFeed().accept(dict(frame, backend="iw"), 100)

    async def test_radio_permissions_require_one_local_adapter_and_one_u32(self):
        phy = number(1, 0)
        mask = number(333, 0x80000001)
        for fields, expected in (
            (phy + mask, 0x80000001),
            (phy + number(333, 0), 0),
            (phy + number(333, 0xFFFFFFFF), 0xFFFFFFFF),
            (phy, None),
            (mask, None),
            (phy + phy + mask, None),
            (phy + mask + mask, None),
            (phy + attr(333, b"x"), None),
            (phy + number(333, 1, "Q"), None),
        ):
            kernel = KernelFixture()

            def dump(*args, extra=fields, fixture=kernel, **kwargs):
                rows = fixture.dump(*args, **kwargs)
                return [rows[0] + extra] if args[1] == 5 else rows

            with (
                self.subTest(fields=fields),
                patch.object(observations.sys, "platform", "linux"),
                patch.object(nl80211, "native_available", return_value=True),
                patch.object(
                    nl80211,
                    "read_snapshot",
                    side_effect=partial(nl80211.read_snapshot, dump=dump),
                ),
            ):
                local = await read_wifi_cache(run_iw, include_phy=True)
                [row] = local["interfaces"]
                self.assertEqual(row.get("local_radio_mask"), expected)
                self.assertEqual(row["survey"][0]["noise_dbm"], -95)
                relay = await read_wifi_cache(run_iw)
                self.assertNotIn("local_radio_mask", repr(relay))
                feed = RemoteWifiFeed()
                feed.accept(dict(local, source="relay", measured_at=100), 100)
                self.assertNotIn("local_radio_mask", repr(feed.summary(100)))
                self.assertEqual(
                    [cmd for _, cmd, _ in kernel.calls], [3, 5, 32, 50] * 2
                )

    async def test_phy_number_only_reaches_local_reports_from_a_unique_attribute(self):
        for fields, expected in (
            (number(1, 0), 0),
            (number(1, 19), 19),
            (number(1, 19) + number(1, 20), None),
            (attr(1, b"x"), None),
            (b"", None),
            (number(1, 2) + number(3, 8), None),
        ):
            kernel = KernelFixture()

            def dump(*args, extra=fields, fixture=kernel, **kwargs):
                rows = fixture.dump(*args, **kwargs)
                return [rows[0] + extra] if args[1] == 5 else rows

            with (
                self.subTest(fields=fields),
                patch.object(observations.sys, "platform", "linux"),
                patch.object(nl80211, "native_available", return_value=True),
                patch.object(
                    nl80211,
                    "read_snapshot",
                    side_effect=partial(nl80211.read_snapshot, dump=dump),
                ),
            ):
                local = await read_wifi_cache(run_iw, include_phy=True)
                relay = await read_wifi_cache(run_iw)
                [row] = local["interfaces"]
                self.assertEqual(row["name"], "radio-8")
                self.assertEqual(row.pop("local_phy", None), expected)
                self.assertEqual(local, relay)
                self.assertNotIn("private_interface", repr(local))
                self.assertNotIn("wdev", repr(local))
                commands = [3, 5] if fields.endswith(number(3, 8)) else [3, 5, 32, 50]
                self.assertEqual([cmd for _, cmd, _ in kernel.calls], commands * 2)

    async def test_local_phy_keeps_identity_when_native_cache_is_unavailable(self):
        kernel = KernelFixture()
        kernel.permitted = False

        def dump(*args, **kwargs):
            rows = kernel.dump(*args, **kwargs)
            return [rows[0] + number(1, 0)] if args[1] == 5 else rows

        with (
            patch.object(observations.sys, "platform", "linux"),
            patch.object(nl80211, "native_available", return_value=True),
            patch.object(
                nl80211,
                "read_snapshot",
                side_effect=partial(nl80211.read_snapshot, dump=dump),
            ),
        ):
            ids = {}
            reading = await observations.read_wifi_cache(
                observations.run_iw, local_ids=ids, include_phy=True
            )
            [row] = reading["interfaces"]
            self.assertEqual(row["local_phy"], 0)
            self.assertFalse(row["channels"])
            self.assertEqual(ids, {"radio-8": (8, kernel.wdev, 0)})
            self.assertNotIn("wdev", repr(row))
            self.assertEqual([cmd for _, cmd, _ in kernel.calls], [3, 5, 32, 50])

    async def test_local_identity_without_survey_never_enters_a_cache_report(self):
        kernel = KernelFixture()
        local_ids = {}
        previous = {}

        def dump(*args, **kwargs):
            if args[1] == 50:
                raise PermissionError
            return kernel.dump(*args, **kwargs)

        with (
            patch.object(observations.sys, "platform", "linux"),
            patch.object(nl80211, "native_available", return_value=True),
            patch.object(
                nl80211,
                "read_snapshot",
                side_effect=partial(nl80211.read_snapshot, dump=dump),
            ),
        ):
            for identity in (2**40 + 1, 2**40 + 2, None):
                kernel.wdev = identity
                reading = await observations.read_wifi_cache(
                    observations.run_iw, previous, local_ids=local_ids
                )
                self.assertEqual(reading["count"], 2)
                self.assertEqual(
                    local_ids, {"radio-8": (8, identity, None)} if identity else {}
                )
                self.assertFalse(previous)
                if identity is not None:
                    self.assertNotIn(str(identity), str(reading))
                self.assertEqual(
                    reading, await observations.read_wifi_cache(observations.run_iw)
                )

    async def test_invalid_phy_preserves_noise_without_extending_a_survey(self):
        kernel = KernelFixture()
        previous = {}

        def dump(*args, **kwargs):
            rows = kernel.dump(*args, **kwargs)
            return [rows[0] + claim] if args[1] == 5 else rows

        with (
            patch.object(observations.sys, "platform", "linux"),
            patch.object(nl80211, "native_available", return_value=True),
            patch.object(
                nl80211,
                "read_snapshot",
                side_effect=partial(nl80211.read_snapshot, dump=dump),
            ),
        ):
            for claim, issue in (
                (b"", "baseline"),
                (b"", None),
                (number(1, 0) + number(1, 7), "unknown_identity"),
                (attr(1, b"x"), "unknown_identity"),
                (b"", "baseline"),
                (b"", None),
            ):
                kernel.active += 100
                kernel.busy += 50
                reading = await read_wifi_cache(run_iw, previous)
                [row] = reading["interfaces"]
                [survey] = row["survey"]
                self.assertEqual(survey["noise_dbm"], -95)
                self.assertEqual(survey.get("busy_issue"), issue)
                self.assertEqual(survey["busy_pct"], None if issue else 50)
                self.assertEqual(bool(previous), not claim)
                self.assertEqual([cmd for _, cmd, _ in kernel.calls], [3, 5, 32, 50])
                kernel.calls.clear()

    def test_inventory_match_excludes_missing_and_conflicting_wireless_ids(self):
        members = set()
        rows = [
            genl(7, number(3, 1), number(1, 0), number(153, 111, "Q")),
            genl(7, number(3, 2), number(1, 0), number(153, 222, "Q")),
            genl(7, number(153, 222, "Q")),
            genl(7, number(3, 3), number(1, 0)),
            genl(7, number(3, 4), number(153, 444, "Q")),
        ]
        nl80211._interface_inventory(rows, members=members)
        self.assertEqual(members, {(1, 111, 0)})

    async def test_native_multi_channel_noise_breaks_counter_continuity(self):
        kernel = KernelFixture()
        kernel.permitted = False
        previous = {}

        def dump(*args, **kwargs):
            rows = kernel.dump(*args, **kwargs)
            if args[1] == nl80211.GET_SURVEY and multi:
                rows.append(
                    genl(
                        51,
                        number(3, 8),
                        attr(84, number(1, 5180) + attr(3) + number(2, -89, "b")),
                    )
                )
            return rows

        with (
            patch.object(observations.sys, "platform", "linux"),
            patch.object(nl80211, "native_available", return_value=True),
            patch.object(
                nl80211,
                "read_snapshot",
                side_effect=partial(nl80211.read_snapshot, dump=dump),
            ),
        ):
            for multi in (False, True, False):
                kernel.active += 100
                kernel.busy += 50
                reading = await observations.read_wifi_cache(
                    observations.run_iw, previous
                )
                [row] = reading["interfaces"]
                self.assertEqual(row["state"], "unavailable")
                if multi:
                    self.assertNotIn((8, kernel.wdev, None), previous)
                    self.assertEqual(
                        row["busy_by_channel"],
                        [
                            {"frequency_mhz": 2412, "busy_issue": "baseline"},
                            {"frequency_mhz": 5180, "busy_issue": "no_reading"},
                        ],
                    )
                    self.assertEqual(row["survey"], [])
                    self.assertNotIn("survey_issue", row)
                    self.assertEqual(
                        row["noise_by_channel"],
                        [
                            {"frequency_mhz": 2412, "noise_dbm": -95},
                            {"frequency_mhz": 5180, "noise_dbm": -89},
                        ],
                    )
                else:
                    self.assertNotIn("noise_by_channel", row)
                    self.assertEqual(row["survey"][0]["busy_issue"], "baseline")
        self.assertEqual([cmd for _, cmd, _ in kernel.calls], [3, 5, 32, 50] * 3)

    async def test_linux_readers_keep_busy_intervals_with_their_exact_channels(self):
        kernel = KernelFixture()
        base = 2**55
        native, fallback = {}, {}
        channels = []

        def dump(*args, **kwargs):
            rows = kernel.dump(*args, **kwargs)
            if args[1] != nl80211.GET_SURVEY:
                return rows
            return [
                genl(
                    51,
                    number(3, 8),
                    attr(
                        84,
                        number(1, freq)
                        + attr(3)
                        + number(4, active, "Q")
                        + number(5, busy, "Q"),
                    ),
                )
                for freq, active, busy in channels
            ]

        async def run(*args):
            if args == ("dev",):
                return "Interface wifi0\n ifindex 8" + (
                    f"\n wdev {kernel.wdev:#x}" if kernel.wdev else ""
                )
            if args[2] == "scan":
                return ""
            return "".join(
                f"Survey data from wifi0\nfrequency: {freq} MHz [in use]\n"
                f"channel active time: {active} ms\nchannel busy time: {busy} ms\n"
                for freq, active, busy in reversed(channels)
            )

        async def check(now, records, expected):
            channels[:] = records
            with (
                patch.object(observations, "monotonic", return_value=now),
                patch.object(nl80211, "time") as clock,
            ):
                clock.monotonic.return_value = now
                first = await observations.read_wifi_cache(observations.run_iw, native)
                second = await observations.read_wifi_cache(run, fallback)
            for report in (first, second):
                [row] = report["interfaces"]
                self.assertEqual(row["survey"], [])
                self.assertNotIn("survey_issue", row)
                self.assertNotIn("noise_by_channel", row)
                fields = [
                    {
                        "frequency_mhz": f,
                        **(
                            {"busy_issue": value}
                            if isinstance(value, str)
                            else {"active_ms": value[0], "busy_ms": value[1]}
                        ),
                    }
                    for f, value in zip(
                        sorted(x[0] for x in records), expected, strict=True
                    )
                ]
                self.assertEqual(row["busy_by_channel"], fields)
                self.assertNotIn(str(base), repr(row))
                feed = RemoteWifiFeed()
                feed.accept(
                    {
                        "state": report["state"],
                        "source": "office",
                        "measured_at": now,
                        "backend": report["backend"],
                        "interfaces": [row],
                    },
                    now,
                )
                self.assertEqual(
                    feed.summary(now)[0]["interfaces"][0]["busy_by_channel"], fields
                )

        with (
            patch.object(observations.sys, "platform", "linux"),
            patch.object(nl80211, "native_available", return_value=True),
            patch.object(
                nl80211,
                "read_snapshot",
                side_effect=partial(nl80211.read_snapshot, dump=dump),
            ),
        ):
            await check(1, [(2412, base, 0), (5180, base, base)], ["baseline"] * 2)
            await check(
                2,
                [(5180, base + 20, base + 20), (2412, base + 100, 0)],
                [(100, 0), (20, 20)],
            )
            await check(
                3,
                [(2412, base + 200, 1), (5180, 200, 40)],
                [(100, 1), "counters_decreased"],
            )
            await check(
                4,
                [(2412, base + 200, 1), (5180, 300, 65)],
                ["no_active_time", (100, 25)],
            )
            await check(
                5,
                [(2412, base + 201, 3), (5180, 500, 165)],
                ["invalid_interval", (200, 100)],
            )
            await check(6, [(2412, base + 301, 4), (5955, 600, 265)], ["baseline"] * 2)
            await check(46, [(2412, base + 401, 5), (5955, 700, 365)], ["gap"] * 2)
            kernel.wdev = 71
            await check(47, [(2412, base + 501, 6), (5955, 800, 465)], ["baseline"] * 2)
            kernel.wdev = None
            await check(
                48, [(2412, base + 601, 7), (5955, 900, 565)], ["unknown_identity"] * 2
            )
            self.assertFalse(native or fallback)
        self.assertEqual([cmd for _, cmd, _ in kernel.calls], [3, 5, 32, 50] * 9)

    async def test_native_cache_rotates_in_pairs_and_restarts_absent_surveys(self):
        rotation = nl80211.InterfaceRotation()
        previous = {}
        last = set()
        kernel = KernelFixture()

        def dump(family, cmd, index, deadline, *, wdev=None):
            if cmd == 3:
                return kernel.dump(family, cmd, index, deadline)
            if cmd == 5:
                return [
                    genl(7, number(3, i), number(1, i), number(153, i, "Q"))
                    for i in range(1, 10)
                ]
            self.assertEqual(index, wdev)
            kernel.wdev = wdev
            return kernel.dump(family, cmd, 8, deadline, wdev=wdev)

        with (
            patch.object(observations.sys, "platform", "linux"),
            patch.object(nl80211, "native_available", return_value=True),
            patch.object(
                nl80211,
                "read_snapshot",
                side_effect=partial(nl80211.read_snapshot, dump=dump),
            ),
        ):
            for group in ((1, 2, 3, 4), (5, 6, 7, 8), (1, 2, 3, 9), (4, 5, 6, 7)):
                for _ in range(2):
                    kernel.active += 100
                    kernel.busy += 25
                    members = set()
                    report = await observations.read_wifi_cache(
                        observations.run_iw,
                        previous,
                        rotation=rotation,
                        include_phy=True,
                        local_members=members,
                    )
                    self.assertEqual(members, {(i, i, i) for i in range(1, 10)})
                    self.assertNotIn("members", repr(report))
                    self.assertEqual(report["interface_total"], 9)
                    self.assertEqual(report["count"], 8)
                    for index, row in zip(group, report["interfaces"], strict=True):
                        self.assertEqual(row["name"], f"radio-{index}")
                        survey = row["survey"][0]
                        if index in last:
                            self.assertEqual(survey["busy_pct"], 25)
                        else:
                            self.assertEqual(survey["busy_issue"], "baseline")
                    last = set(group)

    async def test_cache_and_managed_links_share_the_phy_limit(self):
        calls = []

        def dump(family, cmd, index, deadline, *, wdev=None):
            if cmd == 3:
                return KernelFixture().dump(family, cmd, index, deadline)
            if cmd == 5:
                return [
                    genl(
                        7,
                        number(3, i),
                        number(1, phy),
                        number(5, 2),
                        number(153, i, "Q"),
                    )
                    for i, phy in reversed(list(enumerate((0, 0, 0, 0, 1, 2), 1)))
                ]
            self.assertIn(cmd, (32, 50))
            self.assertEqual(index, wdev)
            calls.append((cmd, index))
            return []

        expected = [1, 2, 5, 6]
        with patch.object(
            nl80211,
            "read_snapshot",
            side_effect=partial(nl80211.read_snapshot, dump=dump),
        ):
            result = await observations._read_native_cache({})
        self.assertEqual(result["interface_total"], 6)
        self.assertEqual(
            [row["name"] for row in result["interfaces"]],
            [f"radio-{i}" for i in expected],
        )
        self.assertEqual(calls, [(cmd, i) for i in expected for cmd in (32, 50)])
        calls.clear()
        links = nl80211.read_station_links(dump=dump)
        self.assertEqual([link.index for link in links], expected)
        self.assertEqual(calls, [(32, i) for i in expected])

    def test_partial_phy_metadata_never_groups_unknown_adapters(self):
        phys = {1: 0, 2: 0, 3: None, 4: None, 5: 1, 6: 2}
        self.assertEqual(nl80211.interface_window(phys, set(), 0)[0], [1, 3, 5, 6])
        self.assertEqual(nl80211.interface_window(phys, {1, 6}, 0)[0], [2, 3, 4, 5])
        self.assertEqual(
            nl80211.interface_window(dict.fromkeys(phys), set(), 0)[0], [1, 2, 3, 4]
        )
        self.assertEqual(
            nl80211.interface_window({1: 0, 2: 0, 3: 0, 4: 1, 5: 1}, set(), 0)[0],
            [1, 2, 4, 5],
        )

    async def test_phy_changes_break_channel_and_whole_radio_intervals(self):
        kernel = KernelFixture()
        previous = {}

        def dump(*args, **kwargs):
            rows = kernel.dump(*args, **kwargs)
            if args[1] == 5 and phy is not None:
                rows[0] += number(1, phy)
            if args[1] == 50:
                rows.append(genl(51, number(3, 8), attr(84, number(7, tick * 50, "Q"))))
            return rows

        with (
            patch.object(
                nl80211,
                "read_snapshot",
                side_effect=partial(nl80211.read_snapshot, dump=dump),
            ),
            patch.object(observations, "monotonic") as clock,
        ):
            last_phy = None
            for tick, phy in enumerate((0, 0, 7, 7, None, None, 0, 0)):
                clock.return_value = tick
                kernel.active += 100
                kernel.busy += 25
                result = await observations._read_native_cache(previous)
                [row] = result["interfaces"]
                [survey] = row["survey"]
                self.assertEqual(survey["noise_dbm"], -95)
                self.assertNotIn("local_phy", row)
                if tick and phy == last_phy:
                    self.assertEqual(survey["busy_pct"], 25)
                    self.assertEqual(row["radio_times_ms"], {"elapsed": 1000, "rx": 50})
                else:
                    self.assertEqual(survey["busy_issue"], "baseline")
                    self.assertIsNone(survey["busy_pct"])
                    self.assertNotIn("radio_times_ms", row)
                last_phy = phy
                self.assertEqual(len(previous), 2)
                self.assertEqual([cmd for _, cmd, _ in kernel.calls], [3, 5, 32, 50])
                kernel.calls.clear()

    async def test_radio_only_without_cache_access_tracks_consecutive_samples(self):
        kernel = KernelFixture()
        kernel.permitted = False
        previous = {}

        def dump(*args, **kwargs):
            rows = kernel.dump(*args, **kwargs)
            if args[1] != 50:
                return rows
            return [genl(51, number(3, 8), attr(84, fields))]

        with (
            patch.object(
                nl80211,
                "read_snapshot",
                side_effect=partial(nl80211.read_snapshot, dump=dump),
            ),
            patch.object(observations, "monotonic") as clock,
        ):
            for at, identity, rx, tx, active, expected in [
                (1, 70, 100, 10, None, None),
                (2, 70, 123, 10, None, dict(elapsed=1000, rx=23, tx=0, scan=0)),
                (3, 70, 1, 11, 300, dict(elapsed=1000, tx=1, scan=0)),
                (4, 70, 2, 12, 10, None),
                (5, 70, 2000, None, 20, dict(elapsed=1000, active=10, scan=0)),
                (45, 70, 2001, 13, None, None),
                (46, 71, 2002, 14, None, None),
                (47, None, 2003, 15, None, None),
                (48, None, 2004, 16, None, None),
            ]:
                clock.return_value = at
                kernel.wdev = identity
                fields = b"".join(
                    number(key, v, "Q")
                    for key, v in ((7, rx), (8, tx), (9, 0), (4, active))
                    if v is not None
                )
                result = await observations._read_native_cache(previous)
                [iface] = result["interfaces"]
                self.assertEqual(iface.get("radio_times_ms"), expected, at)
                self.assertFalse(iface["survey"])
                self.assertEqual([cmd for _, cmd, _ in kernel.calls], [3, 5, 32, 50])
                kernel.calls.clear()

    async def test_resolved_inventory_conflict_starts_a_new_baseline(self):
        kernel = KernelFixture()

        def dump(*args, **kwargs):
            rows = kernel.dump(*args, **kwargs)
            if args[1] == 5 and kernel.active == 2000:
                return rows + [genl(7, number(3, 9), number(153, kernel.wdev, "Q"))]
            return rows

        counters = {}
        with patch.object(
            nl80211,
            "read_snapshot",
            side_effect=partial(nl80211.read_snapshot, dump=dump),
        ):
            await observations._read_native_cache(counters)
            self.assertTrue(counters)
            kernel.active = 2000
            conflict = await observations._read_native_cache(counters)
            self.assertEqual(conflict["state"], "unavailable")
            self.assertEqual(counters, {})
            self.assertEqual(len(kernel.calls), 6)
            kernel.active = 3000
            resumed = await observations._read_native_cache(counters)
            [survey] = resumed["interfaces"][0]["survey"]
            self.assertIsNone(survey["busy_pct"])
            self.assertEqual(survey["busy_issue"], "baseline")

    async def test_reused_index_between_cache_and_survey_cannot_bridge_counters(self):
        kernel = KernelFixture()
        identity = (17 << 32) | 70
        kernel.wdev = identity
        counters = {}

        def dump(*args, **kwargs):
            if args[1] == 50 and kernel.active == 2000:
                self.assertEqual(kwargs, {"wdev": identity})
                kernel.wdev += 1
                raise OSError(errno.ENODEV, "original device removed")
            return kernel.dump(*args, **kwargs)

        with patch.object(
            nl80211,
            "read_snapshot",
            side_effect=partial(nl80211.read_snapshot, dump=dump),
        ):
            await observations._read_native_cache(counters)
            self.assertTrue(counters)
            kernel.active = 2000
            interrupted = await observations._read_native_cache(counters)
            [row] = interrupted["interfaces"]
            self.assertEqual(row["survey_issue"], "unavailable")
            self.assertEqual(row["survey"], [])
            self.assertTrue(row["channels"])
            self.assertEqual(counters, {})
            kernel.active = 3000
            replacement = await observations._read_native_cache(counters)
            [survey] = replacement["interfaces"][0]["survey"]
            self.assertIsNone(survey["busy_pct"])
            self.assertEqual(survey["busy_issue"], "baseline")

    async def test_native_survey_outcome_is_scoped_and_recovers_without_a_retry(self):
        from custom_components.spectrum_observatory.observations import (
            _read_native_cache,
        )

        kernel = KernelFixture()

        def dump(*args, **kwargs):
            result = kernel.dump(*args, **kwargs)
            if args[1] == nl80211.GET_SURVEY:
                if isinstance(outcome, OSError):
                    raise outcome
                if outcome is not None:
                    return outcome
            return result

        counters = {}
        with patch.object(
            nl80211,
            "read_snapshot",
            side_effect=partial(nl80211.read_snapshot, dump=dump),
        ):
            for outcome, expected in (
                (OSError(errno.EOPNOTSUPP, "private"), "not_supported"),
                (PermissionError(errno.EACCES, "private"), "denied"),
                (PermissionError(errno.EPERM, "private"), "denied"),
                (TimeoutError("private"), "timeout"),
                (OSError(errno.ENODEV, "private"), "unavailable"),
                ([], "no_reading"),
                (None, None),
            ):
                with self.subTest(outcome=outcome):
                    kernel.calls.clear()
                    reading = await _read_native_cache(counters)
                    [row] = reading["interfaces"]
                    self.assertEqual(row["state"], "fresh")
                    self.assertEqual(reading["count"], 2)
                    self.assertEqual(len(kernel.calls), 4)
                    self.assertNotIn("private", repr(reading))
                    if expected:
                        self.assertEqual(row["survey_issue"], expected)
                        self.assertEqual(row["survey"], [])
                        self.assertEqual(counters, {})
                    else:
                        self.assertNotIn("survey_issue", row)
                        self.assertEqual(row["survey"][0]["noise_dbm"], -95)
                        self.assertIsNone(row["survey"][0]["busy_pct"])

    @patch("custom_components.spectrum_observatory.observations.sys.platform", "linux")
    @patch(
        "custom_components.spectrum_observatory.observations.asyncio.create_subprocess_exec",
        side_effect=AssertionError("unexpected iw invocation"),
    )
    @patch.object(nl80211, "native_available", return_value=True)
    async def test_native_reports_take_precedence_over_iw(self, _available, _spawn):
        kernel = KernelFixture()
        counters = {}
        with patch.object(
            nl80211,
            "read_snapshot",
            side_effect=partial(nl80211.read_snapshot, dump=kernel.dump),
        ):
            first = await read_wifi_cache(run_iw, counters)
            kernel.active, kernel.busy = 2000, 650
            second = await read_wifi_cache(run_iw, counters)
            for identity in (71, None, None, 70):
                kernel.wdev = identity
                kernel.active += 100
                next_read = await read_wifi_cache(run_iw, counters)
                self.assertIsNone(next_read["interfaces"][0]["survey"][0]["busy_pct"])
                self.assertEqual(
                    next_read["interfaces"][0]["survey"][0]["busy_issue"],
                    "baseline" if identity else "unknown_identity",
                )
        _spawn.assert_not_called()
        self.assertEqual(first["backend"], "nl80211")
        self.assertEqual(first["state"], "fresh")
        self.assertEqual(first["count"], 2)
        self.assertEqual(first["interfaces"][0]["name"], "radio-8")
        self.assertEqual(first["interfaces"][0]["channels"][0]["median_dbm"], -58)
        self.assertIsNone(first["interfaces"][0]["survey"][0]["busy_pct"])
        self.assertEqual(second["interfaces"][0]["survey"][0]["busy_pct"], 25)

    @patch("custom_components.spectrum_observatory.observations.sys.platform", "linux")
    @patch(
        "custom_components.spectrum_observatory.observations.asyncio.create_subprocess_exec",
        side_effect=AssertionError("unexpected iw retry"),
    )
    async def test_native_failure_ends_read_and_resets_counters(self, spawn):
        for error in (PermissionError(), TimeoutError(), OSError(errno.EPROTO, "dump")):
            counters = {"old": 1}
            with (
                self.subTest(error=error),
                patch.object(nl80211, "native_available", return_value=True),
                patch.object(nl80211, "read_snapshot", side_effect=error) as read,
                patch.object(observations, "monotonic", return_value=10),
            ):
                result = await read_wifi_cache(run_iw, counters)
                read.assert_called_once_with(deadline=50, offset=0)
                self.assertEqual(result["backend"], "nl80211")
                self.assertEqual(result["state"], "unavailable")
                self.assertIsNone(result["count"])
                self.assertEqual(counters, {})
        spawn.assert_not_called()

    @patch.object(sys, "platform", "linux")
    async def test_python_socket_features_select_transport_before_io(self):
        features = dict(
            AF_NETLINK=16,
            SOCK_RAW=3,
            MSG_TRUNC=32,
            socket=SimpleNamespace(recvmsg=lambda: None),
        )
        with patch.object(nl80211, "socket", SimpleNamespace(**features)):
            self.assertTrue(nl80211.native_available())
        for missing in features:
            api = SimpleNamespace(**features)
            if missing == "socket":
                api.socket = SimpleNamespace()
            else:
                delattr(api, missing)
            with (
                self.subTest(missing=missing),
                patch.object(nl80211, "socket", api),
                patch.object(nl80211, "read_snapshot") as native,
                patch.object(observations, "run_iw", AsyncMock(return_value="")) as iw,
            ):
                result = await read_wifi_cache(iw)
                self.assertEqual(
                    (result["backend"], result["state"]), ("iw", "no_interface")
                )
                iw.assert_awaited_once_with("dev")
                iw.side_effect = FileNotFoundError
                counters = {"old": 1}
                self.assertEqual(
                    (await read_wifi_cache(iw, counters))["state"], "no_iw"
                )
                self.assertEqual(counters, {})
                native.assert_not_called()

    @patch.object(sys, "platform", "win32")
    async def test_non_linux_skips_both_transports(self):
        counters = {"old": 1}
        with (
            patch.object(nl80211, "read_snapshot") as native,
            patch.object(observations, "run_iw", AsyncMock()) as iw,
        ):
            result = await read_wifi_cache(iw, counters)
            self.assertEqual(result["state"], "unsupported")
            self.assertEqual(counters, {})
            native.assert_not_called()
            iw.assert_not_awaited()


class RelayTests(unittest.TestCase):
    def test_link_inventory_survives_without_settings_and_rejects_mismatches(self):
        def read(ids, backend="nl80211", **settings):
            feed = RemoteWifiFeed()
            iface = {
                "name": "wifi0",
                "state": "waiting",
                "channels": [],
                "reported_links": ids,
                **settings,
            }
            feed.accept(
                {
                    "source": "desk",
                    "measured_at": 100,
                    "state": "waiting",
                    "backend": backend,
                    "interfaces": [iface],
                },
                100,
            )
            return feed.summary(100)[0]["interfaces"][0]

        for backend in ("iw", "nl80211"):
            self.assertEqual(read([14, 0, 7], backend)["reported_links"], [0, 7, 14])
            self.assertEqual(
                read(list(range(15)), backend)["reported_links"], list(range(15))
            )
        for ids in (
            None,
            [],
            "1",
            [False],
            [[]],
            [1.0],
            [-1],
            [15],
            [1, 1],
            list(range(16)),
        ):
            with self.subTest(ids=ids), self.assertRaises(ValueError):
                read(ids)
        for settings in (
            {"backend": None},
            {"tx_levels": [{"mbm": 0}]},
            {"tx_levels": [{"mbm": 0, "link": 1}]},
            {"operating_channels": [{"frequency_mhz": 2412, "link": 14}]},
        ):
            with self.subTest(settings=settings), self.assertRaises(ValueError):
                read([0], **settings)

    def test_s1g_relay_binds_layout_to_native_operating_channel(self):
        def send(rows, backend="nl80211"):
            iface = {
                "name": "wifi0",
                "state": "waiting",
                "channels": [],
                "operating_channels": [
                    {"frequency_mhz": 914, "width_mhz": 4, "link": 3}
                ],
                "s1g_channels": rows,
            }
            feed = RemoteWifiFeed()
            feed.accept(
                {
                    "source": "desk",
                    "measured_at": 100,
                    "state": "waiting",
                    "backend": backend,
                    "interfaces": [iface],
                },
                100,
            )
            return feed.summary(100)[0]["interfaces"][0]["s1g_channels"]

        valid = {"link": 3, "center_khz": 915500, "primary_2mhz": True}
        self.assertEqual(send([valid]), [valid])
        for invalid in (
            {"link": 0},
            {"center_khz": 915501},
            {"center_khz": 915500.0},
            {"center_khz": []},
            {"primary_2mhz": 1},
            {"primary_2mhz": False},
            {"extra": 0},
        ):
            with self.assertRaises(ValueError):
                send([{**valid, **invalid}])
        with self.assertRaises(ValueError):
            send([valid], "iw")
        with self.assertRaises(ValueError):
            send([valid, valid])

    def test_operating_channels_accept_sparse_links_and_reject_mixed_scopes(self):
        feed = RemoteWifiFeed()

        def send(rows, backend="nl80211", levels=None, layouts=None, centers=None):
            iface = {
                "name": "wifi0",
                "state": "waiting",
                "channels": [],
                "operating_channels": rows,
            }
            if centers is not None:
                iface["channel_centers"] = centers
            if layouts is not None:
                iface["puncturing"] = layouts
            if levels is not None:
                iface["tx_levels"] = levels
            feed.accept(
                {
                    "source": "desk",
                    "measured_at": 100,
                    "state": "waiting",
                    "backend": backend,
                    "interfaces": [iface],
                },
                100,
            )

        one = {"frequency_mhz": 5180, "width_mhz": "80+80"}
        other = {"frequency_mhz": 915.005, "width_mhz": 1, "link": 0}
        link = {**one, "link": 14}
        for rows in (
            [],
            None,
            [one, link],
            [link, link],
            [one, one],
            [{**link, "link": True}],
            [{**link, "link": 15}],
            [{**one, "frequency_mhz": 915.0001}],
            [{**one, "mac": "private"}],
            *[
                [{**one, "width_mhz": width}]
                for width in (0, True, 80.0, "160", 640, None)
            ],
        ):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                send(rows)
        for args in (
            ([one], None),
            ([other], "iw"),
            ([one], "iw", [{"mbm": 0, "link": 0}]),
            ([link], "nl80211", [{"mbm": 0}]),
        ):
            with self.assertRaises(ValueError):
                send(*args)
        layout = {"link": 14, "center_mhz": 5210, "bitmap": 8}
        wide = {**link, "width_mhz": 80}
        for invalid in (
            [],
            [layout, layout],
            [{**layout, "link": 0}],
            [{**layout, "link": True}],
            [{**layout, "bitmap": 1}],
            [{**layout, "center_mhz": 5211}],
            [{**layout, "extra": 0}],
            [{**layout, "bitmap": []}],
        ):
            with self.assertRaises(ValueError):
                send([wide, other], layouts=invalid)
        with self.assertRaises(ValueError):
            send([link], layouts=[layout])
        for values in (
            [],
            1,
            [5210],
            [5210, True],
            [5210, 5290],
            [5210, 5270],
            [5775, 5210],
            [5210, 5775, 6015],
        ):
            with self.assertRaises(ValueError):
                send([one], centers=[{"centers_mhz": values}])
        with self.assertRaises(ValueError):
            send(
                [wide, other],
                layouts=[layout],
                centers=[{"link": 14, "centers_mhz": [5210]}],
            )
        send([link, other], levels=[{"mbm": 0, "link": 1}])
        [row] = feed.summary(100)[0]["interfaces"]
        self.assertEqual(row["operating_channels"], [other, link])
        self.assertFalse(feed.summary(145)[0]["interfaces"])

    def test_transmit_level_contract_is_atomic_and_expires_with_its_source(self):
        feed = RemoteWifiFeed()

        def send(levels, backend="nl80211"):
            frame = {
                "source": "desk",
                "measured_at": 100,
                "state": "waiting",
                "backend": backend,
                "interfaces": [
                    {
                        "name": "wifi0",
                        "state": "waiting",
                        "channels": [],
                        "tx_levels": levels,
                    }
                ],
            }
            feed.accept(frame, 100)

        one = {"mbm": 0}
        link = {"link": 1, "mbm": -35}
        for levels in (
            [],
            None,
            [one, link],
            [link, link],
            [one, one],
            [{"mbm": True}],
            [{"mbm": 10001}],
            [{"mbm": -10001}],
            [{"mbm": 1.5}],
            [{**link, "link": False}],
            [{**link, "link": 15}],
            [{**link, "mac": "private"}],
        ):
            with self.subTest(levels=levels), self.assertRaises(ValueError):
                send(levels)
        with self.assertRaises(ValueError):
            send([one], None)
        send([{**link, "link": 14}, link])
        [row] = feed.summary(100)[0]["interfaces"]
        self.assertEqual(row["tx_levels"], [link, {**link, "link": 14}])
        self.assertIsNone(feed.summary(100)[0]["count"])
        self.assertFalse(feed.summary(145)[0]["interfaces"])

    def test_airtime_groups_match_busy_time_and_never_partially_replace_a_report(self):
        feed = RemoteWifiFeed()

        def send(rows, *, backend="nl80211", at=101, **fields):
            interface = {
                "name": "wifi0",
                "state": "waiting",
                "channels": [],
                "airtime_by_channel": rows,
                **fields,
            }
            feed.accept(
                {
                    "state": "waiting",
                    "source": "site",
                    "backend": backend,
                    "interfaces": [interface],
                    "measured_at": at,
                },
                at,
            )

        a = {"frequency_mhz": 2412, "airtime_ms": {"active": 500, "rx": 0, "tx": 125}}
        b = {"frequency_mhz": 5180}
        busy = [
            {"frequency_mhz": 2412, "active_ms": 500, "busy_ms": 99},
            {"frequency_mhz": 5180, "busy_issue": "no_reading"},
        ]
        send([b, a], at=100, busy_by_channel=busy)
        a["airtime_ms"]["rx"] = 400
        for rows in (
            [a],
            [b, b],
            [b, {"frequency_mhz": 2412}],
            [a, {**b, "private": 0}],
            [b, {**a, "busy_ms": 10}],
            [b, {**a, "channel_scan_ms": {"active": 501, "scan": 1}}],
            [b, {**a, "airtime_ms": {"active": 500, "rx": True}}],
            [b, {**a, "airtime_ms": {"active": 500, "tx": 501}}],
            [b, {**a, "airtime_ms": {"active": 500}}],
            [b, {**a, "channel_times_ms": {"active": 500, "bss_rx": -1}}],
        ):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                send(rows)
        for fields in (
            {"busy_by_channel": [{**busy[0], "active_ms": 501}, busy[1]]},
            {"busy_by_channel": [busy[0], {**busy[1], "frequency_mhz": 5955}]},
            {"survey_issue": "denied"},
            {"survey": [{"frequency_mhz": 2412, "noise_dbm": -92}]},
            *(
                {
                    "busy_by_channel": [
                        {"frequency_mhz": 2412, "busy_issue": issue},
                        busy[1],
                    ]
                }
                for issue in (
                    "gap",
                    "no_active_time",
                    "unknown_identity",
                    "channel_changed",
                )
            ),
        ):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                send([a, b], **fields)
        for extra in (
            {"channel_scan_ms": {"active": 500, "scan": 1}},
            {"channel_times_ms": {"active": 500, "bss_rx": 0}},
            {"frequency_mhz": 915.005},
        ):
            with self.assertRaises(ValueError):
                send([{**a, **extra}, b], backend="iw")
        [report] = feed.summary(101)
        self.assertEqual(report["measured_at"], 100)
        self.assertEqual(
            report["interfaces"][0]["airtime_by_channel"],
            [
                {
                    "frequency_mhz": 2412,
                    "airtime_ms": {"active": 500, "rx": 0, "tx": 125},
                },
                b,
            ],
        )
        send([a, b], backend="iw")
        self.assertEqual(
            feed.summary(101)[0]["interfaces"][0]["airtime_by_channel"], [a, b]
        )

    def test_multi_channel_busy_requires_consistent_sets_and_valid_durations(self):
        feed = RemoteWifiFeed()

        def send(rows, at, **fields):
            interface = {
                "state": "waiting",
                "name": "wifi0",
                "channels": [],
                "busy_by_channel": rows,
                **fields,
            }
            feed.accept(
                {
                    "state": "waiting",
                    "measured_at": at,
                    "backend": "nl80211",
                    "source": "site",
                    "interfaces": [interface],
                },
                at,
            )

        a = {"frequency_mhz": 915.005, "active_ms": 10000, "busy_ms": 1}
        b = {"frequency_mhz": 5180, "busy_issue": "no_reading"}
        levels = [
            {"frequency_mhz": 5180, "noise_dbm": -92},
            {"frequency_mhz": 915.005, "noise_dbm": None},
        ]
        send([b, a], 100, noise_by_channel=levels)
        for rows in (
            [a],
            [b, b],
            [a, a],
            [a, {**b, "busy_issue": "private"}],
            [a, {**b, "busy_issue": []}],
            [b, {**b, "frequency_mhz": 2412}],
            *(
                [{**a, **extra}, b]
                for extra in (
                    {"busy_ms": -1},
                    {"busy_ms": 10001},
                    {"active_ms": 0},
                    {"busy_ms": True},
                    {"busy_ms": 0.0},
                    {"active_ms": 2**32},
                    {"busy_pct": 0.01},
                    {"busy_issue": "baseline"},
                )
            ),
        ):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                send(rows, 101)
        for fields in (
            {"survey_issue": "denied"},
            {"survey": [{"frequency_mhz": 5180, "busy_pct": 0}]},
            {"noise_by_channel": [levels[0], {**levels[1], "frequency_mhz": 915}]},
        ):
            with self.assertRaises(ValueError):
                send([a, b], 101, **fields)
        [row] = feed.summary(101)[0]["interfaces"]
        self.assertEqual(row["busy_by_channel"], [a, b])
        self.assertEqual(row["noise_by_channel"], list(reversed(levels)))
        self.assertEqual(feed.summary(151)[0]["interfaces"], [])

    def test_multi_channel_noise_relay_bounds_conflicts_and_expiry(self):
        feed = RemoteWifiFeed()

        def send(rows, backend="nl80211", at=100, **extra):
            interface = {
                "name": "wifi0",
                "state": "waiting",
                "channels": [],
                "noise_by_channel": rows,
                **extra,
            }
            feed.accept(
                {
                    "source": "site",
                    "state": "waiting",
                    "measured_at": at,
                    "backend": backend,
                    "interfaces": [interface],
                },
                at,
            )

        a = {"frequency_mhz": 915.005, "noise_dbm": 0}
        b = {"frequency_mhz": 5180, "noise_dbm": None}
        send([b, a])
        rows = [a, b]
        for bad in (
            None,
            {},
            [a],
            [b, {**b, "frequency_mhz": 2412}],
            [a, a],
            [a, None],
            [a, {**b, "link": 1}],
            [a, {**b, "busy_pct": 0}],
            [{**a, "frequency_mhz": 100.0001}, b],
            *([{**a, "noise_dbm": v}, b] for v in (True, -128, 1, float("inf"))),
            [{**a, "frequency_mhz": 5000 + i} for i in range(17)],
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                send(bad, at=101)
        for kwargs in (
            {"backend": "iw"},
            {"backend": None},
            {"survey_issue": "denied"},
            {"survey": [a]},
        ):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                send(rows, at=101, **kwargs)
        self.assertEqual(
            feed.summary(101)[0]["interfaces"][0]["noise_by_channel"], rows
        )
        whole = [{**a, "frequency_mhz": 2412}, b]
        with self.assertRaisesRegex(ValueError, "Imprecise"):
            send(
                whole,
                "iw",
                101,
                state="fresh",
                channels=[
                    {
                        "frequency_mhz": 2412.005,
                        "count": 1,
                        "median_dbm": -60,
                        "strongest_dbm": -60,
                    },
                ],
            )
        send(whole, "iw", 101)
        self.assertEqual(
            feed.summary(101)[0]["interfaces"][0]["noise_by_channel"][0]["noise_dbm"], 0
        )
        self.assertEqual(feed.summary(151)[0]["interfaces"], [])

    def test_iw_single_survey_requires_whole_unambiguous_centers_and_text_timers(self):
        feed = RemoteWifiFeed()
        channel = dict(
            frequency_mhz=915.005, count=1, median_dbm=-53, strongest_dbm=-53
        )

        def send(backend, survey, at):
            iface = dict(
                name="wifi0", state="fresh", channels=[channel], survey=[survey]
            )
            feed.accept(
                dict(
                    source="relay",
                    measured_at=at,
                    state="fresh",
                    backend=backend,
                    interfaces=[iface],
                ),
                at,
            )

        valid = dict(
            frequency_mhz=916,
            noise_dbm=0,
            channel_times_ms={"active": 100, "ext_busy": 0},
        )
        send("iw", valid, 100)
        for at, bad in enumerate(
            (
                dict(frequency_mhz=915, noise_dbm=-91),
                dict(frequency_mhz=918.005, noise_dbm=-91),
                dict(frequency_mhz=916, channel_times_ms={"active": 100, "bss_rx": 0}),
            ),
            101,
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                send("iw", bad, at)
        [report] = feed.summary(103)
        self.assertEqual(report["measured_at"], 100)
        self.assertEqual(
            report["interfaces"][0]["survey"], [{**valid, "busy_pct": None}]
        )
        for at, backend in enumerate(("nl80211", None), 104):
            precise = dict(
                frequency_mhz=915.005, channel_times_ms={"active": 100, "bss_rx": 0}
            )
            send(backend, precise, at)
            [report] = feed.summary(at)
            [row] = report["interfaces"][0]["survey"]
            self.assertEqual(row["frequency_mhz"], 915.005)
            self.assertEqual(row["channel_times_ms"]["bss_rx"], 0)

    def test_survey_issue_is_backend_specific_optional_and_never_a_measurement(self):
        feed = RemoteWifiFeed()
        interface = {"name": "wifi0", "state": "waiting", "channels": []}

        def send(backend, at, **extra):
            feed.accept(
                {
                    "source": "bridge",
                    "measured_at": at,
                    "state": "waiting",
                    "backend": backend,
                    "interfaces": [{**interface, **extra}],
                },
                at,
            )

        send("iw", 100, survey_issue="imprecise_frequency")
        for extra in (
            {"busy_issue": []},
            {"busy_issue": "private"},
            {"busy_issue": "no_active_time", "airtime_ms": {"active": 20, "tx": 1}},
            {"busy_issue": "baseline", "busy_pct": 0},
            {"busy_issue": "gap", "active_ms": 1, "busy_ms": 0},
        ):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                send("nl80211", 101, survey=[{"frequency_mhz": 2412, **extra}])
        for backend, issue in (
            ("iw", "denied"),
            ("iw", "not_supported"),
            ("nl80211", "imprecise_frequency"),
            ("nl80211", "private"),
            ("nl80211", []),
            (None, "timeout"),
        ):
            with self.assertRaises(ValueError):
                send(backend, 101, survey_issue=issue)
        with self.assertRaises(ValueError):
            send(
                "nl80211",
                101,
                survey_issue="denied",
                survey=[{"frequency_mhz": 2412, "noise_dbm": -95}],
            )
        self.assertEqual(
            feed.summary(101)[0]["interfaces"][0]["survey_issue"], "imprecise_frequency"
        )
        send("nl80211", 101, survey_issue="denied")
        self.assertEqual(
            feed.summary(101)[0]["interfaces"][0]["survey_issue"], "denied"
        )
        self.assertEqual(feed.summary(150)[0]["interfaces"], [])
        send("nl80211", 151)
        self.assertNotIn("survey_issue", feed.summary(151)[0]["interfaces"][0])

    def test_preserves_only_known_backend_labels(self):
        feed = RemoteWifiFeed()
        base = {
            "source": "linux_collector",
            "measured_at": 2000,
            "state": "no_interface",
            "interfaces": [],
        }
        feed.accept({**base, "backend": "nl80211"}, 2000)
        self.assertEqual(feed.summary(2000)[0]["backend"], "nl80211")
        with self.assertRaisesRegex(ValueError, "backend"):
            feed.accept(
                {**base, "measured_at": 2001, "backend": "arbitrary label"}, 2001
            )
        feed.accept({**base, "measured_at": 2002}, 2002)
        self.assertIsNone(feed.summary(2002)[0]["backend"])
