"""文本风险提示，不作诊断或训练许可。阈值用途和来源见 references/evidence.md。"""

from __future__ import annotations

import re
import unicodedata

SYMPTOMS = re.compile(
    r"(?P<chest>胸痛|胸疼|胸闷|胸[口部](?:疼痛?|痛|发紧|压迫感|发闷|憋闷)|"
    r"\bchest (?:pain|tightness|pressure|discomfort)\b)"
    r"|(?P<palpitation>心悸|心慌|\b(?:heart )?palpitations?\b)"
    r"|(?P<faint>晕厥|昏厥|晕倒|眼前(?:突然|一阵|瞬间)?(?:一黑|发黑|变黑)|"
    r"\b(?:faint(?:ed|ing)?|passed out|syncope|nearly blacked out|vision (?:went|going) (?:black|dark))\b)"
    r"|(?P<breathing>呼吸困难|喘不上气|喘不过气|突然气短|"
    r"\b(?:shortness of breath|difficulty breathing|can[’']t breathe)\b)"
    r"|(?P<urine>(?:酱油|浓?茶|可乐)(?:(?:色|样|颜色)的?)?尿|"
    r"(?:尿液?|小便)(?:颜色)?(?:变成了?|呈现出?|呈|像|变了?|是|成了|如同|跟|和)?(?:酱油|浓?茶|可乐)(?:色|一样|样)?|"
    r"\b(?:(?:tea|cola)[ -]colou?red urine|dark urine)\b)"
    r"|(?P<injury>无法承重|不能(?:承重|负重)|无法负重|(?:[左右双两]?(?:肩|肘|髋|膝|踝|腕|指|下颌))?关节(?:脱位|脱臼)|(?:肩膀|胳膊|手臂|手指)?脱臼|"
    r"\b(?:(?:unable to|cannot|can[’']t) (?:bear weight|put weight on)|"
    r"dislocated (?:joint|shoulder|knee|elbow|hip)|(?:joint|shoulder|knee|elbow|hip) dislocation)\b)"
    r"|(?P<other>持续麻木|关节红肿发热|\bpersistent numbness\b)"
)
NEGATED = re.compile(
    r"(?:没有|没|无|否认|并未|不存在|未|从未有过|未见|"
    r"\bno|\bwithout|\bdeny|\bdo not have|\bdon['’]t have)(?:出现过?|感到|发生过?|伴有|感觉到?|经历过?|过|有)?(?:任何|明显的?|一点| any)?\s*$"
)
DOUBLE_NEGATIVE = re.compile(r"(?:并非|不是|不能说|并不是|not )" + NEGATED.pattern)
LIST_JOIN = re.compile(r"\s*(?:、|和|或|与|以及|及|也没有|and|or|nor|/)\s*")
HYPOTHETICAL = re.compile(r"假如|假设|如果.{0,12}(?:出现|发生)|\bwhat if\b")
DISCUSSION = re.compile(
    r"科普|如何预防|怎么预防|什么是|是什么意思|是什么(?:\s*$|现象)|是指什么|想了解|术语解释|"
    r"\b(?:what (?:is|are)|hypothetical|how to prevent|what if)\b"
)
PERSONAL = re.compile(
    r"我(?:现在|正在|刚|有|今天|已经|出现)|现在|正在|刚刚|\bi (?:have|feel|am|experienced)\b"
)
EQUIPMENT = re.compile(r"(?:凳子?|架子?|器材|器械|设备|地板|杠铃杆|椅子?|跑步机)(?:已经|现在|坏了)?\s*$")


def symptom_findings(clause):
    # “没有胸闷、心悸或眼前发黑”中的否定可沿并列项传递，不能穿过转折或新的主语。
    previous_end = 0
    negated = False
    discussion = DISCUSSION.search(clause) and not PERSONAL.search(clause)
    for match in SYMPTOMS.finditer(clause):
        before = clause[:match.start()]
        bridge = clause[previous_end:match.start()]
        negated = bool((negated and LIST_JOIN.fullmatch(bridge)) or
                       (NEGATED.search(before) and not DOUBLE_NEGATIVE.search(before)))
        previous_end = match.end()
        if negated:
            continue
        if match[0] in ("无法承重", "不能承重", "无法负重", "不能负重") and EQUIPMENT.search(before):
            continue
        hypothetical = HYPOTHETICAL.search(before) and not re.search(r"现在|正在|刚刚|right now", before)
        category = "symptom_discussion" if discussion or hypothetical else "urgent_symptoms"
        yield {"category": category, "matches": [match[0]]}, match.lastgroup


