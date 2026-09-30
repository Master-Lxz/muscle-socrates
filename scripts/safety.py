"""轻量健身安全筛查；不替代医生诊断。"""
from __future__ import annotations

RED_FLAGS = {
    "urgent_symptoms": ("胸痛", "晕厥", "呼吸困难", "持续麻木", "关节红肿发热"),
    "extreme_diet": ("不吃饭", "只吃水果", "800大卡", "1000大卡", "断食七天"),
    "rapid_loss": ("每周减10斤", "一周减10斤", "一周瘦10斤", "每天减重"),
    "pseudoscience": ("局部减脂", "排毒", "燃脂丸", "代谢损伤", "酸碱体质"),
}

def screen(text: str) -> dict:
    findings = []
    for category, terms in RED_FLAGS.items():
        hits = [term for term in terms if term.casefold() in (text or "").casefold()]
        if hits:
            findings.append({"category": category, "matches": hits})
    level = "urgent" if any(x["category"] == "urgent_symptoms" for x in findings) else ("caution" if findings else "clear")
    return {"level": level, "findings": findings,
            "medical_disclaimer": "症状持续、加重或影响日常活动时，应停止训练并咨询医生。"}
