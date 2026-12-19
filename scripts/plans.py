"""不可变的本地计划版本。重算保留旧版，恢复和微调均追加新版本。"""

from __future__ import annotations

from collections import Counter
import copy
import datetime as dt
import json

import recovery
import training
from training_data import digest, encode, exists
from workout_log import alias_map, canonical, canonical_or_raw, exclusions, records


def save_options(parser):
    parser.add_argument("--save", metavar="LABEL", help="明确要求保存时命名并追加版本")
    parser.add_argument("--reason", help="本次变更理由")


def register(sub, plan, bounded):
    save_options(plan)
    plan.add_argument("--parent", type=int, help="标记重排依据的旧版本编号，不会自动继承旧设置")
    group = sub.add_parser("plans", help="管理及调整已保存的计划").add_subparsers(
        dest="action", required=True
    )
    group.add_parser("list")
    group.add_parser("show").add_argument("id", type=int)
    diff = group.add_parser("diff")
    diff.add_argument("first", type=int)
    diff.add_argument("second", type=int)
    restore = group.add_parser("restore", help="将旧版复制为新的最新版本")
    restore.add_argument("id", type=int)
    restore.add_argument("--reason", required=True)
    adapt = group.add_parser("adapt", help="按训练日志与当前反馈预览局部调整")
    adapt.add_argument("id", type=int)
    adapt.add_argument("--weekday", type=bounded(1, 7), help="本次准备执行的训练日，周一为1")
    save_options(adapt)
    adherence = group.add_parser("check", help="核对指定周按原定日期记录的工作组")
    adherence.add_argument("id", type=int)
    adherence.add_argument("--week", required=True, help="该周任一天 YYYY-MM-DD")


def load(db, number):
    row = (
        db.execute("SELECT * FROM plans WHERE id=?", (number,)).fetchone()
        if exists(db, "plans")
        else None
    )
    if row is None:
        raise ValueError(f"计划版本 {number} 不存在")
    version = dict(row)
    version["content"] = json.loads(version["content"])
    if digest(version["content"]) != version["checksum"]:
        raise ValueError("计划内容校验失败，未继续使用")
    return version


def save_metadata(label, reason, parent=None):
    label = label.strip()
    reason = (reason or "").strip()
    if not label or len(label) > 80 or len(reason) > 500:
        raise ValueError("计划名需 1 至 80 字，理由最多 500 字")
    if parent is not None and not reason:
        raise ValueError("从旧版修改时请用 --reason 说明变化")
    return label, reason


def save(db, body, label, reason, parent=None):
    if parent is not None:
        load(db, parent)
    label, reason = save_metadata(label, reason, parent)
    now = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    checksum = digest(body)
    cursor = db.execute(
        """INSERT INTO plans(label, created, parent, reason, content, checksum)
                         VALUES(?,?,?,?,?,?)""",
        (label, now, parent, reason, encode(body), checksum),
    )
    return {"id": cursor.lastrowid, "label": label, "parent": parent, "checksum": checksum}


def diff(left, right):
    def index(plan):
        return {
            (d["weekday"], ex["exercise"]): {
                "order": i,
                **{k: ex[k] for k in ("sets", "reps", "rest_seconds", "rir")},
                "action": ex.get("adjustment", {}).get("action"),
            }
            for d in plan["week"]
            for i, ex in enumerate(d["exercises"], 1)
        }

    a, b = index(left), index(right)
    changes = [
        {"weekday": d, "exercise": x, "before": a.get((d, x)), "after": b.get((d, x))}
        for d, x in sorted(a.keys() | b.keys())
        if a.get((d, x)) != b.get((d, x))
    ]
    settings = {k: [left[k], right[k]] for k in ("settings", "focus", "excluded") if left[k] != right[k]}
    return {"changed": changes, "settings": settings, "identical_content": digest(left) == digest(right)}


