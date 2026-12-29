"""Cancel real executor work while synthetic kernel replies are in flight."""

import asyncio
import threading
import unittest
from concurrent.futures import CancelledError, ThreadPoolExecutor
from functools import partial
from types import SimpleNamespace
from unittest.mock import MagicMock, call, patch

from test_nl80211 import genl, packet
from test_wifi_phy import PhyFixture
from wifi_station_fixture import Kernel

from custom_components.spectrum_observatory import (
    nl80211,
    observations,
    wifi_hardware,
    wifi_interface_flags,
    wifi_link,
)


class HeldReply:
    """Let the test cancel the waiter before the worker gets its reply."""

    def __init__(self):
        self.loop = asyncio.get_running_loop()
        self.waiting = asyncio.Event()
        self.resume = threading.Event()
        self.finished = self.loop.create_future()

    def hold(self):
        self.loop.call_soon_threadsafe(self.waiting.set)
        if not self.resume.wait(5):
            raise AssertionError("Worker was never released")

    def observe(self, read):
        def worker(*args, **kwargs):
            try:
                result = read(*args, **kwargs)
            except CancelledError:
                self.loop.call_soon_threadsafe(self.finished.set_result, None)
                raise
            except Exception as error:
                self.loop.call_soon_threadsafe(self.finished.set_exception, error)
                raise
            self.loop.call_soon_threadsafe(self.finished.set_result, None)
            return result

        return worker

    async def cancel(self, operation):
        task = asyncio.create_task(operation)
        try:
            await asyncio.wait_for(self.waiting.wait(), 3)
            task.cancel()
            try:
                await asyncio.wait_for(task, 2)
            except asyncio.CancelledError:
                pass
            else:
                raise AssertionError("Read swallowed cancellation")
        finally:
            self.resume.set()
        await asyncio.wait_for(self.finished, 3)


def cache():
    return observations.read_wifi_cache(observations.run_iw)


