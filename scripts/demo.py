"""可重复的离线案例。只调用正式比较和排程逻辑，在内存中构造四个反事实场景。"""

from __future__ import annotations

import datetime as dt
from html import escape
from pathlib import Path

import plans
import training
from training_data import new_file


def register(sub):
    parser = sub.add_parser("demo", help="四种加重决策示例，不读取个人数据")
    parser.add_argument("--out", help="可选，创建离线交互 HTML")


def scenarios(root):
    today = dt.date.today()
    body = training.generate(
        {"goal": "general", "days": 3, "level": "beginner", "minutes": 45, "equipment": "gym"},
        None,
        root,
    )
    cases = []
    for variant, title in (
        ("apparatus", "换了器械"),
        ("unrecorded", "休息没记"),
        ("fatigue", "连续疲劳"),
        ("matched", "条件一致"),
    ):
        records = []
        for index, offset in enumerate([7, 3]):
            context = {
                "apparatus": "一号杠铃架",
                "rom": "触胸",
                "tempo": "2-0-1",
                "assisted": "no",
                "rest_s": 90,
            }
            if index == 1:
                if variant == "apparatus":
                    context["apparatus"] = "二号杠铃架"
                if variant == "unrecorded":
                    del context["rest_s"]
            records.append(
                {
                    "id": index + 1,
                    "date": (today - dt.timedelta(days=offset)).isoformat(),
                    "exercise": "杠铃卧推",
                    "sets": [{"kg": 60, "reps": 12} for _ in range(2)],
                    "total_reps": 24,
                    "last_set_rir": 2,
                    "context": context,
                }
            )
        checks = [
            {
                "date": (today - dt.timedelta(days=i)).isoformat(),
                "fatigue": 4 if variant == "fatigue" else 2,
                "pain": "no",
            }
            for i in (1, 0)
        ]
        preview = plans.adapt(body, records, checks, root, 1)
        target = next(x for x in preview["plan"]["week"][0]["exercises"] if x["exercise"] == "杠铃卧推")
        action = target["adjustment"]
        cases.append(
            {
                "key": variant,
                "label": title,
                "previous": records[0]["context"],
                "latest": records[1]["context"],
                "fatigue": checks[-1]["fatigue"],
                "action": action["action"],
                "comparison": action["comparison"],
                "reason": action["reason"],
                "sets": target["sets"],
                "recovery": preview["recovery"],
            }
        )
    return cases


def page(cases, root):
    style = (root / "assets" / "report.css").read_text("utf8")
    tabs = []
    panels = []
    labels = {
        "review": "先核对条件",
        "consider_progression": "可考虑小幅进阶",
        "hold": "维持当前安排",
        "reduce": "这次先减组",
        "repeat": "维持当前难度",
    }
    for i, case in enumerate(cases):
        checked = " checked" if i == 0 else ""
        tabs.append(
            f'<input type="radio" id="c{i}" name="state"{checked}>'
            f'<label for="c{i}">{escape(case["label"])}</label>'
        )
        style += f"#c{i}:checked ~ #r{i} {{display:block}}\n"
        comp = case["comparison"]
        prompt = comp["question"] or (
            "下一次训练前，疲劳感是否已经缓解？"
            if case["action"] == "reduce"
            else "下次训练可用的最小加重档位是多少？"
        )
        base, last = case["previous"], case["latest"]
        last_rest = str(last["rest_s"]) + " 秒" if "rest_s" in last else "未记录"
        vals = [
            ("器械", base["apparatus"], last["apparatus"]),
            ("组间休息", "90 秒", last_rest),
            ("训练记录", "60 kg × 12 × 2", "60 kg × 12 × 2"),
            ("末组余力", "2 次", "2 次"),
        ]
        rows = "".join(
            f'<tr><th>{k}</th><td>{a}</td><td class="{"diff" if a != b else ""}">{b}</td></tr>'
            for k, a, b in vals
        )
        panels.append(f"""<article id="r{i}"><section><h2>对照两次记录</h2>
            <p>动作幅度与节奏记录相同，均无辅助。</p>
            <table><thead><tr><th>比较条件</th><th>上一次</th><th>最近一次</th></tr></thead>
            <tbody>{rows}</tbody></table><div class="signal">昨天与今天的疲劳自评　{case["fatigue"]} / 5</div>
            </section><section class="decision"><small>本次建议　 /　目标 {case["sets"]} 组</small>
            <h2>{labels[case["action"]]}</h2><p>{escape(case["reason"])}</p>
            <aside><b>只追问一件事</b><div>{escape(prompt)}</div></aside></section></article>""")
    style += """
    main { max-width:990px }
    .chooser { display:grid; grid-template-columns:repeat(4,1fr); gap:10px }
    .chooser input { position:absolute; width:1px; height:1px; overflow:hidden; opacity:0 }
    .chooser label { display:block; color:#244c41; cursor:pointer; text-align:center;
        padding:12px 5px; background:#fff; border:1px solid #c7d7d1; border-radius:12px; font-weight:600 }
    .chooser input:checked+label { background:#047964; border-color:#047964; color:white }
    .chooser input:focus-visible+label { outline:3px solid #db883e }
    article { display:none; grid-column:1/-1; margin-top:6px }
    .decision h2 { color:#034f42; font-size:28px; margin:6px 0 }
    .decision small { font-size:14px; font-weight:600; color:#047964 }
    .decision p { color:#122f34; font-size:16px }
    .signal { margin-top:16px; color:#365859; font-size:14px }
    .diff { font-weight:700; color:#8b440b; background:#fff7eb; padding-left:10px }
    aside { border-left:4px solid #067463; background:#f1f8f5; padding:14px 18px }
    aside b { color:#067463; font-size:13px }
    table { min-width:0 }
    td { width:36% }
    th { padding-right:8px }
    @media(max-width:620px){.chooser {grid-template-columns:1fr 1fr}.chooser label {font-size:14px}
    td:first-child {min-width:0}td {width:36%}.decision h2 {font-size:23px}}
    """
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
    <title>卧推要加重吗 · 肌格拉底</title><style>{style}</style></head><body><main>
    <header><div class="top"><strong>肌格拉底　/　MUSCLE SOCRATES</strong><span>离线模拟 · 不读取个人数据</span></div>
    <h1>卧推达到目标，要加重吗？</h1><div class="date">两次都完成了 2 组，每组 12 次。切换条件，看看建议如何变化。</div></header>
    <div class="chooser" role="group" aria-label="选择模拟训练条件">{"".join(tabs)}{"".join(panels)}</div>
    <footer>示例使用正式的日志比较与训练调整规则，说明哪些信息会影响决策。所有数值均为模拟，不能替代对本人情况的判断。</footer>
    </main></body></html>"""


def execute(args, root):
    cases = scenarios(root)
    if args.out:
        if Path(args.out).suffix.lower() not in (".html", ".htm"):
            raise ValueError("请选择新的 HTML 文件")
        return {
            "demo": True,
            "written": new_file(args.out, page(cases, root)),
            "actions": [case["action"] for case in cases],
        }
    return {"demo": True, "cases": cases}
