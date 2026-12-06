# -*- coding: utf-8 -*-
"""独立检测进程：PyTorch + CUDA 版 comictextdetector。

不再使用 ONNX Runtime。模型只加载一次，后续每页约 0.1 秒。
"""
import argparse
import faulthandler
import os
import sys

import numpy as np
from PIL import Image

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, "work", "ctd_pytorch", "repo"))
from inference import TextDetector  # noqa: E402

_MODEL = os.path.join(_HERE, "work", "ctd_pytorch", "comictextdetector.pt")


def _is_flat(path):
    try:
        a = np.asarray(Image.open(path).convert("RGB").resize((64, 64))).astype(np.float32)
        return float(a.std()) < 3.0
    except Exception:
        return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--pages", required=True)
    a = ap.parse_args()
    pages = [p for p in a.pages.split(",") if p]
    total = len(pages)
    _stack = open(os.path.join(a.work, "_detect_stack.log"), "a", encoding="utf-8")
    faulthandler.dump_traceback_later(60, repeat=True, file=_stack)

    det = TextDetector(_MODEL, device="cuda", input_size=1024)
    for i, name in enumerate(pages, 1):
        stem = os.path.splitext(name)[0]
        grid = os.path.join(a.work, stem + "_grid.png")
        out = os.path.join(a.work, stem + "_mask.npz")
        if _is_flat(grid):
            page = Image.open(grid)
            w, h = page.size
            np.savez_compressed(out, seg=np.zeros((h, w), bool),
                                gate=np.ones((h, w), bool),
                                text=np.zeros((h, w), bool),
                                flat=np.array(True))
            print("[DETECT] %d/%d %s flat" % (i, total, name), flush=True)
            continue
        arr = np.asarray(Image.open(grid).convert("RGB"))
        # inference 内部按 BGR 处理
        mask, mask_ref, blks = det(arr[:, :, ::-1].copy())
        text = mask_ref > 127
        np.savez_compressed(out, seg=text, gate=np.ones_like(text, bool),
                            text=text, flat=np.array(False))
        print("[DETECT] %d/%d %s blocks=%d text=%.2f%%"
              % (i, total, name, len(blks), 100 * text.mean()), flush=True)


if __name__ == "__main__":
    main()