@patch.object(observations.sys, "platform", "linux")
@patch.object(nl80211, "native_available", lambda: True)
class WorkerCancellationTests(unittest.IsolatedAsyncioTestCase):
    async def test_cancel_before_first_request_and_reuse_the_same_thread(self):
        # This isolated loop owns the executor and closes it on teardown.
        asyncio.get_running_loop().set_default_executor(
            ThreadPoolExecutor(max_workers=1)
        )
        held = HeldReply()
        threads = []
        kernel = Kernel()
        read = nl80211.read_station_snapshot

        def worker(**kwargs):
            threads.append(threading.get_ident())
            if len(threads) == 1:
                held.hold()
            return read(dump=kernel.query, **kwargs)

        with patch.object(nl80211, "read_station_snapshot", held.observe(worker)):
            await held.cancel(wifi_link.WifiLinks().async_refresh())
        self.assertFalse(kernel.calls)
        with patch.object(nl80211, "read_station_snapshot", worker):
            report = await wifi_link.WifiLinks().async_refresh()
        self.assertEqual(threads, [threads[0], threads[0]])
        self.assertEqual(report["links"][0]["state"], "reported")

    async def test_cancel_stops_followup_kernel_requests(self):
        for name, operation, pause_at, expected in (
            ("read_snapshot", cache, 32, [3, 5, 32]),
            (
                "read_station_snapshot",
                wifi_link.WifiLinks().async_refresh,
                32,
                [3, 5, 32],
            ),
            (
                "read_station_snapshot",
                wifi_link.WifiLinks().async_refresh,
                17,
                [3, 5, 32, 17],
            ),
            ("read_phy_inventory", wifi_hardware.WifiHardware().async_refresh, 3, [3]),
        ):
            with self.subTest(name=name, pause_at=pause_at):
                await self.check_requests(name, operation, pause_at, expected)

    async def check_requests(self, name, operation, pause_at, expected):
        kernel = Kernel()
        kernel.interfaces = kernel.interfaces[:1]
        held = HeldReply()
        calls = []

        def dump(family, command, *args, **kwargs):
            calls.append(command)
            if command in (nl80211.GET_SURVEY, nl80211.GET_WIPHY):
                return []
            reply = kernel.query(family, command, *args, **kwargs)
            if command == pause_at:
                held.hold()
            return reply

        worker = partial(getattr(nl80211, name), dump=dump)
        with (
            patch.object(nl80211, name, held.observe(worker)),
            patch.object(wifi_interface_flags, "read_flags") as flags,
        ):
            await held.cancel(operation())
        self.assertEqual(calls, expected)
        flags.assert_not_called()

    async def test_cancelling_cache_leaves_concurrent_link_read_running(self):
        kernel = Kernel()
        held = HeldReply()

        def dump(*args, **kwargs):
            reply = kernel.query(*args, **kwargs)
            if args[1] == nl80211.GET_STATION:
                held.hold()
            return reply

        reader = partial(nl80211.read_station_snapshot, dump=dump)
        with patch.object(nl80211, "read_station_snapshot", held.observe(reader)):
            task = asyncio.create_task(wifi_link.WifiLinks().async_refresh())
            try:
                await asyncio.wait_for(held.waiting.wait(), 3)
                await self.check_requests("read_snapshot", cache, 32, [3, 5, 32])
            finally:
                held.resume.set()
                report = await asyncio.wait_for(task, 3)
                await held.finished
        self.assertEqual([cmd for _, cmd, *_ in kernel.calls], [3, 5, 32, 17, 32])
        self.assertEqual(report["links"][0]["state"], "reported")

    async def test_cancelled_inventory_skips_decoding_the_final_reply(self):
        held = HeldReply()
        kernel = PhyFixture([])

        def dump(*args):
            reply = kernel.dump(*args)
            if args[1] == nl80211.GET_WIPHY:
                held.hold()
            return reply

        worker = partial(nl80211.read_phy_inventory, dump=dump)
        with (
            patch.object(nl80211, "read_phy_inventory", held.observe(worker)),
            patch.object(
                nl80211, "_phy_inventory", wraps=nl80211._phy_inventory
            ) as decode,
        ):
            await held.cancel(wifi_hardware.WifiHardware().async_refresh())
        decode.assert_not_called()

    async def test_cancel_during_multipart_reply_closes_socket_without_receiving_again(
        self,
    ):
        held = HeldReply()
        sock = MagicMock()
        sock.__enter__.return_value = sock
        sock.getsockname.return_value = (1234, 0)

        def receive(size):
            if sock.recvmsg.call_count == 1:
                held.hold()
                return packet(16, genl(1), flags=2, seq=1), [], 0, (0, 0)
            return packet(3, seq=1), [], 0, (0, 0)

        sock.recvmsg.side_effect = receive
        api = SimpleNamespace(
            AF_NETLINK=16, SOCK_RAW=3, MSG_TRUNC=32, socket=lambda *args: sock
        )
        with (
            patch.object(nl80211, "socket", api),
            patch.object(nl80211, "read_snapshot", held.observe(nl80211.read_snapshot)),
            patch.object(nl80211, "_dump_packet", wraps=nl80211._dump_packet) as decode,
        ):
            await held.cancel(cache())
        sock.__exit__.assert_called_once()
        sock.recvmsg.assert_called_once()
        decode.assert_not_called()

    async def test_cancelled_flags_read_closes_both_descriptors(self):
        for stage in ("open", "read"):
            with self.subTest(stage=stage):
                await self.check_flags(stage)

    async def check_flags(self, stage):
        held = HeldReply()
        system = MagicMock()
        visited = []

        def entries():
            for path in ("first", "second"):
                visited.append(path)
                yield SimpleNamespace(path=path)

        system.scandir.return_value.__enter__.return_value = entries()

        def open_file(path, *args, **kwargs):
            if path == "flags":
                if stage == "open":
                    held.hold()
                return 12
            return 11

        def read(fd, length):
            held.hold()
            return b"0x1\n"

        system.open.side_effect = open_file
        system.read.side_effect = read
        with (
            patch.object(
                nl80211, "read_phy_inventory", return_value=nl80211.PhyInventory()
            ),
            patch.object(wifi_interface_flags, "os", system),
            patch.object(
                wifi_interface_flags,
                "read_flags",
                held.observe(wifi_interface_flags.read_flags),
            ),
        ):
            await held.cancel(wifi_hardware.WifiHardware().async_refresh())
        self.assertEqual(system.close.call_args_list, [call(12), call(11)])
        system.scandir.return_value.__exit__.assert_called_once()
        self.assertEqual(visited, ["first"])
        self.assertEqual(system.read.call_count, int(stage == "read"))
