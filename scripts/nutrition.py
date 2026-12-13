"""普通成年训练者的估算工具。公式、用途与局限见 references/coaching.md。"""

from __future__ import annotations


def calculate(values, args):
    protein, fat, carbs, kcal = args.protein_g, args.fat_g, args.carbs_g, args.kcal
    result = {}
    if any(x is not None for x in (protein, fat, carbs, kcal)):
        if protein is None or fat is None or (carbs is None) == (kcal is None):
            raise ValueError("提供蛋白质和脂肪克数，再任选碳水克数或全天能量预算")
        if carbs is not None:
            result["macro_kcal"] = round(4 * protein + 9 * fat + 4 * carbs, 2)
            result["note"] = "按所给克数换算能量，不评价摄入是否合适。"
            return result
    if values.get("special") == "yes" or values.get("adult") == "no" or values.get("age", 18) < 18:
        raise ValueError("未成年人或需要专业评估时，不生成成人摄入估算。仍可做已有食物的克数换算。")
    if kcal is not None:
        if kcal <= 1200:
            raise ValueError("低能量预算需要个人评估，不自动拆分为每日目标")
        remaining = kcal - 4 * protein - 9 * fat
        if remaining < 0:
            raise ValueError("蛋白质和脂肪合计已超过输入的能量预算")
        result["budget"] = {
            "kcal": kcal,
            "protein_g": protein,
            "fat_g": fat,
            "carbs_g": round(remaining / 4, 2),
        }
    weight = values.get("weight_kg")
    if weight is not None:
        result["protein_reference_g_per_day"] = [round(weight * 1.4, 1), round(weight * 2.0, 1)]
    required = ("age", "height_cm", "weight_kg", "sex")
    missing = [k for k in required if k not in values]
    if not missing:
        if not 19 <= values["age"] <= 78:
            result["ree_unavailable"] = "年龄超出原研究样本范围，不返回静息能量估算"
        else:
            ree = 10 * weight + 6.25 * values["height_cm"] - 5 * values["age"]
            ree += 5 if values["sex"] == "male" else -161
            if ree <= 0:
                raise ValueError("输入不适用于此公式，请复核单位")
            result["resting_kcal_per_day"] = round(ree, 1)
            if "activity" in values:
                result["activity_multiplier"] = values["activity"]
                result["estimated_maintenance_kcal_per_day"] = round(ree * values["activity"], 1)
            else:
                result["maintenance_requires"] = "activity"
    elif not result:
        raise ValueError("蛋白质参考需提供 --weight-kg；也可直接提供营养素克数进行换算")
    elif weight is not None:
        result["resting_requires"] = missing
    result["note"] = (
        "仅作健康成年运动者的粗略参考。静息能量不是摄入目标。"
        "活动倍数和预算由用户提供，未自动添加盈余或缺口。"
    )
    return result
