"""回归测试：--compact 单行 JSON 输出、入口按需加载契约与 Markdown 零断链校验。"""

from __future__ import annotations

import contextlib
import io
import json
import pathlib
import re
import shutil
import sys
import unittest
from unittest.mock import patch

from coach_fixture import ROOT, Sandbox

import apilib
import bilibili_fetch
import bilibili_search
import coach
import search_papers
import socrates
import verify_citations


def _slugify(heading: str) -> str:
    text = re.sub(r"`([^`]+)`", r"\1", heading)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = text.strip().casefold()
    text = re.sub(r"[^\w\s-]", "", text, flags=re.UNICODE)
    return re.sub(r"\s+", "-", text)


def _anchors(path: pathlib.Path) -> set[str]:
    text = path.read_text("utf-8-sig", errors="replace")
    return {_slugify(m.group(1)) for m in re.finditer(r"(?m)^#{1,6}\s+(.+?)\s*$", text)}


class CompactFlagTests(Sandbox):
    def run_raw(self, *args: str) -> tuple[int, str]:
        buf = io.StringIO()
        with patch.object(sys, "argv", ["socrates.py", *args]), contextlib.redirect_stdout(buf):
            code = socrates.main()
        return code, buf.getvalue()

    def assert_compact_equivalent(self, *cmd: str, expected_rc: int = 0, expect_smaller: bool = True):
        rc_def, out_def = self.run_raw(*cmd)
        rc_pre, out_pre = self.run_raw("--compact", *cmd)
        rc_post, out_post = self.run_raw(*cmd, "--compact")

        self.assertEqual(rc_def, expected_rc, (cmd, out_def))
        self.assertEqual(rc_pre, expected_rc, (cmd, out_pre))
        self.assertEqual(rc_post, expected_rc, (cmd, out_post))
        self.assertEqual(out_pre, out_post, f"--compact 前后置输出不一致: {cmd}")

        data_def = json.loads(out_def)
        data_cmp = json.loads(out_pre)
        self.assertEqual(data_def, data_cmp, f"JSON 内容不等价: {cmd}")
        self.assertEqual(len(out_pre.splitlines()), 1, f"--compact 必须为单行输出: {cmd}")

        def_bytes = len(out_def.rstrip("\r\n").encode("utf-8"))
        cmp_bytes = len(out_pre.rstrip("\r\n").encode("utf-8"))
        if expect_smaller:
            self.assertLess(cmp_bytes, def_bytes, f"--compact 字节数应小于默认输出: {cmd}")
        return data_cmp, def_bytes, cmp_bytes

    def test_plan_status_safety_nutrition_evidence_wiki_whitelist(self):
        (self.root / "references").mkdir()
        shutil.copy(ROOT / "references" / "claims.json", self.root / "references" / "claims.json")
        shutil.copy(ROOT / "config" / "creators.json", self.root / "config" / "creators.json")
        wiki_dir = self.root / "wiki"
        wiki_dir.mkdir()
        (wiki_dir / "肌酸与力量.md").write_text(
            "---\n主题: 肌酸与力量\n别名: creatine, 肌酸\n状态: 草稿\n更新日期: 2026-01-01\n---\n# 肌酸与力量\n测试条目。\n",
            encoding="utf-8",
        )

        self.assert_compact_equivalent("plan", "--goal", "muscle", "--days", "3", "--equipment", "gym")
        self.assert_compact_equivalent("status", "--offline")
        self.assert_compact_equivalent("safety", "今天深蹲膝盖有点酸")
        self.assert_compact_equivalent(
            "nutrition", "--age", "25", "--height-cm", "175", "--weight-kg", "70", "--sex", "male", "--activity", "1.5"
        )
        self.assert_compact_equivalent("evidence", "search", "休息", "--level", "beginner")
        self.assert_compact_equivalent("wiki", "list")
        self.assert_compact_equivalent("wiki", "search", "肌酸")
        self.assert_compact_equivalent("whitelist", "show")

        # 嵌套子命令中间位置也必须兼容
        rc_mid, out_mid = self.run_raw("wiki", "--compact", "search", "肌酸")
        rc_end, out_end = self.run_raw("wiki", "search", "肌酸", "--compact")
        self.assertEqual(rc_mid, 0)
        self.assertEqual(rc_mid, rc_end)
        self.assertEqual(out_mid, out_end)
        self.assertEqual(len(out_mid.splitlines()), 1)

    def test_log_commands_compact(self):
        self.log(2, reps="10,9,7", kg=60, rir=1, exercise="卧推")
        self.assert_compact_equivalent("log", "list", "--days", "7")
        self.assert_compact_equivalent("log", "summary", "--days", "7")

        # log add 在 --compact 前后置下均有效且保留全部字段
        rc_pre, out_pre = self.run_raw("--compact", "log", "add", "深蹲", "--kg", "80", "--reps", "5,5,5", "--rir", "2")
        rc_post, out_post = self.run_raw("log", "add", "硬拉", "--kg", "100", "--reps", "5", "--rir", "2", "--compact")
        self.assertEqual((rc_pre, rc_post), (0, 0))
        self.assertEqual(len(out_pre.splitlines()), 1)
        self.assertEqual(len(out_post.splitlines()), 1)
        pre_data = json.loads(out_pre)
        post_data = json.loads(out_post)
        self.assertEqual(pre_data["code"], 0)
        self.assertEqual(post_data["code"], 0)
        self.assertEqual(pre_data["record"]["exercise"], "深蹲")
        self.assertEqual(post_data["record"]["exercise"], "硬拉")

    def test_version_and_double_dash_positional(self):
        buf = io.StringIO()
        with (
            patch.object(sys, "argv", ["socrates.py", "--version"]),
            contextlib.redirect_stdout(buf),
            self.assertRaises(SystemExit) as ctx,
        ):
            socrates.main()
        self.assertEqual(ctx.exception.code, 0)
        self.assertIn("muscle-socrates", buf.getvalue())

        rc, out = self.run_raw("safety", "--", "--compact")
        self.assertEqual(rc, 0)
        self.assertGreater(len(out.splitlines()), 1, "-- 后的 --compact 应作为位置参数而非选项")
        self.assertIn("level", json.loads(out))

    def test_error_branches_and_forwarded_compact(self):
        # paper error branch
        self.assert_compact_equivalent("paper", expected_rc=1)
        self.assert_compact_equivalent("paper", "creatine", "--max", "999", expected_rc=2)
        self.assert_compact_equivalent("paper", "(protein", expected_rc=2)
        # verify error branch (--title with multiple ids)
        self.assert_compact_equivalent("verify", "--title", "demo", "12345", "67890", expected_rc=2)
        # douyin error branch
        self.assert_compact_equivalent("douyin", "to-playwright", expected_rc=1)

        # verify forwarding to search_papers / verify_citations / bili_search / bili_fetch
        with patch.object(search_papers, "main", return_value=0) as m_paper:
            rc, _ = self.run_raw("--compact", "paper", "creatine", "--max", "3")
            self.assertEqual(rc, 0)
            self.assertIn("--compact", m_paper.call_args[0][0])

        with patch.object(verify_citations, "verify", return_value=0) as m_verify:
            rc, _ = self.run_raw("verify", "12345", "--compact")
            self.assertEqual(rc, 0)
            self.assertTrue(m_verify.call_args.kwargs["compact"])

        with patch.object(bilibili_search, "main", return_value=0) as m_bs:
            rc, _ = self.run_raw("--compact", "bili-search", "深蹲")
            self.assertEqual(rc, 0)
            self.assertIn("--compact", m_bs.call_args[0][0])

        with patch.object(bilibili_fetch, "main", return_value=0) as m_bf:
            rc, _ = self.run_raw("bili-fetch", "BV1xx411c7mD", "--compact")
            self.assertEqual(rc, 0)
            self.assertIn("--compact", m_bf.call_args[0][0])

        # 新增 --compact 不得破坏既有子命令选项缩写（如 --com -> --comments）
        with patch.object(bilibili_fetch, "main", return_value=0) as m_bf:
            rc, _ = self.run_raw("bili-fetch", "BV1xx411c7mD", "--com", "101")
            self.assertEqual(rc, 0)
            forwarded = m_bf.call_args[0][0]
            self.assertIn("--comments", forwarded)
            self.assertIn("101", forwarded)
            self.assertNotIn("--compact", forwarded)

        with patch.object(bilibili_fetch, "main", return_value=0) as m_bf:
            rc, _ = self.run_raw("bili-fetch", "BV1xx411c7mD", "--com", "101", "--compact")
            self.assertEqual(rc, 0)
            forwarded = m_bf.call_args[0][0]
            self.assertIn("--comments", forwarded)
            self.assertIn("101", forwarded)
            self.assertIn("--compact", forwarded)

        # coach.execute preserves allow_nan=False in compact mode
        with self.assertRaises(ValueError):
            apilib.format_json({"x": float("nan")}, compact=True, allow_nan=False)
        with patch.object(coach, "calculate", return_value={"bad": float("nan")}):
            buf = io.StringIO()
            args = type("Args", (), {"cmd": "plan", "compact": True})()
            with contextlib.redirect_stdout(buf):
                rc = coach.execute(args, self.root)
            self.assertEqual(rc, 2)
            self.assertEqual(len(buf.getvalue().splitlines()), 1)