def check(db, root, body, date):
    start = date - dt.timedelta(days=date.weekday())
    end = start + dt.timedelta(days=6)
    aliases = alias_map(root)
    logged = Counter()
    for r in records(db, min(end, dt.date.today()), 7):
        if start.isoformat() <= r["date"] <= end.isoformat():
            logged[(r["date"], canonical_or_raw(r["exercise"], aliases))] += len(r["sets"])
    expected = matched = 0
    details = []
    for session in body["week"]:
        d = start + dt.timedelta(days=session["weekday"] - 1)
        for ex in session["exercises"]:
            key = (d.isoformat(), canonical(ex["exercise"], aliases))
            n = logged[key]
            status = (
                "upcoming"
                if d > dt.date.today()
                else "unlogged"
                if not n
                else ("covered" if n >= ex["sets"] else "partial")
            )
            if status != "upcoming":
                expected += ex["sets"]
                matched += min(ex["sets"], n)
            details.append(
                {
                    "date": key[0],
                    "exercise": key[1],
                    "planned": ex["sets"],
                    "logged": n,
                    "status": status,
                }
            )
    return {
        "from": start.isoformat(),
        "to": end.isoformat(),
        "due_sets": expected,
        "matched_sets": matched,
        "recorded_coverage": round(matched / expected, 3) if expected else None,
        "details": details,
        "note": "仅计算同日同动作已记录工作组覆盖率，未记录、换日或替代动作不代表没练。",
    }


def adapt(body, history, checks, root, weekday=None):
    """训练日反馈只影响本次目标日，其他日仍可获得历史解释。"""
    today = dt.date.today()
    state = recovery.readiness(checks, today)
    if state["level"] == "pause":
        return {"blocked": True, "recovery": state, "reason": state["reason"]}
    result = copy.deepcopy(body)
    aliases = alias_map(root)
    plan_days = [s["weekday"] for s in result["week"]]
    if weekday is None:
        weekday = min(plan_days, key=lambda n: (n - today.isoweekday()) % 7)
    if weekday not in plan_days:
        raise ValueError("所选星期没有训练安排")
    totals = Counter()
    decisions = []
    for session in result["week"]:
        cost_s = 60 * session["warmup_minutes"]
        active = session["weekday"] == weekday
        for ex in session["exercises"]:
            key = canonical(ex["exercise"], aliases)
            matching = [x for x in history if canonical_or_raw(x["exercise"], aliases) == key]
            before = ex["sets"]
            baseline = ex.pop("usual_sets", before)
            ex["sets"] = baseline
            adj = training.progress(matching, key, baseline, *ex["reps"], target=ex, aliases=aliases)
            signal = recovery.trend(matching, aliases=aliases)
            adj["trend"] = signal["status"]
            if active and state["level"] in ("hold", "reduce"):
                if state["level"] == "reduce":
                    ex["usual_sets"] = baseline
                    ex["sets"] = max(1, baseline - 1)
                adj.update(action="reduce" if ex["sets"] < baseline else "hold", reason=state["reason"])
            elif signal["status"] == "declining_signal":
                adj.update(action="review", reason=signal["reason"])
            elif signal["status"] == "flat_signal" and adj["action"] != "consider_progression":
                adj.update(action="review", reason=signal["reason"])
            elif adj["action"] == "consider_progression" and state["level"] != "no_flag":
                adj.update(action="review", reason="次数达标，恢复反馈不完整，先核实再决定是否进阶。")
            ex["adjustment"] = adj
            decisions.append(
                {
                    "weekday": session["weekday"],
                    "exercise": key,
                    "sets": [before, ex["sets"]],
                    "action": adj["action"],
                    "record_ids": signal["ids"],
                    "reason": adj["reason"],
                }
            )
            totals[ex["primary"]] += ex["sets"]
            cost_s += training.exercise_seconds(ex["sets"], ex["rest_seconds"])
        session["estimated_minutes"] = round(cost_s / 60, 1)
    result["warnings"] = [w for w in result.get("warnings", []) if "近 42 天内没有记录" not in w]
    result["primary_sets"] = dict(totals)
    return {
        "plan": result,
        "recovery": state,
        "target_weekday": weekday,
        "decisions": decisions,
        "changes": diff(body, result),
    }


