"""一周力量训练草案，适用于无特殊限制的成年训练者。"""

from __future__ import annotations

from collections import Counter

from workout_log import alias_map, canonical, canonical_or_raw, exclusions
from comparability import compare, target_conflicts

MUSCLES = ("chest", "back", "quads", "posterior", "shoulders", "biceps", "triceps", "core")
# 只统计主要训练部位。变式按器械划分，不能用不同变式的负重互相推算。
CATALOG = {
    "gym": {
        "chest": ["杠铃卧推", "坐姿器械推胸", "上斜哑铃卧推"],
        "back": ["坐姿绳索划船", "高位下拉", "胸托划船"],
        "quads": ["腿举", "杠铃深蹲", "高脚杯深蹲"],
        "posterior": ["哑铃罗马尼亚硬拉", "坐姿腿弯举", "杠铃臀推"],
        "shoulders": ["坐姿哑铃推举", "哑铃侧平举"],
        "biceps": ["哑铃弯举", "绳索弯举"],
        "triceps": ["绳索下压", "窄距俯卧撑"],
    },
    "dumbbell": {
        "chest": ["哑铃地板卧推", "俯卧撑"],
        "back": ["俯身哑铃划船", "单臂哑铃划船"],
        "quads": ["高脚杯深蹲", "哑铃反向弓步"],
        "posterior": ["哑铃罗马尼亚硬拉", "哑铃臀桥"],
        "shoulders": ["站姿哑铃推举", "哑铃侧平举"],
        "biceps": ["哑铃弯举", "锤式弯举"],
        "triceps": ["哑铃过顶臂屈伸", "窄距俯卧撑"],
    },
    "band": {
        "chest": ["俯卧撑", "弹力带绕背推胸"],
        "back": ["脚踩弹力带俯身划船"],
        "quads": ["徒手深蹲", "反向弓步"],
        "posterior": ["弹力带罗马尼亚硬拉", "臀桥"],
        "shoulders": ["弹力带推举", "弹力带侧平举"],
        "biceps": ["弹力带弯举"],
        "triceps": ["窄距俯卧撑"],
    },
    "bodyweight": {
        "chest": ["俯卧撑", "跪姿俯卧撑"],
        "quads": ["徒手深蹲", "反向弓步"],
        "posterior": ["臀桥", "单腿臀桥"],
        "shoulders": ["靠墙滑臂"],
        "triceps": ["窄距俯卧撑"],
    },
}
DAYS = {1: [1], 2: [1, 4], 3: [1, 3, 5], 4: [1, 2, 4, 5], 5: [1, 2, 4, 5, 6], 6: [1, 2, 3, 4, 5, 6]}
UPPER = "chest back shoulders biceps triceps"
LOWER = "quads posterior core"
FULL = [
    "quads chest back posterior shoulders core biceps triceps",
    "posterior back chest quads core shoulders triceps biceps",
    "back quads posterior chest shoulders core biceps triceps",
]
SPLIT = ["chest shoulders triceps", "back biceps core", "quads posterior"]


def sessions(count):
    if count <= 3:
        return FULL[:count]
    if count == 4:
        return [UPPER, LOWER, UPPER, LOWER]
    return [UPPER, LOWER, *SPLIT] if count == 5 else SPLIT * 2


def progress(history, key, target_sets, low, high, *, target=None, aliases=None):
    """同名动作、相同组数与重量、不同训练日才允许给出加重提示。"""
    matches = [r for r in history if canonical_or_raw(r["exercise"], aliases) == key]
    if not matches:
        return {"action": "baseline", "reason": "无同动作记录，先建立基线"}
    latest = matches[-1]
    result = {
        "last_id": latest["id"],
        "last_date": latest["date"],
        "action": "review",
        "reason": "先核对器械、动作幅度、重量口径及恢复",
    }
    if len(matches) >= 2:
        result["comparison"] = compare(matches[-2], latest, aliases=aliases)
    if (
        len(matches) >= 2
        and result["comparison"]["different"]
        and "kg" not in result["comparison"]["different"]
    ):
        result["reason"] = result["comparison"]["reason"]
    if latest.get("context", {}).get("assisted") == "yes":
        return dict(result, action="review", reason="本次有辅助，不能按独立完成推算加重")
    if len(latest["sets"]) != target_sets or latest["last_set_rir"] is None:
        return result
    if latest["last_set_rir"] < 1 or min(s["reps"] for s in latest["sets"]) < low:
        return dict(
            result, action="hold", reason="末组接近极限或未达次数下限，暂不加重，先检查恢复和技术"
        )
    if len(matches) >= 2 and set(result["comparison"]["different"]) - {"kg"}:
        return dict(result, action="review", reason=result["comparison"]["reason"])
    result.update(action="repeat", reason="维持当前难度，动作稳定时优先补足次数")
    if len(matches) < 2:
        return result
    previous = matches[-2]
    counts = Counter(r["date"] for r in matches)
    if any(counts[r["date"]] != 1 for r in (previous, latest)):
        return result
    load = latest["sets"][0]["kg"]
    for row in [previous, latest]:
        if (
            len(row["sets"]) != target_sets
            or (row["last_set_rir"] or 0) < 2
            or not all(s["kg"] == load and s["reps"] >= high for s in row["sets"])
        ):
            return result
    if result["comparison"]["status"] != "comparable":
        return dict(result, action="review", reason=result["comparison"]["reason"])
    if target:
        conflicts = target_conflicts(latest, target["exercise"], target["rest_seconds"])
        if conflicts:
            return dict(
                result,
                action="review",
                reason="历史记录与本次计划条件不同，请核对" + "、".join(conflicts),
            )
    return dict(
        result,
        action="consider_progression",
        previous_id=previous["id"],
        reason="两次达到次数上限且有余力。确认动作质量和恢复后可试最小加重或稍难变式",
    )


