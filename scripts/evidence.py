"""对每条主张分别检查书目、摘要定位、数值原文与人群条件。"""

from __future__ import annotations

import datetime as dt
import json
import re
import unicodedata

import search_papers
import verify_citations
from training_data import digest, new_file, read_json

RULES = {"adult": ("yes", "no"), "level": ("beginner", "experienced"), "sex": ("male", "female")}
REQUIRED = {"id", "topic", "claim", "population", "outcome", "design", "caveat", "pmid", "doi", "title"}


def register(sub, fields):
    tools = sub.add_parser("evidence", help="结构化证据检索与复核").add_subparsers(
        dest="action", required=True
    )
    find = tools.add_parser("search", help="本地检索，结果未实时复核")
    find.add_argument("query", nargs="?", default="")
    check = tools.add_parser("check", help="联网核对 PMID、DOI、摘要原句和数字")
    check.add_argument("ids", nargs="+", help="条目编号，all 复核全部")
    add = tools.add_parser("add", help="校验已审阅的本地 JSON 主张，明确保存才加 --save")
    add.add_argument("file")
    add.add_argument("--save", action="store_true")
    for p in (find, check, add):
        audience_options(p, fields)


def audience_options(parser, fields):
    parser.add_argument("--profile", action="store_true", help="只在本地匹配个人资料")
    parser.add_argument("--outcome", help="与条目的研究结局精确匹配")
    fields(parser, ("adult", "age", "level", "sex", "special"))


def normalize(text):
    text = unicodedata.normalize("NFKC", text)
    text = text.translate(str.maketrans({"–": "-", "−": "-", "—": "-"}))
    return " ".join(text.casefold().split())


def numbers(text):
    return set(re.findall(r"\d+(?:\.\d+)?", normalize(text)))


def validate(card):
    if not isinstance(card, dict) or any(
        not isinstance(card.get(k), str) or not card[k].strip() or len(card[k]) > 1000 for k in REQUIRED
    ):
        raise ValueError("条目缺少有效的文字字段，请对照 references/claims.json")
    if card.keys() - (REQUIRED | {"constraints", "year", "anchors", "reviewed"}):
        raise ValueError("存在未知字段，不保存未定义资料")
    if not re.fullmatch(r"[A-Z][A-Z0-9-]{1,55}", card["id"]) or card["id"] in {
        "ALL",
        "CON",
        "PRN",
        "AUX",
        "NUL",
    }:
        raise ValueError("条目编号用大写字母、数字和短横线")
    if not re.fullmatch(r"\d{1,9}", card["pmid"]) or not re.fullmatch(r"10\.\d{4,9}/\S+", card["doi"]):
        raise ValueError("请填写规范的 PMID 和 DOI")
    if type(card.get("year")) is not int or not 1800 <= card["year"] <= dt.date.today().year + 1:
        raise ValueError("缺少有效出版年份")
    anchors = card.get("anchors")
    if (
        not isinstance(anchors, list)
        or not 1 <= len(anchors) <= 5
        or any(not isinstance(a, str) or len(a.strip()) < 5 or len(a) > 250 for a in anchors)
    ):
        raise ValueError("请给出 1 至 5 段简短摘要定位原文")
    if sum(len(a.split()) for a in anchors) > 25:
        raise ValueError("请缩短定位片段，只保留核验所需原文")
    constraints = card.get("constraints")
    if not isinstance(constraints, dict) or not constraints:
        raise ValueError("需填写可核对的人群条件")
    for k, v in constraints.items():
        if k in {"min_age", "max_age"}:
            if type(v) is not int or not 0 < v < 130:
                raise ValueError("无效年龄边界")
        elif k not in RULES or v not in RULES[k]:
            raise ValueError("未知人群约束")
    if constraints.get("min_age", 0) > constraints.get("max_age", 130):
        raise ValueError("年龄上下限冲突")
    return card


def catalog(root):
    items = read_json(root / "references" / "claims.json")
    if not isinstance(items, list):
        raise ValueError("内置证据格式错误")
    for path in sorted((root / "data" / "claims").glob("*.json")):
        if not path.is_symlink():
            items.append(read_json(path))
    result = {}
    for item in items:
        item = validate(item)
        if item["id"] in result:
            raise ValueError("存在重复的证据编号")
        result[item["id"]] = item
    return result


def applicability(card, audience, outcome):
    actual = dict(audience)
    if "age" in actual:
        actual["adult"] = "yes" if actual["age"] >= 18 else "no"
    missing, clashes = [], []
    if actual.get("special") == "yes":
        clashes.append("special")
    if outcome and normalize(card["outcome"]) != normalize(outcome):
        clashes.append("outcome")
    for key, target in card["constraints"].items():
        field = "age" if key in ("min_age", "max_age") else key
        if field not in actual:
            missing.append(field)
        elif key == "min_age" and actual[field] < target:
            clashes.append(field)
        elif key == "max_age" and actual[field] > target:
            clashes.append(field)
        elif key in RULES and actual[field] != target:
            clashes.append(field)
    return {
        "status": "indirect" if clashes else "unknown" if missing else "criteria_match",
        "conflicts": sorted(set(clashes)),
        "missing": sorted(set(missing)),
        "note": "只核对已编码条件。还需阅读原文，判断对象、方案、结局、时长和局限是否适用。",
    }


