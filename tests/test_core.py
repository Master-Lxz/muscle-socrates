import pathlib
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import safety
import search_papers
import douyin_cookies


class CoreTests(unittest.TestCase):
    def test_safety_flags_urgent(self):
        self.assertEqual(safety.screen("训练时胸痛")["level"], "urgent")

    def test_safety_clear(self):
        self.assertEqual(safety.screen("如何安排蛋白质")["level"], "clear")

    def test_merge_by_doi(self):
        rows = search_papers.merge_results({
            "a": [{"doi": "10.1/ABC", "title": "A", "abstract": "x"}],
            "b": [{"doi": "https://doi.org/10.1/abc", "title": "A", "cited_by": 4}],
        })
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["sources"], ["a", "b"])

    def test_merge_preserves_unicode_titles_and_doi_prefixes(self):
        rows = search_papers.merge_results({
            "a": [{"title": "蛋白质与增肌", "doi": "DOI:10.1/ABC."}],
            "b": [{"title": "蛋白质与增肌", "doi": "https://doi.org/10.1/abc"}],
        })
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["sources"], ["a", "b"])

    def test_douyin_session_cookie_is_not_expired(self):
        with tempfile.TemporaryDirectory() as tmp:
            cred = pathlib.Path(tmp) / "douyin.json"
            cred.write_text(
                '{"cookies": [{"name": "sessionid_ss", "value": "s", "expires": -1}, '
                '{"name": "ttwid", "value": "t"}]}', encoding="utf-8")
            with mock.patch.object(douyin_cookies, "CRED", cred):
                self.assertTrue(douyin_cookies.cmd_check()["valid"])

    def test_douyin_domain_filter_is_exact(self):
        self.assertTrue(douyin_cookies._keep(".douyin.com"))
        self.assertTrue(douyin_cookies._keep("#HttpOnly_.www.douyin.com"))
        self.assertFalse(douyin_cookies._keep("douyin.com.evil.test"))

    def test_douyin_corrupt_credentials_are_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            cred = pathlib.Path(tmp) / "douyin.json"
            cred.write_text("not json", encoding="utf-8")
            with mock.patch.object(douyin_cookies, "CRED", cred):
                result = douyin_cookies.cmd_check()
                self.assertFalse(result["valid"])


if __name__ == "__main__":
    unittest.main()
