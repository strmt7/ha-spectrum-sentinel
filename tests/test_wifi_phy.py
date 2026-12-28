"""Synthetic nl80211 PHY inventory replies; no hardware scan is performed."""

import errno
import re
import struct
import time
import unittest
from unittest.mock import MagicMock, patch

from custom_components.spectrum_observatory import nl80211

FAMILY = 42
NESTED = 0x8000


def attr(kind, body=b""):
    size = 4 + len(body)
    return struct.pack("=HH", size, kind) + body + bytes((-size) % 4)


def u32(kind, value):
    return attr(kind, struct.pack("=I", value))


def genl(command, *fields):
    return struct.pack("=BBH", command, 1, 0) + b"".join(fields)


def bands(index, *rows):
    encoded = []
    for i, (mhz, disabled, offset) in enumerate(rows, 1):
        fields = u32(1, mhz)
        if disabled:
            fields += attr(2)
        if offset:
            fields += u32(20, offset)
        encoded.append(attr(NESTED | i, fields))
    return attr(NESTED | index, attr(NESTED | 1, b"".join(encoded)))


def phy(index, *items):
    return genl(
        3,
        u32(1, index),
        attr(2, b"fixture-name-not-exposed\0"),
        attr(NESTED | 22, b"".join(items)),
    )


class PhyFixture:
    def __init__(self, replies, *, family=True):
        self.replies = replies
        self.family = family
        self.calls = []

    def dump(self, family, command, index, deadline):
        self.calls.append((family, command, index))
        assert deadline > time.monotonic()
        if (family, command, index) == (16, 3, None):
            return (
                [genl(1, attr(1, struct.pack("=H", FAMILY)), attr(2, b"nl80211\0"))]
                if self.family
                else []
            )
        if (family, command, index) == (FAMILY, 1, None):
            return self.replies
        raise AssertionError(self.calls)