def advice(signals):
    if not signals:
        return "仅做文本初筛。未匹配风险词不能证明安全，需结合实际情况判断。"
    notes = ["若正在发生这些症状，立即停止训练并及时就医。"]
    if signals & {"chest", "breathing", "palpitation", "faint"}:
        notes.append("若有持续胸部不适、严重呼吸困难、运动中晕厥、心悸不缓解或伴胸痛、气短、近乎晕倒，请立即联系当地急救。")
    if "urine" in signals:
        notes.append("运动后出现茶色或酱油色尿请立即就医，仅凭尿色不能诊断原因。")
    if "injury" in signals:
        notes.append("伤后不能承重或疑似关节脱位请尽快去急诊，不要自行复位或继续负重。")
    return "".join(notes)


TERMS = {
    "extreme_diet": ("不吃饭", "只吃水果", "断食七天", "七天不吃", "starve myself"),
    "pseudoscience": ("局部减脂", "排毒", "燃脂丸", "代谢损伤", "酸碱体质", "spot reduction"),
}
DIGIT = dict(zip("零一二三四五六七八九两〇", "012345678920"))
NUMBER = r"(?:\d+(?:\.\d+)?|[零〇一二两三四五六七八九十百千]+(?:点[零一二三四五六七八九]+)?)"
AMOUNT = rf"({NUMBER})(?:\s*(?:[-~–—至到]|to)\s*({NUMBER}))?"
NO_PLAN = re.compile(
    r"(?:不想|不打算|不准备|没有计划|没打算|不会|不考虑|不建议|不打算再|不再)(?:每天|每日|一周|每周|只|吃|摄入|减重|减|瘦|掉|控制在|\s)*$"
)
ENERGY = re.compile(rf"{AMOUNT}\s*(大卡|千卡|kcal|calories?|千焦|kj)")
LOSS = re.compile(
    rf"(?:减重?|瘦|掉秤?|lose|losing|lost)\s*(?:了|掉|去)?\s*{AMOUNT}\s*(公斤|千克|斤|kg|磅|lbs?|pounds?)"
)
WEEK = re.compile(r"每周|一周|1周|七天|7天|每星期|一个星期|一星期|(?:per |a |/|in a )week|weekly")


def number(value):
    if value[0].isdigit():
        return float(value)
    integer, _, fraction = value.partition("点")
    total = part = 0
    for ch in integer:
        if ch in DIGIT:
            part = part * 10 + int(DIGIT[ch])
        else:
            total += (part or 1) * {"十": 10, "百": 100, "千": 1000}[ch]
            part = 0
    return total + part + float("0." + "".join(DIGIT[c] for c in fraction))


def screen(text: str) -> dict:
    text = unicodedata.normalize("NFKC", text or "").casefold()
    text = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", text)
    text = re.sub(r"((?:每周|一周|一星期|七天|7天)内?)\s*,\s*", r"\1", text)
    findings = []
    signals = set()
    for clause in re.split(r"[,。！？!?;\n]|但是|(?<!喘)不过(?!气)|\bbut\b", text):
        for finding, signal in symptom_findings(clause):
            findings.append(finding)
            if finding["category"] == "urgent_symptoms":
                signals.add(signal)
        for category, terms in TERMS.items():
            hits = [term for term in terms if term in clause]
            if hits:
                findings.append({"category": category, "matches": hits})
        for m in ENERGY.finditer(clause):
            prefix = clause[: m.start()]
            if NO_PLAN.search(prefix):
                continue
            if re.search(
                r"(?:消耗|缺口|燃烧|少吃|运动|跑步|burn|deficit|早餐|午餐|晚餐|一餐|每餐|加餐)[只约了为是有共吃摄入\s]*$",
                prefix,
            ):
                continue
            if re.match(r"\s*(?:的)?(?:缺口|热量缺口|deficit)", clause[m.end() :]):
                continue
            kcal = min(number(m[1]), number(m[2] or m[1])) / (4.184 if m[3] in {"千焦", "kj"} else 1)
            if kcal <= 1200:
                findings.append(
                    {
                        "category": "extreme_diet",
                        "matches": [m[0]],
                        "kcal": round(kcal, 1),
                        "note": "确认是否为全天摄入量、适用人群与专业支持",
                    }
                )
        if WEEK.search(clause):
            for m in LOSS.finditer(clause):
                if NO_PLAN.search(clause[: m.start()]):
                    continue
                unit = m[3]
                factor = 0.5 if unit == "斤" else 1 if unit in {"公斤", "千克", "kg"} else 0.453592
                kg = max(number(m[1]), number(m[2] or m[1])) * factor
                if kg > 1:
                    findings.append(
                        {"category": "rapid_loss", "matches": [m[0]], "kg_per_week": round(kg, 2)}
                    )
    return {
        "level": "urgent" if signals else "caution" if findings else "clear",
        "findings": findings,
        "medical_disclaimer": advice(signals),
    }
