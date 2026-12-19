"""肌格拉底统一命令行。运行 python scripts/socrates.py -h 查看子命令。

常规命令使用标准库。登录二维码、部分弹幕与本地姿态分析按需使用额外依赖。
"""

from __future__ import annotations

import argparse
import json
from importlib.machinery import PathFinder
import pathlib
import sys
import tempfile
import time

sys.path.insert(0, str(pathlib.Path(__file__).parent))

import apilib  # noqa: E402

apilib.stdout_utf8()

import bili_lib  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent


def module_present(name, extra=None):
    # 仅检查模块位置，不执行可选第三方库，不触发其缓存或运行时初始化。
    try:
        search = [extra, *sys.path] if extra else sys.path
        return PathFinder.find_spec(name, search) is not None
    except (ImportError, ValueError, OSError):
        return False


def coach_status():
    import sqlite3

    path = ROOT / "data" / "coach.sqlite3"
    info = {"database_file": str(path), "database_exists": False, "sqlite_version": sqlite3.sqlite_version}
    # 避免 SQLite 连接创建 WAL/SHM 文件，不读任何个人记录。
    try:
        if path.is_symlink() or path.parent.resolve() != ROOT.resolve() / "data":
            return {**info, "state": "unavailable", "error": "数据路径指向外部，未读取。"}
        info["database_exists"] = path.is_file()
        with path.open("rb") as stream:
            header = stream.read(16)
    except FileNotFoundError:
        return {**info, "state": "not_created"}
    except (OSError, RuntimeError):
        return {**info, "state": "unavailable", "error": "无法读取本地训练数据库文件。"}
    if header != b"SQLite format 3\x00":
        return {**info, "state": "invalid_header", "error": "未识别到 SQLite 文件头，请保留原文件并检查。"}
    return {**info, "state": "present", "check": "header_only"}


def pose_status():
    import pose_analysis

    model = pose_analysis.model_file(ROOT)
    info = {"model_file": str(model), "model_exists": False, "model_verified": False}
    try:
        libs = pose_analysis.pose_libraries(ROOT)
    except (OSError, RuntimeError):
        libs = None
    for name in ("mediapipe", "cv2"):
        info[name] = module_present(name, libs)
    try:
        info["model_exists"] = model.is_file()
        pose_analysis.verified_model(ROOT)
        info.update(model_status="verified", model_verified=True)
    except FileNotFoundError:
        info["model_status"] = "missing"
    except (OSError, RuntimeError):
        info.update(model_status="unavailable", error="无法读取本地模型。")
    except ValueError as exc:
        info.update(model_status="invalid", error=str(exc))
    info["ready"] = info["mediapipe"] and info["cv2"] and info["model_verified"]
    info["check"] = "module_discovery_and_model_sha256"
    return info


def cmd_status(_args) -> int:
    """一键体检：按需检查视频依赖、文献连通性和本地状态。"""
    cookies, credential_error = bili_lib.read_cookie_state()
    report: dict = {"python": sys.version.split()[0]}

    report["bilibili"] = {
        "logged_in": bili_lib.has_sessdata(cookies),
        "buvid": bool(cookies.get("buvid3")),
        "cookie_file": str(bili_lib.COOKIE_FILE),
    }

    if credential_error:
        report["bilibili"]["error"] = credential_error
    report["coach"] = coach_status()
    report["pose"] = pose_status()

    import douyin_cookies

    report["douyin"] = douyin_cookies.cmd_check()

    try:
        wl = _read_creators()
        report["whitelist"] = {
            "setup_done": bool(wl.get("setup_done")),
            "preferred": [p.get("name") for p in wl.get("preferred", [])],
        }
    except Exception as e:  # noqa: BLE001
        report["whitelist"] = {"setup_done": False, "preferred": [], "error": str(e)[:100]}

    deps = {name: module_present(name) for name in ("qrcode", "brotli")}
    report["optional_deps"] = deps

    import wiki

    entries = list(wiki.entries(ROOT))
    report["wiki"] = {
        "entries": [e["path"].stem for e in entries],
        "stale_over_90d": [
            {"entry": e["path"].stem, "age_days": e["age_days"]}
            for e in entries
            if e["age_days"] is not None and e["age_days"] > 90
        ],
        "needs_review": [e["file"] for e in entries if e["stale"] or e["draft"]],
    }

    if getattr(_args, "offline", False):
        report["europepmc"] = {"ok": None, "skipped": True, "reason": "offline"}
    else:
        try:
            t0 = time.time()
            j = apilib.http_json(
                "https://www.ebi.ac.uk/europepmc/webservices/rest/search",
                params={"query": "exercise", "format": "json", "pageSize": 1},
                timeout=8,
                retries=0,
            )
            report["europepmc"] = {
                "ok": "hitCount" in j or "resultList" in j,
                "ms": int((time.time() - t0) * 1000),
            }
        except Exception as e:  # noqa: BLE001
            report["europepmc"] = {"ok": False, "error": str(e)[:120]}

    hints = []
    if not report["whitelist"]["setup_done"]:
        hints.append(
            "仅首次视频检索可顺带确认作者偏好，不阻塞回答，"
            "用 whitelist add/remove 落实后跑 whitelist done，此后不再询问"
        )
    if not report["bilibili"]["logged_in"]:
        hints.append("需要登录字幕时再按需运行 bili-login")
    if not report["douyin"].get("valid"):
        hints.append("未检测到有效的抖音凭证，按需参考 references/douyin.md")
    if not deps["qrcode"]:
        hints.append("未装 qrcode，bili-login 将显示一次性链接并继续等待。可手动运行 python -m pip install qrcode。")
    if credential_error:
        hints.append(credential_error)
    if not report["pose"]["ready"]:
        hints.append("视频分析可选组件不齐，详见 references/pose.md。其他功能可独立使用。")
    report["hints"] = hints
    print(apilib.format_json(report, compact=bool(getattr(_args, "compact", False)), indent=2))
    return 0


