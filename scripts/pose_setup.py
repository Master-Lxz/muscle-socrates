"""只准备可选姿态模型；不安装依赖、不读取视频。"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys
from urllib.request import urlopen

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pose_analysis import MODEL_HASH, model_file, verified_model  # noqa: E402

ASSET = (
    "https://storage.googleapis.com/mediapipe-models/pose_landmarker/"
    "pose_landmarker_lite/float16/1/pose_landmarker_lite.task"
)


def prepare(root, download):
    dest = model_file(root)
    if dest.is_symlink() or dest.parent.resolve() != root.resolve() / ".cache":
        raise ValueError("目标必须位于本项目 .cache 内")
    if dest.is_file():
        verified_model(root)
        return {"model": "ready", "downloaded": False}
    if not download:
        return {"model": "missing", "downloaded": False}
    with urlopen(ASSET, timeout=45) as stream:
        model = stream.read(6_000_000)
    if hashlib.sha256(model).hexdigest() != MODEL_HASH:
        raise ValueError("模型哈希不匹配，已停止")
    dest.parent.mkdir(exist_ok=True)
    with dest.open("xb") as out:
        out.write(model)
    return {"model": "ready", "downloaded": True}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--download", action="store_true", help="从 Google 模型库获取固定版本")
    try:
        result = prepare(Path(__file__).resolve().parents[1], parser.parse_args().download)
        print(json.dumps(result))
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
