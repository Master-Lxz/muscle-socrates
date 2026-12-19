"""主观反馈和训练表现趋势。保守的训练安排提示，不推断病因。"""

from __future__ import annotations

import datetime as dt
import json

from comparability import compare
from training_data import encode, exists
from workout_log import alias_map, canonical, day, records


def register(sub, bounded):
    checkin = sub.add_parser("checkin", help="记录体重、睡眠和主观恢复反馈").add_subparsers(
        dest="action", required=True
    )
    add = checkin.add_parser("set", help="新增或修改某日反馈，保留未指定字段")
    add.add_argument("--date")
    add.add_argument("--body-kg", type=bounded(15, 400, float))
    add.add_argument("--sleep-h", type=bounded(0, 24, float))
    add.add_argument("--fatigue", type=bounded(1, 5), help="1 精力充足，5 很疲惫")
    add.add_argument("--soreness", type=bounded(1, 5), help="1 无酸痛，5 很明显")
    add.add_argument("--pain", choices=("yes", "no"), help="是否有异常疼痛")
    remove = checkin.add_parser("remove", help="移除指定日期的全部反馈")
    remove.add_argument("date")
    review_parser = sub.add_parser("review", help="复盘一个动作，解释依据")
    for parser in (checkin.add_parser("list"), review_parser):
        parser.add_argument("--end", help="截止日期，默认今天")
        parser.add_argument("--days", type=bounded(1, 3660), default=42)
    review_parser.add_argument("exercise")
    review_parser.add_argument(
        "--plan", type=bounded(1, 2**63 - 1), help="对照已存版本判断具体目标和进阶条件"
    )
    review_parser.add_argument("--mode", choices=("quick", "coach", "socratic"), default="coach")


def checkins(db, end, days):
    if not exists(db, "checkins"):
        return []
    start = end - dt.timedelta(days=days - 1)
    return [
        dict(date=r["day"], **json.loads(r["info"]))
        for r in db.execute(
            "SELECT * FROM checkins WHERE day BETWEEN ? AND ? ORDER BY day",
            (start.isoformat(), end.isoformat()),
        )
    ]


def prepare_checkin(args):
    """在请求创建数据库前解析日期和全部非空字段。"""
    date = day(args.date)
    fields = ("sleep_h", "body_kg", "fatigue", "soreness", "pain")
    patch = {k: getattr(args, k) for k in fields if getattr(args, k) is not None}
    if not patch:
        raise ValueError("至少提供一个当天反馈字段")
    return date, patch


def update(args, db, prepared=None):
    if args.action == "list":
        return {"checkins": checkins(db, day(args.end), args.days)}
    if args.action == "remove":
        date = day(args.date)
        if db is None or not db.execute("DELETE FROM checkins WHERE day=?", (date.isoformat(),)).rowcount:
            raise ValueError("当天没有反馈")
        return {"removed": date.isoformat()}
    date, patch = prepared if prepared is not None else prepare_checkin(args)
    current = next(iter(checkins(db, date, 1)), {})
    current.pop("date", None)
    info = {**current, **patch}
    db.execute("INSERT OR REPLACE INTO checkins VALUES (?,?)", (date.isoformat(), encode(info)))
    return {"checkin": dict(date=date.isoformat(), **info)}


def readiness(checks, end):
    """不根据单次睡眠或长时间前的反馈推断疲劳。"""
    recent = [r for r in checks if 0 <= (end - day(r["date"])).days < 3]

    def output(level, reason):
        return {"level": level, "reason": reason, "dates": [r["date"] for r in recent]}

    pain = next((r.get("pain") for r in reversed(recent) if r.get("pain")), None)
    if pain == "yes":
        return output("pause", "最近有异常疼痛且未记录缓解。暂停自动排练，先核实症状与安全。")
    if not recent or recent[-1]["date"] != end.isoformat():
        return output("unknown", "缺少当日反馈。不能据此判断恢复情况。")
    last = recent[-1]
    if not any(k in last for k in ("fatigue", "soreness")):
        return output("unknown", "只有零散反馈，未记录疲劳或酸痛。")
    high = [r for r in recent if max(r.get("fatigue", 0), r.get("soreness", 0)) >= 4]
    if last in high:
        if len(high) >= 2:
            return output(
                "reduce", "近三天有至少两天反馈较高疲劳或酸痛，今天也偏高。可先减少当次工作组。"
            )
        return output("hold", "今天反馈疲劳或酸痛偏高，先不加量。")
    return output("no_flag", "本次已填的主观反馈未触发保守调整，仍需核实实际状态。")


def trend(rows, *, aliases=None):
    """给出可解释的表现序列。遇到同日多次、不可比条件即截断。"""
    if len(rows) < 2:
        return {
            "status": "insufficient",
            "ids": [r["id"] for r in rows],
            "reason": "至少需要两个训练日的同动作记录。",
        }
    counts = {}
    for r in rows:
        counts[r["date"]] = counts.get(r["date"], 0) + 1
    pair = compare(rows[-2], rows[-1], aliases=aliases)
    series = [rows[-1]]
    for previous in reversed(rows[:-1]):
        if counts[previous["date"]] != 1 or counts[series[-1]["date"]] != 1:
            break
        if compare(previous, series[-1], aliases=aliases)["status"] != "comparable":
            break
        series.append(previous)
    series.reverse()
    reps = [x["total_reps"] for x in series]
    result = {"ids": [r["id"] for r in series], "total_reps": reps, "comparison": pair}
    if len(series) == 1:
        reason = pair["reason"] if pair["status"] != "comparable" else "同一日期有多次记录，先确认场次。"
        return dict(result, status="review", reason=reason)
    status = "observed"
    reason = pair["reason"]
    if len(reps) >= 4 and len(set(reps[-4:])) == 1:
        status = "flat_signal"
        reason = "最近四个可比训练日的总次数相同。先确认是否按计划主动维持，再判断是否停滞。"
    elif len(reps) >= 3 and reps[-1] < reps[-2] < reps[-3]:
        status = "declining_signal"
        reason = "最近三个可比训练日的总次数逐次下降，需检查恢复和执行情况，不据此诊断。"
    return dict(result, status=status, reason=reason)


def review(args, db, root):
    end = day(args.end)
    aliases = alias_map(root)
    name = canonical(args.exercise, aliases)
    rows = records(db, end, args.days, name, aliases)
    signal = trend(rows, aliases=aliases)
    state = readiness(checkins(db, end, 3), end)
    brief = {
        "exercise": name,
        "mode": args.mode,
        "end": end.isoformat(),
        "count": len(rows),
        "status": signal["status"],
        "finding": signal["reason"],
        "recovery": state,
    }
    if args.mode == "quick":
        return brief
    brief.update(trend=signal, last=rows[-1] if rows else None)
    if args.mode == "socratic":
        questions = {
            "insufficient": "你上一次在相同条件下做这个动作，完成了多少次？",
            "review": "条件不同的两次记录里，哪一种更接近你接下来要重复的训练？",
            "flat_signal": "这几次你是在按计划维持次数，还是想增加但没有完成？",
            "declining_signal": "表现开始下降时，训练前的疲劳或训练顺序有什么变化？",
            "observed": "你更想比较相同负重下的完成次数，还是同样次数下的负重？",
        }
        question = signal.get("comparison", {}).get("question") or questions[signal["status"]]
        if state["level"] == "pause":
            question = "异常疼痛现在是否仍在持续或加重？"
        brief["question"] = question
    return brief
