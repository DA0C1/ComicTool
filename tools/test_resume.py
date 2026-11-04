# -*- coding: utf-8 -*-
"""batch_colorize 断点续跑测试（不需要 GPU / ComfyUI）。

把 colorize/make_realistic/upscale 换成「就地染色」的假实现，验证：
  1 首跑全量处理
  2 同参数重跑全部命中缓存（不会把彩页再染一遍）
  3 改参数后缓存失效，重新处理
  4 超分阶段同样幂等（避免 ×2 的图被再次放大成 ×4）
  5 旧目录没有状态文件时，靠饱和度兜底判定「已上色」
  6 summary 行能被 GUI 的正则解析

跑法：python tools/test_resume.py
"""
import io
import os
import re
import sys
import shutil
import tempfile
import contextlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import numpy as np
from PIL import Image

import batch_colorize as bc

PASS, FAIL = [], []


def check(name, ok, detail=""):
    (PASS if ok else FAIL).append(name)
    print(f"{'PASS' if ok else 'FAIL'} {name}  {detail}")


def make_page(path, w=120, h=160, tint=False):
    a = np.full((h, w, 3), 255, np.uint8)
    a[20:140, 20:100] = 30                      # 黑块
    if tint:
        a[..., 0] = np.clip(a[..., 0].astype(int) * 0.3 + 150, 0, 255)
        a[..., 1] = np.clip(a[..., 1].astype(int) * 0.3 + 60, 0, 255)
        a[..., 2] = np.clip(a[..., 2].astype(int) * 0.3 + 40, 0, 255)
    Image.fromarray(a).save(path)


def fake_colorize(src, seed=None, steps=None, resolution=0):
    """假上色：把整页染暖，模拟「输出是新文件」"""
    im = Image.open(src).convert("RGB")
    a = np.asarray(im).astype(np.float32)
    a[..., 1] *= 0.75
    a[..., 2] *= 0.55
    tmp = src + ".ct_out.png"
    Image.fromarray(np.clip(a, 0, 255).astype(np.uint8)).save(tmp)
    return tmp, 1.0


def fake_realistic(src, seed=None, denoise=None, strength=None, steps=None, **kw):
    # **kw 兜住 cfg / lora / use_ref 等新增参数：签名不跟上，这条路径会在
    # 真实调用时报 TypeError（而且只在写实模式下才炸）
    im = Image.open(src).convert("RGB")
    a = np.asarray(im).astype(np.float32) * 0.98
    tmp = src + ".ct_real.png"
    Image.fromarray(np.clip(a, 0, 255).astype(np.uint8)).save(tmp)
    return tmp, 1.0


def fake_upscale(src, scale=2, tile_size=512, vae_tile_size=1024, seed=42):
    im = Image.open(src).convert("RGB")
    w, h = im.size
    tmp = src + ".ct_up.png"
    im.resize((int(w * scale), int(h * scale)), Image.NEAREST).save(tmp)
    return tmp, 1.0


def _as_submit(fake_fn):
    """把同步假函数包装成 submit/wait 一对。

    真实契约：submit_* 返回 (pid, temp_fname)，wait_*(pid, temp_fname) 返回输出路径。
    这里直接在「提交」阶段就把结果写出来，wait 原样返回——对续跑护栏的测试目标
    （状态记录/命中判定）没有区别，但不碰 GPU。
    """
    def _submit(src, **kw):
        out, _el = fake_fn(src, **kw)
        return "fake-pid", out
    return _submit


def fake_wait(pid, temp_fname, timing=None):
    """对应 _as_submit：结果已经在 temp_fname 里，无需等待。

    timing 是新增的可选参数：真实 wait_* 会回填 ComfyUI 给的真实执行秒数
    （execution_start→execution_success）。桩必须接受它，否则一调用就
    TypeError —— 这种失败还会伪装成「后端出错」，把测试带偏。
    """
    if isinstance(timing, dict):
        timing["exec_s"] = 0.01
    return temp_fname