class EntryDocContractTests(unittest.TestCase):
    def test_all_local_markdown_links_and_anchors_valid(self):
        mds = [
            ROOT / "SKILL.md",
            ROOT / "README.md",
            *sorted((ROOT / "references").glob("*.md")),
        ]
        checked = 0
        broken = []
        for md in mds:
            text = md.read_text("utf-8-sig", errors="replace")
            for _, href in re.findall(r"\[([^\]]+)\]\(([^)]+)\)", text):
                if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", href) or href.startswith("mailto:"):
                    continue
                checked += 1
                file_part, _, frag = href.partition("#")
                target = (md.parent / file_part).resolve() if file_part else md.resolve()
                if not target.exists():
                    broken.append((md.name, href, "missing file"))
                elif frag and target.suffix.lower() == ".md" and _slugify(frag) not in _anchors(target):
                    broken.append((md.name, href, "missing anchor"))
        self.assertGreater(checked, 0)
        self.assertEqual(broken, [], f"发现断链或无效锚点: {broken}")

    def test_skill_md_preserves_core_contracts_and_reduces_fast_path_size(self):
        skill = (ROOT / "SKILL.md").read_text("utf-8")
        # Frontmatter trigger words and negative boundaries
        self.assertTrue(skill.startswith("---\nname: muscle-socrates\ndescription: "))
        for token in (
            "protein powder",
            "whey",
            "creatine",
            "squat",
            "bench press",
            "deadlift",
            "hypertrophy",
            "fat loss",
            "workout log",
            "普通睡眠问题、疾病诊断、非健身语境的同名词不触发",
            'python "<技能根>/scripts/socrates.py" status --offline',
            "--compact",
            "references/evidence.md#安全边界",
            "references/knowledge.md",
            "references/evidence.md",
            "references/evidence-deep.md",
            "references/coaching.md",
            "## 引用与知识库",
            "verified",
            "wiki search",
            "登录链接和二维码仅供本人在本机操作",
            "credentials/",
            "健康数据禁入 wiki",
            "个人病史",
            "离线",
            "撤稿",
        ):
            self.assertIn(token, skill, f"SKILL.md 缺少关键契约项: {token}")

        # 快答入口 (SKILL.md + references/knowledge.md) 相对改前基线 16394B 至少下降 40%
        fast_bytes = len((ROOT / "SKILL.md").read_bytes()) + len(
            (ROOT / "references" / "knowledge.md").read_bytes()
        )
        self.assertLessEqual(fast_bytes, int(16394 * 0.60), f"快答入口仍偏大: {fast_bytes}B")


if __name__ == "__main__":
    unittest.main()
