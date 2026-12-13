# 单人动作视频分析

适用于用户提供的本地单人训练视频。只处理指定素材，未经明确授权不上传、不上云、不写入档案或训练日志。仅能评价画面里可观察的现象。用户只给链接且未提供可处理文件时，按 [动作教学](movement.md) 分析可访问内容，不冒充执行过姿态估计。

## 分析

在项目根目录运行。普通命令走本机 Python，独立安装姿态依赖时用下方虚拟环境中的 Python。

```powershell
python scripts/socrates.py pose squat "D:\训练\深蹲.mp4" --start 0 --seconds 30
```

- 选项为 squat 深蹲观察膝角、hinge 髋铰链观察髋角、bench 推举、pushup 俯卧撑、curl 弯举观察肘角。请先核实动作与画面，脚本不识别动作类别。默认前 60 秒，单次最多 300 秒，长片按用户指定区间分段。支持本地 MP4、MOV、WebM、AVI、MKV、M4V。
- 默认每秒约 20 个采样点，可设 `--sample-hz 5..30`。优先用同一侧的三个可见关节点，按全片有效程度选侧。可手动指定 `--side left` 或 `right`。镜像时先核对。默认 `--phase auto` 以第一段稳定的伸展或屈曲为起点，必要时手动指定 extended 或 flexed。
- 输出的时间基于标称帧率，变帧率视频需回看。候选周期指关节从一端经过另一端并返回起始端。半程、画面只拍到中间部分或拍摄角度不合适可能不会计入。每周期报告起止秒、转折秒、二维转折角、往返时长和有效画面覆盖率。
- 推理时增加留边，坐标再换算回有效画面。低可见度或越过原始边界的点不用于角度。如果帧间断档超过约 0.3 秒，分段重新开始，短缺口不人工补点。多人画面、整体覆盖率低于 60% 或有效样本太少返回 insufficient，不能写成做了零次。no_full_cycle 表示未检测到完整周期。检测数与回看不符时以限制说明为先。
- 只有明确需要时才用 `--trace` 输出三点坐标和各帧角度，`--out 新文件.json` 保存结果。需要时间图时改用 `--out 复盘.html`，不加 `--trace`。角度曲线遇不到有效点时留空。review_times_s 只提示相邻采样点发生较大跳变时回看原片，不作动作诊断。默认不保存视频帧。不要根据二维投影诊断伤病、判断关节载荷、精确三维角度、杠铃轨迹或给动作安全性打分。给出值得回看的时间点与下一次拍摄建议。

## 可选依赖

核心训练、证据和日志命令只用 Python 标准库。视频分析依赖 [MediaPipe Pose Landmarker](https://ai.google.dev/edge/mediapipe/solutions/vision/pose_landmarker/python) 和 OpenCV。公开代码仓库不包含模型权重与运行库。先检查现有环境，已有依赖及哈希匹配的模型时可直接运行。

新环境可用以下独立环境，不更改系统 Python。以下命令会访问 PyPI 和 Google 模型仓库，用户只要求分析已提供素材时不要自动安装软件。分析命令本身不会下载模型。

```powershell
python -m venv .cache/pose-env
.cache/pose-env/Scripts/python.exe -m pip install "mediapipe==0.10.32"
python scripts/pose_setup.py --download
.cache/pose-env/Scripts/python.exe scripts/socrates.py pose squat "本地视频.mp4"
```

`python scripts/pose_setup.py` 单独检查模型文件。程序使用 Google 发布的 Pose Landmarker Lite float16 版本 1，下载后校验 SHA-256，拒绝覆盖不同内容。项目本机的 `.cache/pose-python` 仅在视频功能运行时加载，不纳入 Git。
