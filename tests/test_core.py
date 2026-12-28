from copy import deepcopy
from datetime import datetime
import json
from pathlib import Path
import subprocess
import sys
import unittest
from zoneinfo import ZoneInfo

from railclock import Rail, parse_instant, local_to_utc, UnresolvedLocalTime

ROOT = Path(__file__).resolve().parents[1]
SCENARIO = ROOT / "examples" / "fictional-rail.json"


class RailTests(unittest.TestCase):
    def setUp(self):
        self.spec = json.loads(SCENARIO.read_text())
        self.profile = self.spec["profile"]
        self.rule = self.profile["rules"][0]

    def evaluate(self, when, **kwargs):
        return Rail(self.profile).evaluate(parse_instant(when), **kwargs)

    def test_start_inclusive(self):
        self.assertEqual(self.evaluate("2027-01-01T03:30:00Z").status, "open")

    def test_before_open(self):
        r = self.evaluate("2027-01-01T03:29:59Z")
        self.assertEqual((r.status, r.next_open_utc), ("closed", "2027-01-01T03:30:00+00:00"))

    def test_cutoff_exclusive_skip_weekend_holiday(self):
        r = self.evaluate("2027-01-01T10:00:00Z")
        self.assertEqual((r.status, r.next_open_utc), ("closed", "2027-01-05T03:30:00+00:00"))

    def test_fraction_before_cutoff(self):
        self.assertEqual(self.evaluate("2027-01-01T09:59:59.999999Z").status, "open")

    def test_equivalent_offsets(self):
        self.assertEqual(self.evaluate("2027-01-01T10:00:00Z"), self.evaluate("2027-01-01T15:30:00+05:30"))

    def test_ist_local_date(self):
        self.assertEqual(self.evaluate("2027-01-01T18:30:00Z").local_date, "2027-01-02")

    def test_holiday_closed(self):
        r = self.evaluate("2027-01-04T04:00:00Z")
        self.assertEqual((r.status, r.reason), ("closed", "holiday"))

    def test_calendar_uncovered(self):
        self.rule["coverage_from"] = "2027-01-02"
        r = self.evaluate("2027-01-01T04:00:00Z")
        self.assertEqual((r.status, r.reason), ("unknown", "calendar_uncovered"))

    def test_rule_uncovered(self):
        r = self.evaluate("2026-12-31T04:00:00Z")
        self.assertEqual((r.status, r.version), ("unknown", None))

    def test_unknown_gap_stops_search(self):
        self.rule["coverage_until"] = "2027-01-04"
        r = self.evaluate("2027-01-01T10:00:00Z")
        self.assertEqual((r.status, r.next_open_utc, r.reason), ("closed", None, "next_open_unknown:calendar_uncovered"))

    def test_switch_version(self):
        second = deepcopy(self.rule)
        self.rule["effective_until"] = self.rule["coverage_until"] = "2027-01-04"
        second.update(version="demo-2", effective_from="2027-01-05", coverage_from="2027-01-05", holidays=[])
        second["weekdays"]["1"] = [["10:00","14:00"]]
        self.profile["rules"].append(second)
        r = self.evaluate("2027-01-01T10:00:00Z")
        self.assertEqual((r.version, r.next_open_version, r.next_open_utc), ("demo-1", "demo-2", "2027-01-05T04:30:00+00:00"))

    def test_overlap_rejected(self):
        second = deepcopy(self.rule)
        second["version"] = "other"
        self.profile["rules"].append(second)
        with self.assertRaises(ValueError):
            Rail(self.profile)

    def test_missing_weekday_rejected(self):
        del self.rule["weekdays"]["3"]
        with self.assertRaises(ValueError):
            Rail(self.profile)

    def test_invalid_windows(self):
        for windows in ([["08:00","08:00"]], [["10:00","09:00"]], [["09:00","11:00"],["10:00","12:00"]]):
            self.rule["weekdays"]["0"] = windows
            with self.subTest(windows=windows), self.assertRaises(ValueError):
                Rail(self.profile)

    def test_split_windows(self):
        self.rule["weekdays"]["4"] = [["09:00","12:00"],["13:00","15:00"]]
        r = self.evaluate("2027-01-01T06:30:00Z")
        self.assertEqual((r.status, r.next_open_utc), ("closed", "2027-01-01T07:30:00+00:00"))

    def test_lookahead_limit(self):
        r = self.evaluate("2027-01-01T10:00:00Z", lookahead_days=2)
        self.assertEqual(r.reason, "next_open_unknown:lookahead_exhausted")

    def test_local_nonexistent_and_ambiguous(self):
        zone = ZoneInfo("America/New_York")
        for naive in (datetime(2027, 3, 14, 2, 30), datetime(2027, 11, 7, 1, 30)):
            with self.subTest(naive=naive), self.assertRaises(UnresolvedLocalTime):
                local_to_utc(naive, zone)

    def _dst_profile(self, date, window):
        self.profile["timezone"] = "America/New_York"
        self.rule.update(effective_from=date, effective_until=date, coverage_from=date, coverage_until=date, holidays=[])
        self.rule["weekdays"]["6"] = [window]

    def test_dst_gap_boundary_unknown(self):
        self._dst_profile("2027-03-14", ["02:30","04:00"])
        self.assertEqual(self.evaluate("2027-03-14T08:00:00Z").reason, "unresolved_local_boundary")

    def test_dst_fold_boundary_unknown(self):
        self._dst_profile("2027-11-07", ["01:30","04:00"])
        self.assertEqual(self.evaluate("2027-11-07T08:00:00Z").status, "unknown")

    def test_dst_crossing_unique_bounds(self):
        self._dst_profile("2027-03-14", ["01:00","04:00"])
        self.assertEqual(self.evaluate("2027-03-14T07:59:59Z").status, "open")
        self.assertEqual(self.evaluate("2027-03-14T08:00:00Z").status, "closed")

    def test_naive_instant_rejected(self):
        with self.assertRaises(ValueError):
            parse_instant("2027-01-01T09:00:00")

    def test_cli(self):
        out = subprocess.run([sys.executable, "-m", "railclock", str(SCENARIO)], cwd=ROOT, capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(out.stdout)["next_open_utc"], "2027-01-05T03:30:00+00:00")


if __name__ == "__main__":
    unittest.main()
