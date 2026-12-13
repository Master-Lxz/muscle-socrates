import datetime as dt
import sqlite3
from coach_fixture import Sandbox


class DecisionTests(Sandbox):
    def bench_log(self, *args, **kwargs):
        return self.log(*args, exercise="杠铃卧推", **kwargs)

    def test_missing_and_mismatch(self):
        a = self.bench_log(6)
        b = self.bench_log(5, rest_s=120)
        compare = self.cli("log", "compare", b, a)["comparison"]
        self.assertEqual(compare["different"], ["rest_s"])
        self.assertIsNone(compare["comparable_rep_delta"])
        c = self.bench_log(4, rest_s=None)
        compare = self.cli("log", "compare", b, c)["comparison"]
        self.assertEqual(compare["status"], "incomplete")
        self.assertTrue(compare["question"])
        self.assertEqual(
            self.cli("review", "杠铃卧推", "--mode", "socratic")["question"], compare["question"]
        )
        self.cli("checkin", "set", "--fatigue", 1)
        self.assertEqual(self.bench_action(), "review")
        self.bench_log(3, assisted="yes")
        self.assertEqual(self.bench_action(), "review")
        self.bench_log(2)
        self.bench_log(1)
        self.assertEqual(self.bench_action(), "consider_progression")

    def bench_action(self):
        day = self.cli("plan", "--history")["week"][0]
        return next(e for e in day["exercises"] if e["exercise"] == "杠铃卧推")["adjustment"]["action"]

    def test_reported_feedback(self):
        self.bench_log(8)
        self.bench_log(4)
        self.assertEqual(self.bench_action(), "review")
        self.cli("checkin", "set", "--sleep-h", 8)
        self.assertEqual(self.bench_action(), "review")
        self.cli("checkin", "set", "--fatigue", 4)
        self.assertEqual(self.bench_action(), "hold")
        self.cli("checkin", "set", "--pain", "yes")
        self.assertTrue(self.cli("plan", "--history", "--save", "不可保存")["blocked"])
        self.assertFalse(self.cli("plans", "list")["versions"])
        self.cli("checkin", "set", "--pain", "no")
        row = self.cli("checkin", "list")["checkins"][0]
        self.assertEqual(row["sleep_h"], 8)
        self.cli("checkin", "remove", self.date())
        self.assertFalse(self.cli("checkin", "list")["checkins"])

    def test_flat_and_decline(self):
        for ago in range(8, 4, -1):
            self.log(ago)
        self.assertEqual(self.cli("review", "卧推")["status"], "flat_signal")
        self.log(4, "10,10")
        self.log(2, "9,9")
        self.assertEqual(self.cli("review", "卧推")["status"], "declining_signal")
        self.log(0, "8,8", apparatus="史密斯")
        self.assertEqual(self.cli("review", "卧推")["status"], "review")

    def test_version_graph(self):
        self.assertFalse(self.cli("plans", "list")["versions"])
        self.assertFalse((self.root / "data").exists())
        first = self.cli("plan", "--save", "第一周")["version"]
        next_version = self.cli(
            "plan", "--save", "第二周", "--parent", first["id"], "--days", 4, "--reason", "时间变化"
        )["version"]
        result = self.cli("plans", "diff", first["id"], next_version["id"])
        self.assertTrue(result["changed"])
        self.assertFalse(result["identical_content"])
        self.cli("plans", "restore", 1, "--reason", "改回三天")
        restored = self.cli("plans", "show", 3)["version"]
        self.assertEqual(restored["checksum"], first["checksum"])
        self.assertEqual(restored["parent"], 1)
        self.cli("plans", "restore", 123, "--reason", "不存在", rc=2)
        self.assertEqual(len(self.cli("plans", "list")["versions"]), 3)

    def test_adapt_once_and_recover(self):
        original = self.cli("plan", "--save", "日常方案")
        for ago in (0, 1):
            self.cli("checkin", "set", "--date", self.date(ago), "--fatigue", 4)
        for version in (1, 2):
            out = self.cli(
                "plans", "adapt", version, "--weekday", 1, "--save", "减组", "--reason", "疲劳"
            )
            self.assertEqual(out["recovery"]["level"], "reduce")
            self.assertEqual(out["plan"]["week"][0]["exercises"][0]["sets"], 1)
            self.assertEqual(out["plan"]["week"][1]["exercises"][0]["sets"], 2)
        self.cli("checkin", "set", "--fatigue", 1)
        back = self.cli("plans", "adapt", 3, "--weekday", 1)
        self.assertEqual(back["plan"]["primary_sets"], original["primary_sets"])
        self.assertEqual(len(self.cli("plans", "list")["versions"]), 3)
        self.cli("profile", "set", "--exclude", "卧推")
        self.cli("plans", "adapt", 1, rc=2)

    def test_coverage(self):
        self.cli("plan", "--save", "週表")
        monday = dt.date.today() - dt.timedelta(days=dt.date.today().weekday() + 7)
        self.cli("log", "add", "卧推", "--date", monday, "--reps", "10,10,9", "--kg", 60)
        covered = self.cli("plans", "check", 1, "--week", monday)
        self.assertEqual(covered["matched_sets"], 0)
        self.cli("log", "add", "杠铃卧推", "--date", monday, "--reps", "10,10,9", "--kg", 60)
        covered = self.cli("plans", "check", 1, "--week", monday)
        self.assertEqual(covered["matched_sets"], 2)
        self.assertGreater(covered["due_sets"], 2)
        future = self.cli("plans", "check", 1, "--week", monday + dt.timedelta(days=21))
        self.assertIsNone(future["recorded_coverage"])

    def test_old_data_is_readable_without_migration(self):
        folder = self.root / "data"
        folder.mkdir()
        file = folder / "coach.sqlite3"
        db = sqlite3.connect(file)
        with db:
            db.execute(
                "CREATE TABLE workouts (id INTEGER PRIMARY KEY, day TEXT, exercise TEXT, sets_json TEXT, last_rir REAL)"
            )
            db.execute(
                "INSERT INTO workouts VALUES(1,?,?,?,?)",
                (self.date(1), "卧推", '[{"kg":60,"reps":10}]', 1),
            )
        db.close()
        original = file.read_bytes()
        self.assertEqual(self.cli("log", "list")["records"][0]["context"], {})
        self.assertEqual(self.cli("plans", "list")["versions"], [])
        self.assertEqual(original, file.read_bytes())
        self.log(0, "10")
        self.assertEqual(self.cli("log", "compare", 1, 2)["comparison"]["comparable_rep_delta"], None)

    def test_mismatched_equipment_and_rest(self):
        self.cli("checkin", "set", "--fatigue", 1)
        self.bench_log(8, apparatus="一号史密斯")
        self.bench_log(7, apparatus="一号史密斯")
        self.assertEqual(self.bench_action(), "review")
        self.bench_log(6, apparatus="一号杠铃架", rest_s=150)
        r = self.cli("review", "杠铃卧推", "--mode", "socratic")
        self.assertIn("器械", r["question"])
        self.bench_log(5, apparatus="一号杠铃架", rest_s=150)
        self.assertEqual(self.bench_action(), "review")
        self.bench_log(4, apparatus="不知道", rom="未知")
        self.bench_log(3, apparatus="不知道", rom="未知")
        self.assertEqual(self.bench_action(), "review")

    def test_saved_plan_limits_change(self):
        self.cli("plan", "--save", "旧计划")
        self.cli("profile", "set", "--equipment", "bodyweight")
        self.cli("plans", "adapt", 1, rc=2)
        self.assertEqual(
            self.cli("plans", "show", 1)["version"]["content"]["settings"]["equipment"], "gym"
        )

    def test_review_against_version(self):
        self.cli("plan", "--save", "试验版")
        self.bench_log(6)
        self.bench_log(4)
        before = self.cli("review", "杠铃卧推", "--plan", 1, "--mode", "socratic")
        self.assertEqual(before["targets"][0]["action"], "review")
        self.assertIn("疲劳", before["question"])
        self.cli("checkin", "set", "--fatigue", 1)
        r = self.cli("review", "杠铃卧推", "--plan", 1)
        self.assertEqual(r["targets"][0]["action"], "consider_progression")
        self.cli("review", "史密斯卧推", "--plan", 1, rc=2)
        self.cli("review", "杠铃卧推", "--plan", 1, "--end", self.date(1), rc=2)
        self.cli("checkin", "set", "--pain", "yes")
        r = self.cli("review", "杠铃卧推", "--plan", 1)
        self.assertTrue(r["blocked"])
        self.assertFalse(r["targets"])

    def test_interactive_demo_does_not_read_private_log(self):
        file = self.root / "模拟.html"
        self.assertEqual(
            self.cli("demo", "--out", file)["actions"],
            ["review", "review", "reduce", "consider_progression"],
        )
        self.assertEqual(file.read_text("utf8").count('type="radio"'), 4)
        self.cli("demo", "--out", file, rc=2)
        self.assertFalse((self.root / "data").exists())
