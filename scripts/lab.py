"""配对单人观察。只比较日常训练中已有的两种可行安排，指标为固定条件下的总次数。"""

from __future__ import annotations

import datetime as dt
import itertools
import json
import random
import secrets
import statistics

from comparability import compare
from recovery import checkins, readiness
from training_data import digest, encode, exists
from workout_log import alias_map, canonical, exclusions, get_record

PRESETS = {"time": ("上午", "下午"), "order": ("常规顺序靠前", "常规顺序靠后")}


def register(sub, bounded):
    group = sub.add_parser("lab", help="个人配对实验，只比较日常训练安排").add_subparsers(
        dest="action", required=True
    )
    start = group.add_parser("start", help="预览设计，加 --save 才开始")
    start.add_argument("exercise")
    start.add_argument("--factor", choices=(*PRESETS, "rest"), required=True)
    start.add_argument("--rest", nargs=2, type=bounded(60, 600), help="已在使用的两个组间休息秒数")
    start.add_argument("--pairs", type=bounded(2, 16), default=6)
    start.add_argument(
        "--meaningful", type=bounded(1, 1000), required=True, help="预先指定值得关注的总次数差"
    )
    start.add_argument("--save", action="store_true")
    group.add_parser("list")
    for action in ("show", "record", "skip", "undo", "stop", "analyze"):
        parser = group.add_parser(action)
        parser.add_argument("id", type=int)
        if action == "record":
            parser.add_argument("workout", type=int, help="实际训练的日志编号")
            parser.add_argument("--actual", choices=("A", "B"), help="实际条件，休息实验从日志读取")


def schedule(pairs, seed):
    rng = random.Random(seed)
    return [arm for _ in range(pairs) for arm in ("AB" if rng.getrandbits(1) else "BA")]


def design(args, root, seed=None):
    if (args.factor == "rest") != bool(args.rest):
        raise ValueError("只有 rest 实验需要 --rest 两个已习惯的秒数")
    if args.rest and args.rest[0] == args.rest[1]:
        raise ValueError("两种休息条件不能相同")
    arms = args.rest or PRESETS[args.factor]
    if seed is None:
        seed = secrets.randbits(52)
    return {
        "exercise": canonical(args.exercise, alias_map(root)),
        "factor": args.factor,
        "conditions": dict(zip("AB", arms)),
        "pairs": args.pairs,
        "meaningful_reps": args.meaningful,
        "outcome": "相同负重与工作组数下的总次数，按每对 B 减 A 计算",
        "seed": seed,
        "schedule": schedule(args.pairs, seed),
        "limits": "仅限两种原本都可接受的日常条件。不同日正常训练，不为完成实验增加频率、负荷或练到力竭。",
    }


def load(db, number):
    row = (
        db.execute("SELECT * FROM experiments WHERE id=?", (number,)).fetchone()
        if exists(db, "experiments")
        else None
    )
    if not row:
        raise ValueError("没有这个实验")
    observations = [
        dict(r)
        for r in db.execute("SELECT * FROM observations WHERE experiment=? ORDER BY slot", (number,))
    ]
    return {**dict(row), "spec": json.loads(row["spec"]), "observations": observations}


def summary(lab):
    spec = lab["spec"]
    finished = len(lab["observations"])
    order = spec["schedule"]
    done = finished == len(order)
    return {
        "id": lab["id"],
        "state": "complete" if done else lab["state"],
        "exercise": spec["exercise"],
        "created": lab["created"],
        "recorded_slots": finished,
        "total_slots": len(order),
        "next": None
        if done or lab["state"] == "stopped"
        else {
            "slot": finished + 1,
            "pair": finished // 2 + 1,
            "arm": order[finished],
            "condition": spec["conditions"][order[finished]],
        },
    }


def sign_flip(diffs):
    """双侧精确符号翻转检验。配对随机分配，零假设下每对可独立交换。"""
    if not 1 <= len(diffs) <= 16:
        raise ValueError("需要 1 至 16 个完整配对")
    observed = abs(sum(diffs))
    count = sum(
        abs(sum(sign * val for sign, val in zip(signs, diffs))) >= observed
        for signs in itertools.product((-1, 1), repeat=len(diffs))
    )
    return count / (2 ** len(diffs))


