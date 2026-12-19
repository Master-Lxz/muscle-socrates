"""按日期记录工作组。外部负重用 kg，徒手组只计次数。"""

from __future__ import annotations

import datetime as dt
import json
import math
import unicodedata

import comparability
from training_data import exists, encode


def register(parser):
    actions = parser.add_subparsers(dest="action", required=True)
    for action, help_text in [("add", "记录一个动作"), ("replace", "按编号完整替换一条训练记录")]:
        cmd = actions.add_parser(action, help=help_text)
        if action == "replace":
            cmd.add_argument("id", type=int)
        cmd.add_argument("exercise")
        cmd.add_argument("--date", help="YYYY-MM-DD，新增默认今天，替换默认原日期")
        cmd.add_argument("--reps", required=True, help="每组次数，以逗号分隔，例如 10,9,7")
        load = cmd.add_mutually_exclusive_group(required=True)
        load.add_argument("--kg", help="外部总重量，统一重量或每组分别输入，例如 60 或 60,60,55")
        load.add_argument("--bodyweight", action="store_true", help="徒手，不估算负重量")
        cmd.add_argument("--rir", type=float, help="最后一组剩余可做次数")
        comparability.register(cmd)
        cmd.add_argument("--allow-repeat", action="store_true", help="确认是另一条完全相同的记录")
    compare = actions.add_parser("compare", help="按两个编号比较训练条件")
    compare.add_argument("first", type=int)
    compare.add_argument("second", type=int)
    remove = actions.add_parser("remove", help="按编号移除一条记录")
    remove.add_argument("id", type=int)
    for action, hint in [("list", "查询明细"), ("summary", "对比本期与前一等长周期")]:
        cmd = actions.add_parser(action, help=hint)
        cmd.add_argument("--end", help="末日，含当日，默认今天")
        cmd.add_argument("--days", type=int, default=7)
        cmd.add_argument("--exercise")


# 仅将同一动作的精确译名和拼写合并。排除项可以向下覆盖，训练记录不能反向归入泛名。
FAMILIES = {
    "卧推": {"杠铃卧推", "哑铃卧推", "哑铃地板卧推", "上斜哑铃卧推", "上斜杠铃卧推", "史密斯卧推"},
    "深蹲": {"杠铃深蹲", "徒手深蹲", "高脚杯深蹲"},
    "硬拉": {"传统硬拉", "罗马尼亚硬拉", "杠铃罗马尼亚硬拉", "哑铃罗马尼亚硬拉", "弹力带罗马尼亚硬拉"},
    "罗马尼亚硬拉": {"杠铃罗马尼亚硬拉", "哑铃罗马尼亚硬拉", "弹力带罗马尼亚硬拉"},
    "划船": {
        "坐姿划船",
        "坐姿绳索划船",
        "哑铃划船",
        "俯身哑铃划船",
        "单臂哑铃划船",
        "胸托划船",
        "杠铃划船",
        "脚踩弹力带俯身划船",
    },
    "坐姿划船": {"坐姿绳索划船"},
    "哑铃划船": {"俯身哑铃划船", "单臂哑铃划船"},
    "推举": {"坐姿哑铃推举", "站姿哑铃推举", "杠铃推举", "弹力带推举"},
    "侧平举": {"哑铃侧平举", "绳索侧平举", "弹力带侧平举"},
    "弯举": {"哑铃弯举", "绳索弯举", "锤式弯举", "杠铃弯举", "弹力带弯举"},
    "臀推": {"杠铃臀推"},
    "臀桥": {"哑铃臀桥", "单腿臀桥"},
    "弓步": {"反向弓步", "哑铃反向弓步"},
    "反向弓步": {"哑铃反向弓步"},
}


def clean_name(text):
    return " ".join(unicodedata.normalize("NFKC", text).split())


