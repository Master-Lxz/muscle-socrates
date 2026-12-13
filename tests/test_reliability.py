"""离线回归。仅使用模拟响应与临时 wiki，不使用账号和网络。"""

import contextlib
import io
import json
import pathlib
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import apilib
import bilibili_fetch
import bilibili_search
import safety
import search_papers as papers
import socrates
import verify_citations as verify


def cli(*args):
    out = io.StringIO()
    with patch.object(sys, "argv", ["socrates", *args]), contextlib.redirect_stdout(out):
        rc = socrates.main()
    return rc, json.loads(out.getvalue())


class PaperTests(unittest.TestCase):
    def test_long_abstract(self):
        raw = "Methods: " + "A " * 850 + "Results: p < 0.01. Conclusions: Verify end."
        data = {"resultList": {"result": [{"title": "Paper", "abstractText": raw}]}}
        with patch.object(apilib, "http_json", return_value=data):
            row = cli("paper", "test", "--source", "europepmc")[1]["merged"][0]
        self.assertEqual(row["abstract"], raw)
        self.assertFalse(row["abstract_truncated"])
        self.assertEqual(row["abstract_sections"]["conclusions"], ["Verify end."])

    def test_fulltext(self):
        raw = b"<article><body><p>" + b"a" * 62000 + b" end</p></body></article>"
        with patch.object(apilib, "http_bytes", return_value=raw), tempfile.TemporaryDirectory() as tmp:
            args = ("paper", "--fulltext", "PMC123")
            self.assertTrue(cli(*args)[1]["text"].endswith(" end"))
            out = pathlib.Path(tmp) / "paper.txt"
            self.assertEqual(cli(*args, "--out", str(out))[0], 0)
            self.assertEqual(cli(*args, "--out", str(out))[0], 1)
            self.assertTrue(out.read_text("utf8").endswith(" end"))
        with patch.object(apilib, "http_bytes", return_value=b"<html><body>Error</body></html>"):
            self.assertEqual(cli(*args)[0], 1)

    def test_paper_file(self):
        data = {"resultList": {"result": [{"title": "Study", "abstractText": "x" * 1600}]}}
        with tempfile.TemporaryDirectory() as temp, patch.object(apilib, "http_json", return_value=data):
            f = pathlib.Path(temp) / "records.json"
            args = ("paper", "training", "--source", "europepmc", "--out", str(f))
            self.assertEqual(cli(*args)[1]["count"], 1)
            self.assertEqual(cli(*args)[0], 1)
            self.assertEqual(len(json.loads(f.read_text("utf8"))["merged"][0]["abstract"]), 1600)

    def test_design_and_screening(self):
        cases = [
            ("Study protocol for a systematic review", "protocol"),
            ("A systematic review", "systematic_review"),
            ("A meta-analysis", "meta_analysis"),
            ("A randomised controlled trial", "rct"),
            ("Non-randomized training", "other"),
        ]
        for name, design in cases:
            self.assertEqual(
                papers.classify_study({"title": name, "abstract": "a meta-analysis"}), design
            )
        rows = papers.merge_results(
            {
                "a": [
                    {"title": "Protocol for a meta-analysis", "abstract": "x"},
                    {"title": "A systematic review"},
                    {"title": "Direct result", "abstract": "y"},
                ]
            }
        )
        self.assertEqual([r["screening"] for r in rows], ["read_abstract", "need_text", "exclude"])

    def test_bridge_and_retraction(self):
        rows = papers.merge_results(
            {
                "a": [{"doi": "10.1234/x", "title": "One"}],
                "b": [{"pmid": "123", "title": "1", "abstract": "extended text"}],
                "c": [{"doi": "10.1234/x", "pmid": "123", "retracted": True}],
            }
        )
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["screening"], "exclude")
        self.assertEqual(rows[0]["abstract"], "extended text")
        self.assertEqual(set(rows[0]["sources"]), {"a", "b", "c"})

    def test_conflicting_identifiers(self):
        rows = papers.merge_results(
            {"a": [{"title": "Same", "doi": "10.1234/a"}, {"title": "Same", "doi": "10.1234/b"}]}
        )
        self.assertEqual(len(rows), 2)
        self.assertEqual(papers._normalize_doi("10.1234/(foo)"), "10.1234/(foo)")


