"""本地单人视频的二维关节角与候选周期。阈值只用于分段，不用于打分或诊断。"""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from statistics import mean, median
import sys

import reports

from training_data import new_file

MODEL_HASH = "59929e1d1ee95287735ddd833b19cf4ac46d29bc7afddbbf6753c459690d574a"
JOINTS = {
    "squat": ("knee", (23, 25, 27), 150, 118),
    "pushup": ("elbow", (11, 13, 15), 145, 112),
    "bench": ("elbow", (11, 13, 15), 145, 112),
    "curl": ("elbow", (11, 13, 15), 140, 90),
    "hinge": ("hip", (11, 23, 25), 145, 115),
}


def register(sub, bounded):
    p = sub.add_parser("pose", help="本地视频二维关节角与重复周期。需可选 MediaPipe 依赖")
    p.add_argument("exercise", choices=JOINTS)
    p.add_argument("video", help="本地单人视频，建议清晰侧视")
    p.add_argument("--side", choices=("left", "right", "auto"), default="auto")
    p.add_argument("--sample-hz", type=bounded(5, 30), default=20)
    p.add_argument("--phase", choices=("auto", "extended", "flexed"), default="auto")
    p.add_argument("--start", type=bounded(0, 86400, float), default=0)
    p.add_argument("--seconds", type=bounded(1, 300, float), default=60)
    p.add_argument("--trace", action="store_true", help="附时间序列和所选三点的归一化坐标")
    p.add_argument("--out", help="新建分析 JSON 或角度图 HTML，不保存原视频或人脸信息")


def angle(a, b, c):
    u = (a[0] - b[0], a[1] - b[1])
    v = (c[0] - b[0], c[1] - b[1])
    lengths = math.hypot(*u) * math.hypot(*v)
    if lengths < 1e-8:
        return None
    cosine = (u[0] * v[0] + u[1] * v[1]) / lengths
    return math.degrees(math.acos(max(-1, min(1, cosine))))


def inspect_side(landmarks, indices, width, height, margin=0):
    points = [landmarks[i] for i in indices]
    confidence = min(min(p.visibility or 0, p.presence or 0) for p in points)
    # 把推理用的留边剔除，按原有效画幅验点。落在留边上的预测不能参与计数。
    coords = [
        ((p.x * (width + 2 * margin) - margin) / width, (p.y * (height + 2 * margin) - margin) / height)
        for p in points
    ]
    if confidence < 0.6 or any(not 0 <= n <= 1 for xy in coords for n in xy):
        return None
    # 归一坐标的横纵尺度不同，必须先还原像素比例。
    pixels = [(x * width, y * height) for x, y in coords]
    if min(math.dist(pixels[0], pixels[1]), math.dist(pixels[1], pixels[2])) < 0.015 * min(
        width, height
    ):
        return None
    degrees = angle(*pixels)
    if degrees is None:
        return None
    return {
        "angle": round(degrees, 2),
        "visibility": round(confidence, 3),
        "points": [[round(n, 4) for n in xy] for xy in coords],
    }


MAX_GAP_S = 0.301  # 给毫秒级时间戳留下 1 ms 舍入容差


def cycles(points, high, low, max_gap=MAX_GAP_S):
    """固定同一侧，遇到遮挡、断帧或人员变化重置。拒绝半程和瞬时尖峰。"""
    segments = []
    current = []
    for t, value in points:
        if value is None or (current and (t - current[-1][0] > max_gap or t <= current[-1][0])):
            if current:
                segments.append(current)
            current = []
        if value is not None:
            current.append((t, value))
    if current:
        segments.append(current)
    result = []
    for segment in segments:
        anchor = bottom = None
        crossed = False
        for i, (t, _) in enumerate(segment):
            x = median(v for _, v in segment[max(i - 1, 0) : i + 2])
            if x >= high:
                if (
                    crossed
                    and bottom
                    and t - anchor[0] >= 0.45
                    and bottom[0] - anchor[0] >= 0.15
                    and t - bottom[0] >= 0.15
                    and min(anchor[1], x) - bottom[1] >= 30
                ):
                    result.append(
                        {
                            "start_s": anchor[0],
                            "turn_s": bottom[0],
                            "end_s": t,
                            "turn_angle_deg": round(bottom[1], 1),
                            "down_or_flex_s": round(bottom[0] - anchor[0], 3),
                            "return_s": round(t - bottom[0], 3),
                        }
                    )
                anchor, bottom, crossed = (t, x), None, False
            elif anchor:
                if bottom is None or x < bottom[1]:
                    bottom = (t, x)
                if x <= low:
                    crossed = True
    return result