def preload(cards):
    """按 PMID 对齐，批量遗漏单查。两条路径均由 search_papers.europepmc 统一限制 MED。"""
    cache = {}
    ids = list(dict.fromkeys(c["pmid"] for c in cards))
    for offset in range(0, len(ids), 20):
        batch = ids[offset : offset + 20]
        if len(batch) < 2:
            continue
        query = " OR ".join("EXT_ID:" + i for i in batch)
        try:
            rows = search_papers.europepmc(query, len(batch))
        except (OSError, ValueError, TypeError, KeyError):
            continue
        for paper in rows:
            identifier = str(paper.get("pmid", ""))
            if identifier in batch:
                cache[identifier] = paper
    return cache


def check_one(card, cache):
    identifier = card["pmid"]
    if identifier not in cache:
        try:
            hits = search_papers.europepmc("EXT_ID:" + identifier, 1)
            cache[identifier] = hits[0] if hits else {}
        except (OSError, ValueError, TypeError, KeyError):
            cache[identifier] = None
    paper = cache[identifier]
    if paper is None:
        return {"status": "network_error", "passed": False}
    if not paper:
        return {"status": "not_found", "passed": False}
    if (
        str(paper.get("pmid")) != identifier
        or search_papers._normalize_doi(paper.get("doi")) != search_papers._normalize_doi(card["doi"])
        or search_papers._normalize_title(paper.get("title", ""))
        != search_papers._normalize_title(card["title"])
        or str(paper.get("year")) != str(card["year"])
    ):
        return {"status": "mismatch", "passed": False}
    if paper.get("retracted") or paper.get("study_type") in ("notice", "protocol"):
        return {"status": "excluded", "passed": False}
    key = ("identity", card["doi"], card["title"])
    if key not in cache:
        cache[key] = verify_citations.check(card["doi"], card["title"])
    identity = cache[key]
    abstract = normalize(paper.get("abstract") or "")
    missing = [i for i, a in enumerate(card["anchors"], 1) if normalize(a) not in abstract]
    unsupported = sorted(numbers(card["claim"]) - numbers(" ".join(card["anchors"])))
    status = identity["status"]
    if status == "verified":
        if not abstract or paper.get("abstract_truncated"):
            status = "need_text"
        elif missing:
            status = "anchor_mismatch"
        elif unsupported:
            status = "numeric_mismatch"
        else:
            status = "located"
    return {
        "status": status,
        "passed": status == "located",
        "identity": identity["status"],
        "missing_anchors": missing,
        "unsupported_numbers": unsupported,
        "abstract_sha256": digest(abstract),
        "abstract": paper.get("abstract", ""),
        "checked": dt.date.today().isoformat(),
        "note": "定位成功只表示书目、原文片段及数字字面可核实。语义、单位、方向、因果和适用性须另审。",
    }


def inspect(card, audience, outcome, cache):
    return {
        "card": card,
        "link": "https://pubmed.ncbi.nlm.nih.gov/" + card["pmid"] + "/",
        "applicability": applicability(card, audience, outcome),
        "verification": check_one(card, cache) if cache is not None else {"status": "not_checked"},
    }


def execute(args, root, audience):
    items = catalog(root)
    if args.action == "search":
        words = normalize(args.query).split()
        selected = [
            c
            for c in items.values()
            if all(w in normalize(" ".join(c[k] for k in REQUIRED)) for w in words)
        ]
        return {"results": [inspect(c, audience, args.outcome, None) for c in selected]}
    if args.action == "add":
        card = validate(read_json(args.file, 64_000))
        if card["id"] in items:
            raise ValueError("编号已存在，不覆盖旧证据")
        selected = [card]
    else:
        keys = list(items) if args.ids == ["all"] else list(dict.fromkeys(args.ids))
        if any(k not in items for k in keys):
            raise ValueError("未找到指定证据编号")
        selected = [items[k] for k in keys]
    cache = preload(selected)
    checked = [inspect(c, audience, args.outcome, cache) for c in selected]
    ok = all(entry["verification"]["passed"] for entry in checked)
    result = {"code": 0 if ok else 2, "all_located": ok, "results": checked}
    if args.action == "add" and args.save and ok:
        directory = root / "data" / "claims"
        if directory.resolve().parent != root.resolve() / "data":
            raise ValueError("请使用独立的本地数据目录")
        directory.mkdir(parents=True, exist_ok=True)
        card = {**card, "reviewed": dt.date.today().isoformat()}
        result["saved"] = new_file(
            directory / (card["id"] + ".json"), json.dumps(card, ensure_ascii=False, indent=2)
        )
    return result
