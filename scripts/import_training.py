"""离线导入训记 v2 常规工作组、标准 CSV 和本工具的日志 JSON。先预览，再原子写入。"""

from __future__ import annotations

import csv
from collections import Counter
import datetime as dt
import hashlib
import io
import json
import math
from pathlib import Path
from types import SimpleNamespace

from comparability import clean_context, FIELDS
from training_data import database, digest, exists, new_file
from workout_log import alias_map, canonical, day, parse_sets, records, set_details

SCHEMA = "muscle-socrates/workouts-v1"
MAX_BYTES = 20_000_000


def register(sub, bounded):
    p = sub.add_parser("import", help="预览本地训记 JSON、日志 JSON 或逐组 CSV")
    p.add_argument("file")
    p.add_argument("--apply", metavar="TOKEN", help="确认预览结果后提供 preview_token")
    p.add_argument("--accept-partial", action="store_true", help="允许忽略已明确列出的不支持项目")
    p.add_argument(
        "--assume-completed",
        action="store_true",
        help="仅在确认文件只含完成组时处理缺失 done 的训记数据",
    )
    p.add_argument(
        "--dumbbell-basis",
        choices=("total", "per-hand-pair"),
        help="训记双手哑铃重量为总重或每手重量。单侧组需单独核实",
    )
    p = sub.add_parser("export", help="只导出指定周期的训练明细，不含档案或反馈")
    p.add_argument("file")
    p.add_argument("--days", type=bounded(1, 3660), default=365)
    p.add_argument("--end")


def boolean(value):
    if isinstance(value, (int, bool)) and value in (0, 1):
        return bool(value)
    if isinstance(value, str) and value.strip().casefold() in ("yes", "true", "是", "1", "完成"):
        return True
    if isinstance(value, str) and value.strip().casefold() in ("no", "false", "否", "0", "未完成"):
        return False
    raise ValueError("无法识别完成或徒手标记")


def as_number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ValueError("无法识别数值")
    n = float(value)
    if not math.isfinite(n):
        raise ValueError("数值必须有限")
    return n


def load_kg(s, factor):
    if s.get("items") or any(
        s.get(k) for k in ("leftWeight", "rightWeight", "left_weight", "right_weight")
    ):
        raise ValueError("复合组或左右重量必须先拆分核对")
    if s.get("metrics") and s.get("reps") is None:
        raise ValueError("暂不导入有氧或计时组")
    if s.get("weight_kg") not in (None, ""):
        explicit_unit = str(s.get("unit") or "").casefold().strip()
        if explicit_unit and explicit_unit not in ("kg", "公斤", "千克"):
            raise ValueError("weight_kg 和显式单位不一致")
        if s.get("weight") not in (None, "") and as_number(s["weight"]) != as_number(s["weight_kg"]):
            raise ValueError("两列重量冲突，请确认实际工作组重量")
        value, unit = s["weight_kg"], "kg"
    else:
        value, unit = s.get("weight"), str(s.get("unit") or "").casefold().strip()
    if boolean(s.get("selfWeight", False)):
        if value not in (None, "", 0, "0"):
            raise ValueError("负重徒手组须先核对外部重量")
        return None
    if unit not in ("kg", "公斤", "千克", "lb", "lbs", "磅"):
        raise ValueError("缺少 kg / lb 单位或未明确徒手")
    converted = as_number(value) * (0.45359237 if unit in ("lb", "lbs", "磅") else 1)
    return round(converted * factor, 4)


def normalize(date, name, sets, context, rir, aliases, factor=1):
    if not isinstance(date, str) or not date.strip() or not isinstance(name, str):
        raise ValueError("缺少日期或动作名")
    date = day(date.strip()).isoformat()
    name = canonical(name, aliases)
    if not sets or not isinstance(sets, list) or any(not isinstance(s, dict) for s in sets):
        raise ValueError("工作组为空或格式错误")
    if not isinstance(context, dict):
        raise ValueError("动作条件应为对象")
    weights = [load_kg(s, factor) for s in sets]
    if any(x is None for x in weights) and not all(x is None for x in weights):
        raise ValueError("徒手和负重组需拆开记录")
    nums = [as_number(s.get("reps")) for s in sets]
    if not all(n.is_integer() for n in nums):
        raise ValueError("次数须为整数")
    args = SimpleNamespace(
        kg=None if weights[0] is None else ",".join(map(str, weights)),
        reps=",".join(str(int(n)) for n in nums),
        rir=None if rir in (None, "") else as_number(rir),
    )
    return {
        "date": date,
        "exercise": name,
        "sets": parse_sets(args),
        "last_set_rir": args.rir,
        "context": clean_context(context),
    }