def summarize(samples, movement, side, trace=False, phase="auto", sample_hz=None):
    joint, _, high, low = JOINTS[movement]
    if not samples:
        raise ValueError("指定区间没有可解码的视频帧")
    if sample_hz is None:
        # 允许独立分析已采样的序列。用全部采样时间估计步长，不能只看未丢点的关节。
        deltas = [b["t"] - a["t"] for a, b in zip(samples, samples[1:]) if b["t"] > a["t"]]
        sample_hz = 1 / median(deltas) if deltas else 20
    if not math.isfinite(sample_hz) or sample_hz <= 0:
        raise ValueError("采样频率必须为正数")
    jump_gap = min(MAX_GAP_S, max(0.101, 1.5 / sample_hz))
    valid_by_side = {s: [row[s] for row in samples if row.get(s)] for s in ("left", "right")}
    if side == "auto":
        side = max(valid_by_side, key=lambda s: sum(p["visibility"] for p in valid_by_side[s]))
    usable = valid_by_side[side]
    multi = sum(r.get("people", 0) > 1 for r in samples)
    coverage = len(usable) / len(samples)
    sufficient = coverage >= 0.60 and len(usable) >= 6 and not multi
    points = [(row["t"], row[side]["angle"]) for row in samples if row.get(side)]
    if phase == "auto":
        phase = "extended"
        for (t, x), (t2, y) in zip(points, points[1:]):
            if t2 - t > MAX_GAP_S:
                continue
            if min(x, y) >= high:
                break
            if max(x, y) <= low:
                phase = "flexed"
                break
    if phase == "flexed":
        points = [(t, 180 - x) for t, x in points]
        high, low = 180 - low, 180 - high
    events = cycles(points, high, low) if sufficient else []
    for event in events:
        entries = [r for r in samples if event["start_s"] <= r["t"] <= event["end_s"]]
        event["coverage"] = round(sum(bool(r.get(side)) for r in entries) / len(entries), 3)
        if phase == "flexed":
            event["turn_angle_deg"] = round(180 - event["turn_angle_deg"], 1)
        event["outbound_s"] = event.pop("down_or_flex_s")
    events = [event for event in events if event["coverage"] >= 0.60]
    result = {
        "exercise": movement,
        "joint": joint,
        "side": side,
        "sampled_frames": len(samples),
        "usable_frames": len(usable),
        "coverage": round(coverage, 3),
        "multiple_person_frames": multi,
        "interval_s": [samples[0]["t"], samples[-1]["t"]],
        "mean_visibility": round(mean(p["visibility"] for p in usable), 3) if usable else None,
        "status": "insufficient" if not sufficient else "cycles_found" if events else "no_full_cycle",
        "candidate_count": len(events) if sufficient else None,
        "cycles": events,
        "start_phase": phase if sufficient else None,
        "max_gap_s": 0.3,
        "effective_sample_hz": round(sample_hz, 4),
        "review_gap_s": round(jump_gap, 4),
        "angle_range_deg": [min(p["angle"] for p in usable), max(p["angle"] for p in usable)]
        if sufficient
        else None,
        "limits": "固定单侧的二维投影，仅定位候选周期。拍摄角度、遮挡、镜像和视差影响估算。"
        "不能据此判断动作是否安全、关节负荷、受伤风险或真实三维幅度。",
    }
    if sufficient:
        # 只定位突变让人回看，保留原始采样，不把它解释成技术失误。
        jumps = []
        for (t, x), (t2, y) in zip(points, points[1:]):
            if 0 < t2 - t <= jump_gap + 1e-9 and abs(y - x) >= 35 and (not jumps or t2 - jumps[-1] > 0.3):
                jumps.append(t2)
        result["review_times_s"] = jumps[:12]
    if not sufficient:
        result["retry"] = "检测到多人或有效画面不足。建议固定机位，仅保留一人，近侧三个关节点全程可见。"
    if trace and not multi:
        result["trace"] = [{"second": row["t"], "data": row.get(side)} for row in samples]
    return result


def model_file(root):
    return root / ".cache" / "pose_landmarker_lite.task"


def pose_libraries(root):
    path = root / ".cache" / "pose-python"
    if path.is_dir() and not path.is_symlink() and path.resolve() == root.resolve() / ".cache" / "pose-python":
        return str(path)
    return None


def verified_model(root):
    """体检和推理共享一个只读校验，不下载模型、不加载推理库。"""
    path = model_file(root)
    if path.is_symlink() or path.parent.resolve() != root.resolve() / ".cache":
        raise ValueError("模型应位于本项目 .cache 内")
    with path.open("rb") as stream:
        data = stream.read(6_000_001)
    if hashlib.sha256(data).hexdigest() != MODEL_HASH:
        raise ValueError("模型 SHA-256 校验失败")
    return data


