import copy
import json
import shutil
from unittest.mock import patch

from coach_fixture import ROOT, Sandbox

import evidence


class EvidenceTests(Sandbox):
    def setUp(self):
        super().setUp()
        (self.root / "references").mkdir()
        shutil.copy(ROOT / "references" / "claims.json", self.root / "references")
        self.card = evidence.catalog(self.root)["REST-STRENGTH"]
        self.paper = {k: self.card[k] for k in ("pmid", "title", "doi", "year")}
        self.paper["abstract"] = " sample ".join(self.card["anchors"])

    def file(self, value, name="input.json"):
        path = self.root / name
        path.write_text(json.dumps(value, ensure_ascii=False), "utf8")
        return path

    def test_offline(self):
        with patch.object(evidence.search_papers, "europepmc", side_effect=AssertionError):
            out = self.cli("evidence", "search", "卧推", "--level", "beginner")
            self.assertEqual(out["results"][0]["applicability"]["status"], "indirect")
            out = self.cli("evidence", "search", "REE", "--age", 79)
            self.assertEqual(out["results"][0]["applicability"]["status"], "indirect")
            out = self.cli("evidence", "search", "蛋白质")
            self.assertEqual(out["results"][0]["verification"]["status"], "not_checked")
        self.assertFalse((self.root / "data").exists())

    def test_live_mock(self):
        with (
            patch.object(evidence.search_papers, "europepmc", return_value=[self.paper]),
            patch.object(evidence.verify_citations, "check", return_value={"status": "verified"}),
        ):
            item = self.cli(
                "evidence",
                "check",
                "REST-STRENGTH",
                "--age",
                25,
                "--sex",
                "male",
                "--level",
                "experienced",
            )["results"][0]
            self.assertEqual(item["verification"]["status"], "located")
            self.assertEqual(item["applicability"]["status"], "criteria_match")
            item = self.cli("evidence", "check", "REST-STRENGTH", "--outcome", "肌肉厚度")["results"][0]
            self.assertEqual(item["applicability"]["status"], "indirect")
            bad = dict(self.card, id="TEST-CARD", claim="改成 13 分钟")
            self.assertEqual(evidence.check_one(bad, {})["status"], "numeric_mismatch")
            bad = dict(self.card, id="TEST-CARD", anchors=["not in this paper"])
            out = self.cli("evidence", "add", self.file(bad), "--save", rc=2)
            self.assertEqual(out["results"][0]["verification"]["status"], "anchor_mismatch")
            self.assertFalse((self.root / "data").exists())
            good = dict(self.card, id="TEST-CARD")
            self.cli("evidence", "add", self.file(good))
            self.assertFalse((self.root / "data").exists())
            self.cli("evidence", "add", self.file(good), "--save")
            self.cli("evidence", "add", self.file(good), "--save", rc=2)
            self.assertIn("TEST-CARD", evidence.catalog(self.root))

    def test_fail_closed(self):
        for patch_data, status in [
            ({"pmid": "1"}, "mismatch"),
            ({"retracted": True}, "excluded"),
            ({"study_type": "protocol"}, "excluded"),
            ({"abstract": ""}, "need_text"),
        ]:
            with (
                patch.object(
                    evidence.search_papers, "europepmc", return_value=[{**self.paper, **patch_data}]
                ),
                patch.object(evidence.verify_citations, "check", return_value={"status": "verified"}),
            ):
                self.assertEqual(evidence.check_one(self.card, {})["status"], status)
        with patch.object(evidence.search_papers, "europepmc", side_effect=TimeoutError()):
            self.assertEqual(evidence.check_one(self.card, {})["status"], "network_error")
        with (
            patch.object(evidence.search_papers, "europepmc", return_value=[self.paper]),
            patch.object(evidence.verify_citations, "check", return_value={"status": "partial"}),
        ):
            self.assertFalse(evidence.check_one(self.card, {})["passed"])

    def test_debate(self):
        pack = {
            "video": {"bvid": "BVdemo", "owner_mid": 101, "owner": "示例作者"},
            "subtitle": {"segments": [{"t": 10, "text": "这是第一个片段"}, {"t": 12, "text": "下一句"}]},
        }
        second = copy.deepcopy(pack)
        second["video"]["bvid"] = "BVnext"
        path = self.file({"videos": [pack, second]}, "pack.json")
        view = dict(
            bvid="BVdemo",
            second=10,
            stance="supports",
            excerpt="第一个片段下一句",
            source="transcript",
            summary="演示意见",
            context="模拟条件",
        )
        views = [
            view,
            dict(view, bvid="BVnext"),
            dict(view, second=90),
            dict(view, stance="opposes", source="comment", label="热评"),
        ]
        case = dict(
            proposition="示例问题",
            outcome="最大力量",
            views=views,
            evidence=[{"id": "REST-STRENGTH", "relation": "indirect", "why": "测试"}],
        )
        out = self.cli("debate", self.file(case), "--pack", path, "--mode", "socratic")
        self.assertEqual(out["located_author_accounts"], 1)
        self.assertEqual(out["located_clips"], 2)
        self.assertEqual(out["eligible_studies"], 0)
        self.assertFalse(out["reported_disagreement"])
        self.assertTrue(out["question"])
        self.assertEqual(out["views"][2]["status"], "excerpt_not_located")
        self.assertEqual(out["views"][3]["status"], "secondary")
        second["video"]["owner_mid"] = 102
        views[1]["stance"] = "opposes"
        path = self.file({"videos": [pack, second]}, "pack.json")
        out = self.cli("debate", self.file(case), "--pack", path)
        self.assertTrue(out["reported_disagreement"])
        self.assertEqual(out["located_author_accounts"], 2)

    def test_combined_decision(self):
        self.log(7)
        self.log(2, rest_s=None)
        self.cli("profile", "set", "--adult", "yes", "--level", "beginner")
        case = {
            "proposition": "两种休息安排表现不同",
            "outcome": "最大力量",
            "views": [
                {
                    "source": "user_report",
                    "label": "用户转述",
                    "stance": "supports",
                    "summary": "模拟观点",
                    "context": "示例条件",
                }
            ],
            "evidence": [{"id": "REST-STRENGTH", "relation": "supports", "why": "模拟解读"}],
        }
        with (
            patch.object(evidence.search_papers, "europepmc", return_value=[self.paper]) as network,
            patch.object(evidence.verify_citations, "check", return_value={"status": "verified"}),
        ):
            r = self.cli(
                "debate",
                self.file(case),
                "--exercise",
                "卧推",
                "--refresh",
                "--profile",
                "--mode",
                "socratic",
            )
        self.assertIn("休息", r["question"])
        self.assertNotIn("question", r["training_record"])
        self.assertEqual(r["eligible_studies"], 0)
        self.assertEqual(r["views"][0]["alignment"]["REST-STRENGTH"], "作者原话待核")
        network.assert_called_once_with("EXT_ID:26605807", 1)

    def test_batch_realign(self):
        other = dict(self.card, pmid="1234")
        with patch.object(
            evidence.search_papers,
            "europepmc",
            return_value=[{"pmid": "1234"}, {"pmid": "9999"}, self.paper],
        ) as service:
            cache = evidence.preload([self.card, self.card, other])
            self.assertEqual(cache, {"1234": {"pmid": "1234"}, self.card["pmid"]: self.paper})
            service.assert_called_once_with("EXT_ID:26605807 OR EXT_ID:1234", 2)

    def test_new_claims_schema_and_search(self):
        catalog = evidence.catalog(self.root)
        expected = {
            "CREATINE-SAFETY-DOSE": "肌酸",
            "ENERGY-DEFICIT-LM": "热量缺口",
            "RT-FREQUENCY": "训练频率",
            "CAFFEINE-PERFORMANCE": "咖啡因",
        }
        with patch.object(evidence.search_papers, "europepmc", side_effect=AssertionError):
            for claim_id, query in expected.items():
                with self.subTest(claim_id=claim_id, query=query):
                    self.assertIn(claim_id, catalog)
                    card = catalog[claim_id]
                    self.assertEqual(evidence.validate(card), card)
                    self.assertEqual(evidence.numbers(card["claim"]) - evidence.numbers(" ".join(card["anchors"])), set())
                    out = self.cli("evidence", "search", query)
                    ids = [r["card"]["id"] for r in out["results"]]
                    self.assertIn(claim_id, ids)
                    self.assertTrue(
                        all(r["verification"]["status"] == "not_checked" for r in out["results"])
                    )
                    # 未成年人群约束应判为 indirect
                    minor = self.cli("evidence", "search", query, "--age", 16)
                    hit = next(r for r in minor["results"] if r["card"]["id"] == claim_id)
                    self.assertEqual(hit["applicability"]["status"], "indirect")
                    # 成年人群应判为 criteria_match
                    adult = self.cli("evidence", "search", query, "--age", 28)
                    hit = next(r for r in adult["results"] if r["card"]["id"] == claim_id)
                    self.assertEqual(hit["applicability"]["status"], "criteria_match")