def xunji(data, args, aliases, ignored, errors):
    # 接受单日响应、按天组成的列表，以及 res 中直接给出训练列表的格式。
    result = []
    for batch in data if isinstance(data, list) else [data]:
        if not isinstance(batch, dict) or batch.get("success") is False:
            raise ValueError("不是成功的训记数据响应")
        payload = batch.get("res", batch)
        outer_date = batch.get("datestr")
        if isinstance(payload, dict):
            outer_date = payload.get("datestr", outer_date)
            trains = payload.get("trains", [payload] if "movements" in payload else None)
        else:
            trains = payload
        if not isinstance(trains, list):
            raise ValueError("缺少 res.trains 或 movements 数组")
        for session in trains:
            if not isinstance(session, dict) or not isinstance(session.get("movements"), list):
                raise ValueError("每条训练须包含 movements 列表")
            date = session.get("datestr", outer_date)
            for item in session["movements"]:
                index = len(result) + len(errors) + 1
                try:
                    if not isinstance(item, dict) or not isinstance(item.get("sets"), list):
                        raise ValueError("缺少 sets")
                    name = item.get("name")
                    if not isinstance(name, str):
                        raise ValueError("缺少动作名称")
                    pending = []
                    for s in item["sets"]:
                        if not isinstance(s, dict):
                            raise ValueError("训练组格式不支持")
                        if "done" not in s and not args.assume_completed:
                            raise ValueError("缺少 done，不能假定已完成")
                        if not boolean(s.get("done", True)):
                            ignored["unfinished"] += 1
                            continue
                        if any(boolean(s[k]) for k in ("warmup", "isWarmup", "is_warmup") if k in s):
                            ignored["warmup"] += 1
                            continue
                        pending.append(s)
                    if not pending:
                        continue
                    factor = 1
                    if "哑铃" in name or "dumbbell" in name.casefold():
                        if not args.dumbbell_basis:
                            raise ValueError("需确认哑铃重量是两只合计还是每手重量")
                        if args.dumbbell_basis == "per-hand-pair":
                            if any(
                                word in name.casefold()
                                for word in ("单臂", "单手", "交替", "single", "alternat")
                            ):
                                raise ValueError("单侧或交替动作不能按双手自动翻倍")
                            factor = 2
                    result.append(
                        normalize(date, name, pending, {}, pending[-1].get("rir"), aliases, factor)
                    )
                except (TypeError, ValueError) as exc:
                    errors.append({"movement": index, "error": str(exc)})
    return result


def csv_rows(text, aliases, ignored):
    mapping = {
        "日期": "date",
        "动作": "exercise",
        "重量": "weight",
        "单位": "unit",
        "次数": "reps",
        "末组RIR": "rir",
        "场次": "session",
        "徒手": "selfWeight",
        "器械": "apparatus",
        "变式": "variant",
        "体重": "body_kg",
        "休息秒": "rest_s",
        "幅度": "rom",
        "节奏": "tempo",
        "辅助": "assisted",
        "完成": "done",
        "热身": "warmup",
        "总重量kg": "weight_kg",
    }
    data = csv.DictReader(io.StringIO(text, newline=""), strict=True)
    data.fieldnames = [mapping.get(x.strip(), x.strip()) for x in (data.fieldnames or [])]
    if not {"date", "exercise", "reps"} <= set(data.fieldnames) or len(data.fieldnames) != len(
        set(data.fieldnames)
    ):
        raise ValueError("CSV 需包含日期、动作、次数以及重量单位或徒手标记，列名不能重复")
    groups = {}
    for number, r in enumerate(data, 2):
        if None in r or None in r.values():
            raise ValueError(f"第 {number} 行列数错误")
        r = {key: value.strip() for key, value in r.items()}
        if r.get("done") and not boolean(r["done"]):
            ignored["unfinished"] += 1
            continue
        if r.get("warmup") and boolean(r["warmup"]):
            ignored["warmup"] += 1
            continue
        if r.get("assisted"):
            r["assisted"] = "yes" if boolean(r["assisted"]) else "no"
        if not r.get("selfWeight"):
            r["selfWeight"] = False
        if not r["date"]:
            raise ValueError(f"第 {number} 行缺少训练日期")
        key = (day(r["date"]).isoformat(), r.get("session", ""), canonical(r["exercise"], aliases))
        groups.setdefault(key, []).append(r)
    result = []
    for (date, _, name), sets in groups.items():
        context = {}
        cleaned = [clean_context(row) for row in sets]
        for key in FIELDS:
            values = {s[key] for s in cleaned if key in s}
            if len(values) > 1:
                raise ValueError(f"同一训练场次出现不同的 {key}，请拆分场次")
            if values:
                context[key] = values.pop()
        result.append(normalize(date, name, sets, context, sets[-1].get("rir"), aliases))
    return result