def dependencies(root):
    try:
        model = verified_model(root)
    except (OSError, ValueError) as exc:
        raise ValueError("缺少经核验的 Pose Landmarker Lite 模型，请按 references/pose.md 准备") from exc
    libs = pose_libraries(root)
    if libs and libs not in sys.path:
        sys.path.insert(0, libs)
    try:
        import cv2
        import mediapipe as mp
    except (ImportError, OSError) as exc:
        raise ValueError("姿态分析需要 MediaPipe 和 OpenCV。详见 references/pose.md") from exc
    return model, cv2, mp


def run(args, root):
    video = Path(args.video)
    ext = Path(args.out).suffix.lower() if args.out else None
    if args.out and ext not in (".json", ".htm", ".html"):
        raise ValueError("请选择新的 JSON 或 HTML 文件")
    if args.out and Path(args.out).exists():
        raise ValueError("文件已存在，未覆盖")
    if ext in (".htm", ".html") and args.trace:
        raise ValueError("坐标序列需单独保存到 JSON，HTML 仅展示角度与时序")
    if (
        video.suffix.lower() not in {".mp4", ".mov", ".webm", ".avi", ".mkv", ".m4v"}
        or str(video).startswith(("//", "\\\\"))
        or not video.is_file()
    ):
        raise ValueError("只接受本地 MP4、MOV、WebM、AVI、MKV、M4V 文件，不接受链接或摄像头")
    model, cv2, mp = dependencies(root)
    capture = cv2.VideoCapture(str(video.resolve()))
    samples = []
    try:
        fps = capture.get(cv2.CAP_PROP_FPS)
        if not capture.isOpened() or not math.isfinite(fps) or not 5 <= fps <= 300:
            raise ValueError("视频不可读或无法取得有效帧率，需至少 5 fps")
        sample_hz = min(fps, args.sample_hz)
        total_frames = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
        if args.start and not capture.set(cv2.CAP_PROP_POS_FRAMES, int(args.start * fps)):
            raise ValueError("无法定位到指定起始时间")
        vision = mp.tasks.vision
        options = vision.PoseLandmarkerOptions(
            base_options=mp.tasks.BaseOptions(model_asset_buffer=model),
            running_mode=vision.RunningMode.VIDEO,
            num_poses=2,
        )
        indices = JOINTS[args.exercise][1]
        with vision.PoseLandmarker.create_from_options(options) as detector:
            next_time = args.start
            previous_ms = -1
            for i in range(int(args.start * fps), math.ceil((args.start + args.seconds) * fps)):
                if not capture.grab():
                    break
                if i / fps + 1e-6 < next_time:
                    continue
                next_time += 1 / sample_hz
                ok, image = capture.retrieve()
                if not ok:
                    continue
                h, w = image.shape[:2]
                if max(h, w) > 1280:
                    scale = 1280 / max(h, w)
                    image = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
                h, w = image.shape[:2]
                margin = round(min(w, h) * 0.10)
                image = cv2.copyMakeBorder(
                    image, margin, margin, margin, margin, cv2.BORDER_CONSTANT, value=(114, 114, 114)
                )
                frame = mp.Image(
                    image_format=mp.ImageFormat.SRGB, data=cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
                )
                ms = round(1000 * i / fps)
                if ms <= previous_ms:
                    continue
                previous_ms = ms
                poses = detector.detect_for_video(frame, ms).pose_landmarks
                sample = {"t": ms / 1000, "people": len(poses)}
                if len(poses) == 1:
                    for name, offset in (("left", 0), ("right", 1)):
                        sample[name] = inspect_side(
                            poses[0], [n + offset for n in indices], w, h, margin
                        )
                samples.append(sample)
    except (RuntimeError, cv2.error) as exc:
        raise ValueError(f"本地视频推理失败 {type(exc).__name__}，请检查模型和视频格式") from exc
    finally:
        capture.release()
    result = summarize(samples, args.exercise, args.side, args.trace, args.phase, sample_hz=sample_hz)
    result.update(
        framework=mp.__version__,
        opencv=cv2.__version__,
        fps=round(fps, 3),
        timestamp_basis="按标称帧率估计，变帧率视频需回看核实",
        model_sha256=MODEL_HASH,
        has_more=total_frames > math.ceil((args.start + args.seconds) * fps)
        if total_frames > 0
        else None,
    )
    if args.out:
        body = (
            json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False)
            if ext == ".json"
            else reports.render_pose(result, samples, root)
        )
        path = new_file(args.out, body)
        result.pop("trace", None)
        result["written"] = path
    return result