def cmd_paper(args) -> int:
    import search_papers

    compact = bool(getattr(args, "compact", False))
    if args.fulltext:
        return search_papers.fulltext(args.fulltext, args.out, compact=compact)
    if not args.query:
        print(apilib.format_json({"code": -1, "message": "需要检索式，或用 --fulltext PMCID"}, compact=compact, indent=None))
        return 1
    if args.max < 1 or args.max > 100:
        print(
            apilib.format_json(
                {"code": "INVALID_MAX", "message": "--max 必须在 1 到 100 之间"}, compact=compact, indent=None
            )
        )
        return 2
    if args.query.count("(") != args.query.count(")"):
        print(apilib.format_json({"code": "INVALID_QUERY", "message": "检索式括号不匹配"}, compact=compact, indent=None))
        return 2
    argv = [args.query, "--max", str(args.max), "--source", args.source]
    if args.out:
        argv.extend(["--out", args.out])
    if compact:
        argv.append("--compact")
    return search_papers.main(argv)


def cmd_verify(args) -> int:
    import verify_citations

    return verify_citations.verify(args.ids, args.title, compact=bool(getattr(args, "compact", False)))


def cmd_bili_login(_args) -> int:
    import bilibili_login

    return bilibili_login.main()


def cmd_bili_search(args) -> int:
    import bilibili_search

    argv = [args.keyword]
    if args.author:
        argv += ["--author", args.author]
    argv += ["--limit", str(args.limit)]
    if getattr(args, "compact", False):
        argv.append("--compact")
    return bilibili_search.main(argv)


def cmd_bili_fetch(args) -> int:
    import bilibili_fetch

    argv = list(args.bvid) + ["--comments", str(args.comments), "--bursts", str(args.bursts)]
    if args.out:
        argv += ["--out", args.out]
    if getattr(args, "compact", False):
        argv.append("--compact")
    return bilibili_fetch.main(argv)


def cmd_douyin(args) -> int:
    import douyin_cookies as dc

    compact = bool(getattr(args, "compact", False))
    cmd = args.douyin_cmd
    if cmd in ("to-playwright", "from-playwright", "from-netscape") and not args.path:
        print(apilib.format_json({"code": -1, "message": f"{cmd} 需要文件路径参数"}, compact=compact, indent=None))
        return 1
    try:
        if cmd == "check":
            r = dc.cmd_check()
            print(apilib.format_json(r, compact=compact, indent=None))
            return 0 if r["valid"] else 2
        if cmd == "init":
            dc.save([])
            print(f"已生成空模板: {dc.CRED}")
            return 0
        if cmd == "to-playwright":
            print(apilib.format_json({"code": 0, "written": dc.cmd_to_playwright(args.path)}, compact=compact, indent=None))
            return 0
        if cmd == "from-playwright":
            r = dc.cmd_from_playwright(args.path)
        elif cmd == "from-netscape":
            r = dc.cmd_from_netscape(args.path)
        else:
            return 0
        print(apilib.format_json({"code": 0, "imported_from": args.path, **r}, compact=compact, indent=None))
        return 0
    except (OSError, ValueError) as exc:
        print(apilib.format_json({"code": -1, "message": str(exc)}, compact=compact, indent=None))
        return 1


