import unittest

from recurrence import (
    build_rrule,
    build_semester_calendar_summary,
    expand_occurrences,
    merge_recurrence_exdates,
    validate_and_normalize_recurrence,
)


class TestRecurrence(unittest.TestCase):
    def test_validate_and_normalize_recurrence(self):
        norm = validate_and_normalize_recurrence({
            "freq": "weekly",
            "interval": 2,
            "byday": ["fr", "mo", "MO", "INVALID"],
            "until": "2026-04-17",
            "count": 10,  # until takes precedence over count
            "exdates": ["2026-03-02", "2026-02-16", "2026-02-16", "bad-date"],
        })
        self.assertEqual(norm, {
            "freq": "WEEKLY",
            "interval": 2,
            "byday": ["MO", "FR"],
            "until": "2026-04-17",
            "exdates": ["2026-02-16", "2026-03-02"],
        })

    def test_validate_rejects_invalid_freq(self):
        self.assertIsNone(validate_and_normalize_recurrence({"freq": "HOURLY"}))
        self.assertIsNone(validate_and_normalize_recurrence(None))

    def test_build_rrule_timed_until_converts_sgt_end_of_day_to_utc(self):
        # 2026-04-17 23:59:59+08:00 == 2026-04-17 15:59:59Z
        rrule = build_rrule(
            {"freq": "WEEKLY", "interval": 1, "byday": ["MO"], "until": "2026-04-17"},
            start="2026-01-12T10:00:00+08:00",
            all_day=False,
        )
        self.assertEqual(rrule, "FREQ=WEEKLY;BYDAY=MO;UNTIL=20260417T155959Z")

    def test_build_rrule_all_day_until_and_interval(self):
        rrule = build_rrule(
            {"freq": "WEEKLY", "interval": 2, "byday": ["MO", "WE"], "until": "2026-04-17"},
            start="2026-01-12",
            all_day=True,
        )
        self.assertEqual(rrule, "FREQ=WEEKLY;INTERVAL=2;BYDAY=MO,WE;UNTIL=20260417")

    def test_build_rrule_with_count(self):
        rrule = build_rrule(
            {"freq": "DAILY", "count": 5},
            start="2026-07-01T09:00:00+08:00",
            all_day=False,
        )
        self.assertEqual(rrule, "FREQ=DAILY;COUNT=5")

    def test_expand_semester_monday_class_with_exdates(self):
        # Week 1 Mon = 2026-01-12, 14 calendar weeks through 2026-04-13 (Recess after W6 = 2026-02-23)
        # Skip Recess Week (2026-02-23) and 2 weeks before Exam Week (2026-04-06, 2026-04-13)
        result = expand_occurrences(
            start="2026-01-12T10:00:00+08:00",
            end="2026-01-12T12:00:00+08:00",
            recurrence={
                "freq": "WEEKLY",
                "byday": ["MO"],
                "until": "2026-04-17",
                "exdates": ["2026-02-23", "2026-04-06", "2026-04-13"],
            },
            all_day=False,
        )
        self.assertEqual(result["rrule"], "FREQ=WEEKLY;BYDAY=MO;UNTIL=20260417T155959Z")
        self.assertEqual(result["skipped_dates"], ["2026-02-23", "2026-04-06", "2026-04-13"])
        self.assertFalse(result["truncated"])
        # 14 Mondays total minus 3 skipped = 11 occurrences
        self.assertEqual(len(result["occurrences"]), 11)
        occ_dates = [o["start"][:10] for o in result["occurrences"]]
        self.assertNotIn("2026-02-23", occ_dates)
        self.assertNotIn("2026-04-06", occ_dates)
        self.assertNotIn("2026-04-13", occ_dates)
        self.assertEqual(result["occurrences"][0], {
            "start": "2026-01-12T10:00:00+08:00",
            "end": "2026-01-12T12:00:00+08:00",
        })
        self.assertEqual(result["occurrences"][-1]["start"], "2026-03-30T10:00:00+08:00")

    def test_expand_weekly_multi_day_with_count_and_default_duration(self):
        result = expand_occurrences(
            start="2026-07-06T19:00:00+08:00",  # Monday
            end=None,
            recurrence={"freq": "WEEKLY", "byday": ["MO", "WE", "FR"], "count": 4},
            all_day=False,
        )
        self.assertEqual(
            [o["start"] for o in result["occurrences"]],
            [
                "2026-07-06T19:00:00+08:00",
                "2026-07-08T19:00:00+08:00",
                "2026-07-10T19:00:00+08:00",
                "2026-07-13T19:00:00+08:00",
            ],
        )
        # Default 1h duration
        self.assertEqual(result["occurrences"][0]["end"], "2026-07-06T20:00:00+08:00")

    def test_expand_monthly_skips_invalid_month_day(self):
        result = expand_occurrences(
            start="2026-01-31",
            end="2026-01-31",
            recurrence={"freq": "MONTHLY", "count": 3},
            all_day=True,
        )
        # Jan 31, Mar 31, May 31 (Feb & Apr don't have 31 days)
        self.assertEqual(
            [o["start"] for o in result["occurrences"]],
            ["2026-01-31", "2026-03-31", "2026-05-31"],
        )

    def test_expand_open_ended_caps_at_max_occurrences(self):
        result = expand_occurrences(
            start="2026-07-01T09:00:00+08:00",
            end="2026-07-01T10:00:00+08:00",
            recurrence={"freq": "DAILY"},
            all_day=False,
            max_occurrences=5,
        )
        self.assertEqual(len(result["occurrences"]), 5)
        self.assertTrue(result["truncated"])

    def test_merge_recurrence_exdates(self):
        merged = merge_recurrence_exdates(
            {"freq": "WEEKLY", "byday": ["MO"], "exdates": ["2026-02-23"]},
            add_exdates=["2026-03-02", "2026-02-23"],
            remove_exdates=["2026-02-23"],
        )
        self.assertEqual(merged["exdates"], ["2026-03-02"])

    def test_build_semester_calendar_summary(self):
        summary = build_semester_calendar_summary({
            "week1_monday": "2026-01-12",
            "has_recess_week": True,
        })
        self.assertIn("Week 1: 2026-01-12 to 2026-01-18", summary)
        self.assertIn("Week 6: 2026-02-16 to 2026-02-22", summary)
        self.assertIn("Recess Week: 2026-02-23 to 2026-03-01", summary)
        self.assertIn("Week 7: 2026-03-02 to 2026-03-08", summary)
        self.assertIn("Week 13: 2026-04-13 to 2026-04-19", summary)
        self.assertIn("Reading Week: 2026-04-20 to 2026-04-26", summary)


if __name__ == "__main__":
    unittest.main()
