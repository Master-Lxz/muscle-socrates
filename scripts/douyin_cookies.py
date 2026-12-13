"""抖音 cookie 工具：跨 agent 通用的凭证规范与格式互转（纯标准库）。

规范文件: credentials/douyin_cookies.json
  {"updated": "2026-08-29T12:00:00",
   "cookies": [{"name": "sessionid_ss", "value": "...", "domain": ".douyin.com",
                "path": "/", "expires": 1790000000.0}]}

子命令:
  check                       校验登录态（sessionid/sessionid_ss 存在且未过期，ttwid 存在）
  init                        生成空模板
  to-playwright <out.json>    转 Playwright storage_state（Playwright 系 agent 直接用）
  from-playwright <in.json>   从 Playwright storage_state 导入
  from-netscape <in.txt>      从 Netscape cookies.txt 导入（浏览器插件导出格式）

登录流程（任何浏览器工具均可）见 references/douyin.md。凭证勿提交 git、勿外发。
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys
import tempfile
import time

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import apilib  # noqa: E402

CRED = pathlib.Path(__file__).resolve().parent.parent / "credentials" / "douyin_cookies.json"


def load() -> dict | None:
    if not CRED.exists():
        return None
    try:
        data = json.loads(CRED.read_text("utf-8-sig"))
    except (OSError, ValueError, RecursionError):
        # 凭证损坏时让 status/check 给出可操作的失败，而不是堆栈退出。
        return None
    return data if isinstance(data, dict) else None


def save(cookies: list[dict]) -> None:
    """在同一目录写好临时文件后替换，写入失败时不截断已有凭证。"""
    CRED.parent.mkdir(parents=True, exist_ok=True)
    payload = {"updated": time.strftime("%Y-%m-%dT%H:%M:%S"), "cookies": cookies}
    temp = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=CRED.parent,
                                         prefix=".douyin-", delete=False) as stream:
            temp = pathlib.Path(stream.name)
            json.dump(payload, stream, ensure_ascii=False, indent=2)
        temp.replace(CRED)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def cmd_check() -> dict:
    data = load()
    if not data:
        if CRED.exists():
            return {"valid": False, "reason": f"凭证文件无法解析: {CRED} —— 请重新导出 cookie"}
        return {"valid": False, "reason": f"凭证文件不存在: {CRED} —— 先完成一次性扫码登录（见 references/douyin.md）"}
    raw_cookies = data.get("cookies", [])
    if not isinstance(raw_cookies, list):
        return {"valid": False, "reason": "凭证格式错误：cookies 必须是数组，请重新导出"}
    by = {c.get("name"): c for c in raw_cookies
          if isinstance(c, dict) and isinstance(c.get("name"), str)}
    sid = by.get("sessionid_ss") or by.get("sessionid")
    if not isinstance(sid, dict) or not isinstance(sid.get("value"), str) or not sid["value"]:
        return {"valid": False, "reason": "缺 sessionid/sessionid_ss —— 未登录或登录态丢失，请重新扫码"}
    exp = sid.get("expires") or 0
    # Playwright 用 -1 表示 session cookie；只有正数才是 Unix 过期时间。
    try:
        exp = float(exp)
    except (TypeError, ValueError):
        exp = 0
    if exp > 0 and exp < time.time():
        return {"valid": False, "reason": "sessionid 已过期，请重新扫码"}
    ttwid = by.get("ttwid")
    if not isinstance(ttwid, dict) or not isinstance(ttwid.get("value"), str) or not ttwid["value"]:
        return {"valid": False, "reason": "缺 ttwid —— 请从登录用的浏览器重新完整导出（含 ttwid）"}
    return {"valid": True, "cookies": len(by), "updated": data.get("updated"),
            "note": "本地字段与期限检查通过，未联网确认登录状态。"}


def cmd_to_playwright(out: str) -> str:
    data = load()
    if not data:
        raise ValueError(f"凭证文件不存在或无法解析: {CRED}")
    cookies = [c for c in data.get("cookies", []) if isinstance(c, dict)
               and isinstance(c.get("name"), str) and isinstance(c.get("value"), str)]
    pw = {"cookies": [{"name": c["name"], "value": c["value"],
                       "domain": c.get("domain", ".douyin.com"),
                       "path": c.get("path", "/"),
                       "expires": c.get("expires", -1),
                       "httpOnly": False, "secure": True, "sameSite": "Lax"}
                      for c in cookies],
          "origins": []}
    with pathlib.Path(out).open("x", encoding="utf-8") as stream:
        json.dump(pw, stream, ensure_ascii=False, indent=2)
    return out


def _keep(c_domain: str) -> bool:
    domain = (c_domain or "").strip().lower()
    if domain.startswith("#httponly_"):
        domain = domain[len("#httponly_"):]
    domain = domain.lstrip(".")
    return domain == "douyin.com" or domain.endswith(".douyin.com")


def cmd_from_playwright(src: str) -> dict:
    pw = json.loads(pathlib.Path(src).read_text("utf-8-sig"))
    if not isinstance(pw, dict):
        raise ValueError("Playwright storage_state 根节点必须是对象")
    raw_cookies = pw.get("cookies", [])
    if not isinstance(raw_cookies, list):
        raise ValueError("Playwright storage_state 的 cookies 必须是数组")
    kept = [{"name": c["name"], "value": c["value"], "domain": c.get("domain", ".douyin.com"),
             "path": c.get("path", "/"), "expires": c.get("expires", -1)}
            for c in raw_cookies if isinstance(c, dict)
            and isinstance(c.get("name"), str) and isinstance(c.get("value"), str)
            and _keep(c.get("domain", ""))]
    save(kept)
    return {"imported": len(kept),
            "skipped_other_domains": len(raw_cookies) - len(kept)}


def cmd_from_netscape(src: str) -> dict:
    """只收 douyin.com 域：整 profile 导出的 cookies.txt 里会有全浏览器
    （Google/银行/邮箱…）的 cookie，混进这个"抖音专用、不外发"的凭证文件是事故。"""
    cookies: list[dict] = []
    skipped = 0
    for line in pathlib.Path(src).read_text("utf-8", "replace").splitlines():
        if not line.strip() or (line.startswith("#") and not line.startswith("#HttpOnly_")):
            continue
        parts = line.split("\t")
        if len(parts) >= 7:
            domain = parts[0]
            if not _keep(domain):
                skipped += 1
                continue
            try:
                expires = float(parts[4] or 0)
            except ValueError:
                skipped += 1
                continue
            cookies.append({"domain": domain.removeprefix("#HttpOnly_"), "path": parts[2], "name": parts[5],
                            "value": parts[6], "expires": expires})
    save(cookies)
    return {"imported": len(cookies), "skipped_other_domains": skipped}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check")
    sub.add_parser("init")
    p = sub.add_parser("to-playwright"); p.add_argument("out")
    p = sub.add_parser("from-playwright"); p.add_argument("src")
    p = sub.add_parser("from-netscape"); p.add_argument("src")
    a = ap.parse_args(argv)

    apilib.stdout_utf8()
    try:
        if a.cmd == "check":
            result = cmd_check()
            print(json.dumps(result, ensure_ascii=False))
            return 0 if result["valid"] else 2
        if a.cmd == "init":
            save([])
            print(f"已生成空模板: {CRED}")
            return 0
        if a.cmd == "to-playwright":
            print(json.dumps({"code": 0, "written": cmd_to_playwright(a.out)}, ensure_ascii=False))
            return 0
        if a.cmd == "from-playwright":
            r = cmd_from_playwright(a.src)
        elif a.cmd == "from-netscape":
            r = cmd_from_netscape(a.src)
        else:
            return 1
        print(json.dumps({"code": 0, "imported_from": a.src, **r}, ensure_ascii=False))
        return 0
    except (OSError, ValueError) as exc:
        print(json.dumps({"code": -1, "message": str(exc)}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    sys.exit(main())
