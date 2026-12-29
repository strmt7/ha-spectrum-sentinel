"""Synthetic UAPI frames for passive, association-scoped station readings."""

import asyncio
import errno
import struct
import time
import unittest
from collections import Counter
from functools import partial
from itertools import product
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from wifi_station_fixture import (
    FAMILY,
    INDEX,
    OTHER_PEER,
    PEER,
    WDEV,
    Kernel,
    attr,
    bss,
    interface,
    message,
    n,
    station,
)

from collectors.wifi_cache import _station_frame
from custom_components.spectrum_observatory import nl80211, wifi_link
from custom_components.spectrum_observatory.remote_wifi import RemoteWifiFeed


class StationCoverageTests(unittest.IsolatedAsyncioTestCase):
    @patch.object(wifi_link.sys, "platform", "linux")
    async def test_rotation_separates_partial_mlo_reset_and_reused_interface(self):
        source = wifi_link.WifiLinks()
        feed = RemoteWifiFeed()
        calls = []

        def query(family, cmd, index, deadline, *, peer=None, wdev=None):
            calls.append((cmd, index))
            if cmd == 3:
                return [message(1, n(1, FAMILY, "H"), attr(2, b"nl80211\0"))]
            if cmd == 5:
                return [
                    interface(i, wdev=device) + n(1, i) for i, device in devices.items()
                ]
            if cmd == 32:
                self.assertEqual(wdev, devices[index])
                return [bss(index=index, wdev=wdev, extra=n(10, 0) + n(7, -5100, "i"))]
            self.assertEqual((cmd, peer), (17, PEER))
            retries = 0 if index == 2 and tick >= 2 else 50
            fields = n(11, retries) + n(12, 0) + n(42, 123456, "Q") + n(9, tick + 10)
            # Only the station reply reveals the multi-link association.
            scope = n(313, 0, "B") if index == 1 and tick == 2 else b""
            return [station(index=index, fields=fields) + scope]

        read = partial(nl80211.read_station_snapshot, dump=query)
        with (
            patch.object(nl80211, "read_station_snapshot", side_effect=read),
            patch.object(wifi_link, "monotonic") as clock,
            patch.object(nl80211, "time", monotonic=clock),
        ):
            for tick, group in enumerate(
                ("1234", "1234", "1236", "1235", "1245", "1245")
            ):
                # The full inventory loses 4 for one check. Even if every
                # identifier returns unchanged, its revision must be new.
                indexes = (1, 2, 3, 5, 6) if tick == 2 else range(1, 6)
                devices = {i: 2**56 + i for i in indexes}
                now = 100 + 20 * tick
                clock.return_value = now
                calls.clear()
                report = await source.async_refresh()
                self.assertEqual(report["interface_total"], 5)
                self.assertEqual(
                    [r["id"] for r in report["links"]], [f"radio-{i}" for i in group]
                )
                self.assertEqual(len(calls), 13 if tick == 2 else 14)
                feed.accept(
                    dict(
                        source="fixture",
                        measured_at=now,
                        state="no_interface",
                        interfaces=[],
                        **_station_frame(report),
                    ),
                    now,
                )
                remote = feed.summary(now)[0]["station"]
                rows = {r["id"]: r for r in remote["links"]}
                a, b = rows["radio-1"], rows["radio-2"]
                if tick == 0:
                    original = rows["radio-4"]["link_revision"]
                if tick == 2:
                    self.assertEqual(a, {"id": "radio-1", "state": "ambiguous"})
                    self.assertEqual(b["interval_reason"], "reset")
                    self.assertEqual(b["packets"]["rx_delta_packets"], 1)
                    self.assertEqual(rows["radio-3"]["retry_delta"], 0)
                if tick == 3:
                    self.assertEqual(a["interval_reason"], "baseline")
                    self.assertEqual(a["cached_ap"]["signal_mbm"], -5100)
                    self.assertEqual(b["retry_delta"], 0)
                if tick == 4:
                    self.assertEqual(a["retry_delta"], 0)
                    self.assertNotEqual(rows["radio-4"]["link_revision"], original)
                    self.assertEqual(rows["radio-4"]["interval_reason"], "baseline")
                if tick == 5:
                    self.assertEqual(rows["radio-4"]["retry_delta"], 0)

    @patch.object(wifi_link.sys, "platform", "linux")
    async def test_tid_stats_entire_range_from_station_to_relay(self):
        for flag in (0, 0x8000):
            groups = b"".join(
                attr(
                    (tid + 1) | flag,
                    attr(5)
                    + n(1, tid, "Q")
                    + attr(5)
                    + n(2, 2**53 - 1, "Q")
                    + n(3, 0, "Q")
                    + n(4, 1, "Q")
                    + attr(6, n(1, 21)),
                )
                for tid in reversed(range(17))
            )
            kernel = Kernel()
            kernel.reply = [station(fields=attr(31 | flag, groups))]
            read = partial(nl80211.read_station_snapshot, dump=kernel.query)
            with patch.object(nl80211, "read_station_snapshot", read):
                report = await wifi_link.WifiLinks().async_refresh()
            self.assertEqual([call[1] for call in kernel.calls], [3, 5, 32, 17, 32])
            [local] = report["links"]
            expected = [
                {
                    "tid": i,
                    "rx_msdu": i,
                    "tx_msdu": 2**53 - 1,
                    "retries": 0,
                    "failed": 1,
                }
                for i in range(17)
            ]
            self.assertEqual(local["tid_stats"], expected)
            frame = _station_frame(report)
            self.assertEqual(
                frame["station"]["links"], [{"id": local["id"], "state": "no_metrics"}]
            )
            self.assertEqual(frame["station_tid_stats"], {local["id"]: expected})
            feed = RemoteWifiFeed()
            feed.accept(
                {
                    "state": "no_interface",
                    "interfaces": [],
                    "measured_at": 100,
                    "source": "synthetic",
                    **frame,
                },
                100,
            )
            [remote] = feed.summary(100)[0]["station"]["links"]
            self.assertEqual(remote["tid_stats"], expected)
            self.assertEqual(remote["state"], "reported")

    def test_tid_stats_reject_incompatible_netlink_flags(self):
        kernel = Kernel()

        def read(payload):
            kernel.reply = [station(fields=n(7, -57, "b") + payload)]
            [link] = nl80211.read_station_snapshot(dump=kernel.query).links
            self.assertEqual(link.signal_dbm, -57)
            return link.tid_stats

        nested, network = 0x8000, 0x4000
        # An eight-byte nest and a byte-swapped 256 can both look like valid
        # native counters. Neither encoding is a TID statistic.
        fields = (
            attr(1 | nested, n(1, 0))
            + attr(2 | network, struct.pack("!Q", 256))
            + n(3 | network | nested, 11, "Q")
            + n(4, 0, "Q")
        )
        self.assertEqual(
            read(attr(31 | nested, attr(1 | nested, fields))),
            (nl80211.TidStats(0, failed=0),),
        )
        valid = attr(2, n(1, 7, "Q"))
        for flag in (network, network | nested):
            self.assertEqual(read(attr(31 | flag, valid)), ())
            invalid = attr(1 | flag, n(1, 5, "Q"))
            self.assertEqual(
                read(attr(31, valid + invalid)), (nl80211.TidStats(1, rx_msdu=7),)
            )
            # A malformed duplicate still makes its matching slot ambiguous.
            self.assertEqual(read(attr(31, valid + attr(2 | flag))), ())

    def test_tid_stats_faults_stay_within_their_scope(self):
        kernel = Kernel()

        def read(payload):
            kernel.reply = [station(fields=n(7, -57, "b") + payload)]
            [link] = nl80211.read_station_snapshot(dump=kernel.query).links
            self.assertEqual(link.signal_dbm, -57)
            return link.tid_stats

        valid = attr(2, n(1, 0, "Q"))
        for bad in (
            attr(0, n(1, 1, "Q")),
            attr(18, n(1, 1, "Q")),
            attr(1, n(2, 0)),
            attr(1, n(2, 2**53, "Q")),
            attr(1, n(1, 2, "Q") * 3),
            attr(1, n(3, 0, "Q") + b"x"),
            attr(1, attr(6, n(1, 3))),
            attr(1, n(1, 0, "Q")) * 3,
            attr(1, n(3, 1, "Q") + attr(6, bytes(256))),
        ):
            self.assertEqual(
                read(attr(31, valid + bad)), (nl80211.TidStats(1, rx_msdu=0),)
            )
        partial_row = attr(
            17, n(1, 12, "Q") * 2 + n(2, 45) + n(3, 3, "Q") + n(4, 2**53, "Q")
        )
        self.assertEqual(
            read(attr(31, partial_row)), (nl80211.TidStats(16, retries=3),)
        )
        for bad in (
            attr(31, valid) * 2,
            attr(31, valid + b"x"),
            attr(31, valid + attr(90, bytes(4500))),
        ):
            self.assertEqual(read(bad), ())

    @patch.object(wifi_link.sys, "platform", "linux")
    async def test_driver_to_relay_traffic_matrix(self):
        def counters(wide, short):
            return (
                (b"", None),
                (n(short, 0), 0),
                (n(short, 0xFFFFFFFF), 0xFFFFFFFF),
                (n(wide, 0, "Q"), 0),
                (n(wide, 2**53 - 1, "Q") + n(short, 0xFFFFFFFF), 2**53 - 1),
                (n(wide, 2**40 + 9, "Q") + n(short, 8), None),
                (n(wide, 2**53, "Q") + n(short, 0), None),
            )

        kernel = Kernel()
        read = partial(nl80211.read_station_snapshot, dump=kernel.query)
        clock = SimpleNamespace(monotonic=lambda: 10)
        with (
            patch.object(nl80211, "read_station_snapshot", read),
            patch.object(wifi_link, "monotonic", clock.monotonic),
            patch.object(nl80211, "time", clock),
        ):
            cases = product(
                counters(23, 2),
                counters(24, 3),
                (None, 0, 0xFFFFFFFF),
                (None, 0, 1, 999, 1000, 0xFFFFFFFF),
            )
            for (rx, received), (tx, sent), packets, estimate in cases:
                # A synthetic worker can finish before the loop yields.
                await asyncio.sleep(0)
                with self.subTest(rx=rx, tx=tx, packets=packets, estimate=estimate):
                    fields = rx + tx
                    if packets is not None:
                        fields += n(9, packets) + n(10, packets)
                    if estimate is not None:
                        fields += n(27, estimate)
                    kernel.calls.clear()
                    kernel.reply = [station(fields=fields)]
                    report = await wifi_link.WifiLinks().async_refresh()
                    self.assertEqual(len(kernel.calls), 5)
                    feed = RemoteWifiFeed()
                    feed.accept(
                        {
                            "state": "no_interface",
                            "interfaces": [],
                            "measured_at": 100,
                            "source": "synthetic",
                            **_station_frame(report),
                        },
                        100,
                    )
                    [local] = report["links"]
                    [remote] = feed.summary(100)[0]["station"]["links"]
                    for key in ("state", "expected_kbps", "traffic", "packets"):
                        self.assertEqual(remote.get(key), local.get(key))
                    self.assertEqual(remote.get("expected_kbps"), estimate or None)
                    traffic = remote.get("traffic", {})
                    self.assertEqual(
                        traffic.get("rx_bytes", traffic.get("rx_bytes32")), received
                    )
                    self.assertEqual(
                        traffic.get("tx_bytes", traffic.get("tx_bytes32")), sent
                    )
                    for key in ("rx_packets", "tx_packets"):
                        self.assertEqual(remote.get("packets", {}).get(key), packets)

    @patch.object(wifi_link.sys, "platform", "linux")
    async def test_cache_only_check_breaks_counter_history_and_keeps_cooldown(self):
        kernel = Kernel()
        kernel.cache = [bss(extra=n(10, 4) + n(8, 0, "B"))]
        read = partial(nl80211.read_station_snapshot, dump=kernel.query)
        now = 10
        clock = SimpleNamespace(monotonic=lambda: now)
        with (
            patch.object(nl80211, "read_station_snapshot", read),
            patch.object(wifi_link, "monotonic", clock.monotonic),
            patch.object(nl80211, "time", clock),
        ):
            reader = wifi_link.WifiLinks()
            await reader.async_refresh()
            now += 20
            kernel.reply = OSError(errno.EOPNOTSUPP, "no station reader")
            report = await reader.async_refresh()
            [row] = report["links"]
            sample = {"age_ms": 4, "score": 0}
            self.assertEqual(row["cached_ap"], sample)
            self.assertIsNone(row["tx_retries"])
            self.assertIsNone(row["signal_dbm"])
            self.assertEqual(
                _station_frame(report)["station_cached_ap"], {"radio-8": sample}
            )
            self.assertEqual(reader.next_due, now + 20)
            now += 19
            await reader.async_refresh()
            self.assertEqual(len(kernel.calls), 10)
            kernel.reply = [station()]
            for delta in (None, 0):
                now = reader.next_due
                [row] = (await reader.async_refresh())["links"]
                self.assertEqual(row["retry_delta"], delta)

    def test_station_members_include_unqueried_interfaces_but_exclude_conflicts(self):
        kernel = Kernel()
        kernel.interfaces = [interface(i, 2, i) + n(1, 0) for i in range(1, 8)]
        kernel.interfaces += [
            interface(8, 3, 7) + n(1, 1),  # Another role claims WDEV 7.
            interface(9, 3, 9) + n(1, 1),
            interface(10, 2, 10),  # No PHY.
            message(7, n(3, 11), n(5, 2), n(1, 1)),  # No WDEV.
        ]
        queries = []

        def query(family, cmd, index, deadline, *, wdev=None):
            if cmd == 32:
                queries.append(index)
                return []
            return kernel.query(family, cmd, index, deadline)

        snapshot = nl80211.read_station_snapshot(dump=query)
        self.assertEqual(len(queries), 4)
        self.assertEqual(snapshot.total, 9)
        self.assertEqual(snapshot.members, {(i, i, 0) for i in range(1, 7)})
        self.assertNotIn("members", repr(snapshot))

    @patch.object(wifi_link.sys, "platform", "linux")
    async def test_paired_checks_reach_every_managed_interface_at_both_cadences(self):
        calls = []

        def query(family, cmd, index, deadline, *, peer=None, wdev=None):
            calls.append((cmd, index))
            if cmd == 3:
                return [message(1, n(1, FAMILY, "H"), attr(2, b"nl80211\0"))]
            if cmd == 5:
                return [interface(i, 2, i) for i in range(9, 0, -1)] + [
                    interface(10, 3, 10)
                ]
            if cmd == 32:
                self.assertEqual(wdev, index)
                return [bss(index=index, wdev=index)]
            self.assertEqual((cmd, peer), (17, PEER))
            return [station(index=index)]

        read = partial(nl80211.read_station_snapshot, dump=query)
        for cadence in (20, 45):
            source = wifi_link.WifiLinks()
            with (
                self.subTest(cadence=cadence),
                patch.object(nl80211, "read_station_snapshot", side_effect=read),
                patch.object(nl80211, "time") as kernel_time,
                patch.object(
                    wifi_link, "monotonic", new=kernel_time.monotonic
                ) as clock,
            ):
                previous = set()
                for step, expected in enumerate(
                    ([1, 2, 3, 4], [5, 6, 7, 8], [1, 2, 3, 9], [4, 5, 6, 7])
                ):
                    for repeat in range(2):
                        calls.clear()
                        clock.return_value = (step * 2 + repeat) * cadence
                        report = await source.async_refresh()
                        self.assertEqual(report["interface_total"], 9)
                        self.assertEqual(
                            [r["id"] for r in report["links"]],
                            [f"radio-{i}" for i in expected],
                        )
                        self.assertEqual(
                            calls,
                            [(3, None), (5, None)]
                            + [(cmd, i) for i in expected for cmd in (32, 17, 32)],
                        )
                        for i, row in zip(expected, report["links"], strict=True):
                            self.assertEqual(
                                row["retry_delta"],
                                0 if i in previous and cadence == 20 else None,
                            )
                        previous = set(expected)
                        self.assertIsNone(await source.async_refresh())
                        self.assertEqual(len(calls), 14)
                self.assertNotIn(
                    "interface_total", source.snapshot(clock.return_value + 40)
                )

    def test_equal_coverage_across_mixed_phy_sizes_and_non_multiple_limits(self):
        for size in (*range(5, 34), 64, 127, 128):
            with self.subTest(size=size):
                phys = {i: None if i % 5 == 0 else i % 3 for i in range(size)}
                phys[-1] = 4
                counts = Counter()
                offset = 0
                for _ in range(size):
                    group, offset = nl80211.interface_window(phys, {-1}, offset)
                    self.assertEqual(len(set(group)), 4)
                    self.assertNotIn(-1, group)
                    counts.update(group)
                self.assertEqual(offset, 0)
                self.assertEqual(counts, {i: 4 for i in range(size)})

    def test_conflicts_never_rotate_into_healthy_slots(self):
        kernel = Kernel()
        kernel.interfaces = [interface(i, 2, i) for i in range(1, 8)] + [
            interface(8, 3, 1)
        ]

        def query(family, cmd, index, deadline, **kwargs):
            if cmd in (3, 5):
                return kernel.query(family, cmd, index, deadline)
            self.assertEqual(cmd, 32)
            return []

        for offset, expected in (
            (0, [2, 3, 4, 5]),
            (4, [2, 3, 6, 7]),
            (8, [2, 3, 4, 5]),
        ):
            snapshot = nl80211.read_station_snapshot(dump=query, offset=offset)
            self.assertEqual(snapshot.total, 7)
            self.assertEqual([row.index for row in snapshot.links], expected)


