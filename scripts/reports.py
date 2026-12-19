"""日历周/月报。无外部脚本、网络字体、图片或账户依赖。"""

from __future__ import annotations

import datetime as dt
from collections import Counter
from html import escape
from pathlib import Path
from statistics import mean

import recovery
import training
from training_data import new_file
from workout_log import alias_map, canonical, canonical_or_raw, day, records, summarize

GROUPS = dict(
    zip(training.MUSCLES, ("胸", "背", "股四头肌", "后侧链", "肩", "肱二头肌", "肱三头肌", "核心"))
)


def register(sub, bounded):
    p = sub.add_parser("report", help="按日历周或自然月生成本地训练复盘")
    p.add_argument("period", choices=("week", "month"))
    p.add_argument("--end", help="最后一期截止日，默认今天")
    p.add_argument("--periods", type=bounded(2, 12), default=6)
    p.add_argument("--exercise", help="只看一个动作")
    p.add_argument("--wellness", action="store_true", help="额外展示已记录的体重、睡眠与疲劳均值")
    p.add_argument("--out", help="可选，新建离线 HTML 文件")
    p.add_argument("--demo", action="store_true", help="使用内置模拟数据，不读取个人日志")


def windows(period, end, n):
    result = []
    for _ in range(n):
        start = end.replace(day=1) if period == "month" else end - dt.timedelta(days=end.weekday())
        result.append((start, end))
        end = start - dt.timedelta(days=1)
    return list(reversed(result))


