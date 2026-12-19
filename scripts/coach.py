"""离线教练命令。只有明确的档案和训练记录写入才创建本地数据库。"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import sqlite3

import apilib
import training
import plans
import evidence
import debate
import demo
import import_training
import reports
import lab
import pose_analysis
import recovery
import nutrition
import workout_log
from training_data import database, exists


def bounded(low, high, kind=int):
    def parse(text):
        value = kind(text)
        if not math.isfinite(value) or not low <= value <= high:
            raise argparse.ArgumentTypeError(f"请输入 {low} 至 {high} 之间的数")
        return value

    return parse


PERSON = {
    "adult": dict(choices=("yes", "no"), help="已知是否成年但不知道准确年龄时使用"),
    "age": dict(type=bounded(1, 110), help="年龄，周岁"),
    "sex": dict(choices=("male", "female"), help="静息能量计算所用的公式分支"),
    "height_cm": dict(type=bounded(80, 260, float)),
    "weight_kg": dict(type=bounded(15, 400, float)),
    "activity": dict(type=bounded(1, 2.5, float), help="自行提供的全天活动倍数"),
}
PROGRAM = {
    "goal": dict(choices=("general", "muscle", "strength", "fat-loss")),
    "level": dict(choices=("beginner", "experienced")),
    "days": dict(type=bounded(1, 6), help="每周训练天数"),
    "minutes": dict(type=bounded(20, 180), help="每次可用分钟数"),
    "equipment": dict(choices=("gym", "dumbbell", "band", "bodyweight")),
    "focus": dict(nargs="+", choices=training.MUSCLES, help="优先肌群，可列多项"),
    "exclude": dict(nargs="+", help="排除的具体动作全名"),
}
FIELDS = {
    **PERSON,
    **PROGRAM,
    "special": dict(choices=("yes", "no"), help="是否有需要个体专业评估的情况，只记录标志，不记录病史"),
}


def fields(parser, names):
    for key in names:
        parser.add_argument("--" + key.replace("_", "-"), **FIELDS[key])


COMMANDS = {
    "profile",
    "plan",
    "nutrition",
    "log",
    "plans",
    "review",
    "checkin",
    "evidence",
    "debate",
    "demo",
    "import",
    "export",
    "report",
    "lab",
    "pose",
}


def register(sub):
    profile = sub.add_parser("profile", help="本地个人档案")
    actions = profile.add_subparsers(dest="action", required=True)
    actions.add_parser("show", help="查看已保存字段")
    update = actions.add_parser("set", help="只更新给出的字段")
    fields(update, FIELDS)
    remove = actions.add_parser("unset", help="移除指定字段")
    remove.add_argument("names", nargs="+", choices=list(FIELDS))
    actions.add_parser("clear", help="清除个人档案，不影响训练记录")

    plan = sub.add_parser("plan", help="生成一周力量训练草案")
    fields(plan, ("age", "adult", "special", *PROGRAM))
    plan.add_argument("--profile", action="store_true", help="使用本地档案，当次参数优先")
    plan.add_argument("--history", action="store_true", help="参考最近 42 天内同动作记录")

    evidence.register(sub, fields)
    debate.register(sub, fields)
    demo.register(sub)
    import_training.register(sub, bounded)
    reports.register(sub, bounded)
    lab.register(sub, bounded)
    pose_analysis.register(sub, bounded)
    plans.register(sub, plan, bounded)
    recovery.register(sub, bounded)

    food = sub.add_parser("nutrition", help="估算静息能量和蛋白质，或计算宏量营养素")
    fields(food, (*PERSON, "special"))
    food.add_argument("--profile", action="store_true")
    food.add_argument("--kcal", type=bounded(1, 20000, float), help="用户指定的全天能量预算")
    for name in ("protein", "fat", "carbs"):
        food.add_argument("--" + name + "-g", type=bounded(0, 3000, float))
    workout_log.register(sub.add_parser("log", help="记录、查询、修正及汇总训练"))


def read_profile(db):
    row = db.execute("SELECT info FROM profile WHERE id=1").fetchone() if exists(db, "profile") else None
    if row is None:
        return {}
    data = json.loads(row[0])
    if not isinstance(data, dict) or data.keys() - FIELDS.keys():
        raise ValueError("本地档案格式不兼容，未覆盖")
    return data


def params(args):
    result = {k: v for k, v in vars(args).items() if k in FIELDS and v is not None}
    for key in ("exclude", "focus"):
        if key in result:
            if any(not x.strip() or len(x) > 80 for x in result[key]):
                raise ValueError("动作名不能为空或超过 80 个字符")
            result[key] = list(dict.fromkeys(x.strip() for x in result[key]))
    return result


def updated_values(previous, changes):
    result = {**previous, **changes}
    if "age" in result and "adult" in result:
        if (result["age"] >= 18) != (result["adult"] == "yes"):
            raise ValueError("年龄与成年标记冲突，先核对并修正对应字段")
    return result


def profile(args, root):
    if args.action == "show":
        with database(root) as db:
            return {"profile": read_profile(db)}
    changes = updated_values({}, params(args))
    if args.action == "set" and not changes:
        raise ValueError("至少提供一个要保存的字段")
    with database(root, write=True, create=args.action == "set") as db:
        if db is None:
            return {"removed": []}
        previous = read_profile(db)
        if args.action == "set":
            updated = updated_values(previous, changes)
        elif args.action == "unset":
            updated = {k: v for k, v in previous.items() if k not in args.names}
        else:
            updated = {}
        if updated:
            db.execute(
                "INSERT OR REPLACE INTO profile VALUES (1,?)", (json.dumps(updated, ensure_ascii=False),)
            )
        else:
            db.execute("DELETE FROM profile WHERE id=1")
    return {"saved": sorted(changes), "removed": sorted(previous.keys() - updated.keys())}


def calculate(args, root):
    values = {}
    if args.profile:
        with database(root) as db:
            values = read_profile(db)
    changes = params(args)
    if "exclude" in changes and values.get("exclude"):
        changes["exclude"] = list(dict.fromkeys(values["exclude"] + changes["exclude"]))
    values = updated_values(values, changes)
    if args.cmd == "nutrition":
        return nutrition.calculate(values, args)
    if args.save is None and (args.reason is not None or args.parent is not None):
        raise ValueError("--reason 和 --parent 需要与 --save 一起使用")
    if args.save is not None:
        plans.save_metadata(args.save, args.reason, args.parent)
    history = None
    if args.history:
        with database(root) as db:
            history = workout_log.records(db, dt.date.today(), 42)
            feedback = recovery.checkins(db, dt.date.today(), 3)
        state = recovery.readiness(feedback, dt.date.today())
        if state["level"] == "pause":
            return {"blocked": True, "reason": state["reason"], "recovery": state}
    body = training.generate(values, None, root)
    extra = {}
    if args.history:
        preview = plans.adapt(body, history, feedback, root)
        body = preview["plan"]
        extra["recovery"] = preview["recovery"]
        if not history:
            body["warnings"].append("近 42 天内没有记录，按初始方案生成。")
    if args.save:
        with database(root, write=True, create=args.parent is None) as db:
            extra["version"] = plans.save(db, body, args.save, args.reason, args.parent)
    return {**body, **extra}


def execute(args, root):
    try:
        if args.cmd == "profile":
            result = profile(args, root)
        elif args.cmd in ("evidence", "debate"):
            audience = {}
            if args.profile:
                with database(root) as db:
                    audience = read_profile(db)
            handler = evidence if args.cmd == "evidence" else debate
            result = handler.execute(args, root, updated_values(audience, params(args)))
        elif args.cmd == "demo":
            result = demo.execute(args, root)
        elif args.cmd == "pose":
            result = pose_analysis.run(args, root)
        elif args.cmd == "lab":
            start = args.action == "start"
            prepared = lab.design(args, root) if start else None
            create = start and args.save
            write = create or args.action in ("record", "skip", "stop", "undo")
            with database(root, write=write, create=create) as db:
                result = lab.execute(args, db, root, read_profile(db) if start else {}, prepared)
        elif args.cmd == "report":
            if args.demo:
                result = reports.execute(args, None, root)
            else:
                with database(root) as db:
                    result = reports.execute(args, db, root)
        elif args.cmd in ("import", "export"):
            result = import_training.execute(args, root)
        elif args.cmd == "plans":
            writing = args.action == "restore" or bool(getattr(args, "save", None))
            with database(root, write=writing) as db:
                result = plans.execute(
                    args, db, root, read_profile(db) if args.action == "adapt" else {}
                )
        elif args.cmd == "checkin":
            create = args.action == "set"
            prepared = recovery.prepare_checkin(args) if create else None
            with database(root, write=args.action != "list", create=create) as db:
                result = recovery.update(args, db, prepared)
        elif args.cmd == "review":
            with database(root) as db:
                result = (
                    plans.exercise_review(args, db, root, read_profile(db))
                    if args.plan
                    else recovery.review(args, db, root)
                )
        elif args.cmd == "log":
            entry = workout_log.prepare(args, root) if args.action in {"add", "replace"} else None
            write = args.action in {"add", "replace", "remove"}
            with database(root, write=write, create=args.action == "add") as db:
                if db is None and write:
                    raise ValueError("未找到该记录编号")
                result = workout_log.execute(args, db, root, entry)
        else:
            result = calculate(args, root)
        compact = bool(getattr(args, "compact", False))
        print(apilib.format_json({"code": 0, **result}, compact=compact, indent=2, allow_nan=False))
        return result.get("code", 0)
    except (ValueError, OSError, sqlite3.Error) as exc:
        compact = bool(getattr(args, "compact", False))
        print(apilib.format_json({"code": 2, "error": str(exc)}, compact=compact, indent=None, allow_nan=False))
        return 2
