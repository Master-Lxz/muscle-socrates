import json
from unittest.mock import patch
import sqlite3

from coach_fixture import Sandbox


class ImportTests(Sandbox):
    def file(self, data):
        path = self.root / "xunji.json"
        path.write_text(json.dumps(data, ensure_ascii=False), "utf-8-sig")
        return path

    def source(self, *items):
        return self.file(
            {"success": True, "res": {"trains": [{"datestr": self.date(), "movements": items}]}}
        )

    def test_preview_apply_dedup_and_replay(self):
        item = {
            "name": "杠铃卧推",
            "sets": [
                dict(done=False, weight="100", unit="kg", reps=5),
                dict(done=True, warmup=True, weight="30", unit="kg", reps=5),
                dict(done=True, weight="60", unit="kg", reps="10"),
                dict(done=True, weight="60", unit="kg", reps="9", rir=1),
            ],
        }
        path = self.source(item, item)
        data = self.cli("import", path)
        self.assertFalse((self.root / "data").exists())
        self.assertEqual(data["skipped_sets"], {"unfinished": 2, "warmup": 2})
        self.assertEqual(len(data["duplicates"]), 1)
        self.assertEqual(len(data["rows"][0]["sets"]), 2)
        self.assertEqual(data["rows"][0]["last_set_rir"], 1)
        self.cli("import", path, "--apply", "badtoken", rc=2)
        self.assertFalse((self.root / "data").exists())
        self.assertEqual(self.cli("import", path, "--apply", data["preview_token"])["written"], 1)
        self.cli("import", path, "--apply", data["preview_token"], rc=2)
        result = self.cli("import", path)
        self.assertEqual(result["new_records"], 0)
        record = self.cli("log", "list")["records"][0]
        self.assertEqual(record["volume_kg"], 1140)
        self.assertEqual(record["origin"], "xunji")

    def test_unfinished_ambiguous_and_mixed(self):
        path = self.source(
            dict(name="哑铃地板卧推", sets=[dict(done=True, weight_kg=12, reps=10)]),
            dict(name="俯卧撑", sets=[dict(done=True, selfWeight=True, reps="10")]),
            dict(name="划船", sets=[dict(done=True, weight="30", reps=10)]),
            dict(name="双动作", sets=[dict(done=True, items=[{}])]),
            dict(name="计时", sets=[dict(done=True, metrics={"distance": 44})]),
            dict(name="卧推", sets=[dict(weight_kg=40, reps="6")]),
        )
        self.assertEqual(len(self.cli("import", path)["errors"]), 5)
        args = ["import", path, "--dumbbell-basis", "per-hand-pair"]
        preview = self.cli(*args)
        self.assertEqual(preview["rows"][0]["sets"][0]["kg"], 24)
        self.assertIsNone(preview["rows"][1]["sets"][0]["kg"])
        self.cli(*args, "--apply", preview["preview_token"], rc=2)
        self.assertFalse((self.root / "data").exists())
        result = self.cli(*args, "--apply", preview["preview_token"], "--accept-partial")
        self.assertEqual(result["written"], 2)

    def test_csv_and_file_change(self):
        path = self.root / "train.csv"
        path.write_text(
            f"日期,动作,重量,单位,次数,器械,末组RIR\n{self.date()},卧推,100,lb,8,一号,\n"
            f"{self.date()},卧推,100,lb,7,一号,1\n",
            "utf8",
        )
        preview = self.cli("import", path)
        self.assertAlmostEqual(preview["rows"][0]["sets"][0]["kg"], 45.3592)
        self.assertEqual(preview["rows"][0]["context"], {"apparatus": "一号"})
        path.write_text(path.read_text("utf8").replace("100", "105"), "utf8")
        self.cli("import", path, "--apply", preview["preview_token"], rc=2)
        self.assertFalse((self.root / "data").exists())

    def test_transaction(self):
        path = self.source(
            *[dict(name=n, sets=[dict(done=True, weight_kg=60, reps=10)]) for n in ("卧推", "深蹲")]
        )
        data = self.cli("import", path)
        with patch("import_training.set_details", side_effect=[None, sqlite3.IntegrityError("mock")]):
            self.cli("import", path, "--apply", data["preview_token"], rc=2)
        self.assertEqual(self.cli("log", "list")["records"], [])

    def test_native_repeated(self):
        for index in range(2):
            self.cli("log", "add", "俯卧撑", "--bodyweight", "--reps", "10", "--allow-repeat")
        self.log(1)
        self.cli("profile", "set", "--weight-kg", 83)
        path = self.root / "workouts.json"
        self.cli("export", path)
        self.assertNotIn("weight_kg", path.read_text("utf8"))
        self.cli("export", path, rc=2)
        self.assertEqual(self.cli("import", path)["new_records"], 0)
        for i in (1, 2, 3):
            self.cli("log", "remove", i)
        token = self.cli("import", path)["preview_token"]
        self.assertEqual(self.cli("import", path, "--apply", token)["written"], 3)
        self.assertEqual(self.cli("import", path)["new_records"], 0)

    def test_ambiguous_units(self):
        data = self.source(dict(name="硬拉", sets=[dict(done=True, weight_kg=90, unit="lb", reps=4)]))
        preview = self.cli("import", data)
        self.assertEqual(preview["new_records"], 0)
        self.assertIn("单位", preview["errors"][0]["error"])
        self.assertFalse((self.root / "data").exists())

    def test_no_silent_today(self):
        path = self.root / "sample.csv"
        path.write_text("日期,动作,总重量kg,次数\n   ,硬拉,100,5\n", "utf8")
        self.cli("import", path, rc=2)
        self.assertFalse((self.root / "data").exists())
