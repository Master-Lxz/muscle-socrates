"""同负重表现比较。仅检查记录条件，不估算力量增长或因果。"""

from __future__ import annotations

import unicodedata

LABELS = {
    "exercise": "动作",
    "day": "训练日期",
    "sets": "工作组数",
    "kg": "各组外部负重",
    "apparatus": "器械",
    "variant": "动作变式",
    "rom": "动作幅度",
    "assisted": "辅助",
    "tempo": "动作节奏",
    "rest_s": "组间休息",
    "rir": "末组余力",
    "body_kg": "徒手时体重",
}
QUESTIONS = {
    "apparatus": "两次用的是同一器械或同一台机器吗？",
    "rom": "两次动作的起止位置和幅度一致吗？",
    "assisted": "两次是否都独立完成，没有同伴或器械辅助？",
    "tempo": "两次的下放速度和停顿方式相同吗？",
    "rest_s": "两次每组之间分别休息了多少秒？",
    "rir": "两次最后一组分别估计还能做几次？",
    "variant": "两次做的是同一种动作变式吗？",
    "body_kg": "两次徒手训练的体重记录分别是多少？",
}
FIELDS = ("apparatus", "variant", "rom", "assisted", "tempo", "rest_s", "body_kg")


def register(parser):
    parser.add_argument("--apparatus", help="能区分具体器械的名称，如 A馆腿举1号")
    parser.add_argument("--variant", help="变式，如暂停、上斜")
    parser.add_argument("--rom", help="幅度或起止位置，如触胸")
    parser.add_argument("--assisted", choices=("yes", "no"), help="是否有辅助")
    parser.add_argument("--tempo", help="节奏或停顿描述")
    parser.add_argument("--rest-s", type=int, help="工作组间休息秒数")
    parser.add_argument("--body-kg", type=float, help="徒手训练当日体重，仅作可比性核对")


def clean_context(data):
    result = {}
    for key in FIELDS:
        value = data.get(key)
        if isinstance(value, str) and value.strip().casefold() in {
            "未知",
            "不知道",
            "不清楚",
            "没记录",
            "不详",
            "未记录",
            "unknown",
            "n/a",
            "?",
        }:
            continue
        if value is None or value == "":
            continue
        if key == "rest_s":
            if isinstance(value, bool) or not str(value).isdigit() or not 0 <= int(value) <= 7200:
                raise ValueError("组间休息需为 0 至 7200 秒的整数")
            value = int(value)
        elif key == "body_kg":
            if (
                isinstance(value, bool)
                or not isinstance(value, (float, int, str))
                or not 15 <= float(value) <= 400
            ):
                raise ValueError("请复核徒手当日体重单位 kg")
            value = float(value)
        else:
            if not isinstance(value, str):
                raise ValueError(f"{LABELS[key]} 必须是文字")
            value = " ".join(unicodedata.normalize("NFKC", value).split())
            if not 1 <= len(value) <= 80 or key == "assisted" and value not in ("yes", "no"):
                raise ValueError(f"请核对{LABELS[key]}取值")
        result[key] = value
    return result


def compare(a, b, *, vary=None, aliases=None):
    """按记录中的条件严格配对。个人实验仅豁免预先指定的单一变量。"""
    differences, missing = [], []
    first, second = a.get("context", {}), b.get("context", {})
    loads = [[s["kg"] for s in r["sets"]] for r in (a, b)]
    if aliases:
        ex_a, ex_b = (
            aliases.get(" ".join(unicodedata.normalize("NFKC", r["exercise"]).split()).casefold(),
                        " ".join(unicodedata.normalize("NFKC", r["exercise"]).split()))
            for r in (a, b)
        )
    else:
        ex_a, ex_b = a["exercise"], b["exercise"]
    if ex_a != ex_b:
        differences.append("exercise")
    if a["date"] == b["date"]:
        differences.append("day")
    if len(loads[0]) != len(loads[1]):
        differences.append("sets")
    elif loads[0] != loads[1]:
        differences.append("kg")
    for key in ("apparatus", "variant", "assisted", "rom", "rest_s", "tempo", "body_kg"):
        x, y = first.get(key), second.get(key)
        if (
            key == vary
            or (key == "variant" and not x and not y)
            or (key == "rest_s" and max(map(len, loads)) == 1)
            or (key == "body_kg" and None not in loads[0] + loads[1])
        ):
            continue
        if key == "assisted" and "yes" in (x, y):
            # 即使都标为辅助，实际辅助力也未知。
            differences.append(key)
        elif x is None or y is None:
            missing.append(key)
        elif str(x).casefold() != str(y).casefold():
            differences.append(key)
    rir = (a["last_set_rir"], b["last_set_rir"])
    if None in rir:
        missing.append("rir")
    elif rir[0] != rir[1]:
        differences.append("rir")
    status = "different" if differences else "incomplete" if missing else "comparable"
    delta = sum(s["reps"] for s in b["sets"]) - sum(s["reps"] for s in a["sets"])
    reasons = [LABELS[k] for k in differences]
    if differences:
        reason = "不能直接比较，以下条件发生变化或不可控：" + "、".join(reasons)
    elif missing:
        reason = "可比条件缺失：" + "、".join(LABELS[k] for k in missing)
    else:
        reason = f"记录条件相同，后一次总次数变化 {delta:+d}。只反映本次表现。"
    changed_questions = {
        "apparatus": "下次准备在哪台器械上继续记录，以便和同一台的表现比较？",
        "assisted": "下一次比较能否把独立完成的次数和有辅助的次数分开记录？",
        "rest_s": "下次准备沿用哪一次的组间休息时间？",
        "variant": "你接下来计划固定哪一种动作变式？",
        "rom": "接下来准备固定哪一个动作起止位置？",
        "kg": "你更想比较相同负重下的次数，还是相同次数下的负重？",
    }
    question = next((changed_questions[k] for k in differences if k in changed_questions), None)
    if not differences and missing:
        question = QUESTIONS[missing[0]]
    return {
        "ids": [a["id"], b["id"]],
        "dates": [a["date"], b["date"]],
        "status": status,
        "different": differences,
        "missing": missing,
        "observed_rep_delta": delta,
        "comparable_rep_delta": delta if status == "comparable" else None,
        "reason": reason,
        "question": question,
    }


def target_conflicts(latest, exercise, rest_s):
    """两次训练相互可比，仍可能与下一次计划的器械或条件不同。"""
    context = latest.get("context", {})
    conflicts = []
    if len(latest["sets"]) > 1 and context.get("rest_s") != rest_s:
        conflicts.append("休息时长")
    if context.get("variant") and context["variant"] not in exercise:
        conflicts.append("动作变式")
    apparatus = context.get("apparatus", "").casefold()
    incompatible = {
        "杠铃": ("哑铃", "史密斯", "固定器械", "smith", "dumbbell"),
        "哑铃": ("杠铃", "史密斯", "固定器械", "barbell", "smith"),
        "徒手": ("哑铃", "杠铃", "史密斯", "负重", "barbell", "dumbbell", "smith"),
    }
    if any(
        k in exercise and any(word in apparatus for word in words) for k, words in incompatible.items()
    ):
        conflicts.append("器械类型")
    if "杠铃" in exercise and latest["sets"][0]["kg"] is None:
        conflicts.append("负重方式")
    return conflicts
