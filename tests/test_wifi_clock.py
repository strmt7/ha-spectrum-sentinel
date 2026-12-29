"""Deterministic Wi-Fi scheduling and continuity checks, without host suspend."""

import asyncio
import unittest
from threading import get_ident
from types import SimpleNamespace
from unittest.mock import patch

from collectors import wifi_cache
from custom_components.spectrum_observatory import (
    nl80211,
    observation_clock,
    observations,
    wifi_link,
)
from custom_components.spectrum_observatory.nl80211 import StationLink
from custom_components.spectrum_observatory.remote_wifi import RemoteWifiFeed

LINK = StationLink(1, "reported", 2412000, -68, None, 12, 0, b"test")
CACHE = {"state": "no_interface", "interfaces": []}


class ClockTests(unittest.TestCase):
    def test_suspend_marker_ignores_jitter_and_never_reuses_an_epoch(self):
        epoch = observation_clock.SuspendEpoch()
        with patch.object(
            observation_clock,
            "_suspend_offset",
            side_effect=[0, 0.001, 0.09, 0.15, 61, None, None, 61, 61],
        ):
            self.assertEqual([epoch() for _ in range(9)], [1, 1, 1, 2, 3, 4, 4, 5, 5])

    def test_clock_sampling_checks_bracket_and_platform_availability(self):
        with patch.object(observation_clock, "time", SimpleNamespace()):
            self.assertIsNone(observation_clock._suspend_offset())
        with patch.object(observation_clock, "time") as clock:
            clock.monotonic.side_effect = [1, 1.02, 2, 2.2, 3]
            clock.clock_gettime.side_effect = [51.01, 52, PermissionError()]
            self.assertAlmostEqual(observation_clock._suspend_offset(), 50)
            self.assertIsNone(observation_clock._suspend_offset())
            self.assertIsNone(observation_clock._suspend_offset())

    def test_only_contributing_relays_schedule_wifi_count_updates(self):
        feed = RemoteWifiFeed()

        def report(source, at, count):
            feed.accept(
                {
                    "source": source,
                    "measured_at": at,
                    "state": "fresh",
                    "interfaces": [
                        {
                            "name": "radio-1",
                            "state": "fresh",
                            "channels": [
                                {
                                    "frequency_mhz": 5180,
                                    "count": count,
                                    "median_dbm": -70,
                                    "strongest_dbm": -65,
                                }
                            ],
                        }
                    ],
                },
                100,
                steady_now=10,
            )

        with patch.object(observation_clock, "suspend_epoch", return_value=7):
            feed.accept(
                {**CACHE, "source": "empty", "measured_at": 56}, 100, steady_now=10
            )
            self.assertEqual(feed.count_update(10, 7), (None, None))
            report("first", 60, 2)
            report("second", 70, 5)
            self.assertEqual(feed.count_update(10, 7), (7, 15))
            report("first", 80, 2)
            self.assertEqual(feed.count_update(15, 7), (7, 25))
            self.assertEqual(feed.count_update(25, 7), (2, 35))
            self.assertEqual(feed.count_update(26, 8), (None, None))
            self.assertEqual(feed.count_update(35, 7), (None, None))

    def test_resume_expires_every_relay_without_erasing_replay_cutoff(self):
        feed = RemoteWifiFeed()
        frame = {
            **CACHE,
            "source": "wifi",
            "measured_at": 100,
            "station": {"state": "no_interface", "links": []},
        }
        with patch.object(observation_clock, "suspend_epoch", return_value=0) as epoch:
            feed.accept(frame, 100, steady_now=10)
            self.assertIn("station", feed.summary(11)[0])
            epoch.return_value = 1
            self.assertEqual(feed.summary(12)[0]["state"], "stale")
            self.assertNotIn("station", feed.summary(12)[0])
            with self.assertRaises(ValueError):
                feed.accept(frame, 101, steady_now=12)
            feed.accept({**frame, "measured_at": 101}, 101, steady_now=12)
            self.assertEqual(feed.summary(12)[0]["state"], "no_interface")