fake_submit_colorize = _as_submit(fake_colorize)
fake_submit_realistic_krea2 = _as_submit(fake_realistic)
fake_submit_upscale = _as_submit(fake_upscale)


def run(argv):
    """跑一次 batch_colorize.main()，收集 stdout 与退出码"""
    buf = io.StringIO()
    old = sys.argv
    sys.argv = ["batch_colorize.py"] + argv
    code = 0
    try:
        with contextlib.redirect_stdout(buf):
            bc.main()
    except SystemExit as e:
        code = int(e.code or 0)
    except Exception as e:
        code = -1
        buf.write(f"\n!! {e!r}")
    finally:
        sys.argv = old
    return code, buf.getvalue()


def summary_of(out):
    m = re.search(r"summary ok=(\d+) fail=(\d+) skip=(\d+) cached=(\d+) total=(\d+)", out)
    return tuple(int(x) for x in m.groups()) if m else None


def main():
    # 断掉真实启停：这些假的阶段函数不需要 ComfyUI
    bc.ensure_comfyui = lambda: True
    bc.done_comfyui = lambda: True
    bc.keep_comfyui_running = lambda: None
    bc.colorize = fake_colorize
    bc.make_realistic = fake_realistic
    # Krea2 引擎现在是默认后端，也必须打桩，否则这组测试会真的去连 ComfyUI
    # （跑一台 13GB 的底模，一条用例两分钟，还会污染 output 目录）
    bc.make_realistic_krea2 = fake_realistic
    bc.upscale = fake_upscale
    # 三个阶段现在都走 submit/wait 流水线，只打桩上面的同步函数是**不够的**：
    # 桩被完全绕过，测试会静默变成真机跑（慢到像卡死），而且失败时看不出是
    # 「护栏坏了」还是「GPU 出错了」。两组桩必须同时存在：同步桩给 Qwen 回退
    # 路径用，submit/wait 桩给流水线路径用。
    bc.submit_colorize = fake_submit_colorize
    bc.wait_colorize = fake_wait
    bc.submit_realistic_krea2 = fake_submit_realistic_krea2
    bc.wait_realistic_krea2 = fake_wait
    bc.submit_upscale = fake_submit_upscale
    bc.wait_upscale = fake_wait

    work = tempfile.mkdtemp(prefix="ct_resume_")
    pages = os.path.join(work, "pages")
    os.makedirs(pages)
    for n in ("0001.png", "0002.png", "0003.png"):
        make_page(os.path.join(pages, n))

    base = ["--line-dir", pages, "--out-dir", pages, "--skip-color"]

    # 1 首跑
    code, out = run(base)
    s = summary_of(out)
    check("1 首跑全量处理", code == 0 and s and s[0] == 3 and s[3] == 0, str(s))

    # 2 同参数重跑 -> 全命中
    code, out = run(base)
    s = summary_of(out)
    check("2 同参数重跑全命中", code == 0 and s and s[0] == 0 and s[3] == 3, str(s))
    check("2b 输出 skip_color 标记", "skip_color 0001.png" in out)

    # 3 改步数：页已经是彩色的，原线稿被覆盖 -> 绝不能重上色（否则二次染色不可逆），
    #   但要给出明确说明，而不是静默跳过。
    code, out = run(base + ["--steps", "30"])
    s = summary_of(out)
    check("3a 改参数不再二次上色", code == 0 and s and s[0] == 0 and s[3] == 3, str(s))
    check("3b 给出无法重上色的说明", "跳过上色" in out and "恢复原线稿" in out,
          [ln for ln in out.splitlines() if "跳过上色" in ln][:1])

    # 3c 恢复线稿后改参数 -> 正常重新处理（护栏不能误伤真正的重跑）
    for n in ("0001.png", "0002.png", "0003.png"):
        make_page(os.path.join(pages, n))
    code, out = run(base + ["--steps", "30"])
    s = summary_of(out)
    check("3c 线稿改参数重新处理", code == 0 and s and s[0] == 3 and s[3] == 0, str(s))

    # 4 超分幂等
    up = base + ["--upscale", "vosr2", "--upscale-factor", "2"]
    code, out = run(up)
    s = summary_of(out)
    size1 = Image.open(os.path.join(pages, "0001.png")).size
    check("4a 首次超分放大约2倍", code == 0 and s and s[0] == 3 and size1[0] > 200, str(size1))
    code, out = run(up)
    s = summary_of(out)
    size2 = Image.open(os.path.join(pages, "0001.png")).size
    check("4b 重跑不再放大", code == 0 and s and s[0] == 0 and size2 == size1,
          f"{size1} -> {size2}")

    # 5 旧目录（无状态文件）靠饱和度兜底
    os.remove(os.path.join(pages, ".colorized.json"))
    code, out = run(base)
    s = summary_of(out)
    check("5 无状态文件时靠饱和度判已上色", code == 0 and s and s[0] == 0, str(s))

    # 6 summary 行格式与 GUI 正则一致
    gui_re = re.compile(r"summary\s+ok=(?P<ok>\d+)\s+fail=(?P<fail>\d+)\s+skip=(?P<skip>\d+)")
    m = gui_re.search(out)
    check("6 summary 可被 GUI 正则解析", bool(m), m.groupdict() if m else "no match")

    # 7 失败页记账与退出码
    bad = os.path.join(work, "bad")
    os.makedirs(bad)
    make_page(os.path.join(bad, "broken.png"))

    def boom(src, **kw):
        raise RuntimeError("模拟推理失败")

    bc.colorize = boom
    bc.submit_colorize = boom      # 流水线路径走的是 submit，只打同步桩会漏掉
    code, out = run(["--line-dir", bad, "--out-dir", bad, "--skip-color"])
    check("7 失败页退出码=2", code == 2, f"code={code}")
    bc.submit_colorize = fake_submit_colorize

    # 8 写实阶段同样不可逆：_write_back 覆盖后原彩色图就没了，
    #   参数一变**不能**重跑（会把已经写实过的图再写实一遍，累计劣化且回退不了）
    bc.colorize = fake_colorize
    real_dir = os.path.join(work, "real")
    os.makedirs(real_dir)
    for n in ("0001.png", "0002.png"):
        make_page(os.path.join(real_dir, n))
    real_base = ["--line-dir", real_dir, "--out-dir", real_dir, "--skip-color",
                 "--style", "realistic", "--real-engine", "qwen",
                 "--realistic-strength", "0.4",
                 "--realistic-steps", "15"]
    code, out = run(real_base + ["--realistic-denoise", "0.35"])
    s = summary_of(out)
    check("8a 写实阶段首跑", code == 0 and s and s[0] == 2, str(s))
    code, out = run(real_base + ["--realistic-denoise", "0.70"])
    s = summary_of(out)
    check("8b 改写实参数不重跑写实",
          "写实参数已变" in out and "保留旧结果" in out and "done_real" not in out,
          [ln for ln in out.splitlines() if "写实参数已变" in ln][:1])
    # 同参数重跑仍然正常命中（护栏不能把幂等也一起砍掉）
    code, out = run(real_base + ["--realistic-denoise", "0.35"])
    check("8c 同参数重跑命中写实缓存", "skip_real" in out, "")

    # 8d/8e Krea2 引擎反向契约：它吃 config 里的社区固定参数，Qwen 口径的
    # --realistic-denoise 对它是无效输入，改了绝不允许触发重跑（指纹里没有它）。
    k2_dir = os.path.join(work, "real_k2")
    os.makedirs(k2_dir)
    for n in ("0001.png", "0002.png"):
        make_page(os.path.join(k2_dir, n))
    k2_base = ["--line-dir", k2_dir, "--out-dir", k2_dir, "--skip-color",
               "--style", "realistic", "--real-engine", "krea2"]
    code, out = run(k2_base)
    check("8d krea2 引擎首跑", "done_real" in out, "")
    code, out = run(k2_base + ["--realistic-denoise", "0.70",
                               "--realistic-steps", "15"])
    check("8e krea2 改 Qwen 档位仍命中缓存",
          "skip_real" in out and "done_real" not in out,
          [ln for ln in out.splitlines() if "real" in ln][:2])

    # 9 超分同样不可逆：改「别的」参数后 done 会被清空，超分不能跟着重跑
    #   （否则 ×2 直接叠成 ×4，文件头注释警告的就是这个场景）
    up_dir = os.path.join(work, "up")
    os.makedirs(up_dir)
    for n in ("0001.png", "0002.png"):
        make_page(os.path.join(up_dir, n))
    up_base = ["--line-dir", up_dir, "--out-dir", up_dir, "--skip-color",
               "--upscale", "vosr2", "--upscale-factor", "2"]
    code, out = run(up_base)
    s1 = Image.open(os.path.join(up_dir, "0001.png")).size
    check("9a 超分首跑", code == 0 and s1[0] > 200, str(s1))
    # 只改上色步数（与超分无关）——以前会在这里再放大一次
    code, out = run(up_base + ["--steps", "30"])
    s2 = Image.open(os.path.join(up_dir, "0001.png")).size
    check("9b 改无关参数不再叠乘超分", s2 == s1, f"{s1} -> {s2}")
    # 改超分倍数：不能生效，但必须说清楚为什么
    code, out = run(["--line-dir", up_dir, "--out-dir", up_dir, "--skip-color",
                     "--upscale", "vosr2", "--upscale-factor", "3"])
    s3 = Image.open(os.path.join(up_dir, "0001.png")).size
    check("9c 改超分倍数不生效且给出说明",
          s3 == s1 and "超分参数已变" in out, f"{s1} -> {s3}")

    # 10 计时口径：单页耗时必须是 ComfyUI 的真实执行时间，不能把排队算进来。
    #    流水线里后提交的页要等前一页，用「提交→返回」会让同一批里的时间忽长忽短
    #    （实测 0004 报 195.2s，其中约 150s 是排队），这一列也就没法用来判断参数。
    import core as _core
    _h_ok = {"status": {"messages": [
        ["execution_start", {"prompt_id": "x", "timestamp": 1793271839236}],
        ["execution_cached", {"nodes": ["1"], "prompt_id": "x", "timestamp": 1793271839241}],
        ["execution_success", {"prompt_id": "x", "timestamp": 1793271940136}]]}}
    check("10a 真实执行时长从 history 解析",
          abs((_core._exec_seconds(_h_ok) or 0) - 100.9) < 0.05,
          _core._exec_seconds(_h_ok))
    check("10b 拿不到时间戳返回 None", _core._exec_seconds({}) is None
          and _core._exec_seconds({"status": {"messages": []}}) is None,
          _core._exec_seconds({}))
    _st = bc._StageProgress("color", 10)
    _st.tick(45.0)
    check("10c 进度统计与 ETA 外推", _st.done == 1 and abs(_st.eta() - 405.0) < 0.5,
          f"done={_st.done} eta={_st.eta()}")
    _tl = _st.timing_line(200.0, 45.0)
    check("10d 排队时间单独标出", "45.0s" in _tl and "排队" in _tl, _tl)
    check("10e ETA 格式化", bc._fmt_eta(312) == "05:12" and bc._fmt_eta(3725) == "1:02:05",
          f"{bc._fmt_eta(312)} / {bc._fmt_eta(3725)}")

    # 11 机器可读进度行：GUI 拿它画确定进度条，格式一改界面就瞎
    _pdir = os.path.join(work, "prog")
    os.makedirs(_pdir)
    for n in ("0001.png", "0002.png"):
        make_page(os.path.join(_pdir, n))
    code, out = run(["--line-dir", _pdir, "--out-dir", _pdir, "--skip-color"])
    _pgs = re.findall(r"progress stage=(\w+) done=(\d+) total=(\d+) eta=(\d+)", out)
    check("11a 每阶段发出进度行",
          bool(_pgs) and _pgs[-1][0] == "color" and _pgs[-1][1] == "2"
          and _pgs[-1][2] == "2", _pgs[-3:])
    check("11b 阶段开始先发 done=0（GUI 据此知道总数）",
          ("color", "0", "2", "0") in _pgs, _pgs[:2])

    # 12 掉线重排：ComfyUI 进程没了不是这一页的错。
    #    整批串在同一条队列上，掉线若按「本页失败」处理，后面几十页会全部超时，
    #    一次闪崩整批报废。掉线必须重排一次；第二次仍掉线才判失败（防死循环）。
    _ldir = os.path.join(work, "lost")
    os.makedirs(_ldir)
    make_page(os.path.join(_ldir, "0001.png"))
    _st = {"n": 0}

    def _flaky_wait(pid, temp_fname, timing=None):
        _st["n"] += 1
        if _st["n"] == 1:
            raise _core.ComfyLost("ComfyUI 掉线（模拟：连续 18 次连接失败）")
        if isinstance(timing, dict):
            timing["exec_s"] = 0.01
        return temp_fname

    bc.wait_colorize = _flaky_wait
    code, out = run(["--line-dir", _ldir, "--out-dir", _ldir, "--skip-color"])
    s = summary_of(out)
    check("12a 掉线重排一次后本页成功",
          code == 0 and s and s[0] == 1 and _st["n"] == 2,
          f"code={code} summary={s} wait_calls={_st['n']}")
    check("12b 掉线不进失败页名单", "error_color" not in out,
          [ln for ln in out.splitlines() if "error" in ln][:2])

    def _dead_wait(pid, temp_fname, timing=None):
        raise _core.ComfyLost("ComfyUI 掉线（模拟：一直连不上）")

    os.remove(os.path.join(_ldir, ".colorized.json"))
    make_page(os.path.join(_ldir, "0001.png"))
    bc.wait_colorize = _dead_wait
    code, out = run(["--line-dir", _ldir, "--out-dir", _ldir, "--skip-color"])
    check("12c 反复掉线最多重排一次后判失败",
          code == 2 and out.count("掉线，重连后本页重排一次") == 1 and "error_color" in out,
          f"code={code} retry_lines={out.count('掉线，重连后本页重排一次')}")
    bc.wait_colorize = fake_wait

    # 13 分阶段指纹：写实/超分参数变化不得连坐作废上色缓存。
    #    旧版 p_all 一变（哪怕只是写实口径变了），已上色页就被判成未知状态，
    #    落到 _is_colored 饱和度兜底——灰调/素雅的上色输出会被误判成线稿
    #    **再染色一遍**（成品文字崩坏的加重因素）。正确行为：上色参数没变、
    #    文件就是上色输出 → 只跑写实。
    _sdir = os.path.join(work, "staged")
    os.makedirs(_sdir)
    make_page(os.path.join(_sdir, "0001.png"))
    run(["--line-dir", _sdir, "--out-dir", _sdir, "--style", "manga"])
    code, out = run(["--line-dir", _sdir, "--out-dir", _sdir, "--style", "realistic",
                     "--skip-color"])
    check("13a 写实参数变化不触发重上色",
          out.count("done_color") == 0 and out.count("done_real") == 1
          and "skip_color" in out,
          f"color={out.count('done_color')} real={out.count('done_real')} code={code}")

    shutil.rmtree(work, ignore_errors=True)
    print(f"\nresume: {len(PASS)}/{len(PASS) + len(FAIL)} passed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