def _creators_path() -> pathlib.Path:
    return ROOT / "config" / "creators.local.json"


def _write_creators(cfg: dict) -> None:
    target = _creators_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = None
    try:
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=target.parent, prefix=".creators-", delete=False
        ) as stream:
            temp = pathlib.Path(stream.name)
            stream.write(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n")
        temp.replace(target)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def _read_creators():
    local = _creators_path()
    source = local if local.exists() else local.with_name("creators.json")
    return json.loads(source.read_text("utf-8"))


def cmd_whitelist(args) -> int:
    """白名单管理：首次使用时 AI 用它落实用户的偏好，用户之后也随时可改。"""
    compact = bool(getattr(args, "compact", False))
    try:
        cfg = _read_creators()
    except (OSError, json.JSONDecodeError) as exc:
        print(
            apilib.format_json(
                {
                    "code": -1,
                    "message": f"白名单配置不可读，请检查 config/creators.local.json 或默认配置: {exc}",
                },
                compact=compact,
                indent=None,
            )
        )
        return 1
    if not isinstance(cfg, dict):
        print(
            apilib.format_json(
                {"code": -1, "message": "白名单配置格式错误：根节点必须是对象"},
                compact=compact,
                indent=None,
            )
        )
        return 1
    sub = args.wl_cmd

    if sub == "show":
        print(apilib.format_json(cfg, compact=compact, indent=2))
        return 0

    if sub in ("add", "remove"):
        preferred = cfg.setdefault("preferred", [])
        if sub == "add":
            names = {p.get("name") for p in preferred}
            for name in args.names:
                if name not in names:
                    names.add(name)
                    preferred.append(
                        {"name": name, "platforms": ["bilibili", "douyin"], "uid": None, "note": ""}
                    )
            cfg["pending"] = [
                x
                for x in cfg.get("pending", [])
                if (x if isinstance(x, str) else x.get("name")) not in args.names
            ]
        else:
            cfg["preferred"] = [p for p in preferred if p.get("name") not in args.names]
        if cfg.get("setup_done") and not cfg.get("preferred"):
            cfg["setup_done"] = False
        _write_creators(cfg)
        print(
            apilib.format_json(
                {
                    "code": 0,
                    "action": sub,
                    "names": args.names,
                    "preferred": [p.get("name") for p in cfg["preferred"]],
                },
                compact=compact,
                indent=None,
            )
        )
        return 0

    if sub == "uid":
        platform, _, uid = args.value.partition(":")
        if not platform or not uid.isdigit() or int(uid) <= 0:
            print(
                apilib.format_json(
                    {"code": -1, "message": "UID 格式错误，应为平台:正整数，例如 bilibili:2100737396"},
                    compact=compact,
                    indent=None,
                )
            )
            return 1
        for p in cfg.get("preferred", []):
            if p.get("name") == args.name:
                uids = p.get("uid") or {}
                uids[platform.casefold()] = int(uid)
                p["uid"] = uids
                _write_creators(cfg)
                print(apilib.format_json({"code": 0, "name": args.name, "uid": p["uid"]}, compact=compact, indent=None))
                return 0
        print(
            apilib.format_json(
                {"code": -1, "message": f"白名单里没有 {args.name}，先 whitelist add"},
                compact=compact,
                indent=None,
            )
        )
        return 1

    if sub == "done":
        cfg["setup_done"] = True
        _write_creators(cfg)
        print(
            apilib.format_json(
                {
                    "code": 0,
                    "setup_done": True,
                    "preferred": [p.get("name") for p in cfg.get("preferred", [])],
                },
                compact=compact,
                indent=None,
            )
        )
        return 0
    return 1


def cmd_wiki(args) -> int:
    import wiki

    return wiki.execute(args, ROOT)


def cmd_safety(args) -> int:
    import safety

    result = safety.screen(args.text)
    print(apilib.format_json(result, compact=bool(getattr(args, "compact", False)), indent=2))
    return 2 if result["level"] == "urgent" else 0


def _extract_compact(argv: list[str]) -> tuple[list[str], bool]:
    """在 `--` 分隔符之前提取精确 `--compact` 标记，避免与子命令选项缩写冲突（如 `--com` -> `--comments`）。"""
    cleaned: list[str] = []
    compact = False
    after_double_dash = False
    for token in argv:
        if not after_double_dash and token == "--":
            after_double_dash = True
            cleaned.append(token)
        elif not after_double_dash and token == "--compact":
            compact = True
        else:
            cleaned.append(token)
    return cleaned, compact


def main() -> int:
    ap = argparse.ArgumentParser(prog="socrates.py", description="肌格拉底 · 循证健身与个人训练")
    ap.add_argument("--version", action="version", version="muscle-socrates 3.5.0")
    ap.add_argument("--compact", action="store_true", default=False, help="输出紧凑单行 JSON（保留全部字段）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("status", help="检查登录态、数据库、姿态模型、依赖、wiki 和文献源")
    p.add_argument("--offline", action="store_true", help="仅检查本地状态，跳过文献源联网探测")

    p = sub.add_parser("paper", help="文献检索 / OA 全文")
    p.add_argument("query", nargs="?", help="英文检索式")
    p.add_argument("--max", type=int, default=8)
    p.add_argument("--source", default="all", choices=["all", "europepmc", "openalex", "crossref"])
    p.add_argument("--fulltext", metavar="PMCID", help="改为抓取 OA 全文")
    p.add_argument("--out", default=None)

    p = sub.add_parser("verify", help="引用硬校验")
    p.add_argument("--title", help="单条记录的预期题名")
    p.add_argument("ids", nargs="+", help="DOI 或 PMID（可多个）")

    sub.add_parser("bili-login", help="B站扫码登录")

    p = sub.add_parser("bili-search", help="B站视频搜索")
    p.add_argument("keyword")
    p.add_argument("--author", default=None)
    p.add_argument("--limit", type=int, default=20)

    p = sub.add_parser("bili-fetch", help="抓取视频素材包（可多个BV）")
    p.add_argument("bvid", nargs="+")
    p.add_argument("--comments", type=int, default=15)
    p.add_argument("--bursts", type=int, default=8)
    p.add_argument("--out", default=None)

    p = sub.add_parser("douyin", help="抖音 cookie 管理")
    p.add_argument(
        "douyin_cmd", choices=["check", "init", "to-playwright", "from-playwright", "from-netscape"]
    )
    p.add_argument("path", nargs="?", default=None)

    p = sub.add_parser("whitelist", help="UP主偏好管理")
    wsub = p.add_subparsers(dest="wl_cmd", required=True)
    wsub.add_parser("show", help="查看当前白名单配置")
    p = wsub.add_parser("add", help="加入白名单")
    p.add_argument("names", nargs="+")
    p = wsub.add_parser("remove", help="移出白名单")
    p.add_argument("names", nargs="+")
    p = wsub.add_parser("uid", help="回填某UP的平台uid")
    p.add_argument("name")
    p.add_argument("value", help="平台:uid，如 bilibili:2100737396")
    wsub.add_parser("done", help="标记首次白名单引导已完成")

    p = sub.add_parser("wiki", help="本地知识条目索引与创建")
    wsub = p.add_subparsers(dest="wiki_cmd", required=True)
    wsub.add_parser("list", help="列出已有条目")
    p = wsub.add_parser("search", help="按主题搜索条目")
    p.add_argument("query")
    p = wsub.add_parser("create", help="按模板创建条目")
    p.add_argument("kind", choices=["knowledge", "movement"])
    p.add_argument("topic")
    p.add_argument("--distinct", action="store_true", help="确认相近条目主题不同")
    p = wsub.add_parser("backup", help="更新前保存当前内容")
    p.add_argument("file")

    p = sub.add_parser("safety", help="检查健身问题中的安全风险")
    p.add_argument("text", help="待检查的用户问题或建议")

    import coach

    coach.register(sub)
    cleaned_argv, compact_flag = _extract_compact(sys.argv[1:])
    args = ap.parse_args(cleaned_argv)
    args.compact = bool(getattr(args, "compact", False) or compact_flag)
    if args.cmd in coach.COMMANDS:
        return coach.execute(args, ROOT)
    handler = {
        "status": cmd_status,
        "paper": cmd_paper,
        "verify": cmd_verify,
        "bili-login": cmd_bili_login,
        "bili-search": cmd_bili_search,
        "bili-fetch": cmd_bili_fetch,
        "douyin": cmd_douyin,
        "whitelist": cmd_whitelist,
        "wiki": cmd_wiki,
        "safety": cmd_safety,
    }[args.cmd]
    return handler(args)


if __name__ == "__main__":
    sys.exit(main())
