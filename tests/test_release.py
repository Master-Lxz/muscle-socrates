"""3.5 本地回归。所有登录文件、数据库、模型与网络响应均为临时测试数据。"""

import contextlib
from email.message import Message
import io
import json
from pathlib import Path
import shutil
import sys
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError

from coach_fixture import Sandbox, ROOT
import apilib
import bili_lib
import bilibili_login
import douyin_cookies
import safety


class Response(io.BytesIO):
    def __init__(self, data=b"test", cookies=()):
        super().__init__(data)
        self.headers = Message()
        for cookie in cookies:
            self.headers.add_header("Set-Cookie", cookie)


def http_error(code):
    return HTTPError("https://example.invalid/test", code, "test", {}, None)


class RetryTests(unittest.TestCase):
    def test_client_error_raises_original_immediately(self):
        for code in (400, 401, 403, 404, 408, 422, 499):
            error = http_error(code)
            with (self.subTest(code=code), patch("urllib.request.urlopen", side_effect=error) as call,
                  patch("time.sleep") as sleep, self.assertRaises(HTTPError) as caught):
                apilib.http_bytes("https://example.invalid", retries=3)
            self.assertIs(caught.exception, error)
            self.assertEqual(call.call_count, 1)
            sleep.assert_not_called()

    def test_transient_only_sleeps_between_attempts(self):
        for first in (http_error(429), http_error(500), http_error(503), TimeoutError(), URLError("offline")):
            with (self.subTest(first=type(first)), patch("time.sleep") as sleep,
                  patch("urllib.request.urlopen", side_effect=[first, Response(b"OK")]) as call):
                self.assertEqual(apilib.http_bytes("https://example.invalid", retries=1), b"OK")
            self.assertEqual(call.call_count, 2)
            sleep.assert_called_once_with(1.5)

    def test_no_last_sleep(self):
        for retries in (0, 1, 2):
            with (self.subTest(retries=retries), patch("time.sleep") as sleep,
                  patch("urllib.request.urlopen", side_effect=TimeoutError()) as call,
                  self.assertRaises(TimeoutError)):
                apilib.http_bytes("https://example.invalid", retries=retries)
            self.assertEqual(call.call_count, retries+1)
            self.assertEqual([c.args[0] for c in sleep.call_args_list], [1.5, 3.0][:retries])

    def test_unexpected_error_is_not_retried(self):
        with (patch("urllib.request.urlopen", side_effect=ValueError("bad input")) as call,
              patch("time.sleep") as sleep, self.assertRaises(ValueError)):
            apilib.http_bytes("https://example.invalid", retries=5)
        call.assert_called_once()
        sleep.assert_not_called()

    def test_unknown_doi_only_contacts_two_sources_once(self):
        with (patch("time.sleep") as sleep,
              patch("urllib.request.urlopen", side_effect=[http_error(404), http_error(404)]) as call):
            import verify_citations
            self.assertEqual(verify_citations.check("10.1234/not-real")["status"], "not_found")
        self.assertEqual(call.call_count, 2)
        sleep.assert_not_called()


class LocalSystem(Sandbox):
    def setUp(self):
        super().setUp()
        self.cred = self.root / "credentials" / "bilibili.json"
        shutil.copy(ROOT / "config" / "creators.json", self.root / "config")
        self.mock(bili_lib, "COOKIE_FILE", self.cred)
        self.mock(douyin_cookies, "CRED", self.cred.with_name("douyin.json"))

    def mock(self, module, name, value):
        change = patch.object(module, name, value)
        change.start()
        self.addCleanup(change.stop)

    def status(self):
        with patch("urllib.request.urlopen", side_effect=AssertionError("体检发起了网络请求")):
            return self.cli("status", "--offline")


