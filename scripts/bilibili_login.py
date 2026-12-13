"""B站扫码登录：终端出二维码 → 用户B站APP扫码 → 自动保存 Cookie（含 SESSDATA）。

用法: python bilibili_login.py
可选 qrcode 库只用于终端显示。缺少依赖时打印一次性链接，仍等待扫码确认。
Cookie 存 credentials/bilibili.json —— 勿外传、勿提交 git。
"""
from __future__ import annotations

import json
import pathlib
import sys
import time
import urllib.parse
import urllib.request

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import apilib  # noqa: E402
import bili_lib  # noqa: E402

GENERATE = "https://passport.bilibili.com/x/passport-login/web/qrcode/generate"
POLL = "https://passport.bilibili.com/x/passport-login/web/qrcode/poll"

WAIT_MSG = {86101: "等待扫码…", 86090: "已扫码，请在手机上确认…"}


def show_qr(url: str) -> None:
    try:
        import qrcode  # type: ignore
        qr = qrcode.QRCode(border=1)
        qr.add_data(url)
        qr.print_ascii(invert=True)
    except (ImportError, AttributeError, UnicodeError, OSError, ValueError, RuntimeError):
        print("终端二维码不可用。请仅在本机将下方一次性链接转成二维码，勿转发或提交给在线生成器。")
        print("如需终端渲染，可自行运行 python -m pip install qrcode。本次继续等待扫码。")
        print(url, flush=True)


def poll_once(qrcode_key: str) -> dict | None:
    """单轮询循环直到成功/过期。返回 cookie dict；过期/超时返回 None。"""
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        req = urllib.request.Request(POLL + "?" + urllib.parse.urlencode({"qrcode_key": qrcode_key}),
                                     headers={"User-Agent": apilib.UA})
        with urllib.request.urlopen(req, timeout=15) as resp:
            body = json.loads(resp.read().decode("utf-8"))
            set_cookies = resp.headers.get_all("Set-Cookie") or []
        code = body["data"]["code"]
        if code == 0:
            cookies: dict = {}
            for c in set_cookies:
                kv = c.split(";", 1)[0]
                if "=" in kv:
                    k, v = kv.split("=", 1)
                    cookies[k.strip()] = v.strip()
            if not cookies.get("SESSDATA"):  # 部分响应只在回跳 URL 中给出会话字段
                for part in body["data"].get("url", "").split("?")[-1].split("&"):
                    if "=" in part:
                        k, v = part.split("=", 1)
                        if k in ("SESSDATA", "bili_jct", "DedeUserID", "DedeUserID__ckMd5", "sid"):
                            cookies[k] = v
            return cookies
        if code == 86038:
            return None  # 过期 → 外层重新生成
        print(f"\r{WAIT_MSG.get(code, f'状态码 {code}…')}   ", end="", flush=True)
        time.sleep(2)
    return None


def main() -> int:
    apilib.stdout_utf8()
    try:
        return login()
    except (OSError, ValueError, KeyError, TypeError) as exc:
        # 错误信息可能带有登录 URL，禁止原样回显。
        print(f"登录未完成（{type(exc).__name__}），请检查网络、响应和凭证目录。", file=sys.stderr)
        return 1


def login() -> int:
    for attempt in range(2):
        j = apilib.http_json(GENERATE)
        qrcode_key, qr_url = j["data"]["qrcode_key"], j["data"]["url"]
        print("请用 B站APP 扫码登录（180 秒内有效）：")
        show_qr(qr_url)
        cookies = poll_once(qrcode_key)
        if cookies and cookies.get("SESSDATA"):
            break
        if attempt == 0:
            print("\n未完成或已过期，再生成一次二维码…")
    else:
        print("\n本次登录未完成，未修改已有凭证。需要时可重新运行 bili-login。")
        return 1
    cookies = bili_lib.ensure_buvid(cookies)
    bili_lib.save_cookies(cookies)
    saved = ", ".join(sorted(k for k in cookies
                             if k in ("SESSDATA", "bili_jct", "DedeUserID", "buvid3", "buvid4")))
    print(f"\n登录成功，已保存: {saved} → {bili_lib.COOKIE_FILE}")
    print("（凭证文件含 SESSDATA，勿提交 git、勿发给任何人）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