class PhyWireTests(unittest.TestCase):
    @staticmethod
    def fragment(*flags):
        center = attr(NESTED | 1, u32(1, 5260) + b"".join(flags))
        return phy(1, attr(NESTED | 1, attr(NESTED | 1, center)))

    def test_interface_roles_are_per_adapter_not_per_band(self):
        def fragment(phy, kind, *roles):
            return genl(3, u32(1, phy), attr(kind, b"".join(map(attr, roles))))

        kernel = PhyFixture(
            [
                fragment(8, 121, 6, 4),
                fragment(0, 32, 2, 15),
                fragment(8, NESTED | 32, *range(1, 15)),
                fragment(8, 32, *reversed(range(1, 15))),
                fragment(9, 32, 0, 15),
                fragment(10, 121, 6),
            ]
        )
        inventory = nl80211.read_phy_inventory(dump=kernel.dump)
        self.assertEqual(kernel.calls, [(16, 3, None), (FAMILY, 1, None)])
        self.assertFalse(inventory.channels or inventory.roles)
        first, second = inventory.interface_roles
        self.assertEqual(first, (0, ("client",), ()))
        self.assertEqual(second.phy, 8)
        self.assertCountEqual(
            second.roles,
            "adhoc client ap ap_vlan wds monitor mesh p2p_client p2p_owner "
            "p2p_device ocb nan nan_data pd".split(),
        )
        self.assertCountEqual(second.software, ["monitor", "ap_vlan"])

    def test_ambiguous_role_lists_do_not_erase_other_capabilities(self):
        client = attr(32, attr(2))
        monitor = attr(121, attr(6))

        def report(adapter, *fields):
            return genl(3, u32(1, adapter), *fields)

        fixture = PhyFixture(
            [
                report(0, client, client),
                report(1, client),
                report(1, attr(32, attr(3))),
                report(1, client),
                report(2, attr(32, attr(2) + attr(2))),
                report(3, attr(32, attr(2, b"private"))),
                report(4, attr(32, b"bad")),
                phy(4, bands(0, (2412, False, 0))),
                report(5, client, monitor),
                report(6, client, attr(121, b"bad")),
                report(7, client, attr(121, attr(2))),
                report(7, monitor),
                report(8, attr(32, attr(NESTED | 2))),
            ]
        )
        inventory = nl80211.read_phy_inventory(dump=fixture.dump)
        self.assertEqual(len(inventory.channels), 1)
        self.assertEqual(
            inventory.interface_roles,
            tuple((phy, ("client",), ()) for phy in (5, 6, 7)),
        )

    def test_adapter_queue_fragments_are_sparse_and_independent(self):
        def report(adapter, *fields):
            return genl(3, u32(1, adapter), *fields)

        stats = attr(
            265, u32(1, 0xFFFFFFFF) + u32(2, 0) + u32(11, 64) + u32(7, 9) + u32(10, 7)
        )
        limits = report(8, u32(266, 128), u32(267, 65536), u32(268, 300))
        kernel = PhyFixture(
            [
                limits,
                report(0, u32(266, 0)),
                report(8, stats),
                limits,
                report(1, attr(265, u32(2, 3) + u32(2, 4) + u32(1, 1)), u32(266, 5)),
                report(1, u32(266, 6)),
                report(1, u32(266, 5), attr(265, u32(2, 3))),
                report(2, attr(265, b"bad"), u32(268, 7)),
                report(3, stats, stats, u32(266, 0), u32(266, 0), attr(267, b"bad")),
                report(4, attr(265, u32(10, 7))),
                phy(3, bands(0, (2412, False, 0))),
            ]
        )
        inventory = nl80211.read_phy_inventory(dump=kernel.dump)
        self.assertEqual(kernel.calls, [(16, 3, None), (FAMILY, 1, None)])
        self.assertEqual(len(inventory.channels), 1)
        self.assertEqual(
            inventory.tx_queues,
            (
                nl80211.AdapterQueue(0, packet_limit=0),
                nl80211.AdapterQueue(1, backlog_bytes=1),
                nl80211.AdapterQueue(2, quantum_bytes=7),
                nl80211.AdapterQueue(8, 0, 0xFFFFFFFF, 128, 65536, 300, 64),
            ),
        )

    def test_physical_radios_keep_repeated_ranges_and_adapter_local_indices(self):
        def span(lo, hi):
            return attr(NESTED | 2, u32(1, lo) + u32(2, hi))

        def unit(i, *fields):
            return attr(NESTED | i, u32(1, i) + b"".join(fields))

        def report(adapter, *units):
            return genl(3, u32(1, adapter), attr(NESTED | 331, b"".join(units)))

        low = span(2400000, 2500000)
        high = span(5150000, 5895000)
        other = span(5925000, 7125000)
        first = unit(0, low, u32(4, 0x80000001), attr(3, b"ignored"))
        second = unit(1, other, high, high, span(99, 2), u32(4, 0))
        data = report(8, second, first)
        bands_only = phy(8, bands(0, (2412, False, 0)))
        kernel = PhyFixture([data, bands_only, data, report(0, unit(0, u32(4, 15)))])
        inventory = nl80211.read_phy_inventory(dump=kernel.dump)
        self.assertEqual(kernel.calls, [(16, 3, None), (FAMILY, 1, None)])
        self.assertEqual(len(inventory.channels), 1)
        self.assertEqual(
            inventory.physical_radios,
            (
                (0, 0, (), 4),
                (8, 0, ((2400000, 2500000),), 2),
                (8, 1, ((5150000, 5895000), (5925000, 7125000)), None),
            ),
        )
        for broken in (
            report(8, first, first),
            report(8, unit(1, u32(1, 0))),
            report(8, attr(0, u32(1, 1))),
            report(8, unit(32)),
            report(8, b"bad"),
            report(8, unit(0, *(span(i, i + 1) for i in range(17)))),
        ):
            with self.subTest(broken=broken):
                result = nl80211._phy_inventory([bands_only, broken])
                self.assertEqual(result.channels, inventory.channels)
                self.assertFalse(result.physical_radios)
        conflict = nl80211._phy_inventory(
            [data, report(8, second), data, report(0, first)]
        )
        self.assertEqual(conflict.physical_radios, ((0, 0, ((2400000, 2500000),), 2),))
        for count, ranges in ((129, 1), (17, 16)):
            rows = [
                report(
                    i // 32,
                    *(
                        unit(j, *(span(k, k + 1) for k in range(ranges)))
                        for j in range(min(32, count - i))
                    ),
                )
                for i in range(0, count, 32)
            ]
            result = nl80211._phy_inventory([bands_only, *rows])
            self.assertFalse(result.physical_radios)
            self.assertEqual(result.channels, inventory.channels)

    def test_radio_list_generation_covers_all_fragments_and_resets_per_dump(self):
        onboard = phy(0, bands(1, (5180, False, 0)))
        usb = phy(7, bands(0, (2412, False, 0)))
        antenna = genl(3, u32(1, 7), u32(114, 3))
        for generation in (0xFFFFFFFF, 0, 1):
            fixture = PhyFixture(
                [m + u32(46, generation) for m in (usb, onboard, antenna)]
            )
            inventory = nl80211.read_phy_inventory(dump=fixture.dump)
            self.assertEqual([c.phy for c in inventory.channels], [0, 7])
            self.assertEqual(inventory.antennas[0].phy, 7)
        for replies in (
            [onboard + u32(46, 8), usb + u32(46, 9)],
            [usb + u32(46, 0xFFFFFFFF), antenna + u32(46, 0)],
            [onboard, usb + u32(46, 0)],
            [usb + u32(46, 0), onboard],
            [usb + u32(46, 0) * 2],
            [onboard + attr(46, b"abc")],
        ):
            fixture = PhyFixture(replies)
            with self.assertRaises(OSError):
                nl80211.read_phy_inventory(dump=fixture.dump)
            self.assertEqual(fixture.calls, [(16, 3, None), (FAMILY, 1, None)])

    def test_band_modes_need_complete_pairs_and_stay_with_their_radio(self):
        ht = attr(3, bytes(16)) + attr(4, bytes(2))
        vht = attr(7, bytes(8)) + attr(8, bytes(4))
        fixture = PhyFixture(
            [
                phy(4, attr(1, vht), attr(0, ht)),
                phy(4, attr(1, ht + vht)),
                phy(4, bands(1, (5180, False, 0)), bands(0, (2412, False, 0))),
                phy(5, attr(1, ht), bands(1, (5180, False, 0))),
                phy(6, attr(3, ht + vht), bands(3, (5955, False, 0))),
            ]
        )
        inventory = nl80211.read_phy_inventory(dump=fixture.dump)
        self.assertEqual(len(fixture.calls), 2)
        self.assertEqual(len(inventory.channels), 4)
        self.assertEqual(inventory.roles, ())
        self.assertEqual(
            inventory.band_modes,
            (
                nl80211.BandModes(4, 0, ("ht",)),
                nl80211.BandModes(
                    4, 1, ("ht", "vht"), (nl80211.BandStreams("vht", 8, 8),)
                ),
                nl80211.BandModes(5, 1, ("ht",)),
            ),
        )

    def test_bad_band_modes_never_splice_fragments_or_erase_other_modes(self):
        ht = attr(3, bytes(16)) + attr(4, bytes(2))
        vht = attr(7, bytes(8)) + attr(8, bytes(4))
        for fragments, expected in (
            ([ht, attr(7, bytes(8)), attr(8, bytes(4))], ("ht",)),
            ([ht + vht, attr(3, bytes(15)) + attr(4, bytes(2)), ht], ("vht",)),
            ([ht + ht + vht], ("vht",)),
            ([ht + vht + attr(8, bytes(4))], ("ht",)),
            ([ht + attr(7, bytes(9)) + attr(8, bytes(4))], ("ht",)),
            ([ht + attr(7, bytes(8)) + attr(8, bytes(2))], ("ht",)),
            ([vht + attr(3, bytes(16)) + attr(4, bytes(1))], ("vht",)),
        ):
            with self.subTest(fragments=fragments):
                fixture = PhyFixture(
                    [phy(4, attr(1, block)) for block in fragments]
                    + [phy(4, bands(1, (5180, False, 0)))]
                )
                inventory = nl80211.read_phy_inventory(dump=fixture.dump)
                self.assertEqual(len(inventory.channels), 1)
                self.assertEqual(
                    inventory.band_modes,
                    (
                        nl80211.BandModes(
                            4,
                            1,
                            expected,
                            (nl80211.BandStreams("vht", 8, 8),)
                            if "vht" in expected
                            else (),
                        ),
                    ),
                )

    def test_ht_streams_cover_equal_unequal_and_duplicate_modulation(self):
        for index in range(80):
            if index < 32:
                expected = 1 + index // 8
            elif index == 32:
                expected = 1
            elif index < 39:
                expected = 2
            elif index < 53:
                expected = 3
            elif index < 77:
                expected = 4
            else:
                expected = None
            raw = bytearray(16)
            raw[index // 8] = 1 << (index % 8)
            raw[12] = 1
            self.assertEqual(
                nl80211._band_streams("ht", {3: raw}),
                nl80211.BandStreams("ht", expected, expected),
                index,
            )

    def test_ht_transmit_requires_a_defined_set_and_keeps_asymmetric_counts(self):
        for params in range(256):
            raw = bytes.fromhex("ff ff") + bytes(10) + bytes([params]) + bytes(3)
            expected = None
            if params % 2:
                expected = (1, 2, 3, 4)[params // 4 % 4] if params % 4 == 3 else 2
            self.assertEqual(
                nl80211._band_streams("ht", {3: raw}),
                nl80211.BandStreams("ht", 2, expected),
                params,
            )

    def test_band_streams_keep_independent_maps_and_drop_conflicts_per_direction(self):
        def report(rx, tx):
            return attr(7, struct.pack("<4H", rx, 0xFFFF, tx, 0x2000)) + attr(
                8, bytes(4)
            )

        ht = attr(3, bytes.fromhex("ff ff") + bytes(10) + bytes([3, 0, 0, 0])) + attr(
            4, bytes(2)
        )
        vht = report(0xFFEA, 0xFFFA)
        for blocks, rx, tx in (
            ([vht, vht], 3, 2),
            ([vht, report(0xFFEA, 0xFFFD), vht], 3, None),
            ([report(0xFFFF, 0xFFFA)], None, 2),
            ([report(0xFFCF, 0xFFFA)], None, 2),
            ([report(0xFFFF, 0xFFFF)], None, None),
        ):
            fixture = PhyFixture([phy(4, attr(1, block)) for block in [ht, *blocks]])
            inventory = nl80211.read_phy_inventory(dump=fixture.dump)
            expected = [nl80211.BandStreams("ht", 2, 1)]
            if rx or tx:
                expected.append(nl80211.BandStreams("vht", rx, tx))
            self.assertEqual(
                inventory.band_modes,
                (nl80211.BandModes(4, 1, ("ht", "vht"), tuple(expected)),),
            )
            self.assertEqual(len(fixture.calls), 2)

    def test_band_roles_remain_scoped_across_split_replies_and_partial_modes(self):
        def read(*blocks):
            fixture = PhyFixture(
                [phy(4, attr(1, attr(9, block))) for block in blocks]
                + [phy(4, bands(1, (5180, False, 0)))]
            )
            inventory = nl80211.read_phy_inventory(dump=fixture.dump)
            self.assertEqual(len(fixture.calls), 2)
            self.assertEqual(len(inventory.channels), 1)
            return {entry.role: entry.modes for entry in inventory.roles}

        def entry(slot, roles, payload):
            return attr(slot, attr(1, b"".join(attr(role) for role in roles)) + payload)

        he = attr(2, bytes(6)) + attr(3, bytes(11)) + attr(4, bytes(12))
        eht = attr(8, bytes(2)) + attr(9, bytes(9))
        uhr = attr(12, bytes(6)) + attr(13, bytes(5))
        client = entry(1, [2, 8], he + eht + attr(10, bytes(4)) + attr(7, b"private"))
        ap = entry(2, [3, 9], he + eht + attr(10, bytes(3)) + uhr)
        mesh = entry(3, [7], he)
        combined = client + ap + mesh
        self.assertEqual(
            read(combined, combined),
            {
                "client": ("he", "eht"),
                "p2p_client": ("he", "eht"),
                "ap": ("he", "eht", "uhr"),
                "p2p_owner": ("he", "eht", "uhr"),
                "mesh": ("he",),
            },
        )
        self.assertEqual(
            read(client + entry(2, [2], he)), {"p2p_client": ("he", "eht")}
        )
        self.assertEqual(
            read(entry(1, [2], he + eht + attr(10, bytes(3)))), {"client": ("he",)}
        )
        # The five-byte PHY value has three trailing alignment bytes.
        self.assertEqual(read(entry(1, [2], uhr[:-3])), {"client": ("uhr",)})
        for bad in (
            b"x",
            entry(1, [2], eht + attr(10, bytes(4))),
            entry(1, [2], he + attr(2, bytes(6))),
            entry(1, [2], uhr[:-4]),
            entry(1, [31], he),
            entry(1, [2, 2], he),
        ):
            with self.subTest(bad=bad):
                self.assertEqual(read(bad), {})
        self.assertEqual(read(combined, mesh, combined), {})

    def test_he_limits_follow_each_advertised_width_and_direction(self):
        maps = struct.pack("<6H", 0xFFFA, 0xFFFD, 0xFFFC, 0xFFFF, 0xFFCF, 0xFFEA)
        stream = nl80211.SpatialStreams
        for band, widths, expected in (
            (0, 0x1E, (stream("40", 2, 1),)),
            (1, 0, (stream("20", 2, 1),)),
            (1, 0x0C, (stream("80", 2, 1), stream("160", 1, None))),
            (3, 0x14, (stream("80", 2, 1), stream("80+80", None, 3))),
        ):
            with self.subTest(band=band, widths=widths):
                fields = (
                    attr(1, attr(2) + attr(3))
                    + attr(2, bytes(6))
                    + attr(3, bytes([widths]) + bytes(10))
                    + attr(4, maps)
                )
                fixture = PhyFixture([phy(4, attr(band, attr(9, attr(1, fields))))])
                inventory = nl80211.read_phy_inventory(dump=fixture.dump)
                self.assertEqual(
                    inventory.roles,
                    tuple(
                        nl80211.RoleCapability(4, band, role, ("he",), expected)
                        for role in ("client", "ap")
                    ),
                )
                self.assertEqual(len(fixture.calls), 2)

    def test_he_rate_codes_cover_one_through_eight_streams_and_missing_maps(self):
        for count in range(1, 9):
            for code in (0, 1, 2):
                mask = sum((code if i < count else 3) << (2 * i) for i in range(8))
                self.assertEqual(nl80211._stream_limit(mask), count)
        self.assertIsNone(nl80211._stream_limit(0xFFFF))
        self.assertIsNone(nl80211._stream_limit(0xFFCC))
        self.assertEqual(nl80211._he_streams(1, 28, bytes([255]) * 12), ())

    def test_all_he_rate_maps_match_the_contiguous_stream_encoding(self):
        # Read from the most significant end, opposite to the decoder.
        # Unsupported counts (11) must all precede the supported suffix.
        pattern = re.compile(r"(?:11)*((?:00|01|10)+)")
        for word in range(1 << 16):
            bits = f"{word:016b}"
            match = pattern.fullmatch(bits)
            expected = len(match[1]) // 2 if match else None
            self.assertEqual(nl80211._stream_limit(word), expected, bits)

    def test_eht_streams_follow_the_band_role_and_wire_format(self):
        stream = nl80211.SpatialStreams
        wide = bytes.fromhex("24 12 11 22 21 00 12 11 00")
        for band, role, he, eht, rates, expected in (
            (0, 2, 0, 0, bytes.fromhex("42 21 11 00"), (stream("20", 2, 4),)),
            (1, 3, 0, 0, wide[:3], (stream("20", 4, 2),)),
            (0, 2, 2, 0, wide[:3], (stream("40", 4, 2),)),
            (1, 2, 4, 0, wide[:3], (stream("80", 4, 2),)),
            (1, 2, 12, 0, wide[:6], (stream("80", 4, 2), stream("160", 2, 2))),
            (
                3,
                2,
                12,
                2,
                wide,
                (stream("80", 4, 2), stream("160", 2, 2), stream("320", 2, 1)),
            ),
            (1, 2, 12, 2, wide, (stream("80", 4, 2), stream("160", 2, 2))),
            (3, 2, 4, 2, wide[:6], (stream("80", 4, 2),)),
            (3, 2, 8, 0, wide[:3], ()),
            (0, 2, 4, 0, wide[:3], ()),
            (1, 2, 2, 0, wide[:3], ()),
            (3, 2, 4, 0, bytes(3), ()),
        ):
            with self.subTest(band=band, role=role, he=he, eht=eht, rates=rates):
                fields = (
                    attr(1, attr(role))
                    + attr(2, bytes(6))
                    + attr(3, bytes([he]) + bytes(10))
                    + attr(4, bytes.fromhex("fd ff fe ff") * 3)
                    + attr(8, bytes(2))
                    + attr(9, bytes([eht]) + bytes(8))
                    + attr(10, rates)
                )
                fixture = PhyFixture([phy(4, attr(band, attr(9, attr(1, fields))))])
                (result,) = nl80211.read_phy_inventory(dump=fixture.dump).roles
                self.assertEqual(result.modes, ("he", "eht"))
                self.assertEqual(result.eht_streams, expected)
                self.assertEqual(result.he_streams[0].rx, 1)
                self.assertEqual(len(fixture.calls), 2)

    def test_eht_rate_groups_preserve_independent_limits_and_skip_invalid_values(self):
        for value in range(256):
            rx, tx = value % 16, value // 16
            pair = nl80211.SpatialStreams(
                "80", rx if 1 <= rx <= 8 else None, tx if 1 <= tx <= 8 else None
            )
            expected = (pair,) if pair.rx or pair.tx else ()
            for offset in range(3):
                raw = bytearray(3)
                raw[offset] = value
                self.assertEqual(nl80211._eht_streams(1, 4, 0, raw), expected)
        self.assertEqual(
            nl80211._eht_streams(3, 12, 0, bytes.fromhex("21 f2 00 29 10 00")),
            (
                nl80211.SpatialStreams("80", 2, None),
                nl80211.SpatialStreams("160", None, 2),
            ),
        )

    def test_eht_mcs_size_follows_the_advertised_widths(self):
        for first, second, expected in (
            (2, 0, 3),
            (4, 0, 3),
            (12, 0, 6),
            (12, 2, 9),
            (0, 0, 4),
        ):
            fields = (
                attr(1, attr(2))
                + attr(2, bytes(6))
                + attr(3, bytes([first]) + bytes(10))
                + attr(4, bytes(12))
                + attr(8, bytes(2))
                + attr(9, bytes([second]) + bytes(8))
            )
            for length in (3, 4, 6, 9):
                modes = nl80211._role_modes(
                    0, 1, attr(1, fields + attr(10, bytes(length)))
                )
                self.assertEqual(
                    tuple((entry.role, entry.modes) for entry in modes),
                    (("client", ("he", "eht") if length == expected else ("he",)),),
                )

    def test_repeated_frequency_lists_cannot_hide_a_restriction_or_center(self):
        first = attr(1, attr(1, u32(1, 915) + attr(2) + attr(3)) + attr(2, u32(1, 916)))
        second = attr(1, attr(1, u32(1, 915) + attr(5)) + attr(2, u32(1, 917)))
        for blocks in (first + second, second + first):
            fixture = PhyFixture([phy(7, attr(4, blocks))])
            rows = nl80211.read_phy_inventory(dump=fixture.dump).channels
            self.assertEqual([r.frequency_khz for r in rows], [915000, 916000, 917000])
            self.assertTrue(
                rows[0].disabled and rows[0].no_ir and rows[0].radar_required
            )
        fixture = PhyFixture([phy(7, attr(4, attr(1, b"x") + first))])
        with self.assertRaises(OSError):
            nl80211.read_phy_inventory(dump=fixture.dump)

    def test_s1g_capability_is_one_complete_pair_on_the_matching_band(self):
        # 8 MHz, short GI on 1, 2 and 8 MHz, both target wake time roles.
        info = attr(13, bytes([0x96]) + bytes(7) + bytes([0x60, 0]))
        rates = attr(12, bytes.fromhex("fe 00 fc 01 00"))
        full = attr(4, info + rates)
        freq = bands(4, (915, False, 500))
        for replies in (
            [phy(7, full), phy(7, freq), phy(7, full)],
            [phy(7, freq), phy(7, attr(4, rates + info))],
        ):
            fixture = PhyFixture(replies)
            report = nl80211.read_phy_inventory(dump=fixture.dump)
            self.assertEqual(report.s1g, ((7, 8, (1, 2, 8), 1, 1, True, True),))
            self.assertEqual(len(fixture.calls), 2)
        for bad in (
            attr(4, rates),
            attr(4, info),
            attr(4, info + info + rates),
            attr(4, rates + attr(13, bytes(9))),
            attr(4, info + attr(12, bytes(6))),
            attr(4, rates + attr(13, bytes(10))),
        ):
            fixture = PhyFixture([phy(7, bad), phy(7, full), phy(7, freq)])
            result = nl80211.read_phy_inventory(dump=fixture.dump)
            self.assertFalse(result.s1g)
            self.assertEqual(len(result.channels), 1)
        fixture = PhyFixture(
            [
                phy(7, attr(0, rates + info)),
                phy(8, attr(4, rates)),
                phy(8, attr(4, info)),
            ]
        )
        self.assertFalse(nl80211.read_phy_inventory(dump=fixture.dump).s1g)

    def test_s1g_stream_maps_ignore_adjacent_rate_bits_and_gaps(self):
        for value in range(256):
            counts = [i for i in range(4) if (value >> (i * 2)) & 3 != 3]
            expected = (
                len(counts) if counts and counts == list(range(len(counts))) else None
            )
            for shift in (0, 17):
                bits = (value << shift) | (511 << 8) | (511 << 25)
                raw = attr(12, bits.to_bytes(5, "little")) + attr(
                    13, bytes([value]) + bytes(9)
                )
                fixture = PhyFixture([phy(0, attr(4, raw))])
                (cap,) = nl80211.read_phy_inventory(dump=fixture.dump).s1g
                self.assertEqual(
                    (cap.rx, cap.tx), (expected, 4) if not shift else (4, expected)
                )
                self.assertEqual(cap.max_width_mhz, 2 << (value >> 6))
                self.assertEqual(
                    cap.short_gi_mhz,
                    tuple(w for w in (1, 2, 4, 8, 16) if value & (w << 1)),
                )

    def test_edmg_band_metadata_survives_split_dumps_without_crossing_radios(self):
        def capability(mask, config, band=2):
            return attr(
                NESTED | band, attr(10, bytes([mask])) + attr(11, bytes([config]))
            )

        freq = bands(2, (58320, False, 0))
        cap = capability(15, 5)
        for replies in (
            [phy(7, cap), phy(0, capability(63, 15)), phy(7, freq)],
            [phy(7, freq), phy(7, cap), phy(7, cap), phy(0, capability(63, 15))],
        ):
            fixture = PhyFixture(replies)
            inventory = nl80211.read_phy_inventory(dump=fixture.dump)
            self.assertEqual(
                inventory.edmg,
                (nl80211.EdmgCapability(0, 63, 15), nl80211.EdmgCapability(7, 15, 5)),
            )
            self.assertEqual(len(inventory.channels), 1)
            self.assertEqual(len(fixture.calls), 2)
        for bad in (
            capability(0, 5),
            capability(64, 5),
            capability(1, 3),
            capability(1, 16),
            attr(2, attr(10, b"x")),
            attr(2, attr(10, b"xx") + attr(11, bytes([5]))),
            attr(2, attr(10, bytes([1])) * 2 + attr(11, bytes([5]))),
        ):
            fixture = PhyFixture([phy(7, bad), phy(7, cap), phy(7, freq)])
            inventory = nl80211.read_phy_inventory(dump=fixture.dump)
            self.assertFalse(inventory.edmg)
            self.assertEqual(len(inventory.channels), 1)
        fixture = PhyFixture(
            [
                phy(1, capability(15, 5, 1)),
                phy(7, cap),
                phy(7, capability(3, 5)),
                phy(7, cap),
            ]
        )
        self.assertFalse(nl80211.read_phy_inventory(dump=fixture.dump).edmg)

    def test_antenna_masks_merge_per_radio_without_assuming_chain_indices(self):
        fragments = [
            phy(4, bands(0, (2412, False, 0))),
            genl(3, u32(1, 4), u32(114, 0x80000005), u32(113, 9)),
            genl(3, u32(1, 1), u32(113, 0xFFFFFFFF), u32(105, 0x80000000)),
            genl(3, u32(1, 4), u32(106, 0x80000001), u32(105, 2)),
            genl(3, u32(1, 2), u32(113, 0), u32(114, 0)),
        ]
        for sequence in (fragments, list(reversed(fragments))):
            fixture = PhyFixture(sequence)
            inventory = nl80211.read_phy_inventory(dump=fixture.dump)
            self.assertEqual(fixture.calls, [(16, 3, None), (FAMILY, 1, None)])
            self.assertEqual(
                inventory.channels, (nl80211.PhyChannel(4, 0, 2412000, False),)
            )
            self.assertEqual(
                inventory.antennas,
                (
                    nl80211.AntennaCounts(1, None, None, 32, 1),
                    nl80211.AntennaCounts(4, 3, 2, 2, None),
                ),
            )

    def test_antenna_conflict_is_local_to_one_direction_and_stays_unknown(self):
        for bad in (u32(114, 1), attr(114), u32(114, 3) * 2):
            fixture = PhyFixture(
                [
                    genl(3, u32(1, 0), u32(114, 3), u32(106, 1), u32(113, 7)),
                    genl(3, u32(1, 0), bad, u32(105, 0)),
                    genl(3, u32(1, 0), u32(114, 3)),
                ]
            )
            inventory = nl80211.read_phy_inventory(dump=fixture.dump)
            self.assertEqual(
                inventory.antennas, (nl80211.AntennaCounts(0, None, None, 3, None),)
            )
        for replies in (
            [genl(3, u32(1, 1), u32(1, 2))],
            [genl(3, u32(1, i), u32(113, 1)) for i in range(nl80211.MAX_RADIOS + 1)],
        ):
            with self.assertRaises(OSError):
                nl80211.read_phy_inventory(dump=PhyFixture(replies).dump)

    def test_narrow_width_flags_are_positive_and_merge_by_center(self):
        def report(offset, *flags):
            center = attr(NESTED | 1, u32(1, 915) + u32(20, offset) + b"".join(flags))
            return phy(8, attr(NESTED | 4, attr(NESTED | 1, center)))

        for code, width in enumerate((1, 2, 4, 8, 16), 21):
            with self.subTest(width=width):
                kernel = PhyFixture(
                    [
                        report(500, attr(code), attr(code)),
                        report(500, attr(38)),
                        report(0, attr(code, b"x"), attr(35)),
                    ]
                )
                whole, half = nl80211.read_phy_channels(dump=kernel.dump)
                self.assertEqual(kernel.calls, [(16, 3, None), (FAMILY, 1, None)])
                self.assertEqual(whole.widths_mhz, frozenset())
                self.assertEqual(whole.restrictions, {"no_4mhz"})
                self.assertEqual(half.frequency_khz, 915500)
                self.assertEqual(half.widths_mhz, {width})
                self.assertEqual(half.restrictions, {"s1g_no_primary"})

    def test_restrictions_use_explicit_empty_flags_and_survive_split_replies(self):
        expected = {
            9: "no_ht40_minus",
            10: "no_ht40_plus",
            11: "no_80mhz",
            12: "no_160mhz",
            14: "indoor_only",
            16: "no_20mhz",
            17: "no_10mhz",
            19: "no_he",
            26: "no_320mhz",
            27: "no_eht",
            30: "no_6ghz_vlp_client",
            31: "no_6ghz_afc_client",
            35: "no_4mhz",
            36: "no_8mhz",
            37: "no_16mhz",
            38: "s1g_no_primary",
            39: "no_uhr",
        }
        for code in range(1, 42):
            if code in (1, 2, 3, 5, 20):
                continue
            with self.subTest(code=code):
                fixture = PhyFixture([self.fragment(attr(code))])
                (row,) = nl80211.read_phy_channels(dump=fixture.dump)
                self.assertEqual(
                    row.restrictions, {expected[code]} if code in expected else set()
                )
        fixture = PhyFixture(
            [
                self.fragment(attr(9), attr(9), attr(14), attr(27, b"x")),
                self.fragment(attr(14), attr(10), attr(26), u32(6, 1700)),
            ]
        )
        (row,) = nl80211.read_phy_channels(dump=fixture.dump)
        self.assertEqual(
            row.restrictions,
            {"no_ht40_minus", "no_ht40_plus", "indoor_only", "no_320mhz"},
        )
        self.assertEqual(row.tx_limit_mbm, 1700)
        self.assertEqual(len(fixture.calls), 2)

    def test_dfs_preserves_zero_state_and_independent_check_duration(self):
        def read(*rows):
            fixture = PhyFixture(
                [self.fragment(attr(5), u32(8, 999), row) for row in rows]
            )
            (channel,) = nl80211.read_phy_channels(dump=fixture.dump)
            self.assertTrue(channel.radar_required)
            self.assertEqual(len(fixture.calls), 2)
            return channel

        for state in range(3):
            channel = read(u32(7, state), u32(13, 60000), u32(7, state))
            self.assertEqual((channel.dfs_state, channel.cac_ms), (state, 60000))
        self.assertIsNone(read(u32(7, 0)).cac_ms)
        for bad in (attr(7, b"x"), u32(7, 3), u32(7, 0) + u32(7, 0), u32(7, 2)):
            row = read(u32(7, 0), bad, u32(7, 0) + u32(13, 60000))
            self.assertTrue(row.dfs_state_invalid)
            self.assertIsNone(row.dfs_state)
            self.assertEqual(row.cac_ms, 60000)
        for bad in (attr(13), u32(13, 0), u32(13, 1) + u32(13, 1), u32(13, 600000)):
            row = read(u32(13, 60000), bad, u32(13, 60000) + u32(7, 2))
            self.assertTrue(row.cac_invalid)
            self.assertIsNone(row.cac_ms)
            self.assertEqual(row.dfs_state, 2)

    def test_dfs_elapsed_requires_a_matching_state_in_the_same_record(self):
        def read(*rows):
            fixture = PhyFixture([self.fragment(attr(5), row) for row in rows])
            (channel,) = nl80211.read_phy_channels(dump=fixture.dump)
            self.assertEqual(len(fixture.calls), 2)
            return channel

        for state in range(3):
            for ms in (0, 999, 0xFFFFFFFF):
                pair = u32(7, state) + u32(8, ms)
                row = read(pair, u32(13, 60000), pair)
                self.assertEqual(
                    (row.dfs_state, row.dfs_elapsed_ms, row.cac_ms), (state, ms, 60000)
                )
        self.assertIsNone(read(u32(7, 1), u32(8, 50)).dfs_elapsed_ms)
        for bad in (attr(8, b"x"), u32(8, 2) * 2, u32(8, 3)):
            valid = u32(7, 1) + u32(8, 2) + u32(13, 60000)
            conflicting = u32(7, 1) + bad
            for parts in ((valid, conflicting), (conflicting, valid)):
                row = read(*parts, valid)
                self.assertTrue(row.dfs_elapsed_invalid)
                self.assertIsNone(row.dfs_elapsed_ms)
                self.assertEqual((row.dfs_state, row.cac_ms), (1, 60000))
        for bad in (u32(7, 3), attr(7), u32(7, 1) * 2):
            self.assertIsNone(read(bad + u32(8, 50)).dfs_elapsed_ms)

    def test_spectral_density_is_a_separate_signed_byte(self):
        def read(*rows):
            fixture = PhyFixture([self.fragment(attr(3), row) for row in rows])
            (channel,) = nl80211.read_phy_channels(dump=fixture.dump)
            self.assertTrue(channel.no_ir)
            self.assertEqual(len(fixture.calls), 2)
            return channel

        for value in range(-128, 128):
            field = attr(28, struct.pack("=b", value))
            channel = read(field, u32(6, 1700), field)
            self.assertEqual(channel.psd_limit_dbm, value)
            self.assertFalse(channel.psd_limit_invalid)
            self.assertEqual(channel.tx_limit_mbm, 1700)
        valid = attr(28, b"\x00")
        for bad in (attr(28), u32(28, 0), valid + valid, attr(28, b"\xff")):
            channel = read(valid, bad + u32(6, 0), valid)
            self.assertIsNone(channel.psd_limit_dbm)
            self.assertTrue(channel.psd_limit_invalid)
            self.assertEqual(channel.tx_limit_mbm, 0)
        channel = read(valid + attr(6))
        self.assertTrue(channel.tx_limit_invalid)
        self.assertEqual(channel.psd_limit_dbm, 0)
        self.assertIsNone(read(u32(6, 500)).psd_limit_dbm)

    def test_signed_transmit_limits_and_ambiguous_evidence(self):
        def read(*records):
            fixture = PhyFixture([self.fragment(attr(3), record) for record in records])
            (channel,) = nl80211.read_phy_channels(dump=fixture.dump)
            self.assertEqual(fixture.calls, [(16, 3, None), (FAMILY, 1, None)])
            self.assertTrue(channel.no_ir)
            return channel.tx_limit_mbm, channel.tx_limit_invalid

        self.assertEqual(read(b""), (None, False))
        for value in (-10000, -125, 0, 1700, 10000):
            field = u32(6, value & 0xFFFFFFFF)
            self.assertEqual(read(field, b"", field), (value, False))
        valid = u32(6, 1700)
        for ambiguous in (
            attr(6),
            attr(6, b"x"),
            u32(6, 10001),
            u32(6, 0x80000000),
            valid + valid,
            u32(6, 2000),
        ):
            self.assertEqual(read(valid, ambiguous, valid), (None, True))
        for duplicate in (attr(3), u32(1, 5260), u32(20, 0) * 2):
            with self.assertRaises(OSError):
                read(duplicate)

    def test_restrictions_merge_across_fragments_and_reject_payloads(self):
        fragment = self.fragment

        fixture = PhyFixture(
            [fragment(attr(3), attr(4)), fragment(attr(3), attr(5)), fragment()]
        )
        self.assertEqual(
            nl80211.read_phy_channels(dump=fixture.dump),
            (nl80211.PhyChannel(1, 1, 5260000, False, True, True),),
        )
        self.assertEqual(fixture.calls, [(16, 3, None), (FAMILY, 1, None)])
        for flag in (2, 3, 5):
            with self.subTest(flag=flag), self.assertRaises(OSError):
                nl80211.read_phy_channels(
                    dump=PhyFixture([fragment(), fragment(u32(flag, 1))]).dump
                )

    def test_split_dump_merges_frequencies_per_phy_and_remembers_disabled(self):
        fixture = PhyFixture(
            [
                phy(2, bands(0, (2412, False, 0), (2484, True, 0))),
                phy(3, bands(3, (5955, True, 0), (5975, True, 0))),
                phy(2, bands(0, (2412, True, 0)), bands(4, (902, False, 500))),
            ]
        )
        channels = nl80211.read_phy_channels(dump=fixture.dump)
        self.assertEqual(fixture.calls, [(16, 3, None), (FAMILY, 1, None)])
        self.assertEqual(
            [(row.phy, row.band, row.frequency_khz, row.disabled) for row in channels],
            [
                (2, 0, 2412000, True),
                (2, 0, 2484000, True),
                (2, 4, 902500, False),
                (3, 3, 5955000, True),
                (3, 3, 5975000, True),
            ],
        )
        self.assertNotIn("fixture-name", repr(channels))

    def test_inventory_removal_does_not_retain_last_frequency(self):
        fixture = PhyFixture([phy(2, bands(0, (2412, False, 0)))])
        self.assertEqual(len(nl80211.read_phy_channels(dump=fixture.dump)), 1)
        fixture.replies = []
        self.assertEqual(nl80211.read_phy_channels(dump=fixture.dump), ())
        self.assertEqual(fixture.calls, [(16, 3, None), (FAMILY, 1, None)] * 2)

    def test_no_registered_family_does_not_look_it_up_or_probe_a_radio(self):
        fixture = PhyFixture([], family=False)
        self.assertEqual(nl80211.read_phy_channels(dump=fixture.dump), ())
        self.assertEqual(fixture.calls, [(16, 3, None)])

    def test_metadata_only_fragments_are_not_fake_frequency_rows(self):
        fixture = PhyFixture([genl(3, u32(1, 1), attr(2, b"not-a-frequency\0"))])
        self.assertEqual(nl80211.read_phy_channels(dump=fixture.dump), ())

    def test_invalid_nested_fields_cannot_be_partial_success(self):
        malformed_freq = attr(
            NESTED | 0, attr(NESTED | 1, attr(NESTED | 1, attr(1, b"\x01")))
        )
        for replies in (
            [phy(1, bands(0, (2412, False, 0))), phy(1, malformed_freq)],
            [genl(3, attr(NESTED | 22, bands(0, (2412, False, 0))))],
            [phy(2, bands(4, (902, False, 1000)))],
        ):
            with self.subTest(replies=replies), self.assertRaises(OSError) as failed:
                nl80211.read_phy_channels(dump=PhyFixture(replies).dump)
            self.assertEqual(failed.exception.errno, errno.EPROTO)

    def test_transport_sends_only_split_get_wiphy_without_interface_or_scan(self):
        sock = MagicMock()
        sock.__enter__.return_value = sock
        sock.getsockname.return_value = (123, 0)
        sock.recvmsg.return_value = (
            struct.pack("=IHHII", 16, 3, 0, 1, 0),
            [],
            0,
            (0, 0),
        )
        with (
            patch.object(nl80211.socket, "AF_NETLINK", 16, create=True),
            patch.object(nl80211.socket, "MSG_TRUNC", 32, create=True),
            patch.object(nl80211.socket, "socket", return_value=sock),
        ):
            deadline = time.monotonic() + 1
            self.assertEqual(nl80211._kernel_dump(FAMILY, 1, None, deadline), [])
            with self.assertRaises(ValueError):
                nl80211._kernel_dump(FAMILY, 1, 8, deadline)
            with self.assertRaises(ValueError):
                nl80211._kernel_dump(FAMILY, 2, None, deadline)
        sock.sendto.assert_called_once()
        request, target = sock.sendto.call_args.args
        self.assertEqual(target, (0, 0))
        self.assertEqual(
            struct.unpack_from("=IHHII", request), (24, FAMILY, 0x301, 1, 123)
        )
        self.assertEqual(request[16:], genl(1, attr(174)))