@patch.object(wifi_link.sys, "platform", "linux")
class SchedulingTests(unittest.IsolatedAsyncioTestCase):
    async def test_fresh_baseline_after_late_or_interrupted_read(
        self,
    ):
        previous = {}

        def read(*, deadline, offset):
            self.assertEqual(offset, 0)
            self.assertEqual(deadline, now + 40)
            if now == 100:
                clock.return_value = now + 40
            elif now == 150:
                epoch.return_value += 1
            return nl80211.CacheSnapshot(
                [
                    nl80211.InterfaceSnapshot(
                        4,
                        (),
                        nl80211.SurveyCounters(2412, -90, now * 100, now * 25),
                        7,
                        radio_counters={"rx": now * 5},
                    )
                ],
                1,
            )

        with (
            patch.object(nl80211, "native_available", return_value=True),
            patch.object(nl80211, "read_snapshot", side_effect=read) as driver,
            patch.object(observations, "monotonic") as clock,
            patch.object(observation_clock, "suspend_epoch", return_value=1) as epoch,
        ):
            for now in (99, 100, 141, 142, 150, 151, 152):
                clock.return_value = now
                result = await observations.read_wifi_cache(
                    observations.run_iw, previous
                )
                if now in (100, 150):
                    self.assertFalse(previous)
                    self.assertEqual(result["interfaces"], [])
                    self.assertIsNone(result["count"])
                    continue
                [iface] = result["interfaces"]
                [survey] = iface["survey"]
                if now in (142, 152):
                    self.assertEqual(survey["busy_pct"], 25)
                    self.assertEqual(
                        iface["radio_times_ms"], {"rx": 5, "elapsed": 1000}
                    )
                else:
                    self.assertEqual(survey["busy_issue"], "baseline")
                    self.assertNotIn("radio_times_ms", iface)
            self.assertEqual(driver.call_count, 7)

    async def test_expired_second_check_restarts_the_same_cache_group(self):
        rotation = nl80211.InterfaceRotation(offset=4, repeat=True)
        previous = {"old": 1}

        async def run(*args):
            self.fail(args)

        result = await observations.read_wifi_cache(
            run, previous, deadline=0, rotation=rotation
        )
        self.assertEqual(result["state"], "unavailable")
        self.assertEqual(previous, {})
        self.assertEqual(rotation, nl80211.InterfaceRotation(offset=4))

    async def test_cancelled_check_never_commits_partial_interface_counters(self):
        previous = {"old": 1}
        first_ready = asyncio.Event()

        async def run(*args):
            if args == ("dev",):
                return "Interface test0\n ifindex 4\n wdev 0x7\nInterface test1\n ifindex 5\n wdev 0x8"
            if args[2] == "scan":
                return ""
            if args[1] == "test0":
                first_ready.set()
                return "frequency: 2412 MHz [in use]\nchannel active time: 100 ms\nchannel busy time: 10 ms"
            await first_ready.wait()
            raise asyncio.CancelledError

        rotation = nl80211.InterfaceRotation(offset=4, repeat=True)
        with self.assertRaises(asyncio.CancelledError):
            await observations.read_wifi_cache(run, previous, rotation=rotation)
        self.assertEqual(rotation, nl80211.InterfaceRotation(offset=4))
        self.assertTrue(first_ready.is_set())
        self.assertEqual(previous, {})

    async def test_expired_iw_read_does_not_start_a_followup_survey(self):
        previous = {"old": 1}
        calls = []

        async def run(*args):
            calls.append(args)
            if args == ("dev",):
                return "Interface test0\n ifindex 4\n wdev 0x7"
            clock.return_value = 50
            return "BSS fixture(on test0)\nfreq: 5180\nsignal: -64 dBm\nlast seen: 1 ms ago\n"

        local_ids = {"old": (1, 2)}
        with patch.object(observations, "monotonic", return_value=10) as clock:
            result = await observations.read_wifi_cache(
                run, previous, local_ids=local_ids
            )
        self.assertEqual(local_ids, {})
        self.assertEqual(calls, [("dev",), ("dev", "test0", "scan", "dump")])
        self.assertFalse(previous)
        self.assertEqual(result["state"], "unavailable")
        self.assertEqual(result["interfaces"], [])

    async def test_iw_parses_both_dumps_off_the_loop_and_skips_expired_work(self):
        threads = {}

        class Reply(str):
            def splitlines(self):
                threads[str(self)] = get_ident()
                return super().splitlines()

        cache = Reply("BSS fixture\nfreq: 915.5\nlast seen: 1 ms ago\n")
        survey = Reply("frequency: 915 MHz [in use]\nnoise: -90 dBm\n")

        async def run(*args):
            if args == ("dev",):
                return "Interface test0\n ifindex 4\n wdev 0x7"
            if args[2] == "scan":
                return cache
            clock.return_value = finish
            return survey

        with patch.object(observations, "monotonic", return_value=10) as clock:
            finish = 11
            result = await observations.read_wifi_cache(run, deadline=12)
            self.assertEqual(
                result["interfaces"][0]["survey_issue"], "imprecise_frequency"
            )
            self.assertEqual(set(threads), {cache, survey})
            self.assertNotIn(get_ident(), threads.values())
            threads.clear()
            finish = 12
            late = await observations.read_wifi_cache(run, deadline=12)
            self.assertEqual(late["state"], "unavailable")
            self.assertEqual(threads, {})

    async def test_worker_delay_and_early_timer_do_not_skip_the_next_cycle(self):
        frames = []
        args = SimpleNamespace(
            station_links=True, interval=20, once=False, source="wifi"
        )
        with (
            patch.object(wifi_cache, "time") as clock,
            patch.object(wifi_cache, "read_wifi_cache", return_value=CACHE),
            patch.object(wifi_link, "monotonic", side_effect=[1, 5, 6, 25, 25, 26]),
            patch.object(
                wifi_link.nl80211,
                "read_station_snapshot",
                return_value=nl80211.StationSnapshot((LINK,), 1),
            ) as reader,
            patch.object(
                wifi_cache.asyncio,
                "sleep",
                side_effect=[None, None, StopAsyncIteration],
            ) as sleep,
            self.assertRaises(StopAsyncIteration),
        ):
            clock.monotonic.side_effect = [1, 7, 7, 24.99, 25, 25, 27, 27]
            clock.time.side_effect = [100, 124]
            await wifi_cache.collect(args, frames.append)
        self.assertEqual(reader.call_count, 2)
        self.assertEqual(len(frames), 2)
        for frame in frames:
            self.assertEqual(frame["station"]["state"], "checked")
        waits = [call.args[0] for call in sleep.await_args_list]
        self.assertEqual(len(waits), 3)
        self.assertEqual(waits[0], 18)
        self.assertAlmostEqual(waits[1], 0.01)
        self.assertEqual(waits[2], 18)

    async def test_old_queued_request_skips_driver_and_stall_cannot_extend_display(
        self,
    ):
        source = wifi_link.WifiLinks()
        with (
            patch.object(
                wifi_link,
                "monotonic",
                side_effect=[0, 40, 41, 59, 60, 61, 80, 101, 101, 142],
            ),
            patch.object(
                wifi_link.nl80211,
                "read_station_snapshot",
                return_value=nl80211.StationSnapshot((LINK,), 1),
            ) as reader,
        ):
            self.assertEqual((await source.async_refresh())["state"], "unavailable")
            self.assertIsNone(await source.async_refresh())
            reader.assert_not_called()
            self.assertEqual((await source.async_refresh())["state"], "checked")
            self.assertEqual(source.snapshot(99)["state"], "checked")
            self.assertEqual(source.snapshot(100)["state"], "stale")
            self.assertEqual((await source.async_refresh())["links"], [])
            self.assertEqual(reader.call_count, 2)

    async def test_relay_deadline_precedes_station_cooldown_and_excludes_late_baselines(
        self,
    ):
        source = wifi_link.WifiLinks()
        with (
            patch.object(wifi_link, "monotonic", side_effect=[5, 39, 40, 59, 59, 60]),
            patch.object(
                wifi_link.nl80211,
                "read_station_snapshot",
                return_value=nl80211.StationSnapshot((LINK,), 1),
            ) as read,
        ):
            first = await source.async_refresh(deadline=40)
            read.assert_called_once_with(offset=0, deadline=40)
            self.assertEqual(source.next_due, 59)
            self.assertEqual(first["links"], [])
            second = await source.async_refresh(deadline=120)
            read.assert_called_with(offset=0, deadline=99)
            self.assertIsNone(second["links"][0]["retry_delta"])
            self.assertEqual(second["links"][0]["interval_reason"], "baseline")

    async def test_previous_station_deadline_includes_queue_and_relay_wait(self):
        for deadline, end, expected in (
            (None, 39.99, 0),
            (None, 40, None),
            (38, 38, None),
        ):
            with (
                self.subTest(deadline=deadline, end=end),
                patch.object(
                    wifi_link,
                    "monotonic",
                    side_effect=[0, 10, 11, 30, 30, end, 55, 55, 56],
                ),
                patch.object(
                    wifi_link.nl80211,
                    "read_station_snapshot",
                    return_value=nl80211.StationSnapshot((LINK,), 1),
                ),
            ):
                source = wifi_link.WifiLinks()
                await source.async_refresh(deadline=deadline)
                state = source.snapshot(end)["state"]
                [row] = (await source.async_refresh())["links"]
                self.assertEqual(row["retry_delta"], expected)
                if expected is None:
                    self.assertEqual(state, "stale")
                    self.assertEqual(row["interval_reason"], "gap")
                    self.assertIsNone(row["window_s"])
                else:
                    self.assertEqual(state, "checked")
                    self.assertAlmostEqual(row["window_s"], end - 11)
                [recovered] = (await source.async_refresh())["links"]
                self.assertEqual(recovered["retry_delta"], 0)

    async def test_failed_delivery_breaks_both_intervals_without_resetting_cooldown(
        self,
    ):
        args = SimpleNamespace(
            station_links=True, interval=20, once=False, source="wifi"
        )
        frames, waits, baselines = [], [], []

        async def cache(run, previous, *, deadline, rotation, local_ids):
            baselines.append(dict(previous))
            previous["radio"] = 1
            return CACHE

        def deliver(frame):
            frames.append(frame)
            if len(frames) == 1:
                raise OSError("delivery failed")

        async def wait(deadline):
            waits.append(deadline)
            if len(waits) == 3:
                raise StopAsyncIteration

        with (
            patch.object(wifi_cache, "time") as clock,
            patch.object(
                wifi_link, "monotonic", side_effect=[0, 5, 6, 25, 25, 26, 45, 45, 46]
            ),
            patch.object(
                wifi_link.nl80211,
                "read_station_snapshot",
                return_value=nl80211.StationSnapshot((LINK,), 1),
            ),
            patch.object(wifi_cache, "read_wifi_cache", side_effect=cache),
            patch.object(wifi_cache, "_wait_until", side_effect=wait),
            patch("sys.stderr"),
            self.assertRaises(StopAsyncIteration),
        ):
            clock.monotonic.side_effect = [0, 7, 25, 27, 45, 47]
            clock.time.side_effect = [100, 125, 145]
            await wifi_cache.collect(args, deliver)
        self.assertEqual(waits, [25, 45, 65])
        self.assertEqual(baselines, [{}, {}, {"radio": 1}])
        feed = RemoteWifiFeed()
        for frame, delta in zip(frames[1:], [None, 0], strict=True):
            at = frame["measured_at"]
            feed.accept(frame, at)
            [row] = feed.summary(at)[0]["station"]["links"]
            if delta is None:
                self.assertEqual(row["interval_reason"], "baseline")
                self.assertTrue(
                    {"retry_delta", "failed_delta", "window_s"}.isdisjoint(row)
                )
            else:
                self.assertEqual(row["retry_delta"], delta)
                self.assertEqual(row["failed_delta"], 0)
                self.assertEqual(row["window_s"], 20)

    async def test_resume_invalidates_link_and_restarts_interval(self):
        with (
            patch.object(observation_clock, "suspend_epoch", return_value=1) as epoch,
            patch.object(
                wifi_link, "monotonic", side_effect=[0, 0, 1, 20, 20, 21, 40, 40, 41]
            ),
            patch.object(
                wifi_link.nl80211,
                "read_station_snapshot",
                return_value=nl80211.StationSnapshot((LINK,), 1),
            ),
        ):
            source = wifi_link.WifiLinks()
            await source.async_refresh()
            epoch.return_value = 2
            self.assertEqual(source.snapshot(5)["state"], "stale")
            [row] = (await source.async_refresh())["links"]
            self.assertEqual(row["interval_reason"], "gap")
            self.assertIsNone(row["retry_delta"])
            [row] = (await source.async_refresh())["links"]
            self.assertEqual(row["retry_delta"], 0)

    async def test_station_wait_consumes_the_relay_cache_deadline(self):
        frames = []
        args = SimpleNamespace(
            station_links=True, interval=20, once=True, source="wifi"
        )
        with (
            patch.object(wifi_cache, "time") as clock,
            patch.object(wifi_link, "monotonic", side_effect=[10, 10, 49]),
            patch.object(
                wifi_link.nl80211,
                "read_station_snapshot",
                return_value=nl80211.StationSnapshot((LINK,), 1),
            ),
            patch.object(observations, "monotonic", return_value=50),
            patch.object(nl80211, "native_available", return_value=True),
            patch.object(nl80211, "read_snapshot", return_value=[]) as driver,
        ):
            clock.monotonic.side_effect = [10, 50]
            clock.time.return_value = 100
            self.assertEqual(await wifi_cache.collect(args, frames.append), 0)
        driver.assert_not_called()
        [frame] = frames
        self.assertNotIn("station", frame)
        self.assertEqual(frame["state"], "unavailable")
        self.assertEqual(frame["measured_at"], 100)

    async def test_resume_before_station_start_cannot_seed_next_frame(self):
        frames = []
        args = SimpleNamespace(
            station_links=True, interval=20, once=False, source="wifi"
        )

        def start_frame():
            epoch.return_value = 1
            return 100 + 20 * len(frames)

        async def wait(_):
            if len(frames) == 2:
                raise StopAsyncIteration

        with (
            patch.object(observation_clock, "suspend_epoch", return_value=0) as epoch,
            patch.object(wifi_cache, "time") as clock,
            patch.object(wifi_link, "monotonic", side_effect=[0, 0, 1, 20, 20, 21]),
            patch.object(
                wifi_link.nl80211,
                "read_station_snapshot",
                return_value=nl80211.StationSnapshot((LINK,), 1),
            ),
            patch.object(wifi_cache, "read_wifi_cache", return_value=CACHE),
            patch.object(wifi_cache, "_wait_until", side_effect=wait),
            self.assertRaises(StopAsyncIteration),
        ):
            clock.monotonic.side_effect = [0, 20, 21]
            clock.time.side_effect = start_frame
            await wifi_cache.collect(args, frames.append)
        self.assertNotIn("station", frames[0])
        [row] = frames[1]["station"]["links"]
        self.assertIsNone(row["retry_delta"])
        self.assertEqual(row["interval_reason"], "gap")

    async def test_resume_mid_frame_discards_station_and_survey_baselines(self):
        frames = []
        args = SimpleNamespace(
            station_links=True, interval=20, once=False, source="wifi"
        )

        async def cache(run, previous, *, deadline, rotation, local_ids):
            self.assertFalse(previous)
            previous["wlan"] = 123
            if len(frames) == 1:
                epoch.return_value += 1
            return CACHE

        async def wake(_):
            if len(frames) == 1:
                epoch.return_value += 1
            if len(frames) == 3:
                raise StopAsyncIteration

        with (
            patch.object(observation_clock, "suspend_epoch", return_value=0) as epoch,
            patch.object(
                wifi_link, "monotonic", side_effect=[0, 0, 1, 20, 20, 21, 40, 40, 41]
            ),
            patch.object(
                wifi_link.nl80211,
                "read_station_snapshot",
                return_value=nl80211.StationSnapshot((LINK,), 1),
            ),
            patch.object(wifi_cache, "read_wifi_cache", side_effect=cache),
            patch.object(wifi_cache, "_wait_until", side_effect=wake),
            self.assertRaises(StopAsyncIteration),
        ):
            await wifi_cache.collect(args, frames.append)
        self.assertIn("station", frames[0])
        self.assertNotIn("station", frames[1])
        self.assertEqual(frames[1]["state"], "unavailable")
        self.assertEqual(frames[2]["station"]["links"][0]["interval_reason"], "gap")
