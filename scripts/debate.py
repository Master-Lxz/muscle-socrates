"""把同一问题的作者原话、二手资料和研究结论并排展示，不对观点投票。"""

from __future__ import annotations

import re
from types import SimpleNamespace

import recovery

import evidence
from training_data import database, read_json


def register(sub, fields):
    parser = sub.add_parser("debate", help="按单一可检验命题对照字幕、作者观点和研究")
    parser.add_argument("case", help="本地 JSON，格式见 references/debate.md")
    parser.add_argument("--pack", action="append", default=[], help="可多次提供 bili-fetch 的 JSON")
    parser.add_argument("--refresh", action="store_true", help="从公共书目按已知标识重核证据")
    parser.add_argument("--exercise", help="用户要求结合个人记录时，读取该动作最近 42 天的可比性")
    parser.add_argument("--mode", choices=("quick", "coach", "socratic"), default="coach")
    evidence.audience_options(parser, fields)


def material_index(paths):
    result = {}
    for path in paths:
        data = read_json(path, 60_000_000)
        if not isinstance(data, dict) or not isinstance(data.get("videos", []), list):
            raise ValueError("视频包应为单个素材或 videos 列表")
        for item in data.get("videos", [data]):
            if not isinstance(item, dict) or not isinstance(item.get("video"), dict):
                raise ValueError("素材包缺少 video 字段")
            bv = item["video"].get("bvid")
            if not isinstance(bv, str) or not re.fullmatch(r"BV[A-Za-z0-9]+", bv):
                raise ValueError("素材包 BV 号无效")
            if bv in result and result[bv] != item:
                raise ValueError("同一 BV 有冲突的素材包，请指定一个版本")
            result[bv] = item
    return result


def text(obj, key, limit=500):
    value = obj.get(key)
    if not isinstance(value, str) or not 0 < len(value.strip()) <= limit:
        raise ValueError(f"需填写 {key}，最多 {limit} 字")
    return value.strip()


def match_view(view, packs):
    if not isinstance(view, dict):
        raise ValueError("作者观点需为对象")
    source = text(view, "source")
    stance = text(view, "stance")
    if stance not in ("supports", "opposes", "conditional", "unclear"):
        raise ValueError("未知观点方向")
    position = {
        "source": source,
        "stance": stance,
        "summary": text(view, "summary"),
        "context": text(view, "context"),
        "attributable": False,
    }
    if source in ("comment", "metadata", "platform_summary", "user_report"):
        return {
            **position,
            "status": "secondary",
            "source_label": text(view, "label"),
            "note": "只作线索，不归为作者原话。",
        }
    if source != "transcript":
        raise ValueError("未知材料类型")
    bvid = text(view, "bvid")
    start = view.get("second")
    quote = text(view, "excerpt", 150)
    if type(start) not in (float, int) or not 0 <= start <= 86400 or len(quote) < 4:
        raise ValueError("需提供非负字幕起始秒和足以定位的片段")
    pack = packs.get(bvid)
    if pack is None:
        return {**position, "status": "missing_pack", "bvid": bvid}
    video = pack["video"]
    subtitle = pack.get("subtitle")
    if not isinstance(subtitle, dict) or not isinstance(subtitle.get("segments"), list):
        return {**position, "status": "no_transcript", "bvid": bvid}
    segments = subtitle["segments"]
    # 只能在该起始段及随后两段定位，不能把整片别处同一句话套到指定时间。
    clip = None
    for index, seg in enumerate(segments):
        if (
            not isinstance(seg, dict)
            or type(seg.get("t")) not in (float, int)
            or abs(seg["t"] - start) > 1
        ):
            continue
        parts = [
            s["text"]
            for s in segments[index : index + 3]
            if isinstance(s, dict)
            and isinstance(s.get("text"), str)
            and type(s.get("t")) in (float, int)
            and seg["t"] <= s["t"] <= seg["t"] + 12
        ]
        if not parts:
            continue
        joined = "".join(evidence.normalize(part).replace(" ", "") for part in parts)
        match = joined.find(evidence.normalize(quote).replace(" ", ""))
        if 0 <= match < len(evidence.normalize(parts[0]).replace(" ", "")):
            clip = (seg["t"], parts)
            break
    if not clip:
        return {**position, "status": "excerpt_not_located", "bvid": bvid}
    owner, uid = video.get("owner"), video.get("owner_mid")
    known = bool(owner and str(uid).isdigit() and int(uid) > 0)
    return {
        **position,
        "status": "located" if known else "unknown_author",
        "attributable": known,
        "author": owner,
        "author_uid": str(uid) if known else None,
        "title": video.get("title"),
        "bvid": bvid,
        "second": clip[0],
        "nearby": clip[1],
        "url": f"https://www.bilibili.com/video/{bvid}?t={int(clip[0])}",
        "retrieved": pack.get("retrieved"),
        "scope": pack.get("note", "字幕内容，未核实画面或实际讲者"),
    }