class CredentialTests(LocalSystem):
    def test_malformed_credentials(self):
        self.cred.parent.mkdir()
        cases = [b"", b"not-json", b"\xff\xff", b"[", b"null", b"[]", b"{}", b'{"cookies":null}',
                 b'{"cookies":[null]}', b'{"cookies":[{"value":"SECRET"}]}',
                 b'{"cookies":[{"name":"SESSDATA"}]}',
                 b'{"cookies":[{"name":"SESSDATA","value":false}]}',
                 b'{"cookies":[{"name":"SESSDATA","value":"SECRET"},{}]}']
        for raw in cases:
            with self.subTest(raw=raw):
                self.cred.write_bytes(raw)
                self.assertEqual(bili_lib.load_cookies(), {})
                state = self.status()
                self.assertIn("error", state["bilibili"])
                self.assertFalse(state["bilibili"]["logged_in"])
                self.assertNotIn("SECRET", json.dumps(state))
                self.assertEqual(self.cred.read_bytes(), raw)

    def test_invalid_text_encoding_isolated_across_services(self):
        self.cred.parent.mkdir()
        self.cred.write_bytes(b"\xff\xfe")
        douyin_cookies.CRED.write_bytes(b"\x80")
        status = self.status()
        self.assertIn("error",status["bilibili"])
        self.assertFalse(status["douyin"]["valid"])
        self.assertEqual(status["coach"]["state"],"not_created")
        self.assertEqual(status["pose"]["model_status"],"missing")

    def test_missing_unreadable_and_valid_files(self):
        self.assertEqual(bili_lib.load_cookies(), {})
        self.assertNotIn("error", self.status()["bilibili"])
        self.assertFalse(self.cred.exists())
        self.cred.mkdir(parents=True)
        self.assertIn("error", self.status()["bilibili"])
        self.cred.rmdir()
        self.cred.write_text('{"cookies":[{"name":"SESSDATA","value":"DEMO-PERSONAL"}]}', "utf-8-sig")
        info = self.status()["bilibili"]
        self.assertTrue(info["logged_in"])
        self.assertNotIn("DEMO-PERSONAL", json.dumps(info))
        self.assertNotIn("error",info)

    def test_anonymous_search_and_fetch_do_not_destroy_corrupt_file(self):
        self.cred.parent.mkdir()
        self.cred.write_bytes(b'{"cookies":[')
        with (patch.object(bili_lib, "http_json", return_value={"data":{"b_3":"anon", "b_4":"test"}}),
              patch("urllib.request.urlopen",return_value=Response(cookies=("b_nut=demo;",))),
              patch.object(bili_lib, "get_wbi_keys", return_value=("a"*32,"b"*32)),
              patch.object(apilib,"http_json",return_value={"code":0,"data":{"result":[]}})):
            self.assertEqual(self.cli("bili-search","测试")["count"],0)
        with patch("bilibili_fetch.fetch_one",return_value=None) as fetch:
            self.assertEqual(self.cli("bili-fetch","BVtest",rc=1)["failed"],["BVtest"])
            self.assertEqual(fetch.call_args.args[1],{})
        self.assertEqual(self.cred.read_bytes(),b'{"cookies":[')

    def test_atomic_write_failure_preserves_old_file(self):
        bili_lib.save_cookies({"SESSDATA":"old-test"})
        before = self.cred.read_bytes()
        with patch.object(Path,"replace",side_effect=PermissionError), self.assertRaises(PermissionError):
            bili_lib.save_cookies({"SESSDATA":"new-test"})
        self.assertEqual(before, self.cred.read_bytes())
        self.assertEqual(list(self.cred.parent.iterdir()),[self.cred])

    def test_no_qrcode_poll_and_save(self):
        url = "https://example.invalid/login-test"
        generated = {"data":{"url":url,"qrcode_key":"KEY-TEST"}}
        replies = [Response(b'{"data":{"code":86101}}'), Response(b'{"data":{"code":86090}}'),
                   Response(b'{"data":{"code":0}}',("SESSDATA=FAKE-SESSION; path=/", "buvid3=abc;", "b_nut=def;"))]
        out=io.StringIO()
        with (patch.dict(sys.modules,{"qrcode":None}), patch.object(apilib, "http_json",return_value=generated),
              patch("urllib.request.urlopen", side_effect=replies) as poll, patch("time.sleep"),
              patch("subprocess.run",side_effect=AssertionError("不允许自动安装")),
              contextlib.redirect_stdout(out)):
            self.assertEqual(bilibili_login.main(),0)
        self.assertIn(url,out.getvalue())
        self.assertIn("python -m pip install qrcode",out.getvalue())
        self.assertNotIn("FAKE-SESSION",out.getvalue())
        self.assertNotIn("KEY-TEST",out.getvalue())
        self.assertEqual(poll.call_count,3)
        self.assertEqual(bili_lib.load_cookies()["SESSDATA"],"FAKE-SESSION")

    def test_normal_render_does_not_print_url(self):
        module = Mock()
        url = "https://example.invalid/QR-demo"
        out = io.StringIO()
        with patch.dict(sys.modules,{"qrcode":module}), contextlib.redirect_stdout(out):
            bilibili_login.show_qr(url)
        module.QRCode.return_value.add_data.assert_called_once_with(url)
        module.QRCode.return_value.print_ascii.assert_called_once()
        self.assertNotIn(url,out.getvalue())

    def test_expired_and_unrenderable_bounded(self):
        generated = {"data":{"url":"https://example.invalid/demo","qrcode_key":"FAKE-KEY"}}
        qr = Mock()
        qr.QRCode.return_value.print_ascii.side_effect = UnicodeError()
        with (patch.dict(sys.modules,{"qrcode":qr}), patch.object(apilib,"http_json",return_value=generated),
              patch.object(bilibili_login,"poll_once",return_value=None) as poll, contextlib.redirect_stdout(io.StringIO())):
            self.assertEqual(bilibili_login.main(),1)
        self.assertEqual(poll.call_count,2)
        self.assertFalse(self.cred.exists())


