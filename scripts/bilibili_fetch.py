"""抓取B站视频的教学素材包：AI字幕（需登录）+ 弹幕爆点 + 高赞评论。

用法:
  python bilibili_fetch.py BV1xxx [BV2yyy ...] [--comments 15] [--bursts 8] [--out 素材包.json]
  （支持多个 BV；--out 时写 UTF-8 文件；stdout 输出 JSON 摘要）
字幕依赖 SESSDATA；未登录自动回退弹幕，并在 subtitle.note 里说明。
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import pathlib
import re
import sys
from urllib.parse import urlsplit

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import apilib  # noqa: E402
import bili_lib  # noqa: E402

VIEW = "https://api.bilibili.com/x/web-interface/view"
PLAYER = "https://api.bilibili.com/x/player/wbi/v2"
DANMAKU = "https://api.bilibili.com/x/v1/dm/list.so"
REPLY = "https://api.bilibili.com/x/v2/reply"


def get_subtitles(bvid: str, cid: int, aid: int, cookies: dict) -> tuple[list, str]:
    if not bili_lib.has_sessdata(cookies):
        return [], "未登录（无 SESSDATA），AI字幕不可用，已回退弹幕时间轴；先跑 bilibili_login.py"
    try:
        img, sub = bili_lib.get_wbi_keys(cookies)
        params = bili_lib.wbi_sign({"bvid": bvid, "cid": cid, "aid": aid}, img, sub)
        j = apilib.http_json(PLAYER, params=params, cookies=cookies)
        subs = ((j.get("data") or {}).get("subtitle") or {}).get("subtitles") or []
        if not subs:
            return [], "该视频没有可用的AI字幕"
        # 优先中文轨；同语言里优先 ai_status==2（AI 识别完成，社区经验值）
        best = sorted(
            subs,
            key=lambda s: (
                0 if str(s.get("lan", "")).startswith("zh") else 1,
                0 if s.get("ai_status") == 2 else 1,
            ),
        )[0]
        url = (best.get("subtitle_url") or "").replace("http://", "https://")
        if url.startswith("//"):
            url = "https:" + url
        body = apilib.http_json(url).get("body", [])
        segs = [{"t": round(b["from"], 1), "text": b["content"]} for b in body]
        return (
            segs,
            f"字幕轨道: {best.get('lan_doc') or best.get('lan')} (ai_status={best.get('ai_status')})",
        )
    except Exception as e:  # noqa: BLE001
        return [], f"字幕抓取失败: {e}"


def get_comments(aid: int, cookies: dict, want: int) -> list[dict]:
    out: list[dict] = []
    for pn in (1, 2):
        try:
            j = apilib.http_json(
                REPLY, params={"type": 1, "oid": aid, "pn": pn, "ps": 20, "sort": 1}, cookies=cookies
            )
        except Exception:  # noqa: BLE001
            break
        for r in (j.get("data") or {}).get("replies") or []:
            out.append(
                {
                    "user": (r.get("member") or {}).get("uname", ""),
                    "like": r.get("like") or 0,
                    "text": ((r.get("content") or {}).get("message") or "")[:300],
                }
            )
        page = (j.get("data") or {}).get("page") or {}
        if len(out) >= want * 2 or page.get("count", 0) <= pn * 20:
            break
    return sorted(out, key=lambda x: -x["like"])[:want]


def fetch_one(raw_bvid: str, cookies: dict, a) -> dict | None:
    cleaned = raw_bvid.strip()
    if "://" not in cleaned and any(ch in cleaned for ch in "/\\"):
        print(
            json.dumps({"code": -1, "message": "无效的 BV 号", "bvid": raw_bvid}, ensure_ascii=False),
            file=sys.stderr,
        )
        return None
    bvid = urlsplit(cleaned).path.rstrip("/").split("/")[-1]
    if not re.fullmatch(r"[A-Za-z0-9]+", bvid):
        print(
            json.dumps({"code": -1, "message": "无效的 BV 号", "bvid": raw_bvid}, ensure_ascii=False),
            file=sys.stderr,
        )
        return None
    v = apilib.http_json(VIEW, params={"bvid": bvid}, cookies=cookies)
    if v.get("code") != 0:
        print(
            json.dumps(
                {"code": v.get("code"), "message": v.get("message"), "bvid": bvid}, ensure_ascii=False
            ),
            file=sys.stderr,
        )
        return None
    d = v["data"]
    aid, cid = d["aid"], d["cid"]
    pages = len(d.get("pages") or []) or 1

    segs, note = get_subtitles(bvid, cid, aid, cookies)
    dm: list[dict] = []
    dm_note = ""
    try:
        dm = bili_lib.parse_danmaku(apilib.http_bytes(DANMAKU, params={"oid": cid}, cookies=cookies))
    except (RuntimeError, OSError, ValueError) as e:
        dm_note = str(e)
    pack = {
        "retrieved": dt.date.today().isoformat(),
        "video": {
            "bvid": bvid,
            "aid": aid,
            "cid": cid,
            "title": d.get("title"),
            "owner": (d.get("owner") or {}).get("name"),
            "owner_mid": (d.get("owner") or {}).get("mid"),
            "pubdate": d.get("pubdate"),
            "duration_s": d.get("duration"),
            "pages": pages,
            "view": (d.get("stat") or {}).get("view"),
            "danmaku_count": (d.get("stat") or {}).get("danmaku"),
            "url": f"https://www.bilibili.com/video/{bvid}",
        },
        "teaching_source": "transcript" if segs else "metadata_only",
        "subtitle": {"note": note, "segments": segs},
        "danmaku": {
            "note": dm_note,
            "fetched": len(dm),
            "bursts_30s": bili_lib.danmaku_bursts(dm, top=a.bursts),
        },
        "comments": get_comments(aid, cookies, a.comments),
    }
    if pages > 1:  # 分P教学只抓了第一P，提示归纳时别漏后半段
        pack["note"] = f"该视频共 {pages}P，本素材包仅覆盖第1P；归纳时注明或按需抓取其余分P"
    return pack


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("bvid", nargs="+", help="BV 号或完整视频链接（可多个）")
    ap.add_argument("--comments", type=int, default=15)
    ap.add_argument("--bursts", type=int, default=8)
    ap.add_argument(
        "--out",
        default=None,
        help="结果落盘路径；缺省写到 <技能根>/.cache/，传 - 则把完整 JSON 打到 stdout",
    )
    ap.add_argument("--compact", action="store_true", help="输出紧凑单行 JSON（保留全部字段）")
    a = ap.parse_args(argv)

    apilib.stdout_utf8()
    if not 0 <= a.comments <= 100 or not 0 <= a.bursts <= 50:
        print(
            apilib.format_json(
                {"code": "INVALID_ARGS", "message": "--comments 需在 0 到 100，--bursts 需在 0 到 50 之间"},
                compact=a.compact,
                indent=None,
            )
        )
        return 2
    cookies = bili_lib.load_cookies()

    packs: list[dict] = []
    failed: list[str] = []
    for raw in a.bvid:
        try:
            pack = fetch_one(raw, cookies, a)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            print(f"抓取失败 {type(exc).__name__}", file=sys.stderr)
            pack = None
        if pack is None:  # 单个失效（被删/风控）不拖垮整批，动作管线一次抓 3–5 个
            failed.append(raw)
        else:
            packs.append(pack)
    if not packs:
        print(apilib.format_json({"code": 1, "failed": failed}, compact=a.compact, indent=None))
        return 1

    result = packs[0] if len(packs) == 1 else {"videos": packs}
    if failed:
        result = {
            **result,
            "failed": failed,
            "failure_note": f"{len(failed)} 个视频抓取失败（被删/失效/风控），其余已正常抓取",
        }

    if a.out == "-":  # 显式要求全文走 stdout
        print(apilib.format_json(result, compact=a.compact, indent=2))
        return 0
    if a.out is None:  # 默认落盘，避免整包字幕/弹幕灌爆上下文
        cache_dir = bili_lib.ROOT / ".cache"
        cache_dir.mkdir(exist_ok=True)
        stem = "_".join(p["video"]["bvid"] for p in packs)[:80]
        a.out = str(cache_dir / f"素材包_{stem}.json")
        pathlib.Path(a.out).write_text(json.dumps(result, ensure_ascii=False, indent=2), "utf-8")
    else:
        try:
            with pathlib.Path(a.out).open("x", encoding="utf-8") as stream:
                json.dump(result, stream, ensure_ascii=False, indent=2)
        except OSError as exc:
            print(apilib.format_json({"code": "OUTPUT_ERROR", "message": str(exc)}, compact=a.compact, indent=None))
            return 1
    print(
        apilib.format_json(
            {
                "code": 0,
                "written": a.out,
                "videos": len(packs),
                "failed": failed,
                "teaching_sources": [p["teaching_source"] for p in packs],
                "titles": [p["video"]["title"] for p in packs],
                "danmaku_total": sum(p["danmaku"]["fetched"] for p in packs),
                "comments_total": sum(len(p["comments"]) for p in packs),
            },
            compact=a.compact,
            indent=None,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