def execute(args, root, audience):
    case = read_json(args.case, 300_000)
    if not isinstance(case, dict):
        raise ValueError("对照文件应为对象")
    topic = text(case, "proposition")
    outcome = args.outcome or text(case, "outcome")
    sources = case.get("views")
    refs = case.get("evidence", [])
    if not isinstance(sources, list) or not 1 <= len(sources) <= 30 or not isinstance(refs, list):
        raise ValueError("需要 1 至 30 条观点及可选的证据列表")
    packs = material_index(args.pack)
    views = [match_view(v, packs) for v in sources]
    authors = {v["author_uid"] for v in views if v["attributable"]}
    directions = {v["stance"] for v in views if v["attributable"]}
    items = evidence.catalog(root) if refs else {}
    cache = {} if args.refresh else None
    studies = []
    seen = set()
    for ref in refs:
        if not isinstance(ref, dict):
            raise ValueError("证据需指明条目编号、方向与解释")
        key, relation = text(ref, "id"), text(ref, "relation")
        if (
            key not in items
            or key in seen
            or relation not in ("supports", "opposes", "indirect", "unclear")
        ):
            raise ValueError("证据编号或方向无效，或重复列入同一条目")
        seen.add(key)
        detail = evidence.inspect(items[key], audience, outcome, cache)
        verified = detail["verification"].get("passed") is True
        eligible = verified and detail["applicability"]["status"] == "criteria_match"
        studies.append(
            {
                "id": key,
                "proposed_relation": relation,
                "interpretation": text(ref, "why"),
                "eligible_for_review": eligible,
                **detail,
            }
        )
    eligible = [s for s in studies if s["eligible_for_review"]]
    count = len({s["card"]["pmid"] for s in eligible})
    for view in views:
        view["alignment"] = {}
        for item in studies:
            relation, stance = item["proposed_relation"], view["stance"]
            if not view["attributable"]:
                label = "作者原话待核"
            elif not item["eligible_for_review"] or relation in ("unclear", "indirect"):
                label = "依据不足或仅间接相关"
            elif stance not in ("opposes", "supports"):
                label = "需核对适用条件"
            elif relation == stance:
                label = "标注方向相同，需复核语义"
            else:
                label = "标注方向相反，需核对对象与结局"
            view["alignment"][item["id"]] = label
    result = {
        "proposition": topic,
        "outcome": outcome,
        "located_author_accounts": len(authors),
        "located_clips": len({v["bvid"] for v in views if v["attributable"]}),
        "reported_disagreement": {"supports", "opposes"}.issubset(directions),
        "eligible_studies": count,
        "views": views,
        "evidence": studies,
        "note": "观点与方向由整理人标注。字幕定位不确认讲者或语义，账号数量不代表独立证据或共识。",
    }
    if args.exercise:
        with database(root) as db:
            personal = recovery.review(
                SimpleNamespace(exercise=args.exercise, end=None, days=42, mode=args.mode), db, root
            )
        result["training_record"] = personal
        result["boundary"] = (
            "日志只回答个人表现与条件可比性。它不能替代研究，也不能单独判断某个观点的因果。"
        )
    if args.mode == "quick":
        for s in studies:
            s["verification"].pop("abstract", None)
        for v in views:
            v.pop("nearby", None)
    if args.mode == "socratic":
        if len(authors) < 2:
            question = "另一位作者在原视频里具体怎么说，能定位到哪一段？"
        elif any("level" in s["applicability"]["missing"] for s in studies):
            question = "你目前刚开始训练，还是已持续进行系统训练？"
        elif not count:
            question = "你最想验证的结果是什么，和研究测量的结果一致吗？"
        else:
            question = "两种做法之间，哪一个差异能在保持其他条件一致时观察到？"
        if args.exercise:
            if personal["recovery"]["level"] == "pause" or personal.get("trend", {}).get(
                "comparison", {}
            ).get("question"):
                question = personal["question"]
            personal.pop("question", None)
        result["question"] = question
    return result