def check_limits(profile, body, root):
    if profile.get("adult") == "no" or profile.get("age", 18) < 18 or profile.get("special") == "yes":
        raise ValueError("当前档案不适用成人通用计划，停止自动调整")
    settings = body["settings"]
    if (
        ("equipment" in profile and profile["equipment"] != settings["equipment"])
        or ("days" in profile and profile["days"] < settings["days"])
        or (
            "minutes" in profile
            and any(s["estimated_minutes"] > profile["minutes"] for s in body["week"])
        )
    ):
        raise ValueError("旧版和当前可用时间或器械不匹配，请按最新档案重新排计划")
    avoided = profile.get("exclude", [])
    aliases = alias_map(root)
    if exclusions(avoided, aliases) - exclusions(body["excluded"], aliases):
        raise ValueError("个人排除项已变化，请先按最新限制重排计划")


def exercise_review(args, db, root, profile):
    """只返回指定动作各计划日的进阶建议。按相同窗口读取记录，避免看见未来数据。"""
    if args.end and dt.date.fromisoformat(args.end) != dt.date.today():
        raise ValueError("计划进阶建议只面向当前安排，复盘过去时请去掉 --plan")
    body = load(db, args.plan)["content"]
    check_limits(profile, body, root)
    review = recovery.review(args, db, root)
    aliases = alias_map(root)
    today = dt.date.today()
    logs = records(db, today, min(42, args.days), review["exercise"], aliases)
    checks = recovery.checkins(db, today, 3)
    if not any(
        canonical(ex["exercise"], aliases) == review["exercise"]
        for s in body["week"]
        for ex in s["exercises"]
    ):
        raise ValueError("该动作不在所选计划中，请使用计划中的完整动作名（含器械与变式）后重试")
    current = review["recovery"]
    review["plan_version"] = args.plan
    review["adjustment_window_days"] = min(42, args.days)
    review["targets"] = []
    if current["level"] == "pause":
        review["blocked"] = True
        return review
    matching_days = [
        s["weekday"]
        for s in body["week"]
        if any(canonical(ex["exercise"], aliases) == review["exercise"] for ex in s["exercises"])
    ]
    target_day = min(matching_days, key=lambda n: (n - today.isoweekday()) % 7)
    adapted = adapt(body, logs, checks, root, target_day)
    for session in adapted["plan"]["week"]:
        for ex in session["exercises"]:
            if canonical(ex["exercise"], aliases) == review["exercise"]:
                review["targets"].append(
                    {
                        "weekday": session["weekday"],
                        "next": session["weekday"] == target_day,
                        "sets": ex["sets"],
                        "reps": ex["reps"],
                        "rest_seconds": ex["rest_seconds"],
                        "action": ex["adjustment"]["action"],
                        "reason": ex["adjustment"]["reason"],
                    }
                )
    if (
        args.mode == "socratic"
        and current["level"] == "unknown"
        and any("恢复反馈不完整" in x["reason"] for x in review["targets"])
    ):
        review["question"] = "你今天训练前的疲劳或酸痛程度怎样？"
    return review


def execute(args, db, root, profile):
    if args.action == "list":
        rows = (
            db.execute("SELECT id,label,created,parent,reason,checksum FROM plans ORDER BY id DESC")
            if exists(db, "plans")
            else []
        )
        return {"versions": [dict(r) for r in rows]}
    if args.action == "diff":
        return diff(load(db, args.first)["content"], load(db, args.second)["content"])
    version = load(db, args.id)
    if args.action == "show":
        return {"version": version}
    body = version["content"]
    if args.action == "restore":
        return {"version": save(db, body, version["label"], args.reason, args.id)}
    if args.action == "check":
        return check(db, root, body, dt.date.fromisoformat(args.week))
    check_limits(profile, body, root)
    today = dt.date.today()
    feedback = recovery.checkins(db, today, 3)
    result = adapt(body, records(db, today, 42), feedback, root, args.weekday)
    if args.save and not result.get("blocked"):
        result["version"] = save(db, result["plan"], args.save, args.reason, args.id)
    return result