def analyze(lab, db):
    spec = lab["spec"]
    rows = lab["observations"]
    details, diffs = [], []
    for start in range(0, len(rows), 2):
        pair = rows[start : start + 2]
        info = {"pair": start // 2 + 1, "workouts": [r["workout"] for r in pair]}
        details.append(info)
        if len(pair) != 2 or not all(info["workouts"]):
            info["status"] = "skipped" if None in info["workouts"] else "pending"
            continue
        entries = [get_record(db, r["workout"]) for r in pair]
        if any(not r or digest(r) != obs["fingerprint"] for r, obs in zip(entries, pair)):
            info["status"] = "record_changed"
            continue
        arms = spec["schedule"][start : start + 2]
        info["assigned"] = arms
        info["actual"] = [r["actual"] for r in pair]
        if info["actual"] != arms:
            info["status"] = "not_as_assigned"
            continue
        comp = compare(*entries, vary="rest_s" if spec["factor"] == "rest" else None)
        if comp["status"] != "comparable":
            info.update(status=comp["status"], reason=comp["reason"])
            continue
        outcomes = {arm: row["total_reps"] for arm, row in zip(arms, entries)}
        delta = outcomes["B"] - outcomes["A"]
        diffs.append(delta)
        info.update(status="paired", reps=outcomes, difference=delta)
    complete = len(diffs) == spec["pairs"] and lab["state"] != "stopped"
    effect = statistics.mean(diffs) if diffs else None
    p = sign_flip(diffs) if complete and len(diffs) >= 6 else None
    verdict = "inconclusive"
    if p is not None and p <= 0.05 and abs(effect) >= spec["meaningful_reps"]:
        verdict = "B_higher" if effect > 0 else "A_higher"
    return {
        **summary(lab),
        "design": spec,
        "pairs": details,
        "paired_count": len(diffs),
        "mean_difference": round(effect, 3) if effect is not None else None,
        "observed_range": [min(diffs), max(diffs)] if diffs else None,
        "two_sided_p": p,
        "verdict": verdict,
        "limits": "范围是有效配对的最小和最大差，非置信区间。全部按计划完成且至少六对才做检验。"
        "未控制的睡眠、学习效应和前次训练残留仍可能干扰。仅描述本人本段记录，不推断长期增肌或普遍因果。",
    }


def guard(db, profile):
    if profile.get("adult") == "no" or profile.get("age", 18) < 18 or profile.get("special") == "yes":
        raise ValueError("仅适用于没有特殊训练限制的健康成年人")
    today = dt.date.today()
    state = readiness(checkins(db, today, 3), today)
    if state["level"] in {"pause", "hold", "reduce"}:
        raise ValueError("先处理近期不适或恢复问题，暂不启动新实验")


def execute(args, db, root, profile, prepared=None):
    if args.action == "list":
        ids = (
            db.execute("SELECT id FROM experiments ORDER BY id DESC")
            if exists(db, "experiments")
            else []
        )
        return {"experiments": [summary(load(db, row[0])) for row in ids]}
    if args.action == "start":
        guard(db, profile)
        spec = prepared if prepared is not None else design(args, root)
        if spec["exercise"] in exclusions(profile.get("exclude", []), alias_map(root)):
            raise ValueError("动作已被个人档案排除")
        if not args.save:
            return {
                "preview": {k: v for k, v in spec.items() if k not in ("schedule", "seed")},
                "saved": False,
                "note": "正式开始时才固定随机顺序。",
            }
        for existing in db.execute("SELECT id FROM experiments WHERE state='active'"):
            if summary(load(db, existing[0]))["next"]:
                raise ValueError("已有实验进行中，避免同时改变多个条件")
        spec["prior_max_id"] = db.execute("SELECT COALESCE(MAX(id), 0) FROM workouts").fetchone()[0]
        cursor = db.execute(
            "INSERT INTO experiments(spec,state,created) VALUES(?,?,?)",
            (encode(spec), "active", dt.date.today().isoformat()),
        )
        return summary(load(db, cursor.lastrowid))
    lab = load(db, args.id)
    if args.action == "analyze":
        return analyze(lab, db)
    if args.action == "show":
        return {**summary(lab), "design": lab["spec"], "observations": lab["observations"]}
    if lab["state"] == "stopped":
        raise ValueError("已停止的实验保留原记录，不再追加")
    next_slot = summary(lab)["next"]
    if args.action == "stop":
        if next_slot is None:
            raise ValueError("实验已完成")
        db.execute("UPDATE experiments SET state='stopped' WHERE id=?", (args.id,))
    elif args.action == "undo":
        if not lab["observations"]:
            raise ValueError("没有可撤回的实验记录")
        other = db.execute(
            "SELECT 1 FROM experiments WHERE id>? AND state='active'", (args.id,)
        ).fetchone()
        if other:
            raise ValueError("后续已有新实验，保留本次实验历史")
        db.execute(
            "DELETE FROM observations WHERE experiment=? AND slot=?",
            (args.id, lab["observations"][-1]["slot"]),
        )
    else:
        if next_slot is None:
            raise ValueError("实验已完成")
        slot = next_slot["slot"]
        if args.action == "skip":
            db.execute("INSERT INTO observations(experiment,slot) VALUES (?,?)", (args.id, slot))
        else:
            row = get_record(db, args.workout)
            spec = lab["spec"]
            if (
                not row
                or row["exercise"] != spec["exercise"]
                or row["date"] < lab["created"]
                or row["id"] <= spec["prior_max_id"]
            ):
                raise ValueError("需选用实验开始后同一动作的有效日志")
            if any(r["workout"] == args.workout for r in lab["observations"]):
                raise ValueError("该训练记录已经使用")
            if db.execute("SELECT 1 FROM observations WHERE workout=?", (args.workout,)).fetchone():
                raise ValueError("不能重复使用先前实验的记录")
            for previous in reversed(lab["observations"]):
                if previous["workout"] is not None:
                    before = get_record(db, previous["workout"])
                    if not before or digest(before) != previous["fingerprint"]:
                        raise ValueError("上一条实验日志已被修改或删除，需先复核")
                    if row["date"] <= before["date"]:
                        raise ValueError("请按不同训练日、日期递增记录")
                    break
            actual = args.actual
            if spec["factor"] == "rest":
                if len(row["sets"]) < 2:
                    raise ValueError("休息实验需有组间休息")
                logged = row["context"].get("rest_s")
                detected = next((arm for arm, sec in spec["conditions"].items() if sec == logged), None)
                if detected is None or actual and actual != detected:
                    raise ValueError("实际休息与记录不符，无法归组，可跳过")
                actual = detected
            if not actual:
                raise ValueError("用 --actual A 或 B 如实标记当天实际条件")
            db.execute(
                "INSERT INTO observations VALUES(?,?,?,?,?)",
                (args.id, slot, args.workout, digest(row), actual),
            )
    return summary(load(db, args.id))