class StatusTests(LocalSystem):
    def test_no_files_or_imports_and_offline(self):
        before = list(self.root.rglob("*"))
        with patch("sqlite3.connect",side_effect=AssertionError("不应打开数据库")):
            state = self.status()
        self.assertEqual(before,list(self.root.rglob("*")))
        self.assertEqual(state["coach"]["state"], "not_created")
        self.assertFalse(state["coach"]["database_exists"])
        self.assertFalse(state["pose"]["ready"])
        self.assertEqual(state["pose"]["model_status"],"missing")
        self.assertTrue(state["europepmc"]["skipped"])
        self.assertNotIn("自动补装",str(state))

    def test_status_reads_only_header_and_checks_model(self):
        self.cli("profile", "set","--age",30)
        file = self.root/"data"/"coach.sqlite3"
        self.assertEqual(file.read_bytes()[:16],b"SQLite format 3\x00")
        libs=self.root/".cache"/"pose-python"
        libs.mkdir(parents=True)
        for name in ("mediapipe","cv2"):
            (libs/f"{name}.py").write_text("raise RuntimeError('do not import')","utf8")
        model=libs.parent/"pose_landmarker_lite.task"
        model.write_bytes(b"bad")
        before=file.read_bytes()
        with patch("sqlite3.connect",side_effect=AssertionError("不应打开数据库")):
            state=self.status()
        self.assertTrue(state["coach"]["database_exists"])
        self.assertEqual(state["coach"]["state"],"present")
        self.assertEqual(state["pose"]["model_status"],"invalid")
        self.assertFalse(state["pose"]["ready"])
        self.assertEqual(file.read_bytes(),before)
        import hashlib
        with patch("pose_analysis.MODEL_HASH",hashlib.sha256(b"bad").hexdigest()):
            pose=self.status()["pose"]
            self.assertTrue(pose["cv2"] and pose["mediapipe"] and pose["model_verified"] and pose["ready"])
        file.write_bytes(b"not SQLite")
        self.assertEqual(self.status()["coach"]["state"], "invalid_header")

    def test_default_keeps_bounded_probe(self):
        with patch.object(apilib,"http_json",return_value={"hitCount":2}) as source:
            self.assertTrue(self.cli("status")["europepmc"]["ok"])
            source.assert_called_once()
            self.assertEqual(source.call_args.kwargs["retries"],0)


class KnowledgeAndSafetyTests(Sandbox):
    def test_new_and_existing_aliases(self):
        (self.root/"wiki").mkdir()
        shutil.copy(ROOT/"wiki"/"_知识条目模板.md",self.root/"wiki")
        self.cli("wiki","create","knowledge","肌酸")
        f=self.root/"wiki"/"肌酸.md"
        self.assertIn('别名: ""', f.read_text("utf8").split("\n---",1)[0])
        self.assertEqual(self.cli("wiki","search","creatine")["count"],1)
        self.cli("wiki","create","knowledge","creatine",rc=1)
        f.write_text(f.read_text("utf8").replace('别名: ""','别名: "肌酸补充剂, Cr monohydrate"'),"utf8")
        self.assertEqual(self.cli("wiki","search","Cr monohydrate")["count"],1)
        self.cli("wiki","create","knowledge","Cr monohydrate",rc=1)

    def test_new_alerts(self):
        for symptom in ("胸闷","心悸","眼前发黑","酱油尿","茶色尿","无法承重","关节脱位","肩关节脱臼"):
            with self.subTest(symptom=symptom):
                self.assertEqual(self.cli("safety",f"训练时出现{symptom}",rc=2)["level"],"urgent")
                self.assertEqual(safety.screen(f"我没有出现{symptom}")["level"],"clear")
                self.assertEqual(safety.screen(f"什么是{symptom}？")["level"],"caution")
                self.assertEqual(safety.screen(f"{symptom}是什么？")["level"],"caution")
                self.assertEqual(safety.screen(f"如果我出现{symptom}怎么办？")["level"],"caution")

    def test_combined_symptoms(self):
        for text in ("没有胸闷、心悸或眼前发黑","没有心悸和胸闷","深蹲架无法承重","no chest tightness or palpitations"):
            self.assertEqual(safety.screen(text)["level"],"clear",text)
        for text in ("训练时眼前一黑","眼前突然发黑","我训练后尿液变成了茶色","训练后发现酱油色的尿","尿液呈茶色","跑步后尿液像酱油","不是没有心悸","没有胸闷但心悸",
                     "not without heart palpitations","I have tea-coloured urine","I cannot bear weight","dislocated shoulder"):
            self.assertEqual(safety.screen(text)["level"],"urgent",text)
        self.assertEqual(safety.screen("没有胸闷或心悸，但眼前发黑")["findings"],
                         [{"category":"urgent_symptoms","matches":["眼前发黑"]}])
        self.assertEqual(safety.screen("What if I have heart palpitations?")["level"],"caution")
        self.assertIn("立即就医",safety.screen("硬拉后酱油尿")["medical_disclaimer"])
        self.assertIn("复位",safety.screen("怀疑关节脱位")["medical_disclaimer"])


