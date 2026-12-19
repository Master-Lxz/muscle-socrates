"""B站视频搜索（关键词与作者名检索，按 UID 核对偏好）。

用法:
  python bilibili_search.py "深蹲 教学" [--author 凯圣王] [--limit 20]
stdout 输出 JSON:
  {"code": 0, "query": "...", "count": n,
   "results": [{"bvid","aid","title","author","mid","play","danmaku","favorites",
                "pubdate","duration_s","desc","url"}]}
搜索受限时停止本轮请求。
"""

from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import apilib  # noqa: E402
import bili_lib  # noqa: E402

API = "https://api.bilibili.com/x/web-interface/wbi/search/type"
CONFIG = pathlib.Path(__file__).resolve().parent.parent / "config" / "creators.json"


def creators_path():
    local = CONFIG.with_name("creators.local.json")
    return local if local.exists() else CONFIG


def load_whitelist() -> tuple[set, set]:
    """读 UP主白名单（config/creators.json），返回 (名字集合, B站uid集合)。

    配置缺失/损坏时静默降级为空集——搜索照常工作，只是没有置顶。
    """
    try:
        cfg = json.loads(creators_path().read_text("utf-8"))
    except Exception:  # noqa: BLE001
        return set(), set()
    names, uids = set(), set()
    if not isinstance(cfg, dict) or not isinstance(cfg.get("preferred"), list):
        return set(), set()
    for p in cfg["preferred"]:
        if not isinstance(p, dict) or not isinstance(p.get("uid") or {}, dict):
            continue
        uid = (p.get("uid") or {}).get("bilibili")
        if isinstance(uid, int):
            uids.add(uid)
        elif p.get("name"):
            names.add(str(p["name"]).casefold())
    return names, uids


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("keyword", help="搜索关键词（中文即可）")
    ap.add_argument("--author", default=None, help="将作者加入检索词，再按作者名筛选")
    ap.add_argument("--limit", type=int, default=20)
    ap.add_argument("--compact", action="store_true", help="输出紧凑单行 JSON（保留全部字段）")
    a = ap.parse_args(argv)

    apilib.stdout_utf8()
    if not 1 <= a.limit <= 50:
        print(
            apilib.format_json(
                {"code": "INVALID_LIMIT", "message": "--limit 必须在 1 到 50 之间"},
                compact=a.compact,
                indent=None,
            )
        )
        return 2
    keyword = f"{a.author} {a.keyword}" if a.author else a.keyword

    def do_search(ck: dict) -> dict:
        img, sub = bili_lib.get_wbi_keys(ck)
        params = bili_lib.wbi_sign({"search_type": "video", "keyword": keyword, "page": 1}, img, sub)
        return apilib.http_json(
            API, params=params, cookies=ck, headers={"Referer": "https://search.bilibili.com/"}
        )

    try:
        cookies = bili_lib.ensure_buvid(bili_lib.load_cookies())
        j = do_search(cookies)
    except Exception as e:  # noqa: BLE001
        print(apilib.format_json({"code": -1, "message": f"请求失败: {e}"}, compact=a.compact, indent=None))
        return 1

    if bili_lib.is_risk_challenged(j) or j.get("code") != 0:
        print(
            apilib.format_json(
                {
                    "code": j.get("code") or -412,
                    "message": j.get("message"),
                    "hint": "搜索受限，暂停请求。可改用已知视频链接或稍后再试。",
                },
                compact=a.compact,
                indent=None,
            )
        )
        return 1

    rows = (j.get("data") or {}).get("result") or []
    names, wuids = load_whitelist()
    results = []
    for r in rows:
        if r.get("type") != "video":
            continue
        author = r.get("author") or r.get("uname") or ""
        mid = r.get("mid") or r.get("uid")
        mid = int(mid) if str(mid).isdigit() else None
        pubdate = r.get("pubdate")
        duration = str(r.get("duration") or "")
        seconds = None
        if re.fullmatch(r"\d+(?::\d+){0,2}", duration):
            seconds = sum(int(v) * 60**i for i, v in enumerate(reversed(duration.split(":"))))
        results.append(
            {
                "bvid": r.get("bvid"),
                "aid": r.get("aid"),
                "title": re.sub(r"<.*?>", "", r.get("title") or ""),
                "author": author,
                "mid": mid,
                "whitelist": author.casefold() in names or mid in wuids,
                "play": r.get("play"),
                "danmaku": r.get("video_review"),
                "favorites": r.get("favorites"),
                "pubdate": time.strftime("%Y-%m-%d", time.localtime(pubdate)) if pubdate else None,
                "duration_s": seconds,
                "desc": (r.get("description") or "")[:120],
                "url": f"https://www.bilibili.com/video/{r.get('bvid')}",
            }
        )

    if a.author:  # 定向检索：将作者加入检索词，再按作者名筛选
        results = [r for r in results if a.author.lower() in r["author"].lower()]

    # 白名单置顶：稳定排序，两组内部保持B站原相关性顺序
    results.sort(key=lambda x: not x["whitelist"])
    results = results[: a.limit]

    print(
        apilib.format_json(
            {
                "code": 0,
                "query": keyword,
                "scope": "关键词搜索第 1 页，不代表作者全部投稿",
                "count": len(results),
                "whitelist_count": sum(1 for r in results if r["whitelist"]),
                "whitelist_ups": sorted({r["author"] for r in results if r["whitelist"]}),
                "results": results,
            },
            compact=a.compact,
            indent=None,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
