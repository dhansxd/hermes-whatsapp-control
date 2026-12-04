from datetime import datetime
import unittest
from unittest.mock import patch

from reply_schedule import get_local_time, is_scheduled, make_run_time, make_schedule


def epoch(value):
    return int(datetime.fromisoformat(value).timestamp())


class ReplyScheduleTest(unittest.TestCase):
    def test_outbound_clock_calculates_one_send_time(self):
        self.assertEqual(make_run_time({"run_at_local": "2026-12-04T21:00", "timezone": "Asia/Jakarta"}),
                         epoch("2026-12-04T14:00+00:00"))
        self.assertEqual(make_run_time({"run_at_local": "2000-01-01T08:00+08:00", "timezone": "Asia/Jakarta"}),
                         epoch("2000-01-01T00:00+00:00"))
        with patch("reply_schedule.time.time", return_value=3000):
            self.assertEqual(make_run_time({"run_after_seconds": 600, "_command_sent_at": 1000}), 1600)
            self.assertEqual(make_run_time({"run_after_seconds": 0, "_command_sent_at": 1000}), 1000)

    def test_outbound_clock_requires_one_time_and_authenticates_relative_clock(self):
        for args in ({}, {"run_at_local": "2026-12-04T21:00", "run_after_seconds": 600},
                     {"run_after_seconds": -1, "_command_sent_at": 1000},
                     {"run_after_seconds": True, "_command_sent_at": 1000},
                     {"run_after_seconds": 600}, {"run_after_seconds": 600, "_command_sent_at": False}):
            with self.subTest(args=args), self.assertRaises(ValueError):
                make_run_time(args)

    def test_relative_intervals_use_original_message_time(self):
        window = make_schedule({"start_after_seconds": -86400, "duration_seconds": 90000,
                                "_command_sent_at": 90000})
        self.assertEqual(window, {"starts_at": 3600, "ends_at": 93600})
        self.assertFalse(is_scheduled(window, 3599))
        self.assertTrue(is_scheduled(window, 3600))
        self.assertTrue(is_scheduled(window, 93599))
        self.assertFalse(is_scheduled(window, 93600))
        self.assertEqual(make_schedule({"duration_seconds": 7200, "_command_sent_at": 1000}),
                         {"starts_at": 1000, "ends_at": 8200})

    def test_relative_intervals_require_a_real_message_clock(self):
        for args in ({"duration_seconds": 100}, {"duration_seconds": 0, "_command_sent_at": 100},
                     {"start_after_seconds": True, "_command_sent_at": 100}):
            with self.subTest(args=args), self.assertRaises(ValueError):
                make_schedule(args)

    def test_absolute_wall_times_respect_location_and_explicit_offset(self):
        args = {"starts_at_local": "2026-12-04T19:13", "ends_at_local": "2026-12-04T21:13",
                "timezone": "Asia/Jakarta"}
        jakarta = make_schedule(args)
        makassar = make_schedule({**args, "timezone": "Asia/Makassar"})
        self.assertEqual(jakarta, {"starts_at": epoch("2026-12-04T12:13+00:00"),
                                   "ends_at": epoch("2026-12-04T14:13+00:00")})
        self.assertEqual(makassar["starts_at"], jakarta["starts_at"] - 3600)
        self.assertEqual(make_schedule({**args, "starts_at_local": "2026-12-04T19:13+08:00"}),
                         {**jakarta, "starts_at": makassar["starts_at"]})

    def test_end_only_defaults_to_host_time_and_host_zone_is_available(self):
        now = epoch("2026-12-04T12:13+00:00")
        with patch("reply_schedule.time.time", return_value=now):
            self.assertEqual(get_local_time("Asia/Jakarta"), {
                "now": "2026-12-04T19:13:00+07:00", "timezone": "Asia/Jakarta", "epoch_seconds": now,
            })
            self.assertEqual(get_local_time()["now"], datetime.fromtimestamp(now).astimezone().isoformat())
            self.assertEqual(make_schedule({"ends_at_local": "2026-12-04T21:13", "timezone": "Asia/Jakarta"}),
                             {"starts_at": now, "ends_at": now + 7200})
        local = datetime.fromtimestamp(now).isoformat()
        self.assertEqual(make_schedule({"starts_at_local": local})["starts_at"], now)

    def test_invalid_or_ambiguous_absolute_time_requires_correct_clock(self):
        for args in ({"starts_at_local": "2026-03-08T02:30", "timezone": "America/New_York"},
                     {"starts_at_local": "2026-11-01T01:30", "timezone": "America/New_York"},
                     {"starts_at_local": "2026-12-04", "ends_at_local": "2026-12-03"},
                     {"starts_at_local": "2026-12-04", "start_after_seconds": 0},
                     {"starts_at_local": "2026-12-04", "timezone": "invalid"}):
            with self.subTest(args=args), self.assertRaises(ValueError):
                make_schedule(args)
        self.assertEqual(make_schedule({"starts_at_local": "2026-11-01T01:30-04:00",
                                        "timezone": "America/New_York"})["starts_at"],
                         epoch("2026-11-01T05:30+00:00"))

    def test_weekly_interval_uses_starting_weekday_and_local_overnight(self):
        window = make_schedule({"weekdays": [5, 5], "start_time": "22:00", "end_time": "01:00",
                                "timezone": "Asia/Jakarta"})
        self.assertEqual(window["weekly"]["weekdays"], [5])
        for local, expected in (("2026-12-04T21:59+07:00", False), ("2026-12-04T22:00+07:00", True),
                                ("2026-12-05T00:59+07:00", True), ("2026-12-05T01:00+07:00", False),
                                ("2026-12-05T22:00+07:00", False), ("2026-12-11T23:00+07:00", True)):
            with self.subTest(local=local):
                self.assertIs(is_scheduled(window, epoch(local)), expected)

    def test_weekly_schedule_without_timezone_follows_host_local_clock(self):
        window = make_schedule({"weekdays": [5], "start_time": "19:13", "end_time": "21:13"})
        for hours, minutes, expected in ((19, 12, False), (19, 13, True), (21, 13, False)):
            with self.subTest(hours=hours, minutes=minutes):
                stamp = datetime(2026, 12, 4, hours, minutes).timestamp()
                self.assertIs(is_scheduled(window, stamp), expected)

    def test_weekly_daylight_saving_and_whole_weekday(self):
        sunday = make_schedule({"weekdays": [7], "start_time": "00:00", "end_time": "00:00",
                                "timezone": "America/New_York"})
        self.assertTrue(is_scheduled(sunday, epoch("2026-03-08T05:00+00:00")))
        self.assertTrue(is_scheduled(sunday, epoch("2026-03-09T03:59+00:00")))
        self.assertFalse(is_scheduled(sunday, epoch("2026-03-09T04:00+00:00")))
        for invalid in (None, True, "100", float("inf"), float("nan")):
            with self.subTest(stamp=invalid):
                self.assertFalse(is_scheduled(sunday, invalid))

    def test_weekly_fields_describe_one_complete_interval(self):
        base = {"weekdays": [1], "start_time": "09:00", "end_time": "17:00"}
        for override in ({"weekdays": [0]}, {"start_time": "25:00"}, {"end_time": None},
                         {"starts_at_local": "2026-12-04"}):
            with self.subTest(override=override), self.assertRaises(ValueError):
                make_schedule({**base, **override})
