import datetime as dt
from unittest.mock import patch

from coach_fixture import Sandbox
import lab
import reports


class LabTests(Sandbox):
    def setUp(self):
        super().setUp()

        class Calendar(dt.date):
            current = dt.date(2026, 2, 1)

            @classmethod
            def today(cls):
                return cls.current

        self.clock = Calendar
        today = patch.object(dt, "date", Calendar)
        self.addCleanup(today.stop)
        today.start()

    def begin(self, *extra):
        return self.cli("lab", "start", "卧推", "--meaningful", 2, "--save", *extra)

    def next_day(self):
        self.clock.current += dt.timedelta(days=3)

    def test_design_only(self):
        result = self.cli("lab", "start", "卧推", "--factor", "time", "--meaningful", 1)
        self.assertFalse(result["saved"])
        self.assertFalse((self.root / "data").exists())
        self.cli("lab", "start", "卧推", "--factor", "rest", "--rest", 120, 120, "--meaningful", 1, rc=2)
        self.cli("profile", "set", "--adult", "no")
        self.cli("lab", "start", "卧推", "--factor", "order", "--meaningful", 1, "--save", rc=2)

    def test_full_experiment(self):
        prior = self.log(0)
        state = self.begin("--factor", "rest", "--rest", 90, 120)
        self.cli("lab", "record", 1, prior, rc=2)
        self.cli("lab", "start", "卧推", "--factor", "time", "--meaningful", 2, "--save", rc=2)
        for _ in range(12):
            self.next_day()
            seconds = state["next"]["condition"]
            event = self.log(0, "11,11" if seconds == 120 else "10,10", rest_s=seconds)
            state = self.cli("lab", "record", 1, event)
        analysis = self.cli("lab", "analyze", 1)
        self.assertEqual(analysis["paired_count"], 6)
        self.assertEqual(analysis["mean_difference"], 2)
        self.assertEqual(analysis["two_sided_p"], 2 / 64)
        self.assertEqual(analysis["verdict"], "B_higher")
        self.cli("log", "remove", event)
        changed = self.cli("lab", "analyze", 1)
        self.assertEqual(changed["pairs"][-1]["status"], "record_changed")
        self.assertEqual(changed["verdict"], "inconclusive")
        self.assertIsNone(changed["two_sided_p"])

    def test_missing_and_stop(self):
        self.begin("--factor", "time")
        self.next_day()
        first = self.log(0)
        self.cli("lab", "record", 1, first, rc=2)
        self.cli("lab", "record", 1, first, "--actual", "A")
        self.cli("lab", "record", 1, first, "--actual", "B", rc=2)
        self.cli("lab", "skip", 1)
        self.assertEqual(self.cli("lab", "analyze", 1)["pairs"][0]["status"], "skipped")
        self.cli("lab", "undo", 1)
        self.next_day()
        self.cli("lab", "record", 1, self.log(0), "--actual", "A")
        self.assertEqual(self.cli("lab", "analyze", 1)["pairs"][0]["status"], "not_as_assigned")
        self.cli("lab", "stop", 1)
        self.assertEqual(self.cli("lab", "analyze", 1)["state"], "stopped")
        self.cli("lab", "skip", 1, rc=2)
        self.assertEqual(self.cli("lab", "list")["experiments"][0]["state"], "stopped")

    def test_schedule_and_stats(self):
        for seed in range(40):
            order = lab.schedule(9, seed)
            self.assertEqual(order, lab.schedule(9, seed))
            self.assertTrue(all(set(order[i : i + 2]) == {"A", "B"} for i in range(0, 18, 2)))
        self.assertEqual(lab.sign_flip([0] * 6), 1)
        self.assertEqual(lab.sign_flip([1, -1, 2, -2, 3, -3]), 1)
        self.assertEqual(lab.sign_flip([1] * 16), 2 / 65536)


class ReportTests(Sandbox):
    def test_calendar(self):
        self.assertEqual(
            reports.windows("month", dt.date(2024, 3, 9), 2)[0],
            (dt.date(2024, 2, 1), dt.date(2024, 2, 29)),
        )
        self.assertEqual(
            reports.windows("week", dt.date(2025, 1, 1), 2)[-1],
            (dt.date(2024, 12, 30), dt.date(2025, 1, 1)),
        )
        data = self.cli("report", "week", "--end", "2024-03-03")
        self.assertFalse(data["partial"])
        self.assertEqual(data["periods"][-1]["days"], 0)

    def test_private_and_html(self):
        self.cli("log", "add", "<script>alert(1)</script>", "--bodyweight", "--reps", "10")
        self.cli("checkin", "set", "--body-kg", 61.3, "--fatigue", 4)
        dest = self.root / "report.html"
        data = self.cli("report", "week", "--out", dest)
        self.assertNotIn("feedback", data["current"])
        page = dest.read_text("utf8")
        self.assertNotIn("<script>", page)
        self.assertIn("&lt;script&gt;", page)
        self.assertNotIn("61.3", page)
        self.cli("report", "week", "--out", dest, rc=2)
        data = self.cli("report", "week", "--wellness")
        self.assertEqual(data["periods"][-1]["feedback"]["body_kg"]["mean"], 61.3)

    def test_demo(self):
        dest = self.root / "demo.html"
        self.cli("report", "month", "--wellness", "--demo", "--out", dest)
        self.assertIn("模拟样例", dest.read_text("utf8"))
        self.assertFalse((self.root / "data").exists())