def alias_map(root):
    aliases = {}
    groups = json.loads((root / "config" / "exercise_aliases.json").read_text("utf8"))
    for key, synonyms in groups.items():
        if key in {"减脂", "增肌", "蛋白粉", "肌酸"}:
            continue
        for term in [key, *synonyms]:
            term = clean_name(term)
            # 兼容旧词典里挂在“卧推/深蹲”下的带器械名称。
            if term in FAMILIES.get(key, ()) or (term != key and term in groups):
                continue
            lower = term.casefold()
            if lower in aliases and aliases[lower] != key:
                raise ValueError(f"动作别名 {term} 同时指向两个动作，请先核对词典")
            aliases[lower] = key
    return aliases


def canonical(name, aliases):
    name = clean_name(name)
    if not name or len(name) > 80:
        raise ValueError("动作名需为 1 至 80 个字符")
    return aliases.get(name.casefold(), name)


def canonical_or_raw(name, aliases):
    cleaned = clean_name(name)
    return aliases.get(cleaned.casefold(), cleaned) if aliases else cleaned


def exclusions(names, aliases):
    """泛名排除项同样拦住已知变式。只排除具体变式时保留其他动作。"""
    result = set()
    for name in names:
        key = canonical(name, aliases)
        result.add(key)
        result.update(FAMILIES.get(key, ()))
    return result


def day(text):
    value = dt.date.fromisoformat(text) if text else dt.date.today()
    if value > dt.date.today() or value.year < 1900:
        raise ValueError("请提供 1900 年至今天的实际训练日期")
    return value


def parse_sets(args):
    try:
        reps = [int(n) for n in args.reps.replace("，", ",").split(",")]
        kg = [float(x) for x in args.kg.replace("，", ",").split(",")] if args.kg is not None else [None]
    except ValueError as exc:
        raise ValueError("请用逗号分隔各组的数字") from exc
    if not 1 <= len(reps) <= 100 or any(not 1 <= n <= 1000 for n in reps):
        raise ValueError("请检查工作组数和次数，次数必须是正整数")
    if len(kg) == 1:
        kg *= len(reps)
    if len(kg) != len(reps):
        raise ValueError("重量数量须为一个或与组数一致")
    if any(w is not None and (not math.isfinite(w) or not 0 < w <= 2000) for w in kg):
        raise ValueError("外部重量需为正数，徒手请用 --bodyweight")
    if args.rir is not None and not 0 <= args.rir <= 10:
        raise ValueError("最后一组 RIR 应在 0 至 10 之间")
    return [{"kg": w, "reps": n} for w, n in zip(kg, reps)]


def unpack(row):
    sets = json.loads(row["sets_json"])
    volume = None if sets[0]["kg"] is None else round(sum(s["kg"] * s["reps"] for s in sets), 3)
    return {
        "id": row["id"],
        "date": row["day"],
        "exercise": row["exercise"],
        "sets": sets,
        "last_set_rir": row["last_rir"],
        "total_reps": sum(s["reps"] for s in sets),
        "volume_kg": volume,
        "context": json.loads(row["context"] or "{}"),
        "origin": row["origin"] or "manual",
    }


def select_records(db):
    if exists(db, "workout_details"):
        return (
            "SELECT w.*, d.context, d.origin FROM workouts w LEFT JOIN workout_details d "
            "ON w.id=d.workout_id"
        )
    return "SELECT w.*, NULL AS context, NULL AS origin FROM workouts w"


def get_record(db, record_id):
    if not exists(db, "workouts"):
        return None
    row = db.execute(select_records(db) + " WHERE w.id=?", (record_id,)).fetchone()
    return unpack(row) if row else None


def set_details(db, record_id, context, origin="manual", key=None):
    db.execute(
        """INSERT INTO workout_details (workout_id,context,origin,source_key) VALUES(?,?,?,?)
                  ON CONFLICT(workout_id) DO UPDATE SET context=excluded.context""",
        (record_id, encode(context), origin, key),
    )


def records(db, end, days, exercise=None, aliases=None):
    if not exists(db, "workouts"):
        return []
    start = end - dt.timedelta(days=days - 1)
    query = select_records(db) + " WHERE day BETWEEN ? AND ?"
    values = [start.isoformat(), end.isoformat()]
    if exercise and not aliases:
        query += " AND exercise=?"
        values.append(exercise)
    rows = [unpack(r) for r in db.execute(query + " ORDER BY day,id", values)]
    if exercise and aliases:
        target = canonical(exercise, aliases)
        return [r for r in rows if canonical_or_raw(r["exercise"], aliases) == target]
    return rows


