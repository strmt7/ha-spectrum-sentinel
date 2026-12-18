"""Deterministic Wi-Fi scheduling and continuity checks, without host suspend."""

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from collectors import wifi_cache
from custom_components.spectrum_observatory import observation_clock, wifi_link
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
                wifi_link.nl80211, "read_station_links", return_value=(LINK,)
            ) as reader,
            patch.object(
                wifi_cache.asyncio,
                "sleep",
                side_effect=[None, None, StopAsyncIteration],
            ) as sleep,
            self.assertRaises(StopAsyncIteration),
        ):
            clock.monotonic.side_effect = [1, 7, 24.99, 25, 25, 27]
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
                wifi_link.nl80211, "read_station_links", return_value=(LINK,)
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

    async def test_resume_invalidates_link_and_restarts_interval(self):
        with (
            patch.object(observation_clock, "suspend_epoch", return_value=1) as epoch,
            patch.object(
                wifi_link, "monotonic", side_effect=[0, 0, 1, 20, 20, 21, 40, 40, 41]
            ),
            patch.object(wifi_link.nl80211, "read_station_links", return_value=(LINK,)),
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

    async def test_resume_mid_frame_discards_station_and_survey_baselines(self):
        frames = []
        args = SimpleNamespace(
            station_links=True, interval=20, once=False, source="wifi"
        )

        async def cache(run, previous):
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
            patch.object(wifi_link.nl80211, "read_station_links", return_value=(LINK,)),
            patch.object(wifi_cache, "read_wifi_cache", side_effect=cache),
            patch.object(wifi_cache, "_wait_until", side_effect=wake),
            self.assertRaises(StopAsyncIteration),
        ):
            await wifi_cache.collect(args, frames.append)
        self.assertIn("station", frames[0])
        self.assertNotIn("station", frames[1])
        self.assertEqual(frames[1]["state"], "unavailable")
        self.assertEqual(frames[2]["station"]["links"][0]["interval_reason"], "gap")