def exercise_seconds(sets, rest_seconds):
    """器械切换 1 分钟、每组 1 分钟，加上组间休息；以整秒累计后统一换算。"""
    return 60 * (1 + sets) + (sets - 1) * rest_seconds


def generate(values, history, root):
    if values.get("adult") == "no" or values.get("age", 18) < 18 or values.get("special") == "yes":
        raise ValueError("成人通用模板不适用，需根据个人限制单独评估")
    defaults = {"goal": "general", "level": "beginner", "days": 3, "minutes": 45, "equipment": "gym"}
    settings = {key: values.get(key, val) for key, val in defaults.items()}
    count, budget = settings["days"], settings["minutes"]
    focus = values.get("focus", [])
    exclude = values.get("exclude", [])
    aliases = alias_map(root)
    avoided = exclusions(exclude, aliases)
    equipment = settings["equipment"]
    catalog = {**CATALOG[equipment], "core": ["死虫式", "鸟狗式"]}
    variants = {
        group: [(name, canonical(name, aliases)) for name in names] for group, names in catalog.items()
    }
    options = {group: [p for p in choices if p[1] not in avoided] for group, choices in variants.items()}
    warnings = []
    available = {key for pairs in variants.values() for _, key in pairs}
    for name in sorted(n for n in exclude if not exclusions([n], aliases) & available):
        warnings.append(f"排除项「{name}」未精确匹配动作库，需人工检查同类变式")
    if count == 1:
        warnings.append("仅排一天。若条件允许，可另找一天分散全身练习。")
    if equipment == "bodyweight":
        warnings.append("无可用拉力器械或可靠支点，缺少背部拉力动作。可在有合适器械后补充。")
    splits = sessions(count)
    if equipment == "bodyweight" and count > 4:
        splits = [UPPER, LOWER] * 3
        splits = splits[:count]
    usage, totals = Counter(), Counter()
    plan = []
    strength = settings["goal"] == "strength"
    experienced = settings["level"] == "experienced"
    for day, split in zip(DAYS[count], splits):
        groups = split.split()
        groups.sort(key=lambda g: (g not in focus, usage[g]))
        warmup = 5 if budget < 40 else 8
        elapsed_s = 60 * warmup
        exercises = []
        for group in groups:
            names = options.get(group)
            if not names:
                continue
            name, key = names[usage[group] % len(names)]
            heavy = (
                strength
                and experienced
                and equipment == "gym"
                and name in {"杠铃卧推", "杠铃深蹲", "腿举", "坐姿器械推胸", "高位下拉", "坐姿绳索划船"}
            )
            major = group in MUSCLES[:4]
            low, high = (5, 8) if heavy else (8, 12) if major else (10, 15)
            rest = 150 if heavy else 90 if major else 60
            sets = 3 if experienced and major else 2
            if group in focus:
                sets += 1
            elif settings["goal"] == "muscle" and major and not focus:
                sets += 1
            # 每组按 1 分钟，另计器械切换、组间休息。时间不足先减组，再跳过该动作。
            while sets >= 2:
                cost_s = exercise_seconds(sets, rest)
                if elapsed_s + cost_s <= budget * 60:
                    break
                sets -= 1
            if sets < 2:
                continue
            item = {
                "exercise": name,
                "primary": group,
                "sets": sets,
                "reps": [low, high],
                "rest_seconds": rest,
                "rir": [2, 3],
                "alternatives": [n for n, _ in names if n != name],
            }
            if history is not None:
                item["adjustment"] = progress(history, key, sets, low, high, target=item, aliases=aliases)
            elapsed_s += cost_s
            usage[group] += 1
            totals[group] += sets
            exercises.append(item)
        if not exercises:
            raise ValueError("当前器械和排除条件无法安排部分训练日，请调整可用动作或天数")
        plan.append(
            {
                "weekday": day,
                "warmup_minutes": warmup,
                "estimated_minutes": round(elapsed_s / 60, 1),
                "exercises": exercises,
            }
        )
    for group in dict.fromkeys([*focus, *MUSCLES[:4]]):
        if not totals[group]:
            warnings.append(f"{group} 本周未排入，需调整时间、器械或排除项")
    if settings["goal"] == "fat-loss":
        warnings.append("这是减脂期的力量训练部分，不自动推算热量缺口。")
    if history is not None and not history:
        warnings.append("近 42 天内没有记录，按初始方案生成。")
    return {
        "settings": settings,
        "assumed": [key for key in defaults if key not in values],
        "focus": focus,
        "excluded": exclude,
        "week": plan,
        "primary_sets": dict(totals),
        "warnings": warnings,
        "scope": "健康成人起始草案。周一为 1，仅统计主要肌群工作组。时间为估算，含热身。",
    }