def sample(ranges):
    rows, feedback = [], []
    for index, (begin, end) in enumerate(ranges):
        for offset in [0, 2, 4, 6, 8, 10, 14, 16, 18, 21, 23, 25]:
            date = begin + dt.timedelta(days=offset)
            if date > end or (index in (0, 3) and offset in (2, 4)):
                continue
            feedback.append(
                {
                    "date": date.isoformat(),
                    "body_kg": 70 + index * 0.2 + offset * 0.01,
                    "sleep_h": 7 + (offset % 3) / 4,
                    "fatigue": 2 + (index % 3),
                }
            )
            for name, kg, base in [
                ("卧推", 60, 8),
                ("高位下拉", 45, 10),
                ("腿举", 100, 9),
                ("俯卧撑", None, 12),
            ]:
                n = base + (index + offset // 2) % 3
                sets = [{"kg": kg, "reps": v} for v in (n, n, n - 1)]
                rows.append(
                    {
                        "date": date.isoformat(),
                        "exercise": name,
                        "id": len(rows) + 1,
                        "sets": sets,
                        "volume_kg": kg * (3 * n - 1) if kg else None,
                        "last_set_rir": 2,
                        "total_reps": 3 * n - 1,
                        "context": {
                            "apparatus": "示例器械",
                            "rom": "全程",
                            "tempo": "2-0-1",
                            "rest_s": 120 if name == "高位下拉" and offset == 4 else 90,
                            "assisted": "no",
                        },
                    }
                )
    return rows, feedback


def report_data(args, db, root):
    end = day(args.end)
    ranges = windows(args.period, end, args.periods)
    days = (end - ranges[0][0]).days + 1
    if args.demo:
        rows, checks = sample(ranges)
    else:
        rows = records(db, end, days)
        checks = recovery.checkins(db, end, days) if args.wellness else []
    aliases = alias_map(root)
    name = canonical(args.exercise, aliases) if args.exercise else None
    if name:
        rows = [r for r in rows if canonical_or_raw(r["exercise"], aliases) == name]
    primary = {
        canonical(ex, aliases): GROUPS[group]
        for gym in training.CATALOG.values()
        for group, exercises in gym.items()
        for ex in exercises
    }
    # 肌群可归类，明细和趋势仍按器械、变式分别汇总。
    primary.update({"死虫式": "核心", "鸟狗式": "核心", "卧推": "胸", "深蹲": "股四头肌",
                    "哑铃卧推": "胸", "史密斯卧推": "胸"})
    periods = []
    for begin, finish in ranges:
        a, b = begin.isoformat(), finish.isoformat()
        within = [r for r in rows if a <= r["date"] <= b]
        summary = summarize(within, finish, (finish - begin).days + 1, aliases)
        exercises = summary["exercises"]
        groups = Counter()
        for exercise, data in exercises.items():
            groups[primary.get(exercise, "未分类")] += data["sets"]
        period = {
            "from": a,
            "to": b,
            "days": summary["training_days"],
            "sets": sum(groups.values()),
            "reps": sum(r["total_reps"] for r in within),
            "primary": dict(groups),
            "exercises": exercises,
        }
        if args.wellness:
            period["feedback"] = {}
            for metric in ("body_kg", "sleep_h", "fatigue"):
                values = [r[metric] for r in checks if a <= r["date"] <= b and metric in r]
                period["feedback"][metric] = {
                    "mean": round(mean(values), 2) if values else None,
                    "days": len(values),
                }
        periods.append(period)
    # 观察窗口内的最后一次训练须落在报告周期内，避免把早期表现当成当期表现。
    trends = {}
    for exercise in periods[-1]["exercises"]:
        matching = [r for r in rows if canonical_or_raw(r["exercise"], aliases) == exercise]
        trends[exercise] = recovery.trend(matching, aliases=aliases)
    partial = (end + dt.timedelta(days=1)).day != 1 if args.period == "month" else end.weekday() != 6
    return {
        "period": args.period,
        "demo": args.demo,
        "exercise": name,
        "partial": partial,
        "periods": periods,
        "trends": trends,
        "note": "只统计已记录的工作组，空白不代表休息。不同器械的重量不可直接比较，负重量不能替代增肌效果。",
    }


def line_chart(samples, low, high, suffix, *, markers=(), time_axis=False):
    """自包含矢量折线。空值处断开，不向中间补造测量点。"""
    valid = [v for _, v in samples if v is not None]
    if not valid or len(samples) < 2:
        return ""
    width, height = 795, 220

    def xy(index, value):
        x = index / (len(samples) - 1)
        if time_axis:
            start, end = samples[0][0], samples[-1][0]
            x = (samples[index][0] - start) / max(1e-6, end - start)
        return 98 + width * x, 22 + height * (high - value) / (high - low)

    elements = []
    for tick in range(5):
        y = 22 + height * tick / 4
        val = high - (high - low) * tick / 4
        elements.append(f'<path d="M98 {y}h{width}" stroke="#dbe6df"/>')
        elements.append(f'<text x="87" y="{y + 5}" text-anchor="end">{val:g}{suffix}</text>')
    for marker in markers:
        x1 = 98 + width * (marker["start_s"] - samples[0][0]) / (samples[-1][0] - samples[0][0])
        x2 = 98 + width * (marker["end_s"] - samples[0][0]) / (samples[-1][0] - samples[0][0])
        elements.append(
            f'<rect x="{x1:.1f}" y="22" width="{x2 - x1:.1f}" height="{height}" fill="#c8eee4" opacity=".43"/>'
        )
    labels = {
        round(i * (len(samples) - 1) / min(len(samples) - 1, 6)) for i in range(min(len(samples), 7))
    }
    line, connected = [], False
    for i, (label, value) in enumerate(samples):
        x, y = xy(i, value if value is not None else low)
        if i in labels:
            text = f"{label:.1f}s" if time_axis else escape(str(label))
            tier = "major" if i in (0, round((len(samples) - 1) / 2), len(samples) - 1) else "minor"
            elements.append(
                f'<text class="{tier}" x="{x:.1f}" y="268" text-anchor="middle">{text}</text>'
            )
        if value is None:
            connected = False
            continue
        line.append(f"{'L' if connected else 'M'}{x:.1f},{y:.1f}")
        connected = True
        if not time_axis:
            elements.append(
                f'<circle cx="{x:.1f}" cy="{y:.1f}" r="5" fill="#047964"><title>{value:g} kg</title></circle>'
            )
    elements.append(
        f'<path d="{" ".join(line)}" stroke="#047964" stroke-width="3" stroke-linejoin="round" fill="none"/>'
    )
    for i, marker in enumerate(markers, 1):
        x = 98 + width * (marker["turn_s"] - samples[0][0]) / (samples[-1][0] - samples[0][0])
        _, y = xy(0, marker["turn_angle_deg"])
        elements.append(
            f'<circle cx="{x:.1f}" cy="{y:.1f}" r="6" stroke="#fff" stroke-width="2" fill="#cc641b">'
            f"<title>第 {i} 次 · {marker['turn_s']} 秒 · {marker['turn_angle_deg']}°</title></circle>"
        )
    return (
        '<div class="scroll"><svg class="chart" viewBox="0 0 990 284" role="img" '
        f'aria-label="{"关节投影角度随时间变化" if time_axis else "各期已记录的体重均值"}">'
        + "".join(elements)
        + "</svg></div>"
    )


def render_pose(result, samples, root, *, credit=""):
    joint = {"knee": "膝", "elbow": "肘", "hip": "髋"}[result["joint"]]
    side = "左" if result["side"] == "left" else "右"
    exercise = {"squat": "深蹲", "pushup": "俯卧撑", "bench": "推举", "curl": "弯举", "hinge": "髋铰链"}[
        result["exercise"]
    ]
    period = result["interval_s"]
    count = result["candidate_count"]
    cards = "".join(
        f'<div class="stat"><span>{key}</span><b>{value}</b></div>'
        for key, value in [
            ("候选周期", count if count is not None else "待核对"),
            ("有效采样", f"{result['coverage']:.1%}"),
            ("可用帧数", result["usable_frames"]),
            ("观察位置", f"{side}{joint}"),
        ]
    )
    style = (root / "assets" / "report.css").read_text("utf8")
    content = ""
    if count is not None:
        data = [(r["t"], r[result["side"]]["angle"] if r.get(result["side"]) else None) for r in samples]
        content = (
            "<section><h2>关节投影角度</h2><p>深绿线为有效观察。浅绿区域标记候选周期，橙点标记平滑后的转折。空白段没有可用观测。</p>"
            + line_chart(data, 0, 180, "°", markers=result["cycles"], time_axis=True)
            + "</section>"
        )
    details = ""
    for i, event in enumerate(result["cycles"], 1):
        details += f"""<tr><td>第 {i} 次</td><td>{event["start_s"]:.2f} – {event["end_s"]:.2f} s</td>
        <td>{event["turn_s"]:.2f} s</td><td>{event["turn_angle_deg"]:.1f}°</td>
        <td>{event["coverage"]:.1%}</td></tr>"""
    if details:
        content += f"""<section><h2>回看时间点</h2><p>时间按标称帧率估计。转折角用于找位置，不设合格线。</p>
        <div class="scroll"><table class="motion"><thead><tr><th>周期</th><th>起止时间</th><th>转折时间</th>
        <th>转折角</th><th>覆盖率</th></tr></thead><tbody>{details}</tbody></table></div></section>"""
    else:
        content += (
            "<section><h2>需要回看</h2>"
            + escape(result.get("retry", "没有检测到完整往返。请检查动作起点、遮挡和取景。"))
            + "</section>"
        )
    jumps = result.get("review_times_s") or []
    if jumps:
        moments = "、".join(f"{t:.2f} 秒" for t in jumps)
        content += (
            f"<section><h2>建议核对的画面</h2><p>相邻采样点变化较大，可能受到遮挡、相机视角或跟踪误差影响。"
            f"请回看原片，不能据此断定动作有误。</p><b>{moments}</b></section>"
        )
    label = "公开素材实测" if credit else "本地分析 · 不含原片"
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
    <title>{exercise} · 动作复盘</title><style>{style}</style></head>
    <body><main><header><div class="top"><strong>肌格拉底　/　MUSCLE SOCRATES</strong><span>{label}</span></div>
    <h1>{exercise}动作复盘</h1><div class="date">分析区间　{period[0]:.2f} – {period[1]:.2f} 秒　·　{result["sampled_frames"]} 个采样点</div>
    <div class="stats">{cards}</div></header>{content}
    <footer>{escape(result["limits"])}<br>{escape(credit)}</footer></main></body></html>"""


def render(data, root):
    current = data["periods"][-1]
    interval = "周" if data["period"] == "week" else "月"
    span = "周" if interval == "周" else "个月"
    title = "训练" + interval + "报"
    label = "模拟样例 · 非个人数据" if data["demo"] else "私人记录 · 本地生成"
    if data["exercise"]:
        title = escape(data["exercise"]) + " · " + title
    subtitle = "本期尚未结束" if data["partial"] else "完整自然" + interval
    if not current["days"]:
        subtitle += " · 暂无训练记录"
    cards = "".join(
        f'<div class="stat"><span>{key}</span><b>{value if current["days"] else "—"}</b></div>'
        for key, value in [
            ("训练天数", current["days"]),
            ("工作组", current["sets"]),
            ("完成次数", current["reps"]),
            ("动作数量", len(current["exercises"])),
        ]
    )
    peak = max(1, max(p["sets"] for p in data["periods"]))
    bars = ""
    for p in data["periods"]:
        date = p["from"][5:].replace("-", "/") if interval == "周" else p["from"][2:7].replace("-", "/")
        count = p["sets"]
        height = round(100 * count / peak, 3)
        bars += (
            f'<div class="bar" title="{p["from"]} 至 {p["to"]} · 已记录 {count} 组">'
            f'<div style="height:{height}%"><b>{count or "—"}</b></div><small>{date}</small></div>'
        )
    groups = ""
    for group, count in sorted(current["primary"].items(), key=lambda pair: -pair[1]):
        width = 100 * count / max(current["primary"].values())
        groups += (
            f'<div class="group"><span>{escape(group)}</span><i><em style="width:{width}%"></em></i>'
            f"<b>{count}</b></div>"
        )
    exercises = ""
    for name, stats in current["exercises"].items():
        signal = data["trends"][name]
        vol = stats["external_volume_kg"]
        total = f"{vol:,.1f} kg" if vol is not None else "徒手"
        detail = escape(signal["reason"])
        badges = {
            "observed": "可比较",
            "review": "待核对",
            "flat_signal": "持平",
            "declining_signal": "连续下降",
            "insufficient": "记录较少",
        }
        status = badges[signal["status"]]
        bars_by_period = []
        for p in data["periods"]:
            item = p["exercises"].get(name)
            stat = f"{item['sets']} 组 / {item['reps']} 次" if item else "无记录"
            bars_by_period.append(f"<span>{p['from']}　{stat}</span>")
        exercises += (
            f"<details><summary><strong>{escape(name)}</strong><span>{stats['sets']} 组</span>"
            f"<span>{stats['reps']} 次</span><span>{total}</span><mark>{status}</mark></summary>"
            f'<div class="detail"><b>{detail}</b><div class="history">{"".join(bars_by_period)}</div></div></details>'
        )
    wellness = ""
    if "feedback" in current:
        rows = ""
        for p in reversed(data["periods"]):
            cells = ""
            for key in ("body_kg", "sleep_h", "fatigue"):
                item = p["feedback"][key]
                val = f"{item['mean']} <small>({item['days']} 天)</small>" if item["days"] else "—"
                cells += f"<td>{val}</td>"
            rows += f"<tr><td>{p['from']}</td>{cells}</tr>"
        weights = [(p["from"][2:], p["feedback"]["body_kg"]["mean"]) for p in data["periods"]]
        valid = [v for _, v in weights if v is not None]
        chart = ""
        if len(valid) >= 2:
            lo, hi = int(min(valid)) - 1, int(max(valid)) + 2
            chart = "<p>体重均值趋势 · kg</p>" + line_chart(weights, lo, hi, "")
        wellness = f"""<section><h2>主观反馈与体重</h2><p>按有记录的天数取均值，括号内是样本天数。</p>{chart}
        <div class="scroll"><table><thead><tr><th>周期开始</th><th>体重 kg</th><th>睡眠 h</th>
        <th>疲劳 1–5</th></tr></thead><tbody>{rows}</tbody></table></div></section>"""
    style = (root / "assets" / "report.css").read_text("utf8")
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
    <title>{title} · {current["to"]} · 肌格拉底</title><style>{style}</style></head>
    <body><main><header><div class="top"><strong>肌格拉底　/　MUSCLE SOCRATES</strong><span>{label}</span></div>
    <h1>{title}</h1><div class="date">{current["from"]}　—　{current["to"]}　 ·　{subtitle}</div>
    <div class="stats">{cards}</div></header>
    <div class="split"><section><h2>工作组趋势</h2><p>最近 {len(data["periods"])} {span}，横轴为周期开始日期</p>
    <div class="scroll"><div class="bars">{bars}</div></div></section>
    <section><h2>本期主要肌群</h2><p>每组只记一个主要肌群</p>{groups or "暂无可统计的工作组"}</section></div>
    <section><h2>动作表现</h2><p>展开查看历期组次和比较依据。重量列为本期外部负重量合计。</p>
    {exercises or "本期暂无动作记录"}</section>{wellness}
    <footer>{escape(data["note"])}</footer></main></body></html>"""


def execute(args, db, root):
    data = report_data(args, db, root)
    if args.out:
        if Path(args.out).suffix.casefold() not in (".html", ".htm"):
            raise ValueError("请选择新的 HTML 文件名")
        path = new_file(args.out, render(data, root))
        return {
            "written": path,
            "demo": args.demo,
            "period": data["period"],
            "partial": data["partial"],
            "current": data["periods"][-1],
            "trends": data["trends"],
        }
    return data
