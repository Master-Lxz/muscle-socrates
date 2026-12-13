"""全程用临时数据库和固定样例，不读取个人档案或平台账号。"""

from __future__ import annotations

import contextlib
import datetime as dt
import io
import itertools
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import socrates
import training


class CoachTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        (self.root / "config").mkdir()
        shutil.copy(ROOT / "config" / "exercise_aliases.json", self.root / "config")
        self.addCleanup(patch.stopall)
        patch.object(socrates, "ROOT", self.root).start()

    def cli(self, *args, rc=0):
        out = io.StringIO()
        with patch.object(sys, "argv", ["socrates", *map(str, args)]), contextlib.redirect_stdout(out):
            result = socrates.main()
        self.assertEqual(result, rc, (args, out.getvalue()))
        return json.loads(out.getvalue())

    def test_read_only(self):
        self.assertEqual(self.cli("profile", "show")["profile"], {})
        self.assertEqual(self.cli("log", "list")["records"], [])
        self.assertFalse(self.cli("log", "summary")["current"]["entries"])
        self.cli("plan", "--profile", "--history")
        self.cli("nutrition", "--weight-kg", 70)
        self.assertFalse((self.root / "data").exists())

    def test_profile_updates(self):
        self.cli("profile", "set", "--weight-kg", 70, "--days", 4, "--focus", "chest", "back")
        self.cli("profile", "set", "--level", "experienced", "--days", 2)
        plan = self.cli("plan", "--profile", "--days", 3)
        self.assertEqual(len(plan["week"]), 3)
        self.assertEqual(plan["focus"], ["chest", "back"])
        self.assertEqual(plan["settings"]["level"], "experienced")
        self.assertEqual(self.cli("profile", "show")["profile"]["days"], 2)
        self.assertEqual(self.cli("nutrition", "--profile")["protein_reference_g_per_day"], [98, 140])
        self.cli("profile", "unset", "weight_kg")
        self.assertNotIn("weight_kg", self.cli("profile", "show")["profile"])
        self.cli("profile", "clear")
        self.assertEqual(self.cli("profile", "show")["profile"], {})

    def test_protect_special_cases(self):
        self.cli("profile", "set", "--age", 16, "--weight-kg", 62)
        self.cli("plan", "--profile", rc=2)
        self.cli("nutrition", "--profile", rc=2)
        self.cli("profile", "set", "--age", 32, "--special", "yes")
        self.cli("plan", "--profile", rc=2)
        self.cli("nutrition", "--profile", rc=2)
        out = self.cli("nutrition", "--profile", "--protein-g", 30, "--fat-g", 12, "--carbs-g", 60)
        self.assertEqual(out["macro_kcal"], 468)

    def test_adult_flag_and_focus(self):
        self.cli(
            "profile", "set", "--adult", "yes", "--days", 4, "--minutes", 40, "--equipment", "dumbbell"
        )
        ordinary = self.cli("plan", "--profile")
        focused = self.cli("plan", "--profile", "--focus", "chest", "back")
        for muscle in ("chest", "back"):
            self.assertGreater(focused["primary_sets"][muscle], ordinary["primary_sets"][muscle])
        self.cli("profile", "set", "--age", 16, rc=2)
        self.assertNotIn("age", self.cli("profile", "show")["profile"])
        self.cli("profile", "set", "--adult", "no")
        self.cli("nutrition", "--profile", "--weight-kg", 60, rc=2)
        self.cli("plan", "--profile", rc=2)

    def test_macros(self):
        data = self.cli("nutrition", "--kcal", 2200, "--protein-g", 120, "--fat-g", 60)
        self.assertEqual(data["budget"]["carbs_g"], 295)
        self.cli("nutrition", "--kcal", 1200, "--protein-g", 100, "--fat-g", 30, rc=2)
        self.cli("nutrition", "--kcal", 2000, "--protein-g", 200, "--fat-g", 150, rc=2)
        self.cli("nutrition", "--fat-g", 30, rc=2)
        self.cli("nutrition", rc=2)

    def test_resting_estimate(self):
        args = ["nutrition", "--age", 30, "--weight-kg", 70, "--height-cm", 180]
        data = self.cli(*args, "--sex", "female")
        self.assertEqual(data["resting_kcal_per_day"], 1514)
        self.assertNotIn("estimated_maintenance_kcal_per_day", data)
        data = self.cli(*args, "--sex", "male", "--activity", 1.5)
        self.assertEqual(data["resting_kcal_per_day"], 1680)
        self.assertEqual(data["estimated_maintenance_kcal_per_day"], 2520)
        self.assertNotIn("resting_kcal_per_day", self.cli(*args))

    def test_log_and_replacement(self):
        args = [
            "log",
            "add",
            "杠铃卧推",
            "--date",
            "2025-04-07",
            "--kg",
            60,
            "--reps",
            "10,9,7",
            "--rir",
            0,
        ]
        row = self.cli(*args)["record"]
        self.assertEqual((row["total_reps"], row["volume_kg"], row["last_set_rir"]), (26, 1560, 0))
        self.cli(*args, rc=2)
        other = self.cli(*args, "--allow-repeat")["record"]["id"]
        self.cli("log", "remove", other)
        self.cli("log", "replace", row["id"], "卧推", "--kg", "60,60,55", "--reps", "10，9，8")
        self.cli("log", "replace", row["id"], "卧推", "--kg", "60,55", "--reps", "10", rc=2)
        rows = self.cli("log", "list", "--exercise", "bench press", "--end", "2025-04-08")["records"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["date"], "2025-04-07")
        self.assertEqual(rows[0]["volume_kg"], 1580)
        self.assertIsNone(rows[0]["last_set_rir"])

    def test_intervals(self):
        for date in ["2025-03-30", "2025-03-31", "2025-04-06", "2025-04-07", "2025-04-13"]:
            self.cli("log", "add", "俯卧撑", "--date", date, "--reps", "12,10", "--bodyweight")
        self.cli("log", "add", "卧推", "--date", "2025-04-07", "--kg", 42.5, "--reps", "10")
        self.cli("profile", "set", "--days", 4)
        self.cli("profile", "clear")
        data = self.cli("log", "summary", "--days", 7, "--end", "2025-04-13")
        self.assertEqual(data["previous"]["from"], "2025-03-31")
        self.assertEqual(data["previous"]["entries"], 2)
        self.assertEqual(data["current"]["entries"], 3)
        self.assertEqual(data["current"]["training_days"], 2)
        totals = data["current"]["exercises"]
        self.assertEqual(totals["俯卧撑"]["reps"], 44)
        self.assertIsNone(totals["俯卧撑"]["external_volume_kg"])
        self.assertEqual(totals["卧推"]["external_volume_kg"], 425)

    def test_invalid_input(self):
        for kg, reps in [("nan", "3"), ("-5", "3"), ("60", "0"), ("60,61", "1"), ("60", "1,")]:
            self.cli("log", "add", "卧推", "--kg", kg, "--reps", reps, rc=2)
        self.cli("log", "add", "卧推", "--kg", 60, "--reps", "1", "--date", "2099-01-01", rc=2)
        self.cli("log", "list", "--days", -1, rc=2)
        self.assertFalse((self.root / "data").exists())
        self.assertEqual(self.cli("log", "list")["records"], [])

    def test_exclusions(self):
        self.cli("profile", "set", "--exclude", "卧推")
        data = self.cli("plan", "--profile", "--exclude", "高位下拉")
        for session in data["week"]:
            for item in session["exercises"]:
                names = {item["exercise"], *item["alternatives"]}
                self.assertFalse(names & {"杠铃卧推", "高位下拉"})
        self.assertTrue(self.cli("plan", "--equipment", "bodyweight", "--focus", "back")["warnings"])

    def test_plan_matrix(self):
        for count, minutes, equipment, goal in itertools.product(
            range(1, 7), (20, 45, 60), training.CATALOG, ("general", "muscle", "strength", "fat-loss")
        ):
            spec = dict(
                days=count,
                minutes=minutes,
                equipment=equipment,
                goal=goal,
                level="experienced",
                focus=["chest", "back"],
            )
            plan = training.generate(spec, None, self.root)
            self.assertEqual(len(plan["week"]), count)
            self.assertEqual(len({s["weekday"] for s in plan["week"]}), count)
            for s in plan["week"]:
                self.assertLessEqual(s["estimated_minutes"], minutes)
                self.assertTrue(s["exercises"])
                for item in s["exercises"]:
                    self.assertGreaterEqual(item["sets"], 2)
                    if item["primary"] != "core":
                        self.assertIn(item["exercise"], training.CATALOG[equipment][item["primary"]])

    def test_end_to_end(self):
        self.cli(
            "profile",
            "set",
            "--adult",
            "yes",
            "--level",
            "beginner",
            "--days",
            4,
            "--minutes",
            40,
            "--equipment",
            "dumbbell",
            "--focus",
            "chest",
            "back",
        )
        yesterday = dt.date.today() - dt.timedelta(days=1)
        row = self.cli(
            "log",
            "add",
            "哑铃地板卧推",
            "--kg",
            24,
            "--reps",
            "12,10,9",
            "--rir",
            2,
            "--date",
            yesterday,
        )["record"]
        self.assertEqual(row["volume_kg"], 744)
        summary = self.cli("log", "summary")["current"]["exercises"]["哑铃地板卧推"]
        self.assertEqual((summary["sets"], summary["reps"]), (3, 31))
        plan = self.cli("plan", "--profile", "--history")
        self.assertEqual(plan["primary_sets"]["chest"], 6)
        self.assertEqual(plan["primary_sets"]["back"], 6)
        first = plan["week"][0]["exercises"][0]
        self.assertEqual(first["adjustment"]["last_id"], row["id"])
        self.assertEqual(first["adjustment"]["action"], "repeat")

    def test_progression(self):
        def add(days, weight, rir):
            date = dt.date.today() - dt.timedelta(days=days)
            self.cli(
                "log",
                "add",
                "杠铃卧推",
                "--date",
                date,
                "--kg",
                weight,
                "--reps",
                "12,12",
                "--rir",
                rir,
                "--apparatus",
                "杠铃",
                "--assisted",
                "no",
                "--rom",
                "触胸",
                "--rest-s",
                90,
                "--tempo",
                "2-0-1",
            )

        def advice():
            day = self.cli("plan", "--history")["week"][0]
            bench = next(e for e in day["exercises"] if e["exercise"] == "杠铃卧推")
            return bench["adjustment"]["action"]

        self.cli("checkin", "set", "--fatigue", 2)
        add(50, 60, 2)
        self.assertEqual(advice(), "baseline")
        add(14, 60, 2)
        self.assertEqual(advice(), "repeat")
        add(10, 60, 2)
        self.assertEqual(advice(), "consider_progression")
        add(5, 62.5, 2)
        self.assertEqual(advice(), "repeat")
        add(1, 62.5, 0)
        self.assertEqual(advice(), "hold")


if __name__ == "__main__":
    unittest.main()