def parse(args, root):
    path = Path(args.file)
    if not path.is_file() or not 0 < path.stat().st_size <= MAX_BYTES:
        raise ValueError("请选择不超过 20 MB 的非空本地 CSV 或 JSON")
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("请确认文件为 UTF-8 编码的 CSV/JSON。中文 Excel 请另存为 CSV UTF-8 后重试。") from exc
    aliases = alias_map(root)
    ignored = {"unfinished": 0, "warmup": 0}
    errors = []
    if path.suffix.casefold() == ".csv":
        kind = "csv"
        try:
            rows = csv_rows(text, aliases, ignored)
        except csv.Error as exc:
            raise ValueError("CSV 分隔符或引号错误") from exc
    else:
        data = json.loads(text)
        if isinstance(data, dict) and data.get("schema") == SCHEMA:
            kind = "muscle"
            rows = []
            if not isinstance(data.get("records"), list):
                raise ValueError("日志缺少 records 列表")
            for item in data["records"]:
                if (
                    not isinstance(item, dict)
                    or not isinstance(item.get("sets"), list)
                    or any(not isinstance(s, dict) or "kg" not in s for s in item["sets"])
                ):
                    raise ValueError("日志结构不完整")
                sets = [
                    {"weight_kg": s["kg"], "selfWeight": s["kg"] is None, "reps": s.get("reps")}
                    for s in item["sets"]
                ]
                rows.append(
                    normalize(
                        item.get("date"),
                        item.get("exercise"),
                        sets,
                        item.get("context", {}),
                        item.get("last_set_rir"),
                        aliases,
                    )
                )
        else:
            kind = "xunji"
            rows = xunji(data, args, aliases, ignored, errors)
    return {
        "file_sha256": hashlib.sha256(raw).hexdigest(),
        "source": kind,
        "rows": rows,
        "skipped_sets": ignored,
        "errors": errors,
    }


def fingerprint(row):
    return digest([row[k] for k in ("date", "exercise", "sets")])


def occurrence_key(key, occurrence):
    return key if occurrence == 1 else digest([key, occurrence])


def preview(db, parsed):
    known = set()
    if exists(db, "workouts"):
        occurrences = Counter()
        for r in db.execute("SELECT day,exercise,sets_json FROM workouts"):
            key = digest([r["day"], r["exercise"], json.loads(r["sets_json"])])
            occurrences[key] += 1
            known.add(occurrence_key(key, occurrences[key]))
    if exists(db, "workout_details"):
        known.update(
            r[0]
            for r in db.execute("SELECT source_key FROM workout_details WHERE source_key IS NOT NULL")
        )
    accepted, duplicates = [], []
    occurrences = Counter()
    for i, r in enumerate(parsed["rows"], 1):
        key = fingerprint(r)
        # 本工具原生备份区分显式重复组，导入第三方文件则保守列为疑似重复。
        if parsed["source"] == "muscle":
            occurrences[key] += 1
            key = occurrence_key(key, occurrences[key])
        if key in known:
            duplicates.append({"row": i, "date": r["date"], "exercise": r["exercise"]})
        else:
            accepted.append({**r, "source_key": key})
            known.add(key)
    token = digest([parsed, accepted, duplicates])
    return {
        **parsed,
        "rows": accepted,
        "duplicates": duplicates,
        "new_records": len(accepted),
        "preview_token": token,
    }


def execute(args, root):
    if args.cmd == "export":
        end = day(args.end)
        with database(root) as db:
            rows = records(db, end, args.days)
        data = {
            "schema": SCHEMA,
            "from": (end - dt.timedelta(days=args.days - 1)).isoformat(),
            "to": end.isoformat(),
            "records": rows,
        }
        return {
            "written": new_file(args.file, json.dumps(data, ensure_ascii=False, indent=2)),
            "count": len(rows),
        }
    parsed = parse(args, root)
    with database(root) as db:
        report = preview(db, parsed)
    if not args.apply:
        return {**report, "written": 0}
    if report["preview_token"] != args.apply:
        raise ValueError("文件、参数或已有记录已变化，请重新预览")
    if report["errors"] and not args.accept_partial:
        raise ValueError("含不支持的动作，请核对预览。只导入已解析部分需明确 --accept-partial")
    if not report["rows"]:
        return {**report, "written": 0}
    ids = []
    with database(root, write=True, create=True) as db:
        if preview(db, parsed)["preview_token"] != args.apply:
            raise ValueError("现有记录已变更，未写入")
        for r in report["rows"]:
            cursor = db.execute(
                "INSERT INTO workouts(day,exercise,sets_json,last_rir) VALUES(?,?,?,?)",
                (r["date"], r["exercise"], json.dumps(r["sets"]), r["last_set_rir"]),
            )
            ids.append(cursor.lastrowid)
            set_details(db, cursor.lastrowid, r["context"], parsed["source"], r["source_key"])
    return {
        "ids": ids,
        "written": len(ids),
        "file_sha256": report["file_sha256"],
        "duplicates": report["duplicates"],
        "errors": report["errors"],
        "skipped_sets": report["skipped_sets"],
    }