class VideoAndDouyinHardeningTests(Sandbox):
    def test_bili_search_and_fetch_reject_invalid_args_and_bvid(self):
        with patch.object(apilib, "http_json", side_effect=AssertionError("不应发起请求")):
            bad_limit = self.cli("bili-search", "深蹲", "--limit", "0", rc=2)
            self.assertEqual(bad_limit["code"], "INVALID_LIMIT")
            bad_neg = self.cli("bili-search", "深蹲", "--limit", "-5", rc=2)
            self.assertEqual(bad_neg["code"], "INVALID_LIMIT")
            bad_comments = self.cli("bili-fetch", "BV1xx411c7mD", "--comments", "-1", rc=2)
            self.assertEqual(bad_comments["code"], "INVALID_ARGS")
            with contextlib.redirect_stderr(io.StringIO()):
                bad_bv = self.cli("bili-fetch", "../evil", rc=1)
            self.assertEqual(bad_bv["failed"], ["../evil"])

    def test_bili_fetch_explicit_out_does_not_overwrite(self):
        target = self.root / "existing.json"
        target.write_text("keep", "utf-8")
        sample_pack = {
            "retrieved": "2026-12-13",
            "video": {"bvid": "BV1xx411c7mD", "title": "测试"},
            "teaching_source": "metadata_only",
            "subtitle": {"note": "", "segments": []},
            "danmaku": {"note": "", "fetched": 0, "bursts_30s": []},
            "comments": [],
        }
        with patch("bilibili_fetch.fetch_one", return_value=sample_pack):
            res = self.cli("bili-fetch", "BV1xx411c7mD", "--out", str(target), rc=1)
        self.assertEqual(res["code"], "OUTPUT_ERROR")
        self.assertEqual(target.read_text("utf-8"), "keep")

    def test_douyin_atomic_save_bom_import_and_no_overwrite_export(self):
        cred = douyin_cookies.CRED
        cred.parent.mkdir(parents=True, exist_ok=True)
        cred.write_text('{"updated":"old","cookies":[]}', "utf-8")
        with patch.object(douyin_cookies.json, "dump", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                douyin_cookies.save([{"name": "sessionid", "value": "x", "domain": ".douyin.com"}])
        self.assertEqual(cred.read_text("utf-8"), '{"updated":"old","cookies":[]}')

        bom_src = self.root / "pw_bom.json"
        bom_src.write_bytes(
            b"\xef\xbb\xbf"
            + json.dumps(
                {
                    "cookies": [
                        {"name": "sessionid_ss", "value": "v1", "domain": ".douyin.com", "expires": -1},
                        {"name": "ttwid", "value": "v2", "domain": ".douyin.com", "expires": -1},
                    ]
                }
            ).encode("utf-8")
        )
        imported = self.cli("douyin", "from-playwright", str(bom_src))
        self.assertEqual(imported["imported"], 2)

        existing = self.root / "out.json"
        existing.write_text("preserve", "utf-8")
        err = self.cli("douyin", "to-playwright", str(existing), rc=1)
        self.assertEqual(err["code"], -1)
        self.assertEqual(existing.read_text("utf-8"), "preserve")

        fresh = self.root / "exported.json"
        ok = self.cli("douyin", "to-playwright", str(fresh))
        self.assertEqual(ok["written"], str(fresh))
        self.assertEqual(len(json.loads(fresh.read_text("utf-8"))["cookies"]), 2)

        cred.unlink()
        missing = self.cli("douyin", "to-playwright", str(self.root / "none.json"), rc=1)
        self.assertEqual(missing["code"], -1)


if __name__ == "__main__":
    unittest.main()