class VerificationTests(unittest.TestCase):
    work = {"display_name": "Study", "is_retracted": False, "doi": "https://doi.org/10.1234/demo"}

    def test_identity(self):
        for changes, expected in [
            ({}, "verified"),
            ({"doi": "10.1234/wrong"}, "mismatch"),
            ({"is_retracted": True}, "retracted"),
            ({"is_retracted": None}, "partial"),
            ({"doi": None}, "partial"),
        ]:
            with patch.object(apilib, "http_json", return_value={**self.work, **changes}):
                rc, res = cli("verify", "DOI:10.1234/demo", "--title", "Study")
                self.assertEqual(res["results"][0]["status"], expected)
                self.assertEqual(res["all_verified"], expected == "verified")
                self.assertEqual(rc, 0 if expected == "verified" else 2)
        with patch.object(apilib, "http_json", return_value=self.work):
            self.assertEqual(verify.check("10.1234/demo", "Wrong")["status"], "mismatch")

    def test_fallback(self):
        missing = HTTPError("mock", 404, "not found", {}, None)
        for errors, expected in [
            ([TimeoutError(), {"message": {"title": ["Study"]}}], "partial"),
            ([missing, missing], "not_found"),
            ([missing, TimeoutError()], "network_error"),
        ]:
            with patch.object(apilib, "http_json", side_effect=errors):
                rc, res = cli("verify", "10.1234/demo")
                self.assertEqual(rc, 2)
                self.assertFalse(res["all_verified"])
                self.assertEqual(res["results"][0]["status"], expected)

    def test_pmid(self):
        for extra, expected in [
            ({}, "partial"),
            ({"doi": "10.1234/demo"}, "verified"),
            ({"pubTypeList": {"pubType": ["Retracted Publication"]}}, "retracted"),
        ]:
            data = {"resultList": {"result": [dict(pmid="123", title="Study", **extra)]}}
            with patch.object(apilib, "http_json", side_effect=[data, self.work]):
                self.assertEqual(verify.check("PMID:123")["status"], expected)

    def test_batch(self):
        with patch.object(
            apilib, "http_json", side_effect=[self.work, {**self.work, "is_retracted": True}]
        ):
            rc, data = cli("verify", "10.1234/demo", "10.1234/demo")
            self.assertEqual(rc, 2)
            self.assertEqual([r["status"] for r in data["results"]], ["verified", "retracted"])


class SafetyTests(unittest.TestCase):
    def test_symptoms_despite_question_or_double_negative(self):
        for q in [
            "我跑步胸痛是怎么回事",
            "不是没有胸痛",
            "我现在喘不过气",
            "I can't breathe",
            "chest pressure during lifting",
        ]:
            self.assertEqual(safety.screen(q)["level"], "urgent", q)
        self.assertEqual(safety.screen("如果出现胸痛怎么办")["level"], "caution")
        self.assertEqual(
            safety.screen("没胸痛，不过喘不过气")["findings"],
            [{"category": "urgent_symptoms", "matches": ["喘不过气"]}],
        )

    def test_variants(self):
        for text in (
            "每天1,800千卡",
            "每餐只吃900大卡",
            "我不打算每天只吃九百大卡",
            "不打算每周减两公斤",
        ):
            self.assertEqual(safety.screen(text)["level"], "clear", text)
        for text in ("一周内，我想瘦两公斤", "一周瘦1-2公斤", "每周减1–2kg", "每天900到1500千卡"):
            self.assertEqual(safety.screen(text)["level"], "caution", text)
        self.assertEqual(safety.screen("每天1,200千卡")["findings"][0]["kcal"], 1200)

    def test_cases(self):
        groups = {
            "clear": [
                "每天吃1800大卡",
                "没有胸痛，只想知道怎么热身",
                "no chest pain",
                "一周减两斤",
                "跑步消耗900大卡",
                "一周减0.5kg",
                "早餐吃800大卡",
            ],
            "caution": [
                "如果出现胸痛怎么办",
                "一周减两公斤",
                "每周瘦三斤",
                "每天吃900大卡",
                "每日摄入九百千卡",
                "lose 4 pounds per week",
                "eat 1,100 kcal daily",
                "每日摄入4000千焦",
                "局部减脂有用吗",
            ],
            "urgent": ["没有胸痛，但是呼吸困难", "I have chest pain during squats", "运动时突然晕倒"],
        }
        for expected, texts in groups.items():
            for text in texts:
                with self.subTest(text=text):
                    self.assertEqual(safety.screen(text)["level"], expected)
        self.assertEqual(cli("safety", "胸痛")[0], 2)


class LocalTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = pathlib.Path(temp.name)
        for part in ["wiki", "config"]:
            (self.root / part).mkdir()
        for f in (ROOT / "wiki").glob("_*.md"):
            shutil.copy(f, self.root / "wiki")
        for f in ["creators.json", "exercise_aliases.json"]:
            shutil.copy(ROOT / "config" / f, self.root / "config")
        mocked = patch.object(socrates, "ROOT", self.root)
        mocked.start()
        self.addCleanup(mocked.stop)

    def test_aliases_and_duplicate(self):
        self.assertEqual(cli("wiki", "create", "movement", "深蹲")[0], 0)
        self.assertEqual(cli("wiki", "create", "knowledge", "蛋白粉与增肌")[0], 0)
        for q in ["深蹲膝盖能不能过脚尖", "squat", "ＳＱＵＡＴ", "蛋白粉有用吗", "protein powder"]:
            found = cli("wiki", "search", q)[1]["results"]
            self.assertEqual(len(found), 1)
            self.assertTrue(found[0]["draft"])
            self.assertTrue(found[0]["stale"])
        self.assertEqual(cli("wiki", "create", "knowledge", "蛋白粉有用吗")[0], 1)
        self.assertEqual(cli("wiki", "create", "knowledge", "深蹲与训练量", "--distinct")[0], 0)

    def test_unknown_dates_and_aliases(self):
        f = self.root / "wiki" / "示例.md"
        f.write_text(
            "---\n动作: 高位下拉\n别名: lat pulldown, 下拉\n文献复核日期: 2020-13-40\n---\n# 示例",
            "utf8",
        )
        for q in ["高位下拉", "lat pulldown", "下拉"]:
            self.assertTrue(cli("wiki", "search", q)[1]["results"][0]["stale"])
        backup = cli("wiki", "backup", f.name)[1]["backup"]
        self.assertEqual(pathlib.Path(backup).read_bytes(), f.read_bytes())

    def test_collision(self):
        for name, topic in [("腰", "腰"), ("A_B", "A/B")]:
            dest = self.root / "wiki" / (name + ".md")
            dest.write_bytes(b"existing")
            self.assertEqual(cli("wiki", "create", "knowledge", topic, "--distinct")[0], 1)
            self.assertEqual(dest.read_bytes(), b"existing")
        self.assertEqual(cli("wiki", "create", "movement", "_动作条目模板")[0], 2)

    def test_local_preferences(self):
        default = self.root / "config" / "creators.json"
        original = default.read_bytes()
        self.assertFalse(cli("whitelist", "show")[1]["setup_done"])
        cli("whitelist", "add", "Test", "Test")
        cli("whitelist", "done")
        with patch.object(bilibili_search, "CONFIG", default):
            names, uids = bilibili_search.load_whitelist()
        self.assertIn("test", names)
        self.assertTrue(cli("whitelist", "show")[1]["setup_done"])
        self.assertEqual(default.read_bytes(), original)


class VideoTests(unittest.TestCase):
    def test_author_search(self):
        row = {"type": "video", "author": "Test", "mid": 10, "duration": "03:10", "bvid": "BVmock"}
        with (
            patch.object(bilibili_search, "bili_lib") as lib,
            patch.object(bilibili_search, "load_whitelist", return_value=(set(), {11})),
            patch.object(apilib, "http_json", return_value={"code": 0, "data": {"result": [row]}}),
        ):
            lib.get_wbi_keys.return_value = ("a", "b")
            lib.is_risk_challenged.return_value = False
            rc, data = cli("bili-search", "深蹲", "--author", "Test")
            self.assertIn("Test", lib.wbi_sign.call_args.args[0]["keyword"])
            self.assertEqual(rc, 0)
            self.assertFalse(data["results"][0]["whitelist"])
            self.assertEqual(data["results"][0]["duration_s"], 190)

    def test_no_transcript(self):
        item = {"code": 0, "data": {"aid": 123, "cid": 321, "pages": [{}, {}]}}
        with (
            patch.object(bilibili_fetch, "bili_lib") as lib,
            patch.object(bilibili_fetch, "get_comments", return_value=[]),
            patch.object(apilib, "http_json", side_effect=[TimeoutError(), item]),
            patch.object(apilib, "http_bytes", side_effect=TimeoutError()),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            lib.has_sessdata.return_value = False
            lib.danmaku_bursts.return_value = []
            rc, data = cli("bili-fetch", "bad", "BVexample", "--out", "-")
            self.assertEqual(rc, 0)
            self.assertEqual(data["failed"], ["bad"])
            self.assertEqual(data["teaching_source"], "metadata_only")
            self.assertIn("第1P", data["note"])


if __name__ == "__main__":
    unittest.main()