def summarize(rows, end, days, aliases=None):
    totals = {}
    for r in rows:
        key = canonical_or_raw(r["exercise"], aliases) if aliases else r["exercise"]
        stats = totals.setdefault(
            key,
            {
                "sets": 0,
                "reps": 0,
                "weighted_sets": 0,
                "external_volume_kg": None,
                "max_external_kg": None,
            },
        )
        stats["sets"] += len(r["sets"])
        stats["reps"] += r["total_reps"]
        if r["volume_kg"] is not None:
            stats["weighted_sets"] += len(r["sets"])
            stats["external_volume_kg"] = round((stats["external_volume_kg"] or 0) + r["volume_kg"], 3)
            stats["max_external_kg"] = max(stats["max_external_kg"] or 0, *(s["kg"] for s in r["sets"]))
    return {
        "from": (end - dt.timedelta(days=days - 1)).isoformat(),
        "to": end.isoformat(),
        "training_days": len({r["date"] for r in rows}),
        "entries": len(rows),
        "exercises": totals,
    }


def prepare(args, root):
    date = day(args.date).isoformat() if args.date or args.action == "add" else None
    name = canonical(args.exercise, alias_map(root))
    sets = json.dumps(parse_sets(args), allow_nan=False)
    return date, name, sets, comparability.clean_context(vars(args))


def execute(args, db, root, prepared=None):
    if args.action == "compare":
        a, b = (get_record(db, i) for i in (args.first, args.second))
        if not a or not b or a["id"] == b["id"]:
            raise ValueError("需提供两条不同的已有记录编号")
        a, b = sorted((a, b), key=lambda x: (x["date"], x["id"]))
        return {"comparison": comparability.compare(a, b, aliases=alias_map(root)), "records": [a, b]}
    if args.action in {"list", "summary"}:
        if not 1 <= args.days <= 3660:
            raise ValueError("查询天数应在 1 至 3660 之间")
        end = day(args.end)
        aliases = alias_map(root)
        name = canonical(args.exercise, aliases) if args.exercise else None
        current = records(db, end, args.days, name, aliases)
        if args.action == "list":
            return {"records": current}
        previous_end = end - dt.timedelta(days=args.days)
        previous = records(db, previous_end, args.days, name, aliases)
        return {
            "current": summarize(current, end, args.days, aliases),
            "previous": summarize(previous, previous_end, args.days, aliases),
            "note": "未记录不等于未训练。外部负重量只计有重量的组，训练日按日期去重。",
        }
    old = None
    if args.action in {"remove", "replace"}:
        old = db.execute("SELECT * FROM workouts WHERE id=?", (args.id,)).fetchone()
        if old is None:
            raise ValueError("未找到该记录编号")
        if args.action == "remove":
            db.execute("DELETE FROM workouts WHERE id=?", (args.id,))
            return {"removed": args.id}
    date, name, sets, context = prepared
    if date is None:
        date = old["day"]
    values = (date, name, sets, args.rir)
    duplicate = db.execute(
        select_records(db)
        + """ WHERE day=? AND exercise=?
                            AND sets_json=? AND last_rir IS ? AND w.id!=?
                            AND COALESCE(d.context, '{}')=?""",
        (*values, old["id"] if old else -1, encode(context)),
    ).fetchone()
    if duplicate and not args.allow_repeat:
        raise ValueError(f"与记录 {duplicate['id']} 完全相同，未重复写入。确为另一条时用 --allow-repeat")
    if old:
        record_id = old["id"]
        db.execute(
            "UPDATE workouts SET day=?, exercise=?, sets_json=?, last_rir=? WHERE id=?",
            (*values, record_id),
        )
    else:
        record_id = db.execute(
            "INSERT INTO workouts (day,exercise,sets_json,last_rir) VALUES (?,?,?,?)", values
        ).lastrowid
    set_details(db, record_id, context)
    return {"record": get_record(db, record_id)}