class StationTests(unittest.TestCase):
    def test_multi_link_interface_stays_visible_when_other_links_fill_a_group(self):
        kernel = Kernel()
        kernel.interfaces = [interface(i, wdev=i) + n(1, i) for i in range(1, 6)]
        kernel.interfaces[-1] += attr(312, attr(1, n(313, 0, "B")))
        queries = []

        def query(family, cmd, index, deadline, *, wdev=None):
            if cmd == 32:
                queries.append(index)
                return []
            return kernel.query(family, cmd, index, deadline)

        first = nl80211.read_station_snapshot(dump=query)
        following = nl80211.read_station_snapshot(dump=query, offset=first.next_offset)
        self.assertEqual([link.index for link in first.links], [1, 2, 3, 4])
        self.assertEqual([link.index for link in following.links], [1, 2, 3, 5])
        self.assertEqual(following.links[-1], nl80211.StationLink(5, "ambiguous"))
        self.assertEqual(queries, [1, 2, 3, 4, 1, 2, 3])
        self.assertEqual(first.members, {(i, i, i) for i in range(1, 5)})

    def test_multi_link_scope_is_checked_before_query_and_before_using_metrics(self):
        nested = attr(0x8000 | 312, attr(1, n(313, 0, "B") + n(98, 1200)))
        for marker in (
            nested,
            attr(312),
            attr(312, b"x"),
            n(313, 0, "B"),
            attr(314, OTHER_PEER),
        ):
            for stage in ("inventory", "station"):
                with self.subTest(stage=stage, marker=marker):
                    kernel = Kernel()
                    kernel.cache = [bss(extra=n(10, 0) + n(7, -5100, "i"))]
                    if stage == "inventory":
                        kernel.interfaces[0] += marker
                    else:
                        kernel.reply = [station() + marker]
                    [link] = nl80211.read_station_links(dump=kernel.query)
                    self.assertEqual(link, nl80211.StationLink(INDEX, "ambiguous"))
                    self.assertEqual(
                        [call[1] for call in kernel.calls],
                        [3, 5] if stage == "inventory" else [3, 5, 32, 17],
                    )

        # A capability flag alone says nothing about the current association.
        kernel = Kernel()
        kernel.interfaces[0] += attr(315)
        kernel.reply = [station() + attr(315)]
        [link] = nl80211.read_station_links(dump=kernel.query)
        self.assertEqual(link.signal_dbm, -64)
        # Keep the separate per-link settings available to the cache reader.
        [row], _, _ = nl80211._interface_inventory([interface() + nested])
        self.assertEqual([(s.link, s.mbm) for s in row.settings], [(0, 1200)])

    def test_invalid_phy_keeps_station_totals_but_breaks_counter_comparisons(self):
        kernel = Kernel()
        previous = None
        for claim, reason in (
            (b"", "baseline"),
            (b"", None),
            (n(1, 0) * 2, "unknown_identity"),
            (n(1, 0) + n(1, 7), "unknown_identity"),
            (n(1, 7, "H"), "unknown_identity"),
            (attr(1), "unknown_identity"),
            (b"", "baseline"),
            (b"", None),
        ):
            with self.subTest(claim=claim):
                kernel.calls.clear()
                kernel.interfaces = [interface() + claim]
                [row] = nl80211.read_station_links(dump=kernel.query)
                deltas = wifi_link._deltas(row, previous, 20)
                previous = row
                self.assertEqual(
                    (row.signal_dbm, row.tx_retries, row.tx_failed), (-64, 0, 4)
                )
                self.assertEqual(
                    deltas,
                    (None, None, reason) if reason else (0, 0, None),
                )
                self.assertEqual([call[1] for call in kernel.calls], [3, 5, 32, 17, 32])

    def test_station_intervals_require_consistent_radio_metadata(self):
        kernel = Kernel()
        previous = None
        for tick, phy in enumerate((0, 0, 7, 7, None, None, 0, 0)):
            kernel.interfaces = [interface() + (n(1, phy) if phy is not None else b"")]
            [link] = nl80211.read_station_links(dump=kernel.query)
            self.assertEqual(link.state, "reported")
            self.assertEqual(link.signal_dbm, -64)
            self.assertEqual(
                wifi_link._deltas(link, previous, 20),
                (0, 0, None)
                if tick % 2
                else (None, None, "changed" if tick else "baseline"),
            )
            previous = link
            self.assertEqual([call[1] for call in kernel.calls], [3, 5, 32, 17, 32])
            kernel.calls.clear()

    def test_deadline_stops_station_and_recheck_after_queue_delay(self):
        for stop_at, expected in ((32, [3, 5, 32]), (17, [3, 5, 32, 17])):
            kernel = Kernel()
            with self.subTest(stop_at=stop_at), patch.object(nl80211, "time") as clock:
                clock.monotonic.return_value = 39.9

                def query(
                    family,
                    cmd,
                    index,
                    deadline,
                    *,
                    stop_at=stop_at,
                    kernel=kernel,
                    **kwargs,
                ):
                    self.assertEqual(deadline, 40)
                    if cmd == stop_at:
                        clock.monotonic.return_value = 40
                    return kernel.query(family, cmd, index, deadline, **kwargs)

                [row] = nl80211.read_station_links(dump=query, deadline=40)
                self.assertEqual([cmd for _, cmd, _, _ in kernel.calls], expected)
                self.assertEqual(row.state, "unavailable")
                self.assertIsNone(row.tx_retries)
                self.assertIsNone(row.signal_dbm)

    def test_expired_inventory_skips_split_dump(self):
        kernel = Kernel()
        with patch.object(nl80211, "time") as clock:
            clock.monotonic.return_value = 59.9

            def query(family, cmd, index, deadline):
                self.assertEqual(deadline, 60)
                clock.monotonic.return_value = 60
                return kernel.query(family, cmd, index, deadline)

            with self.assertRaises(TimeoutError):
                nl80211.read_phy_inventory(dump=query, deadline=60)
        self.assertEqual([cmd for _, cmd, _, _ in kernel.calls], [3])

    def test_optional_station_identity_must_match_the_selected_device(self):
        for identity, expected in (
            (n(153, WDEV, "Q"), "reported"),
            (n(153, WDEV + 1, "Q"), "unavailable"),
            (n(153, WDEV), "unavailable"),
            (n(153, WDEV, "Q") * 2, "unavailable"),
        ):
            with self.subTest(identity=identity):
                kernel = Kernel()
                kernel.reply = [station() + identity]
                [row] = nl80211.read_station_links(dump=kernel.query)
                self.assertEqual(row.state, expected)
                if expected == "unavailable":
                    self.assertIsNone(row.tx_retries)

    def test_other_roles_cannot_alias_a_station_or_change_its_role(self):
        for other in (
            interface(9, 3, WDEV),
            interface(INDEX, 3, WDEV + 1),
            message(7, n(153, WDEV, "Q")),
            interface(9, 3, WDEV + 1) + n(3, INDEX),
        ):
            for inventory in ([interface(), other], [other, interface()]):
                with self.subTest(inventory=inventory):
                    kernel = Kernel()
                    kernel.interfaces = inventory
                    [row] = nl80211.read_station_links(dump=kernel.query)
                    self.assertEqual(row.state, "ambiguous")
                    self.assertEqual(len(kernel.calls), 2)

    def test_malformed_neighbor_does_not_hide_valid_station(self):
        kernel = Kernel()
        kernel.interfaces.append(message(7, n(3, 1), n(5, 2), n(153, 99)))
        bad, good = nl80211.read_station_links(dump=kernel.query)
        self.assertEqual((bad.index, bad.state), (1, "ambiguous"))
        self.assertEqual((good.index, good.state), (INDEX, "reported"))
        self.assertEqual([call[2] for call in kernel.calls[2:]], [INDEX] * 3)

    def test_duplicated_fields_cannot_authorize_station_lookup(self):
        for extra in (n(3, INDEX), n(153, WDEV, "Q"), n(5, 2)):
            kernel = Kernel()
            kernel.interfaces = [interface() + extra]
            [row] = nl80211.read_station_links(dump=kernel.query)
            self.assertEqual(row.state, "ambiguous")
            self.assertEqual(len(kernel.calls), 2)

        for row in (
            bss() + n(3, INDEX),
            bss() + n(153, WDEV, "Q"),
            message(
                34,
                n(3, INDEX),
                n(153, WDEV, "Q"),
                attr(47, attr(1, OTHER_PEER) + attr(1, PEER) + n(2, 5180) + n(9, 1)),
            ),
        ):
            kernel = Kernel()
            kernel.cache = [row]
            [link] = nl80211.read_station_links(dump=kernel.query)
            self.assertEqual(link.state, "unavailable")
            self.assertEqual(len(kernel.calls), 3)

    def test_conflicting_interface_identity_never_selects_last_device(self):
        kernel = Kernel()
        kernel.interfaces.insert(
            0, message(7, n(3, INDEX), n(5, 2), n(153, WDEV + 1, "Q"))
        )
        [row] = nl80211.read_station_links(dump=kernel.query)
        self.assertEqual(row.state, "ambiguous")
        self.assertEqual(len(kernel.calls), 2)

    def test_recheck_cannot_extend_the_total_deadline(self):
        kernel = Kernel()
        clock = [0.0]

        def query(family, command, index, deadline, **kwargs):
            self.assertLessEqual(deadline, nl80211.TOTAL_TIMEOUT)
            if command == nl80211.GET_STATION:
                clock[0] = nl80211.TOTAL_TIMEOUT
            return kernel.query(family, command, index, deadline, **kwargs)

        with patch.object(nl80211.time, "monotonic", side_effect=lambda: clock[0]):
            [row] = nl80211.read_station_links(dump=query)
        self.assertEqual(row.state, "unavailable")
        self.assertIsNone(row.tx_retries)
        self.assertEqual(len(kernel.calls), 4)

    def test_only_looks_up_one_cached_infrastructure_peer_and_keeps_exact_units(self):
        kernel = Kernel()
        [link] = nl80211.read_station_links(dump=kernel.query)
        self.assertEqual(
            kernel.calls,
            [
                (16, 3, None, None),
                (FAMILY, 5, None, None),
                (FAMILY, 32, INDEX, None),
                (FAMILY, 17, INDEX, PEER),
                (FAMILY, 32, INDEX, None),
            ],
        )
        self.assertEqual(link.state, "reported")
        self.assertEqual(link.cache_frequency_khz, 5_955_125)
        self.assertEqual((link.signal_dbm, link.signal_avg_dbm), (-64, -69))
        self.assertEqual((link.tx_retries, link.tx_failed), (0, 4))
        identity = link.association
        assert isinstance(identity, bytes)
        self.assertEqual(len(identity), 16)
        self.assertNotIn(repr(PEER), repr(link))

    def test_cache_sample_comes_only_from_the_final_matching_association(self):
        first = n(10, 0) + n(7, -2100, "i")
        sample = (
            n(10, 1789) + n(7, -6055, "i") + attr(19, n(3, -64, "b") + n(0, -55, "b"))
        )
        kernel = Kernel()
        kernel.cache = [bss(extra=first)]
        kernel.cache_after = [bss(OTHER_PEER, status=0, extra=first), bss(extra=sample)]
        kernel.reply = [station(fields=n(7, -47, "b") + attr(25, n(0, -49, "b")))]
        [row] = nl80211.read_station_links(dump=kernel.query)
        self.assertEqual([call[1] for call in kernel.calls], [3, 5, 32, 17, 32])
        self.assertEqual(row.signal_dbm, -47)
        self.assertEqual(row.chains, (nl80211.ChainSignal(0, -49, None),))
        self.assertEqual(
            row.cached_ap,
            nl80211.CachedApSignal(1789, -6055, None, ((0, -55), (3, -64))),
        )
        self.assertNotIn(repr(PEER), repr(row))
        for after in (
            [bss(extra=sample), bss(extra=first)],
            [bss()],
            [bss(status=0, extra=sample), bss()],
        ):
            kernel.calls.clear()
            kernel.cache_after = after
            [row] = nl80211.read_station_links(dump=kernel.query)
            self.assertIsNone(row.cached_ap)
            self.assertEqual(row.signal_dbm, -47)
        for changed in (
            bss(OTHER_PEER, extra=sample),
            bss(offset=126, extra=sample),
            bss(mlo=True, extra=sample),
            bss(wdev=13, extra=sample),
        ):
            kernel.calls.clear()
            kernel.cache_after = [changed]
            [row] = nl80211.read_station_links(dump=kernel.query)
            self.assertEqual(row.state, "unavailable")
            self.assertIsNone(row.cached_ap)

    def test_unsupported_station_keeps_only_the_confirmed_cache_sample(self):
        kernel = Kernel()
        kernel.reply = OSError(errno.EOPNOTSUPP, "no station reader")
        kernel.cache = [bss(extra=n(10, 124) + n(7, -7300, "i"))]
        for fields, expected in (
            (n(7, -6017, "i"), {"signal_mbm": -6017}),
            (n(8, 0, "B"), {"score": 0}),
            (attr(19, n(3, -64, "b")), {"chains": [{"index": 3, "signal_dbm": -64}]}),
        ):
            kernel.calls.clear()
            kernel.cache_after = [bss(extra=n(10, 5) + fields)]
            [row] = nl80211.read_station_links(dump=kernel.query)
            self.assertEqual([call[1] for call in kernel.calls], [3, 5, 32, 17, 32])
            self.assertEqual(row.state, "reported")
            self.assertEqual(
                wifi_link._station_details(row),
                {"cached_ap": {"age_ms": 5, **expected}},
            )
            self.assertIsNone(row.association)
            self.assertIsNone(row.signal_dbm)
            self.assertIsNone(row.tx_retries)
            self.assertIsNone(row.tx_failed)

    def test_station_capability_and_cache_matrix(self):
        # Seven starting entries, twelve rechecks and twelve station outcomes.
        signal = n(10, 300) + n(7, -6583, "i")
        usable = {
            "dbm": nl80211.CachedApSignal(300, -6583, None, ()),
            "score": nl80211.CachedApSignal(0, None, 0, ()),
            "chain": nl80211.CachedApSignal(1, None, None, ((2, -80),)),
        }
        entries = {
            "dbm": [bss(extra=signal)],
            "score": [bss(extra=n(10, 0) + n(8, 0, "B"))],
            "chain": [bss(extra=n(10, 1) + attr(19, n(2, -80, "b")))],
            "missing": [bss()],
            "duplicate": [bss(extra=signal)] * 2,
            "stale": [bss(extra=n(10, 120001) + n(7, -6583, "i"))],
            "malformed": [bss(extra=signal + signal)],
        }
        changed = {
            "gone": [],
            "multi-link": [bss(mlo=True, extra=signal)],
            "retune": [bss(offset=124, extra=signal)],
            "device": [bss(wdev=WDEV + 1, extra=signal)],
            "roam": [bss(OTHER_PEER, extra=signal)],
        }
        replies = {
            "full": [station()],
            "empty": [station(fields=b"")],
            "wrong": [station(OTHER_PEER)],
        }
        errors = (
            errno.EOPNOTSUPP,
            errno.EPERM,
            errno.EACCES,
            errno.ENOENT,
            errno.EBUSY,
            errno.EAGAIN,
            errno.ETIMEDOUT,
            errno.EPROTO,
            errno.ENODEV,
        )
        final = entries | changed
        for before, after, outcome in product(entries, final, (*replies, *errors)):
            with self.subTest(before=before, after=after, outcome=outcome):
                kernel = Kernel()
                kernel.cache = entries[before]
                kernel.cache_after = final[after]
                kernel.reply = (
                    replies[outcome]
                    if outcome in replies
                    else OSError(outcome, "fixture")
                )
                [row] = nl80211.read_station_links(dump=kernel.query)

                supported = outcome in ("full", "empty")
                fallback = outcome == errno.EOPNOTSUPP and before in usable
                recheck = supported or fallback
                commands = [3, 5, 32, 17] + ([32] if recheck else [])
                self.assertEqual([call[1] for call in kernel.calls], commands)
                expected = usable.get(after) if recheck else None
                self.assertEqual(row.cached_ap, expected)
                if supported and after not in changed:
                    full = outcome == "full"
                    self.assertEqual(
                        row.state, "reported" if full or expected else "no_metrics"
                    )
                    self.assertEqual(row.signal_dbm, -64 if full else None)
                    self.assertEqual(row.tx_retries, 0 if full else None)
                else:
                    # No identity token, station level or counter can cross a gap.
                    state = "reported" if expected else "unavailable"
                    self.assertEqual(
                        row, nl80211.StationLink(INDEX, state, cached_ap=expected)
                    )

    def test_unsupported_station_needs_device_identity_and_remaining_time(self):
        sample = n(10, 1) + n(8, 57, "B")

        def check(identity):
            kernel = Kernel()
            if identity is None:
                kernel.interfaces = [message(7, n(3, INDEX), n(5, 2))]
            kernel.reply = OSError(errno.EOPNOTSUPP, "no station reader")
            clock = [39.9]

            def query(family, command, index, deadline, *, wdev=None, peer=None):
                self.assertEqual(deadline, 40)
                if command == 32:
                    self.assertEqual(wdev, identity)
                    kernel.calls.append((family, command, index, peer))
                    return [bss(wdev=identity, extra=sample)]
                if command == 17 and identity is not None:
                    clock[0] = 40
                return kernel.query(family, command, index, deadline, peer=peer)

            with patch.object(nl80211.time, "monotonic", side_effect=lambda: clock[0]):
                [row] = nl80211.read_station_links(dump=query, deadline=40)
            self.assertEqual([call[1] for call in kernel.calls], [3, 5, 32, 17])
            self.assertEqual(row.state, "unavailable")
            self.assertIsNone(row.cached_ap)

        check(None)
        check(WDEV)

    def test_station_errors_cannot_turn_into_cache_readings(self):
        kernel = Kernel()
        kernel.cache = [bss(extra=n(10, 1) + n(8, 57, "B"))]
        for reply in (
            [station() + attr(6, PEER)],
            [station() + n(153, WDEV + 1, "Q")],
            [station(index=13)],
            [],
            [station(), station()],
        ):
            with self.subTest(reply=reply):
                kernel.calls.clear()
                kernel.reply = reply
                [row] = nl80211.read_station_links(dump=kernel.query)
                self.assertEqual([call[1] for call in kernel.calls], [3, 5, 32, 17])
                self.assertEqual(row.state, "unavailable")
                self.assertIsNone(row.cached_ap)

    def test_cache_age_units_and_chain_bounds_cannot_erase_station_counters(self):
        age = n(10, 0)
        power = n(7, -5500, "i")
        score = n(8, 0, "B")
        for extra in (
            power,
            n(10, 120001) + power,
            n(10, 5, "H") + power,
            age + age + power,
            age + power + power,
            age + n(7, 0, "i"),
            age + n(7, -12701, "i"),
            age + n(7, 1, "i"),
            age + n(7, -12, "b"),
            age + score + power,
            age + n(8, 101, "B"),
            age + n(8, 80),
            age + attr(19, n(4, -55, "b")),
            age + attr(19, n(0, -55, "b") * 2),
            age + attr(19, b"bad"),
        ):
            with self.subTest(extra=extra):
                kernel = Kernel()
                kernel.cache_after = [bss(extra=extra)]
                [row] = nl80211.read_station_links(dump=kernel.query)
                self.assertIsNone(row.cached_ap)
                self.assertEqual(row.tx_failed, 4)
        for raw in range(256):
            kernel = Kernel()
            kernel.cache_after = [bss(extra=age + attr(19, n(2, raw, "B")))]
            [row] = nl80211.read_station_links(dump=kernel.query)
            self.assertEqual(
                row.cached_ap.chains, ((2, raw if raw < 128 else raw - 256),)
            )

    def test_cached_ap_only_signal_round_trips_through_legacy_relay_projection(self):
        kernel = Kernel()
        kernel.reply = [station(fields=b"")]
        for extra, values in (
            (n(7, -12700, "i"), {"signal_mbm": -12700}),
            (n(7, -1, "i") + attr(19, b"bad"), {"signal_mbm": -1}),
            (n(8, 0, "B"), {"score": 0}),
            (n(8, 100, "B"), {"score": 100}),
            (
                n(8, 55, "B") + attr(19, n(1, -51, "b")),
                {"score": 55, "chains": [{"index": 1, "signal_dbm": -51}]},
            ),
            (attr(19, n(3, -100, "b")), {"chains": [{"index": 3, "signal_dbm": -100}]}),
        ):
            kernel.calls.clear()
            kernel.cache_after = [
                bss(extra=n(10, 120000) + extra + attr(6, b"private name"))
            ]
            [link] = nl80211.read_station_links(dump=kernel.query)
            expected = {"age_ms": 120000, **values}
            self.assertEqual(wifi_link._station_details(link), {"cached_ap": expected})
            row = {
                "state": link.state,
                "id": "radio-8",
                **wifi_link._station_details(link),
            }
            frame = _station_frame({"state": "checked", "links": [row]})
            self.assertEqual(
                frame["station"]["links"], [{"id": "radio-8", "state": "no_metrics"}]
            )
            self.assertEqual(frame["station_cached_ap"], {"radio-8": expected})
            feed = RemoteWifiFeed()
            feed.accept(
                {
                    "state": "no_interface",
                    "interfaces": [],
                    "measured_at": 100,
                    "source": "synthetic",
                    **frame,
                },
                100,
            )
            self.assertEqual(feed.summary(139)[0]["station"]["links"], [row])
            self.assertEqual(feed.summary(140)[0]["station"]["links"], [])

    def test_cached_channel_or_peer_change_during_query_hides_metrics(self):
        for newer in ([bss(mhz=5975)], [bss(OTHER_PEER)], [], [bss(wdev=None)]):
            with self.subTest(newer=newer):
                kernel = Kernel()
                kernel.cache_after = newer
                [link] = nl80211.read_station_links(dump=kernel.query)
                self.assertEqual(link.state, "unavailable")
                self.assertIsNone(link.signal_dbm)
                self.assertIsNone(link.association)

    def test_known_device_id_requires_the_same_scope_before_station_lookup(self):
        kernel = Kernel()
        kernel.cache = [bss(wdev=None)]
        [link] = nl80211.read_station_links(dump=kernel.query)
        self.assertEqual(link.state, "unavailable")
        self.assertFalse(any(call[1] == 17 for call in kernel.calls))

    def test_unassociated_or_ambiguous_cache_never_queries_a_peer(self):
        for cache, state in (
            ([bss(status=0)], "no_association"),
            ([bss(), bss(OTHER_PEER)], "ambiguous"),
            ([bss(mlo=True)], "ambiguous"),
        ):
            with self.subTest(state=state):
                kernel = Kernel()
                kernel.cache = cache
                [link] = nl80211.read_station_links(dump=kernel.query)
                self.assertEqual(link.state, state)
                self.assertIsNone(link.signal_dbm)
                self.assertFalse(any(call[1] == 17 for call in kernel.calls))

    def test_denied_malformed_and_wrong_peer_are_not_link_metrics(self):
        for reply in (
            PermissionError(errno.EPERM, "fixture denied"),
            [station(OTHER_PEER)],
            [station(index=13)],
            [station(), station()],
            [station() + n(3, INDEX)],
            [station() + attr(6, PEER)],
            [station() + attr(21, n(7, -55, "b"))],
        ):
            with self.subTest(reply=reply):
                kernel = Kernel()
                kernel.reply = reply
                [link] = nl80211.read_station_links(dump=kernel.query)
                self.assertEqual(link.state, "unavailable")
                self.assertIsNone(link.tx_retries)

    def test_sparse_chain_masks_preserve_kernel_indexes_and_signed_values(self):
        for mask in range(16):
            with self.subTest(mask=mask):
                kernel = Kernel()
                last = b"".join(
                    n(i, -60 - i, "b") for i in reversed(range(4)) if mask & 1 << i
                )
                avg = b"".join(
                    n(i, -70 - i, "b") for i in range(4) if not mask & 1 << i
                )
                kernel.reply = [station(fields=attr(25, last) + attr(0x8000 | 26, avg))]
                [link] = nl80211.read_station_links(dump=kernel.query)
                self.assertEqual(link.state, "reported")
                self.assertIsNone(link.signal_dbm)
                self.assertIsNone(link.signal_avg_dbm)
                self.assertEqual(
                    link.chains,
                    tuple(
                        (
                            i,
                            -60 - i if mask & 1 << i else None,
                            None if mask & 1 << i else -70 - i,
                        )
                        for i in range(4)
                    ),
                )
                self.assertEqual(
                    [cmd for _, cmd, _, _ in kernel.calls], [3, 5, 32, 17, 32]
                )

    def test_bad_chain_group_cannot_displace_other_readings(self):
        good = n(0, -62, "b")
        for bad in (
            n(4, 1, "B"),
            n(0, 1, "I"),
            good + good,
            good + b"x",
            good * 5,
            b"",
        ):
            with self.subTest(bad=bad):
                kernel = Kernel()
                kernel.reply = [
                    station(fields=n(7, -55, "b") + attr(25, bad) + attr(26, good))
                ]
                [link] = nl80211.read_station_links(dump=kernel.query)
                self.assertEqual(link.signal_dbm, -55)
                self.assertEqual(link.chains, ((0, None, -62),))
        kernel = Kernel()
        kernel.reply = [station(fields=attr(25, good) + attr(25, good))]
        self.assertEqual(
            nl80211.read_station_links(dump=kernel.query)[0].state, "unavailable"
        )

    def test_chain_only_reading_is_discarded_on_roam(self):
        kernel = Kernel()
        kernel.reply = [station(fields=attr(25, n(3, -80, "b")))]
        kernel.cache_after = [bss(OTHER_PEER)]
        [link] = nl80211.read_station_links(dump=kernel.query)
        self.assertEqual(link.state, "unavailable")
        self.assertFalse(link.chains)

    def test_driver_inactivity_and_frame_signals_are_independent(self):
        for key, name, value, fmt in (
            (1, "inactive_ms", 0, "I"),
            (1, "inactive_ms", 2**32 - 1, "I"),
            (30, "beacon_avg_dbm", -70, "b"),
            (34, "ack_dbm", -63, "b"),
            (35, "ack_avg_dbm", -66, "b"),
        ):
            with self.subTest(field=name, value=value):
                kernel = Kernel()
                kernel.reply = [station(fields=n(key, value, fmt))]
                [row] = nl80211.read_station_links(dump=kernel.query)
                self.assertEqual(row.state, "reported")
                self.assertEqual(getattr(row, name), value)
                self.assertIsNone(row.signal_dbm)
                self.assertIsNone(row.signal_avg_dbm)
                self.assertEqual(
                    [cmd for _, cmd, _, _ in kernel.calls], [3, 5, 32, 17, 32]
                )
                kernel.reply = [station(fields=n(key, 0, "H") + n(11, 7))]
                [row] = nl80211.read_station_links(dump=kernel.query)
                self.assertIsNone(getattr(row, name))
                self.assertEqual(row.tx_retries, 7)
                kernel.reply = [station(fields=n(key, value, fmt) * 2)]
                self.assertEqual(
                    nl80211.read_station_links(dump=kernel.query)[0].state,
                    "unavailable",
                )

    def test_station_signal_bytes_match_signed_driver_values(self):
        for byte in range(256):
            kernel = Kernel()
            kernel.reply = [
                station(fields=b"".join(n(key, byte, "B") for key in (30, 34, 35)))
            ]
            [row] = nl80211.read_station_links(dump=kernel.query)
            signed = byte if byte < 128 else byte - 256
            self.assertEqual(
                (row.beacon_avg_dbm, row.ack_dbm, row.ack_avg_dbm), (signed,) * 3
            )

    def test_traffic_counters_prefer_confirmed_wide_values_without_extra_requests(self):
        for fields, expected in (
            (n(2, 0), (None, 0)),
            (n(23, 0, "Q"), (0, None)),
            (n(23, 2**40 + 7, "Q") + n(2, 7), (2**40 + 7, None)),
            (n(2, 0xFFFFFFFF) + n(23, 2**53 - 1, "Q"), (2**53 - 1, None)),
            (n(23, 2**53, "Q") + n(2, 0), (None, None)),
            (n(23, 1) + n(2, 1), (None, None)),
            (n(2, 1) * 2, (None, None)),
            (n(2, 2) + n(23, 1, "Q"), (None, None)),
            (n(2, 1) + n(23, 1, "Q") * 2, (None, None)),
            (n(2, 1) * 2 + n(23, 1, "Q"), (None, None)),
        ):
            with self.subTest(fields=fields):
                kernel = Kernel()
                kernel.reply = [
                    station(
                        fields=fields
                        + n(3, 5)
                        + n(24, 5, "Q")
                        + n(9, 0)
                        + n(10, 0xFFFFFFFF)
                    )
                ]
                [link] = nl80211.read_station_links(dump=kernel.query)
                self.assertEqual((link.rx_bytes, link.rx_bytes32), expected)
                self.assertEqual((link.tx_bytes, link.tx_bytes32), (5, None))
                self.assertEqual((link.rx_packets, link.tx_packets), (0, 0xFFFFFFFF))
                self.assertEqual(len(kernel.calls), 5)

    def test_airtime_weight_is_a_setting_not_an_airtime_counter(self):
        for fields, expected in (
            (b"", None),
            (n(40, 1, "H"), 1),
            (n(40, 256, "H"), 256),
            (n(40, 65535, "H"), 65535),
            (n(40, 0, "H"), None),
            (n(40, 2, "B"), None),
            (n(40, 256), None),
            (n(40, 256, "H") * 3, None),
            (n(40, 256, "H") + n(40, 1, "H"), None),
            (attr(15, n(40, 256, "H")), None),
            (n(41, 256), None),
        ):
            for extra in (b"", n(7, -57, "b") + n(39, 0, "Q")):
                with self.subTest(fields=fields, extra=extra):
                    kernel = Kernel()
                    kernel.reply = [station(fields=fields + extra)]
                    [link] = nl80211.read_station_links(dump=kernel.query)
                    self.assertEqual(
                        [cmd for _, cmd, _, _ in kernel.calls], [3, 5, 32, 17, 32]
                    )
                    self.assertEqual(link.airtime_weight, expected)
                    self.assertEqual(link.signal_dbm, -57 if extra else None)
                    self.assertEqual(link.tx_duration_us, 0 if extra else None)
                    self.assertIsNone(link.association)
                    self.assertEqual(
                        link.state, "reported" if extra or expected else "no_metrics"
                    )
                    self.assertEqual(
                        wifi_link._station_details(link),
                        {"airtime_weight": expected} if expected else {},
                    )

    def test_each_bss_flag_subset_preserves_schedule_and_never_guesses_off(self):
        names = ("cts_protection", "short_preamble", "short_slot_time")
        for mask in range(8):
            flags = [name for i, name in enumerate(names) if mask & (1 << i)]
            fields = b"".join(attr(i + 1, b"") for i in (2, 1, 0) if names[i] in flags)
            for schedule in (b"", n(4, 3, "B") + n(5, 100, "H")):
                with self.subTest(mask=mask, schedule=schedule):
                    kernel = Kernel()
                    kernel.reply = [
                        station(fields=attr(0x8000 | 15, fields + schedule))
                    ]
                    [link] = nl80211.read_station_links(dump=kernel.query)
                    self.assertEqual(len(kernel.calls), 5)
                    self.assertEqual(
                        link.state, "reported" if fields or schedule else "no_metrics"
                    )
                    self.assertEqual(link.bss_flags, tuple(flags))
                    expected = (
                        {"dtim_period": 3, "beacon_interval_tu": 100}
                        if schedule
                        else {}
                    )
                    if flags:
                        expected["bss_flags"] = flags
                    self.assertEqual(wifi_link._station_details(link), expected)

    def test_ambiguous_bss_flags_never_hide_other_station_data(self):
        cts, preamble, slot = (attr(i, b"") for i in (1, 2, 3))
        period = n(4, 3, "B")
        for fields, flags, dtim in (
            (attr(15, cts * 3 + slot + period), ("short_slot_time",), 3),
            (attr(15, n(1, 1, "B") + cts + preamble), ("short_preamble",), None),
            (attr(15, cts + attr(2, b"x") + period), ("cts_protection",), 3),
            (attr(15, preamble + period * 2), ("short_preamble",), None),
            (attr(15, cts + period + b"x"), (), None),
            (attr(15, cts) + attr(15, preamble + period), (), None),
            (attr(15, slot), ("short_slot_time",), None),
        ):
            with self.subTest(fields=fields):
                kernel = Kernel()
                kernel.reply = [station(fields=fields + n(7, -65, "b"))]
                [link] = nl80211.read_station_links(dump=kernel.query)
                self.assertEqual(link.bss_flags, flags)
                self.assertEqual(link.dtim_period, dtim)
                self.assertEqual(link.signal_dbm, -65)

    def test_beacon_settings_are_optional_and_independent_of_other_metrics(self):
        period = n(4, 3, "B")
        interval = n(5, 100, "H")
        for fields, expected in (
            (attr(0x8000 | 15, attr(99, b"") + period + interval), (100, 3)),
            (attr(15, n(5, 65535, "H") + n(4, 255, "B")), (65535, 255)),
            (attr(15, n(5, 1, "H")), (1, None)),
            (attr(15, n(4, 1, "B")), (None, 1)),
            (attr(15, n(4, 0, "B") + interval), (100, None)),
            (attr(15, n(5, 0, "H") + period), (None, 3)),
            (attr(15, n(4, 3, "H") + interval), (100, None)),
            (attr(15, n(5, 100) + period), (None, 3)),
            (attr(15, interval + period * 3), (100, None)),
            (attr(15, interval * 2 + period), (None, 3)),
            (attr(15, period) + attr(15, interval), (None, None)),
            (attr(15, period + interval) * 3, (None, None)),
            (attr(15, interval + b"x"), (None, None)),
            (attr(15, attr(99, b"")), (None, None)),
        ):
            for extra in (b"", n(7, -65, "b") + n(16, 0)):
                with self.subTest(fields=fields, extra=extra):
                    kernel = Kernel()
                    kernel.reply = [station(fields=fields + extra)]
                    [link] = nl80211.read_station_links(dump=kernel.query)
                    self.assertEqual(
                        [cmd for _, cmd, _, _ in kernel.calls], [3, 5, 32, 17, 32]
                    )
                    self.assertEqual(
                        (link.beacon_interval_tu, link.dtim_period), expected
                    )
                    self.assertIsNone(link.association)
                    self.assertEqual(link.signal_dbm, -65 if extra else None)
                    self.assertEqual(
                        link.state,
                        "reported" if extra or any(expected) else "no_metrics",
                    )
                    wanted = dict(
                        zip(
                            ("beacon_interval_tu", "dtim_period"), expected, strict=True
                        )
                    )
                    details = {k: v for k, v in wanted.items() if v is not None}
                    if extra:
                        details["connected_s"] = 0
                    self.assertEqual(wifi_link._station_details(link), details)

    def test_connection_duration_is_independent_of_identity_and_activity(self):
        for fields, expected in (
            (n(16, 0), 0),
            (n(16, 3661), 3661),
            (n(16, 0xFFFFFFFF), 0xFFFFFFFF),
            (n(16, 7, "Q"), None),
            (n(16, 2, "H"), None),
            (n(16, 0) + n(16, 1), None),
            (b"", None),
        ):
            for other in (b"", n(1, 200) + n(7, -56, "b") + n(11, 12)):
                with self.subTest(fields=fields, other=other):
                    kernel = Kernel()
                    kernel.reply = [station(fields=fields + other)]
                    [link] = nl80211.read_station_links(dump=kernel.query)
                    self.assertEqual(len(kernel.calls), 5)
                    self.assertEqual(link.connected_s, expected)
                    self.assertEqual(link.inactive_ms, 200 if other else None)
                    self.assertEqual(link.signal_dbm, -56 if other else None)
                    self.assertIsNone(link.association)
                    self.assertEqual(
                        link.state,
                        "reported" if other or expected is not None else "no_metrics",
                    )
                    self.assertEqual(
                        wifi_link._station_details(link).get("connected_s"), expected
                    )
                    if other:
                        self.assertEqual(
                            wifi_link._deltas(link, link, 20)[2], "unknown_identity"
                        )

    def test_station_estimate_is_positive_and_independent_of_link_rate(self):
        for fields, expected in (
            (n(27, 1), 1),
            (n(27, 0xFFFFFFFF), 0xFFFFFFFF),
            (n(27, 0), None),
            (n(27, 7, "Q"), None),
            (n(27, 1) * 2, None),
        ):
            with self.subTest(fields=fields):
                kernel = Kernel()
                kernel.reply = [station(fields=fields)]
                [link] = nl80211.read_station_links(dump=kernel.query)
                self.assertEqual(link.state, "reported" if expected else "no_metrics")
                self.assertEqual(link.expected_kbps, expected)
                self.assertIsNone(link.tx_rate)
                self.assertIsNone(link.signal_dbm)

    def test_optional_station_airtime_is_directional_and_requires_no_more_queries(self):
        for fields, expected in (
            (n(32, 0, "Q"), (0, None)),
            (n(39, 2**53 - 1, "Q"), (None, 2**53 - 1)),
            (n(32, 2**40, "Q") + attr(33) + n(39, 7, "Q"), (2**40, 7)),
            (n(32, 10, "Q") * 2 + n(39, 5, "Q"), (None, 5)),
            (n(32, 0) + n(39, 2**53, "Q") + n(11, 3), (None, None)),
        ):
            with self.subTest(fields=fields):
                kernel = Kernel()
                kernel.reply = [station(fields=fields)]
                [link] = nl80211.read_station_links(dump=kernel.query)
                self.assertEqual(link.state, "reported")
                self.assertEqual((link.rx_duration_us, link.tx_duration_us), expected)
                self.assertEqual(len(kernel.calls), 5)
                if expected == (None, None):
                    self.assertEqual(link.tx_retries, 3)

    def test_receive_counts_are_independent_optional_station_attributes(self):
        for fields, expected in (
            (n(36, 0), (0, None, None)),
            (n(37, 0xFFFFFFFF), (None, 0xFFFFFFFF, None)),
            (n(28, 2**40, "Q"), (None, None, 2**40)),
            (n(28, 1, "Q") + n(36, 32) + n(37, 2), (32, 2, 1)),
            (n(28, 1) + n(36, 32) + n(37, 2) * 3, (32, None, None)),
            (n(28, 2**53, "Q") + n(36, 1, "Q") + n(37, 0), (None, 0, None)),
        ):
            with self.subTest(fields=fields):
                kernel = Kernel()
                kernel.reply = [station(fields=fields)]
                [link] = nl80211.read_station_links(dump=kernel.query)
                self.assertEqual(link.state, "reported")
                self.assertEqual(
                    (link.rx_mpdus, link.fcs_errors, link.rx_dropped_misc), expected
                )
                self.assertEqual(len(kernel.calls), 5)
        kernel = Kernel()
        kernel.reply = [station(fields=n(37, 2) + n(36, 22) + n(28, 0, "Q"))]
        kernel.cache_after = [bss(OTHER_PEER)]
        [link] = nl80211.read_station_links(dump=kernel.query)
        self.assertEqual(link.state, "unavailable")
        self.assertIsNone(link.fcs_errors)

    def test_beacon_events_and_received_announcements_are_independent(self):
        for fields, expected in (
            (n(18, 0), (0, None)),
            (n(29, 2**40, "Q"), (None, 2**40)),
            (n(18, 2**32 - 1) + n(29, 0, "Q"), (2**32 - 1, 0)),
            (n(18, 1, "Q") + n(29, 4, "Q"), (None, 4)),
            (n(18, 4) + n(29, 4), (4, None)),
            (n(18, 1) * 2 + n(29, 2**53, "Q"), (None, None)),
        ):
            with self.subTest(fields=fields):
                kernel = Kernel()
                kernel.reply = [station(fields=fields)]
                [link] = nl80211.read_station_links(dump=kernel.query)
                self.assertEqual((link.beacon_loss_count, link.rx_beacon), expected)
                self.assertEqual(len(kernel.calls), 5)
                self.assertEqual(
                    link.state,
                    "reported"
                    if any(v is not None for v in expected)
                    else "no_metrics",
                )

    def test_rates_support_old_and_wide_encodings_and_independent_directions(self):
        for fields, expected in (
            (n(1, 540, "H"), 540),
            (n(1, 65535, "H") + n(5, 65535), 65535),
            (n(5, 65536), 65536),
            (n(5, 0xFFFFFFFF) + attr(99, b"future"), 0xFFFFFFFF),
            (n(1, 0, "H"), None),
            (n(5, 0), None),
            (n(1, 540, "H") + n(5, 541), None),
            (n(5, 540, "H") + n(1, 540, "H"), None),
            (n(1, 540), None),
            (n(5, 540) * 2, None),
            (n(13, 9, "B") + n(5, 0), None),
            (n(5, 540) + b"x", None),
            (n(5, 540) + attr(99, bytes(512)), None),
        ):
            with self.subTest(fields=fields):
                kernel = Kernel()
                kernel.reply = [
                    station(
                        fields=attr(8, fields)
                        + attr(14 | 0x8000, n(5, 8667))
                        + n(11, 0)
                    )
                ]
                [link] = nl80211.read_station_links(dump=kernel.query)
                self.assertEqual(
                    link.tx_rate, nl80211.StationRate(expected) if expected else None
                )
                self.assertEqual(link.rx_rate, nl80211.StationRate(8667))
                self.assertEqual(link.tx_retries, 0)
                self.assertEqual(len(kernel.calls), 5)
        kernel = Kernel()
        kernel.reply = [station(fields=attr(8, n(5, 1)) * 2 + attr(14, n(5, 2)))]
        [link] = nl80211.read_station_links(dump=kernel.query)
        self.assertEqual(link.state, "reported")
        self.assertIsNone(link.tx_rate)
        self.assertEqual(link.rx_rate, nl80211.StationRate(2))
        kernel.calls.clear()
        kernel.cache_after = [bss(OTHER_PEER)]
        [link] = nl80211.read_station_links(dump=kernel.query)
        self.assertIsNone(link.rx_rate)

    def test_coding_without_a_bitrate_is_not_zero_or_a_calculated_speed(self):
        kernel = Kernel()
        kernel.reply = [
            station(fields=attr(8, n(13, 9, "B")) + attr(14, n(2, 32, "B") + attr(3)))
        ]
        [link] = nl80211.read_station_links(dump=kernel.query)
        self.assertEqual(link.state, "reported")
        self.assertEqual(link.tx_rate, nl80211.StationRate(None, None, "he", 9))
        self.assertEqual(link.rx_rate, nl80211.StationRate(None, 40, "ht", 32))
        self.assertEqual(len(kernel.calls), 5)
        for index in (33, 76):
            self.assertEqual(
                nl80211._station_rate(n(2, index, "B")),
                nl80211.StationRate(None, None, "ht", index),
            )
        for fields in (
            n(2, 32, "B"),
            n(2, 77, "B"),
            attr(3),
            n(7, 1, "B"),
            n(2, 1, "B") * 2,
            n(2, 1, "B") + n(13, 0, "B"),
            n(1, 0, "H") + n(2, 1, "B"),
            n(5, 2, "H") + n(2, 1, "B"),
            n(5, 2) + n(1, 3, "H") + n(2, 1, "B"),
        ):
            self.assertIsNone(nl80211._station_rate(fields))
        self.assertEqual(
            nl80211._station_rate(n(5, 5) + n(2, 32, "B") + attr(3)),
            nl80211.StationRate(5, 40),
        )

    def test_station_guards_and_tones_follow_the_reported_format(self):
        he = [(26,), (52,), (106,), (242,), (484,), (996,), (996, 996)]
        eht = [
            (26,),
            (52,),
            (52, 26),
            (106,),
            (106, 26),
            (242,),
            (484,),
            (484, 242),
            (996,),
            (996, 484),
            (996, 484, 242),
            (996, 996),
            (996, 996, 484),
            (996, 996, 996),
            (996, 996, 996, 484),
            (996, 996, 996, 996),
        ]
        for key, gi, ru, groups in (
            (13, 15, 17, he),
            (19, 21, 22, eht),
            (30, 21, 22, eht),
        ):
            for idx, tones in enumerate(groups):
                for code, guard in enumerate((800, 1600, 3200)):
                    fields = n(key, 0, "B") + n(gi, code, "B") + n(ru, idx, "B")
                    with self.subTest(key=key, ru=idx, gi=code):
                        rate = nl80211._station_rate(fields)
                        self.assertIsNone(rate.rate_100kbps)
                        self.assertIsNone(rate.width_mhz)
                        self.assertEqual(
                            rate.modulation,
                            nl80211.StationModulation(guard, None, tones),
                        )
            self.assertIsNone(
                nl80211._station_rate(
                    n(key, 1, "B") + n(ru, len(groups), "B")
                ).modulation
            )
        for key in (2, 6, 23):
            fields = n(key, 1, "B")
            self.assertEqual(
                nl80211._station_rate(fields + attr(4)).modulation,
                nl80211.StationModulation(short_gi=True),
            )
            for bad in (
                b"",
                n(4, 1, "B"),
                attr(4) * 2,
                attr(4) + n(15, 0, "B"),
                n(17, 0, "B"),
            ):
                self.assertIsNone(nl80211._station_rate(fields + bad).modulation)

    def test_invalid_modulation_never_invents_width_or_loses_a_valid_rate(self):
        base = n(5, 100) + n(13, 1, "B")
        gi = n(15, 0, "B")
        ru = n(17, 0, "B")
        for invalid in (
            n(15, 3, "B"),
            n(15, 1),
            gi * 2,
            gi + attr(4),
            n(21, 1, "B"),
            gi + n(21, 1, "B"),
        ):
            self.assertEqual(
                nl80211._station_rate(base + invalid + ru),
                nl80211.StationRate(
                    100, None, "he", 1, None, nl80211.StationModulation(ru_tones=(26,))
                ),
            )
        for invalid in (
            n(17, 7, "B"),
            n(17, 1),
            ru * 2,
            ru + attr(3),
            ru + attr(9),
            n(22, 0, "B"),
            ru + n(22, 0, "B"),
        ):
            self.assertEqual(
                nl80211._station_rate(base + gi + invalid),
                nl80211.StationRate(
                    100, None, "he", 1, None, nl80211.StationModulation(800)
                ),
            )
        for key in (19, 30):
            for idx in range(16):
                rate = nl80211._station_rate(n(key, 14, "B") + n(22, idx, "B"))
                self.assertEqual(rate.modulation is not None, idx in (8, 11, 15))
        self.assertIsNone(nl80211._station_rate(gi + ru))
        kernel = Kernel()
        kernel.reply = [
            station(fields=attr(8, base + gi + ru) + attr(14, n(6, 1, "B") + attr(4)))
        ]
        [link] = nl80211.read_station_links(dump=kernel.query)
        self.assertTrue(link.rx_rate.modulation.short_gi)
        self.assertEqual(link.tx_rate.modulation.ru_tones, (26,))
        self.assertEqual(len(kernel.calls), 5)

    def test_rate_width_and_coding_need_explicit_unambiguous_driver_fields(self):
        value = n(5, 1201)
        for key, width in (
            (3, 40),
            (8, 80),
            (10, 160),
            (11, 10),
            (12, 5),
            (18, 320),
            (25, 1),
            (26, 2),
            (27, 4),
            (28, 8),
            (29, 16),
        ):
            self.assertEqual(nl80211._station_rate(value + attr(key)).width_mhz, width)
        for fields in (
            b"",
            attr(9),
            attr(8) + attr(3),
            n(8, 1, "B"),
            attr(8) + n(17, 0, "B"),
            attr(18) + n(22, 1, "B"),
        ):
            self.assertEqual(
                nl80211._station_rate(value + fields), nl80211.StationRate(1201)
            )
        for mode, key, index, stream_key, count in (
            ("ht", 2, 0, None, None),
            ("vht", 6, 11, 7, 2),
            ("he", 13, 13, 14, 8),
            ("eht", 19, 15, 20, 1),
            ("s1g", 23, 10, 24, 4),
            ("uhr", 30, 23, 20, 1),
        ):
            fields = n(key, index, "B") + (
                n(stream_key, count, "B") if stream_key else b""
            )
            self.assertEqual(
                nl80211._station_rate(value + fields),
                nl80211.StationRate(1201, None, mode, index, count),
            )
        for extra in (
            n(13, 14, "B"),
            n(30, 16, "B"),
            n(2, 2, "B") + n(6, 8, "B"),
            n(13, 3, "B") + n(7, 1, "B"),
            n(19, 0, "B") + n(20, 9, "B"),
            n(23, 1, "B") + n(24, 5, "B"),
            n(6, 8, "B") + n(7, 2),
        ):
            self.assertEqual(
                nl80211._station_rate(value + extra), nl80211.StationRate(1201)
            )

    def test_missing_metrics_are_not_zero(self):
        kernel = Kernel()
        kernel.reply = [station(fields=n(42, 123_456, "Q"))]
        [link] = nl80211.read_station_links(dump=kernel.query)
        self.assertEqual(link.state, "no_metrics")
        self.assertIsNone(link.tx_retries)
        self.assertIsNone(link.signal_dbm)

    def test_station_request_is_unicast_not_dump_and_uses_only_index_and_peer(self):
        def frame(payload, flags=0):
            return (
                struct.pack("=IHHII", 16 + len(payload), FAMILY, flags, 1, 0) + payload
            )

        fake = MagicMock()
        fake.__enter__.return_value = fake
        fake.getsockname.return_value = (321, 0)
        fake.recvmsg.return_value = (frame(station()), [], 0, (0, 0))
        with (
            patch.object(nl80211.socket, "AF_NETLINK", 16, create=True),
            patch.object(nl80211.socket, "MSG_TRUNC", 0x20, create=True),
            patch.object(nl80211.socket, "socket", return_value=fake),
        ):
            got = nl80211._kernel_dump(
                FAMILY, 17, INDEX, time.monotonic() + 1, peer=PEER
            )
            self.assertEqual(got, [station()])
            [(request, destination)] = [
                call.args for call in fake.sendto.call_args_list
            ]
            self.assertEqual(destination, (0, 0))
            self.assertEqual(
                struct.unpack_from("=IHHII", request), (len(request), FAMILY, 1, 1, 321)
            )
            self.assertEqual(request[16:], message(17, n(3, INDEX), attr(6, PEER)))
            fake.recvmsg.return_value = (frame(station(), flags=2), [], 0, (0, 0))
            with self.assertRaises(OSError):
                nl80211._kernel_dump(FAMILY, 17, INDEX, time.monotonic() + 1, peer=PEER)

    def test_address_never_expands_the_allowlist(self):
        for cmd, peer in (
            (17, None),
            (17, bytes(6)),
            (17, bytes([255]) * 6),
            (18, PEER),
            (32, PEER),
        ):
            with self.subTest(cmd=cmd, peer=peer), self.assertRaises(ValueError):
                nl80211._kernel_dump(
                    FAMILY, cmd, INDEX, time.monotonic() + 1, peer=peer
                )
