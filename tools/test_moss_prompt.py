# -*- coding: utf-8 -*-
"""MOSS 新版提示词生效性回归测试（纯 build + 假提交，不碰 ComfyUI）。

覆盖的 bug
----------
`moss_engine.PROMPT` 在 39-42 行改成了点名「手部结构 / 肢体朝向 / 文字逐字保持」
的新版，但 `submit_moss()` 把 `prompt=None` 原样传给 `build()`，而 `build()` 只在
`prompt is not None` 时才覆盖节点 39 —— 于是主流程（batch_colorize 不传 prompt）
实际跑的一直是 workflow JSON 里的旧提示词，用户反馈的手/脸/文字变形没被处理。

这份测试用三种角度把这件事钉住：
  1. 代码与 JSON 两份 PROMPT 必须逐字一致；
  2. `build(prompt=None)` 产出的节点 39 就是新版 PROMPT；
  3. `submit_moss(prompt=None)`（真正的主流程路径）产出的工作流也是新版 PROMPT。

跑法：python tools/test_moss_prompt.py
零副作用：check_assets / core._copy_input / core._busy / core._queue 全部打桩，
不会上传图片、不会提交任务、不会启动 ComfyUI。
"""
import contextlib
import inspect
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

PASS, FAIL = [], []


def check(name, ok, detail=""):
    (PASS if ok else FAIL).append(name)
    print("%s %s%s" % ("PASS" if ok else "FAIL", name,
                       ("  " + str(detail)) if detail else ""))


def summary():
    print("\nSUMMARY passed=%d failed=%d" % (len(PASS), len(FAIL)))
    return 0 if not FAIL else 1


import core                      # noqa: E402
import moss_engine as m          # noqa: E402


def main():
    # 1) PROMPT 本身不能被偷偷简化
    #    "眼镜/配饰" 是 2026-12-04 A/B 实测补上的：v1 会把眼镜当噪声丢掉，必须钉住。
    for kw in ("手部结构", "肢体朝向", "文字", "逐字", "摄影", "眼镜", "配饰"):
        check("PROMPT 含关键词 %s" % kw, kw in m.PROMPT,
              "" if kw in m.PROMPT else m.PROMPT)

    # 2) JSON 与代码两份必须逐字一致（不一致就是这次 bug 的根）
    with open(m.WORKFLOW, encoding="utf-8") as f:
        wf_json = json.load(f)
    json_prompt = wf_json["39"]["inputs"]["prompt"]
    check("JSON 节点39 prompt == PROMPT", json_prompt == m.PROMPT,
          "json=%r" % json_prompt[:60])

    # 3) build(prompt=None) -> 新版
    wf0 = m.build("fake_input.png")
    check("build(prompt=None) 用新版", wf0["39"]["inputs"]["prompt"] == m.PROMPT,
          wf0["39"]["inputs"]["prompt"][:60])
    check("build 不传 prompt 仍设置其它字段",
          wf0["8"]["inputs"]["image"] == "fake_input.png"
          and wf0["30"]["inputs"]["unet_name"] == m.UNET)

    # 4) 显式 prompt 的能力不能被破坏（make_moss / 实验脚本依赖它）
    wf1 = m.build("fake_input.png", prompt="自定义提示词")
    check("build(显式 prompt) 原样生效",
          wf1["39"]["inputs"]["prompt"] == "自定义提示词",
          wf1["39"]["inputs"]["prompt"])

    # 5) 真正的主流程路径：submit_moss(prompt=None)
    captured = []

    def _fake_copy_input(path, *a, **kw):
        return "fake_input.png"

    def _fake_queue(workflow, max_retries=3):
        captured.append(workflow)
        return "fake-pid"

    real_check = m.check_assets
    real_copy = core._copy_input
    real_busy = core._busy
    real_queue = core._queue
    try:
        m.check_assets = lambda: []
        core._copy_input = _fake_copy_input
        core._busy = lambda: contextlib.nullcontext()
        core._queue = _fake_queue

        pid, fname = m.submit_moss("any.png")
        check("submit_moss 返回契约不变",
              pid == "fake-pid" and fname == "fake_input.png", (pid, fname))
        check("submit_moss(prompt=None) 用新版（本次 bug 的主路径）",
              bool(captured) and captured[-1]["39"]["inputs"]["prompt"] == m.PROMPT,
              captured[-1]["39"]["inputs"]["prompt"][:60] if captured else "无捕获")

        m.submit_moss("any.png", prompt="自定义提示词")
        check("submit_moss(显式 prompt) 原样生效",
              captured[-1]["39"]["inputs"]["prompt"] == "自定义提示词",
              captured[-1]["39"]["inputs"]["prompt"])

        # 6) make_moss 仍保留 prompt 参数，并把显式值透传到 submit_moss
        real_submit = m.submit_moss
        seen = {}

        def _capture_submit(path, seed=None, prompt=None):
            seen["prompt"] = prompt
            return "fake-pid", "fake_input.png"

        try:
            m.submit_moss = _capture_submit
            m.wait_moss = lambda pid, temp_fname, timing=None: temp_fname
            m.make_moss("any.png", prompt="显式")
            check("make_moss 显式 prompt 透传", seen.get("prompt") == "显式",
                  seen.get("prompt"))
            check("make_moss / submit_moss 签名保留 prompt",
                  "prompt" in inspect.signature(m.make_moss).parameters
                  and "prompt" in inspect.signature(real_submit).parameters)
        finally:
            m.submit_moss = real_submit
    finally:
        m.check_assets = real_check
        core._copy_input = real_copy
        core._busy = real_busy
        core._queue = real_queue

    # 7) 零副作用：上面全程没有走真实 HTTP，也没有碰磁盘上的输入目录
    check("所有提交都被假 queue 接住（没提交 ComfyUI）", len(captured) == 2,
          len(captured))
    return summary()


if __name__ == "__main__":
    sys.exit(main())
