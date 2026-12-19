"""动作别名与排除族离线回归测试。确保高频动作可映射且绝不误合并不同器械或变式。"""

from __future__ import annotations

import json
import unittest

from coach_fixture import ROOT, Sandbox

import training
import workout_log


class AliasTests(Sandbox):
    def setUp(self):
        super().setUp()
        self.aliases = workout_log.alias_map(self.root)
        self.raw = json.loads((self.root / "config" / "exercise_aliases.json").read_text("utf8"))

    def canon(self, name):
        return workout_log.canonical(name, self.aliases)

    def test_alias_map_loads_cleanly_and_excludes_knowledge_keys(self):
        for term in ("减脂", "增肌", "蛋白粉", "肌酸"):
            self.assertIn(term, self.raw)
            self.assertNotIn(term.casefold(), self.aliases)
        self.assertGreaterEqual(len(self.raw), 55)

    def test_all_catalog_exercises_present_and_self_canonical(self):
        catalog_names = {
            name
            for equipment_map in training.CATALOG.values()
            for names in equipment_map.values()
            for name in names
        }
        catalog_names.update({"死虫式", "鸟狗式"})
        for name in sorted(catalog_names):
            with self.subTest(exercise=name):
                self.assertIn(name, self.raw)
                self.assertEqual(self.canon(name), name)

    def test_high_frequency_synonyms(self):
        cases = {
            "罗马尼亚硬拉": ["RDL", "rdl", "Romanian deadlift", "romanian deadlifts"],
            "哑铃罗马尼亚硬拉": ["dumbbell RDL", "DB RDL", "dumbbell romanian deadlift", "DB romanian deadlift"],
            "杠铃罗马尼亚硬拉": ["barbell RDL", "BB RDL", "barbell romanian deadlift"],
            "弹力带罗马尼亚硬拉": ["band RDL", "banded RDL", "resistance band RDL"],
            "传统硬拉": ["conventional deadlift", "traditional deadlift"],
            "高位下拉": ["lat pulldown", "lat pull-down", "pulldown", "cable lat pulldown"],
            "坐姿绳索划船": ["seated cable row", "cable row", "绳索划船", "低位绳索划船"],
            "坐姿划船": ["seated row", "seated rows"],
            "哑铃划船": ["dumbbell row", "DB row"],
            "俯身哑铃划船": ["bent-over dumbbell row", "bent over dumbbell row", "DB bent-over row", "哑铃俯身划船"],
            "单臂哑铃划船": ["single-arm dumbbell row", "one-arm dumbbell row", "one-arm DB row", "哑铃单臂划船"],
            "胸托划船": ["chest-supported row", "chest supported row"],
            "杠铃划船": ["barbell row", "BB row", "bent-over barbell row", "俯身杠铃划船"],
            "上斜哑铃卧推": ["incline dumbbell bench press", "incline DB press", "incline dumbbell press", "上斜哑铃推胸"],
            "上斜杠铃卧推": ["incline barbell bench press", "incline BB press", "incline barbell press", "上斜杠铃推胸"],
            "坐姿器械推胸": ["chest press machine", "seated chest press", "machine chest press", "器械推胸"],
            "侧平举": ["lateral raise", "lateral raises", "side lateral raise"],
            "哑铃侧平举": ["dumbbell lateral raise", "DB lateral raise", "dumbbell side raise"],
            "绳索侧平举": ["cable lateral raise", "cable side raise", "龙门架侧平举"],
            "弹力带侧平举": ["band lateral raise", "resistance band lateral raise"],
            "腿举": ["leg press", "leg press machine", "倒蹬", "倒蹬机"],
            "保加利亚分腿蹲": ["Bulgarian split squat", "BSS", "保加利亚蹲"],
            "坐姿腿弯举": ["seated leg curl", "seated hamstring curl"],
            "俯卧腿弯举": ["lying leg curl", "prone leg curl", "俯身腿弯举"],
            "腿屈伸": ["leg extension", "seated leg extension"],
            "双杠臂屈伸": ["dips", "dip", "parallel bar dips"],
            "哑铃过顶臂屈伸": ["dumbbell overhead triceps extension", "DB overhead triceps extension", "哑铃颈后臂屈伸"],
            "绳索下压": ["triceps pushdown", "cable pushdown", "cable triceps pushdown", "三头下压", "龙门架下压"],
            "面拉": ["face pull", "cable face pull", "绳索面拉"],
            "坐姿哑铃推举": ["seated DB shoulder press", "seated dumbbell shoulder press", "坐姿哑铃肩推"],
            "站姿哑铃推举": ["standing DB shoulder press", "standing dumbbell shoulder press", "站姿哑铃肩推"],
            "杠铃推举": ["OHP", "military press", "barbell overhead press", "barbell shoulder press", "杠铃肩推"],
            "哑铃弯举": ["dumbbell curl", "DB curl", "dumbbell bicep curl"],
            "绳索弯举": ["cable curl", "cable bicep curl", "龙门架弯举"],
            "锤式弯举": ["hammer curl", "dumbbell hammer curl", "DB hammer curl", "对握弯举"],
            "杠铃弯举": ["barbell curl", "BB curl", "barbell bicep curl"],
            "高脚杯深蹲": ["goblet squat", "酒杯深蹲"],
            "杠铃臀推": ["barbell hip thrust", "BB hip thrust"],
            "臀桥": ["glute bridge", "徒手臀桥"],
        }
        for target, inputs in cases.items():
            for raw_name in inputs:
                with self.subTest(target=target, raw_name=raw_name):
                    self.assertEqual(self.canon(raw_name), target)

    def test_variants_never_mismerge(self):
        groups = [
            ["bench press", "barbell bench press", "dumbbell bench press", "incline dumbbell bench press", "incline barbell bench press", "smith machine bench press"],
            ["deadlift", "conventional deadlift", "RDL", "barbell RDL", "dumbbell RDL", "band RDL"],
            ["lat pulldown", "pull-up"],
            ["row", "seated row", "seated cable row", "dumbbell row", "bent-over dumbbell row", "single-arm dumbbell row", "chest-supported row", "barbell row"],
            ["lateral raise", "dumbbell lateral raise", "cable lateral raise", "band lateral raise"],
            ["biceps curl", "dumbbell curl", "cable curl", "hammer curl", "barbell curl"],
            ["triceps pushdown", "dips", "dumbbell overhead triceps extension"],
            ["overhead press", "seated DB shoulder press", "standing DB shoulder press", "OHP", "band overhead press"],
            ["seated leg curl", "lying leg curl", "leg extension"],
            ["squat", "barbell squat", "bodyweight squat", "goblet squat", "Bulgarian split squat"],
            ["hip thrust", "barbell hip thrust", "glute bridge", "dumbbell glute bridge", "single-leg glute bridge"],
        ]
        for group in groups:
            mapped = [self.canon(name) for name in group]
            with self.subTest(group=group):
                self.assertEqual(len(set(mapped)), len(group), mapped)

    def test_family_exclusions_downward_only(self):
        self.assertTrue(
            {"传统硬拉", "罗马尼亚硬拉", "杠铃罗马尼亚硬拉", "哑铃罗马尼亚硬拉", "弹力带罗马尼亚硬拉"}
            <= workout_log.exclusions(["硬拉"], self.aliases)
        )
        rdl_excl = workout_log.exclusions(["RDL"], self.aliases)
        self.assertTrue({"罗马尼亚硬拉", "杠铃罗马尼亚硬拉", "哑铃罗马尼亚硬拉", "弹力带罗马尼亚硬拉"} <= rdl_excl)
        self.assertNotIn("硬拉", rdl_excl)
        self.assertNotIn("传统硬拉", rdl_excl)

        db_rdl_excl = workout_log.exclusions(["DB RDL"], self.aliases)
        self.assertEqual(db_rdl_excl, {"哑铃罗马尼亚硬拉"})

        seated_row_excl = workout_log.exclusions(["坐姿划船"], self.aliases)
        self.assertTrue({"坐姿划船", "坐姿绳索划船"} <= seated_row_excl)
        self.assertNotIn("俯身哑铃划船", seated_row_excl)
        self.assertNotIn("胸托划船", seated_row_excl)

        db_row_excl = workout_log.exclusions(["dumbbell row"], self.aliases)
        self.assertTrue({"哑铃划船", "俯身哑铃划船", "单臂哑铃划船"} <= db_row_excl)
        self.assertNotIn("坐姿绳索划船", db_row_excl)

        row_excl = workout_log.exclusions(["row"], self.aliases)
        self.assertTrue(
            {"坐姿划船", "坐姿绳索划船", "俯身哑铃划船", "单臂哑铃划船", "胸托划船", "杠铃划船", "脚踩弹力带俯身划船"}
            <= row_excl
        )

        bench_excl = workout_log.exclusions(["bench press"], self.aliases)
        self.assertIn("上斜杠铃卧推", bench_excl)
        self.assertIn("上斜哑铃卧推", bench_excl)
        self.assertNotIn("上斜杠铃卧推", workout_log.exclusions(["incline DB press"], self.aliases))

        self.assertTrue(
            {"哑铃侧平举", "绳索侧平举", "弹力带侧平举"}
            <= workout_log.exclusions(["lateral raise"], self.aliases)
        )
        self.assertTrue(
            {"哑铃弯举", "绳索弯举", "锤式弯举", "杠铃弯举", "弹力带弯举"}
            <= workout_log.exclusions(["biceps curl"], self.aliases)
        )
        self.assertTrue(
            {"坐姿哑铃推举", "站姿哑铃推举", "杠铃推举", "弹力带推举"}
            <= workout_log.exclusions(["overhead press"], self.aliases)
        )

    def test_plan_exclude_and_log_aggregation(self):
        plan = self.cli("plan", "--equipment", "gym", "--exclude", "RDL", "杠铃卧推")
        planned = {
            name
            for day in plan["week"]
            for item in day["exercises"]
            for name in (item["exercise"], *item["alternatives"])
        }
        self.assertNotIn("哑铃罗马尼亚硬拉", planned)
        self.assertNotIn("杠铃卧推", planned)
        self.assertIn("上斜哑铃卧推", planned)
        self.assertIn("坐姿器械推胸", planned)

        today = self.date()
        self.cli("log", "add", "deadlift", "--date", today, "--kg", 100, "--reps", "5")
        self.cli("log", "add", "RDL", "--date", today, "--kg", 70, "--reps", "8")
        self.cli("log", "add", "DB RDL", "--date", today, "--kg", 40, "--reps", "10")
        self.cli("log", "add", "Romanian deadlift", "--date", today, "--kg", 75, "--reps", "8")
        summary = self.cli("log", "summary", "--days", 7)["current"]["exercises"]
        self.assertEqual(set(summary), {"硬拉", "罗马尼亚硬拉", "哑铃罗马尼亚硬拉"})
        self.assertEqual(summary["硬拉"]["sets"], 1)
        self.assertEqual(summary["罗马尼亚硬拉"]["sets"], 2)
        self.assertEqual(summary["哑铃罗马尼亚硬拉"]["sets"], 1)

    def test_reverse_lunge_excludes_dumbbell_reverse_lunge(self):
        excl = workout_log.exclusions(["reverse lunge"], self.aliases)
        self.assertTrue({"反向弓步", "哑铃反向弓步"} <= excl)
        plan = self.cli("plan", "--equipment", "dumbbell", "--exclude", "reverse lunge")
        planned = {
            name
            for day in plan["week"]
            for item in day["exercises"]
            for name in (item["exercise"], *item["alternatives"])
        }
        self.assertNotIn("哑铃反向弓步", planned)

    def test_legacy_alias_records_query_summary_compare_review_and_report(self):
        import sqlite3

        d1 = self.date(3)
        d2 = self.date(1)
        # 先通过新版写入一条“罗马尼亚硬拉”建库，再直接插入一条旧版名称“RDL”的历史记录
        self.cli(
            "log", "add", "罗马尼亚硬拉",
            "--date", d2, "--kg", 70, "--reps", "8,8", "--rir", 2,
            "--apparatus", "barbell", "--assisted", "no", "--rom", "full", "--rest-s", 120, "--tempo", "2-1-1",
        )
        db = sqlite3.connect(self.root / "data" / "coach.sqlite3")
        try:
            cur = db.execute(
                "INSERT INTO workouts (day, exercise, sets_json, last_rir) VALUES (?, ?, ?, ?)",
                (d1, "RDL", json.dumps([{"kg": 70.0, "reps": 8}, {"kg": 70.0, "reps": 8}]), 2.0),
            )
            legacy_id = cur.lastrowid
            db.execute(
                "INSERT INTO workout_details (workout_id, context, origin, source_key) VALUES (?, ?, ?, ?)",
                (legacy_id, json.dumps({"apparatus": "barbell", "assisted": "no", "rom": "full", "rest_s": 120, "tempo": "2-1-1"}), "manual", None),
            )
            db.commit()
        finally:
            db.close()

        # 新名与旧名查询均命中全部两条
        by_canon = self.cli("log", "list", "--days", 7, "--exercise", "罗马尼亚硬拉")["records"]
        by_legacy = self.cli("log", "list", "--days", 7, "--exercise", "RDL")["records"]
        self.assertEqual(len(by_canon), 2)
        self.assertEqual([r["id"] for r in by_canon], [r["id"] for r in by_legacy])

        # 汇总（过滤与全量）均合并到规范名“罗马尼亚硬拉”
        filtered_sum = self.cli("log", "summary", "--days", 7, "--exercise", "罗马尼亚硬拉")["current"]["exercises"]
        all_sum = self.cli("log", "summary", "--days", 7)["current"]["exercises"]
        self.assertEqual(set(filtered_sum), {"罗马尼亚硬拉"})
        self.assertEqual(filtered_sum["罗马尼亚硬拉"]["sets"], 4)
        self.assertEqual(set(all_sum), {"罗马尼亚硬拉"})
        self.assertEqual(all_sum["罗马尼亚硬拉"]["sets"], 4)

        # compare / review / report 均识别旧名与新名为同一动作
        cmp_res = self.cli("log", "compare", by_canon[0]["id"], by_canon[1]["id"])
        self.assertEqual(cmp_res["comparison"]["status"], "comparable")

        rev_res = self.cli("review", "罗马尼亚硬拉", "--days", 7)
        self.assertEqual(rev_res["count"], 2)
        self.assertEqual(rev_res["status"], "observed")

        rep_res = self.cli("report", "week", "--periods", 2, "--exercise", "罗马尼亚硬拉")
        total_sets = sum(p["sets"] for p in rep_res["periods"])
        self.assertEqual(total_sets, 4)


if __name__ == "__main__":
    unittest.main()
