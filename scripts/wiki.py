"""本地 wiki 候选检索和独占创建。搜索不代表内容已经核实。"""

from __future__ import annotations

import datetime as dt
import json
import re
import unicodedata

import apilib


def field(text, key):
    match = re.search(rf"(?m)^{key}:[ \t]*(.*)$", text)
    return match[1].strip().strip("'\"") if match else ""


def age_days(date):
    try:
        age = (dt.date.today() - dt.date.fromisoformat(date)).days
        return age if age >= 0 else None
    except (TypeError, ValueError):
        return None


def entries(root):
    for path in sorted((root / "wiki").glob("*.md")):
        if path.name.startswith("_") or path.is_symlink():
            continue
        text = path.read_text("utf-8-sig", errors="replace")
        title = re.search(r"(?m)^#[ \t]+(.+)$", text)
        meta = text.split("\n---", 1)[0] if text.startswith("---") else text
        reviewed = field(meta, "文献复核日期")
        age = age_days(reviewed)
        yield dict(
            path=path,
            text=text,
            file=path.name,
            title=title[1].strip() if title else path.stem,
            topic=field(meta, "主题") or field(meta, "动作"),
            aliases=field(meta, "别名"),
            updated=field(meta, "更新日期"),
            reviewed=reviewed,
            age_days=age,
            stale=age is None or age > 90,
            draft=field(meta, "状态") == "草稿",
        )


def normalized(text):
    text = unicodedata.normalize("NFKC", text).casefold()
    return re.sub(r"[\W_]+", "", text)


def contains(text, word):
    if not word:
        return False
    text = unicodedata.normalize("NFKC", text)
    word = unicodedata.normalize("NFKC", word)
    if word.isascii():
        pattern = re.escape(word).replace(r"\ ", r"[\s_-]+")
        return re.search(r"(?<![a-z0-9])" + pattern + r"(?![a-z0-9])", text, re.I) is not None
    return normalized(word) in normalized(text)


def score(query, entry, groups):
    names = [entry["path"].stem, entry["title"], entry["topic"]]
    if "{" not in entry["aliases"]:
        names += re.split(r"[,，、;；|]+", entry["aliases"].strip("[]"))
    names = [n.strip(" \"'") for n in names if normalized(n)]
    key = normalized(query)
    if not key:
        return 0
    if any(key == normalized(n) for n in names):
        return 100
    if any(contains(n, query) or (len(normalized(n)) > 1 and contains(query, n)) for n in names):
        return 85
    for main, synonyms in groups.items():
        terms = [main, *synonyms]
        if any(contains(query, t) for t in terms) and any(contains(n, t) for n in names for t in terms):
            return 75
    # 连续双字仅用于候选召回。让调用方判断是否同一问题。
    pairs = set(re.findall(r"(?=([\u3400-\u9fff]{2}))", key))
    overlap = sum(any(part in normalized(n) for n in names) for part in pairs)
    return min(65, overlap * 20)


def emit(code, *, _compact: bool = False, **values):
    print(apilib.format_json(dict(code=code, **values), compact=_compact, indent=2))
    return code


def execute(args, root):
    compact = bool(getattr(args, "compact", False))
    folder = root / "wiki"
    items = list(entries(root))

    def public(entry):
        return {k: v for k, v in entry.items() if k not in {"path", "text"}}

    if args.wiki_cmd == "list":
        return emit(0, _compact=compact, count=len(items), entries=[public(e) for e in items])
    if args.wiki_cmd == "backup":
        entry = next((e for e in items if e["file"] == args.file), None)
        if not entry:
            return emit(2, _compact=compact, error="需提供现有条目的完整文件名")
        history = folder / ".history"
        history.mkdir(exist_ok=True)
        target = history / (dt.datetime.now().strftime("%Y%m%d_%H%M%S_%f_") + entry["file"])
        with target.open("xb") as f:
            f.write(entry["path"].read_bytes())
        return emit(0, _compact=compact, backup=str(target))
    config = root / "config" / "exercise_aliases.json"
    groups = json.loads(config.read_text("utf8")) if config.exists() else {}
    query = (args.query if args.wiki_cmd == "search" else args.topic).strip()
    ranked = sorted([(score(query, e, groups), e) for e in items], key=lambda pair: -pair[0])
    if args.wiki_cmd == "search":
        rows = [
            dict(public(e), score=s, preview=re.sub(r"\s+", " ", e["text"])[:500])
            for s, e in ranked
            if s
        ]
        return emit(0, _compact=compact, query=query, count=len(rows), results=rows)
    slug = re.sub(r'[<>:"/\\|?*]', "_", query).strip(" .")
    if (
        not normalized(slug)
        or slug.startswith("_")
        or len(slug) > 120
        or re.search(r"[\x00-\x1f]", query)
        or re.match(r"(?i)^(con|prn|aux|nul|com\d|lpt\d)(?:\.|$)", slug)
    ):
        return emit(2, _compact=compact, error="主题无法作为安全文件名")
    if ranked and (ranked[0][0] == 100 or (ranked[0][0] >= 60 and not args.distinct)):
        return emit(
            1,
            _compact=compact,
            error="存在相近条目，先确认是否同一问题",
            file=ranked[0][1]["file"],
            hint="确属不同主题时可用 --distinct，不能覆盖原文件",
        )
    movement = args.kind == "movement"
    template = (folder / ("_动作条目模板.md" if movement else "_知识条目模板.md")).read_text("utf8")
    today = dt.date.today().isoformat()
    template = template.replace("{YYYY-MM-DD}", today)
    key = '{中文名，如"深蹲"}' if movement else '{问题主题，如"蛋白粉与增肌"}'
    template = template.replace(key, json.dumps(query, ensure_ascii=False))
    template = template.replace("{动作名}" if movement else "{问题}", query)
    path = folder / f"{slug}.md"
    try:
        with path.open("x", encoding="utf8") as f:
            f.write(template)
    except FileExistsError:
        return emit(1, _compact=compact, error="文件已存在，未覆盖", file=path.name)
    return emit(0, _compact=compact, created=path.name, kind=args.kind, updated=today)
