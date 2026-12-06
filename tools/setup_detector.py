#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""下载 PyTorch 版 comictextdetector（模型 + 推理代码）。

检测不再使用 ONNX Runtime；模型权重与推理代码都放在 work/ctd_pytorch/，
work/ 已在 .gitignore 中，不会进仓库。

用法：
    python tools/setup_detector.py
"""
import os
import subprocess
import sys

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEST = os.path.join(ROOT, "work", "ctd_pytorch")
MODEL = os.path.join(DEST, "comictextdetector.pt")
REPO = os.path.join(DEST, "repo")
MODEL_URL = "https://hf-mirror.com/MuShanYu/lingva-models/resolve/main/comictextdetector.pt"
REPO_URL = "https://github.com/dmMaze/comic-text-detector.git"


def download_model():
    if os.path.isfile(MODEL) and os.path.getsize(MODEL) > 70 * 1024 * 1024:
        print("[skip] model exists:", MODEL)
        return
    os.makedirs(DEST, exist_ok=True)
    print("[download]", MODEL_URL)
    with requests.get(MODEL_URL, stream=True, timeout=60) as r:
        r.raise_for_status()
        tmp = MODEL + ".part"
        with open(tmp, "wb") as f:
            for chunk in r.iter_content(1024 * 1024):
                if chunk:
                    f.write(chunk)
        os.replace(tmp, MODEL)
    print("[ok] model:", MODEL)


def clone_repo():
    if os.path.isdir(os.path.join(REPO, ".git")):
        print("[skip] repo exists:", REPO)
    else:
        os.makedirs(DEST, exist_ok=True)
        print("[clone]", REPO_URL)
        subprocess.run(["git", "clone", "--depth", "1", REPO_URL, REPO], check=True)
    # 旧代码用了 numpy 2.x 已删除的别名
    p = os.path.join(REPO, "utils", "io_utils.py")
    if os.path.isfile(p):
        s = open(p, encoding="utf-8").read()
        s = s.replace("NP_BOOL_TYPES = (np.bool_, np.bool8)", "NP_BOOL_TYPES = (np.bool_,)")
        s = s.replace("np.float_", "np.float64")
        open(p, "w", encoding="utf-8").write(s)
    print("[ok] repo:", REPO)


if __name__ == "__main__":
    try:
        download_model()
        clone_repo()
    except Exception as e:
        print("[error]", e)
        sys.exit(1)
    print("done. next: pip install -r requirements.txt")
