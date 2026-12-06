# -*- coding: utf-8 -*-
"""定稿 v2 管线（单页）。

视觉流程与 003/007 定稿完全一致，只做了一项纯效率优化：
文字框和文字掩膜由同一次检测前向输出（原来跑两次，省约 7.4s/页）。

流程：
  归一网格 → 检测（框+mask 一次）→ 上色 12 步 → 缩回网格
  → 涂荧光绿 → Qwen 去绿补全 12 步 → Krea2 写实
  → 贴回原文字素 → VOSR2 2x
"""
import json
import os
import shutil
import subprocess
import sys
import time

import cv2
import numpy as np
from PIL import Image
from scipy.ndimage import binary_dilation, gaussian_filter

import config
import core

GREEN = [0, 255, 0]
PIPELINE_VERSION = "2026-12-06-clean2"  # 改了检测/补全逻辑就改这里，旧 _v2work 会自动清空


# ---------------- 批量：阶段式 ----------------


def _is_colored(path):
    """输入已是彩页（平均饱和度 > 0.10）→ 跳过上色，直接拿原页做后续。"""
    try:
        a = np.asarray(Image.open(path).convert("RGB").resize((160, 160))).astype(np.float32) / 255.0
        mx, mn = a.max(-1), a.min(-1)
        sat = np.where(mx > 1e-6, (mx - mn) / np.maximum(mx, 1e-6), 0.0)
        return float(sat.mean()) > 0.10
    except Exception:
        return False


def _is_flat_page(path):
    """纯黑/纯白/纯色页：标准差极低，直接原样复制，绝不送模型。"""
    try:
        a = np.asarray(Image.open(path).convert("RGB").resize((64, 64))).astype(np.float32)
        return float(a.std()) < 3.0
    except Exception:
        return False


def _retry(fn, tries=3, gap=3.0, log=print, what=""):
    last = None
    for i in range(tries):
        try:
            return fn()
        except Exception as e:
            last = e
            if i < tries - 1:
                log("重试 %s（%d/%d）：%s" % (what, i + 1, tries, e))
                time.sleep(gap)
    raise last


def _list_pages(line_dir, out_dir=None):
    exts = (".png", ".jpg", ".jpeg", ".webp", ".bmp")
    # 续跑时以 _versions/original 为页清单：目录里后来多出来的图（对比图、
    # 临时导出）不会被当成漫画页重复处理。首次运行还没有清单，才扫目录。
    if out_dir:
        odir = os.path.join(out_dir, "_versions", "original")
        if os.path.isdir(odir):
            manifest = [f for f in sorted(os.listdir(odir)) if f.lower().endswith(exts)]
            manifest = [f for f in manifest if os.path.isfile(os.path.join(line_dir, f))]
            if manifest:
                return manifest
    return sorted(f for f in os.listdir(line_dir)
                  if f.lower().endswith(exts) and not f.startswith("."))


def _prepare_grid(src_path, work_dir):
    raw = Image.open(src_path).convert("RGB")
    W, H = core.canon_size(*raw.size)
    page = raw.resize((W, H), Image.LANCZOS)
    name = os.path.splitext(os.path.basename(src_path))[0]
    page_path = os.path.join(work_dir, name + "_grid.png")
    # 每次从原图重新生成，避免旧网格缓存（旧尺寸/旧重采样）被复用
    page.save(page_path)
    return {"name": name, "page": page_path, "size": (W, H)}


def _load_wf(name):
    """工作流一律从 workflows/*.json 读，代码里不再硬编码节点图。"""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "workflows", name)
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _qwen_submit(img_path, seed, steps):
    """上色：workflows/color_q12_api.json（测试定稿 q12，提示词在 JSON 里）。"""
    wf = _load_wf("color_q12_api.json")
    wf["4"]["inputs"]["image"] = core._copy_input(img_path)
    wf["7"]["inputs"]["seed"] = int(seed)
    wf["7"]["inputs"]["steps"] = int(steps)
    return core._queue(wf)


def _fill_submit(marked_path, seed, steps):
    """补全：workflows/fill_bfill_api.json（测试定稿 B_fill，seed 固定 666）。"""
    wf = _load_wf("fill_bfill_api.json")
    wf["4"]["inputs"]["image"] = core._copy_input(marked_path)
    wf["7"]["inputs"]["seed"] = 666
    wf["7"]["inputs"]["steps"] = int(steps)
    return core._queue(wf)


def _qwen_wait(pid):
    return core._save_output(core._wait(pid))


def _real_submit(filled_path, size, seed):
    W, H = size
    f = core._copy_input(filled_path)
    # 用工作网格的实际面积，不要写死 1.5MP：
    # 1056x1528 若按 1.5MP 会被 Krea2 的 349 节点重算成 1040x1512，
    # 贴字时再缩回 1056x1528，多一次重采样、掩膜也对不齐。
    wf = core.community_workflow_prompt(
        f, seed=666, prompt=config.KREA2_PROMPT,
        megapixels=W * H / (1024.0 * 1024.0))
    return core._queue(wf)


def run_batch(line_dir, out_dir, seed=12345, keep_versions=True, log=print, limit=None,
              style="realistic", upscale="2x", upscale_factor=2,
              only_files="", steps=None):
    """阶段式批量，阶段内队列深度 2；单页失败重试后跳过，不阻塞整批。"""
    names = _list_pages(line_dir, out_dir)
    if only_files:
        wanted = {x.strip() for x in str(only_files).split(",") if x.strip()}
        names = [n for n in names if n in wanted]
    if limit:
        names = names[:int(limit)]
    if not names:
        log("没有可处理的页")
        return []
    work = os.path.join(out_dir, "_v2work")
    os.makedirs(work, exist_ok=True)
    ver_path = os.path.join(work, "version.txt")
    try:
        cur_ver = open(ver_path, encoding="utf-8").read().strip()
    except OSError:
        cur_ver = ""
    if cur_ver != PIPELINE_VERSION:
        # 代码/参数变了：旧网格、旧掩膜、旧中间图全部作废
        for _f in os.listdir(work):
            _p = os.path.join(work, _f)
            if os.path.isdir(_p):
                shutil.rmtree(_p, ignore_errors=True)
            else:
                try: os.remove(_p)
                except OSError: pass
        with open(ver_path, "w", encoding="utf-8") as _vf:
            _vf.write(PIPELINE_VERSION)
    state_path = os.path.join(work, "state.json")
    state = {}
    if os.path.isfile(state_path):
        try:
            state = json.load(open(state_path, encoding="utf-8"))
        except Exception:
            state = {}
    failed = state.setdefault("failed", {})

    def save_state():
        # 原子写：先写 .tmp 再 os.replace，进程被 Ctrl+C/杀掉的瞬间也不会留下
        # 半截 JSON（否则续跑会读失败、丢进度、整批重跑）。
        tmp = state_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=1)
        os.replace(tmp, state_path)

    # 原稿留存（成品会就地覆盖）
    if keep_versions:
        odir = os.path.join(out_dir, "_versions", "original")
        os.makedirs(odir, exist_ok=True)
        for n in names:
            dst = os.path.join(odir, n)
            if not os.path.isfile(dst):
                Image.open(os.path.join(line_dir, n)).save(dst)

    # 阶段 0：检测（独立子进程，避免 batch 进程 import core 后 ORT 死锁）
    jobs = {}
    for n in names:
        jobs[n] = _prepare_grid(os.path.join(line_dir, n), work)
    worker = os.path.join(os.path.dirname(os.path.abspath(__file__)), "detect_worker.py")
    cmd = [sys.executable, worker, "--work", work, "--pages", ",".join(names)]
    log("[V2] 检测进程启动（独立进程，避免 ORT 死锁）")
    subprocess.run(cmd, check=True, cwd=os.path.dirname(os.path.abspath(__file__)))
    for n in names:
        stem = os.path.splitext(n)[0]
        d = np.load(os.path.join(work, stem + "_mask.npz"))
        jobs[n].update({"boxes": [], "seg": d["seg"], "gate": d["gate"],
                        "text": d["text"],
                        "flat": bool(d["flat"]) if "flat" in d else False})
    save_state()

    # 检测已完成，这时才启动 ComfyUI；避免模型加载和 ONNX 检测并发。
    try:
        core.ensure_comfyui()
        log("[V2] ComfyUI 已就绪")
    except Exception as e:
        log("[V2] ComfyUI 启动失败：%s" % e)

    # 阶段 A：上色 + 补全（Qwen 常驻；colorize N+1 与 fill N 重叠）
    todo = [n for n in names if not os.path.isfile(os.path.join(work, jobs[n]["name"] + "_filled.png"))]
    pending = {}

    def submit_color(n):
        # 续跑时若上色页已在，直接跳过推理（省一次 ~110s）
        if os.path.isfile(os.path.join(work, jobs[n]["name"] + "_color.png")):
            pending[n] = None
            return
        # 纯色页：纯黑/纯白/纯色底，原样复制，跳过上色和补全
        if _is_flat_page(jobs[n]["page"]):
            Image.open(jobs[n]["page"]).convert("RGB").save(
                os.path.join(work, jobs[n]["name"] + "_color.png"))
            pending[n] = None
            jobs[n]["flat"] = True
            log("纯色页跳过上色 %s" % n)
            return
        # 彩页：原页就是彩色，不再上色，直接作为 color 页
        if _is_colored(jobs[n]["page"]):
            Image.open(jobs[n]["page"]).convert("RGB").save(
                os.path.join(work, jobs[n]["name"] + "_color.png"))
            pending[n] = None
            log("彩页跳过上色 %s" % n)
            return
        pending[n] = _retry(lambda: _qwen_submit(jobs[n]["page"], seed,
                                                config.COLORIZE_STEPS),
                            log=log, what="上色 " + n)

    for i in range(min(2, len(todo))):
        n = todo[i]
        try:
            submit_color(n)
        except Exception as e:
            failed[n] = str(e)
            save_state()
            log("跳过 %s（上色提交失败）：%s" % (n, e))
    for idx, n in enumerate(todo):
        j = jobs[n]
        base = j["name"]
        color_path = os.path.join(work, base + "_color.png")
        filled_path = os.path.join(work, base + "_filled.png")
        try:
            if n not in pending:
                submit_color(n)
            pid = pending.pop(n)
            if pid is not None:
                src = _qwen_wait(pid)
                Image.open(src).convert("RGB").resize(j["size"], Image.LANCZOS).save(color_path)
                core._cleanup_output(src)
            if idx + 2 < len(todo):
                submit_color(todo[idx + 2])
            if int(j["text"].sum()) == 0:
                # 纯黑/纯白/无文字页：没有可补的区域，直接复制彩页，
                # 绝不把整页送进 Qwen 重绘。
                Image.open(color_path).convert("RGB").save(filled_path)
                if keep_versions:
                    vdir = os.path.join(out_dir, "_versions", "color")
                    os.makedirs(vdir, exist_ok=True)
                    Image.open(color_path).save(os.path.join(vdir, n))
                failed.pop(n, None)
                log("跳过补全（无文字掩膜）%s" % n)
                continue
            k = np.ones((13, 13), np.uint8)
            mark = cv2.dilate((j["text"] * 255).astype(np.uint8), k, iterations=1) > 127
            a = np.asarray(Image.open(color_path).convert("RGB")).copy()
            a[mark] = GREEN
            marked_path = os.path.join(work, base + "_marked.png")
            Image.fromarray(a).save(marked_path)
            src = _qwen_wait(_retry(
                lambda: _fill_submit(marked_path, seed,
                                     int(steps) if steps else config.COLORIZE_STEPS),
                log=log, what="补全 " + n))
            Image.open(src).convert("RGB").resize(j["size"], Image.LANCZOS).save(filled_path)
            core._cleanup_output(src)
            if keep_versions:
                vdir = os.path.join(out_dir, "_versions", "color")
                os.makedirs(vdir, exist_ok=True)
                Image.open(color_path).save(os.path.join(vdir, n))
            failed.pop(n, None)
            log("上色+补全 %s" % n)
            log("[V2] 页 %d/%d 完成" % (idx + 1, len(todo)))
            log("[PROGRESS] progress stage=color done=%d total=%d eta=%d"
                % (idx + 1, len(todo), max(0, (len(todo) - idx - 1) * 200)))
        except Exception as e:
            failed[n] = str(e)
            save_state()
            log("跳过 %s（上色/补全失败）：%s" % (n, e))
            continue
    save_state()

    # 阶段 B：写实（Krea2 常驻，深度 2）
    todo = [] if style == "manga" else [
        n for n in names
        if not jobs[n].get("flat")
        and not os.path.isfile(os.path.join(work, jobs[n]["name"] + "_real.png"))]
    pending = []
    real_done = [0]

    def drain_real():
        n0, pid0 = pending.pop(0)
        try:
            s = core._save_output(core._wait(pid0))
            Image.open(s).convert("RGB").save(os.path.join(work, jobs[n0]["name"] + "_real.png"))
            core._cleanup_output(s)
            if keep_versions:
                vdir = os.path.join(out_dir, "_versions", "real")
                os.makedirs(vdir, exist_ok=True)
                Image.open(os.path.join(work, jobs[n0]["name"] + "_real.png")).save(os.path.join(vdir, n0))
            failed.pop(n0, None)
            log("写实 %s" % n0)
            real_done[0] += 1
            log("[PROGRESS] progress stage=real done=%d total=%d eta=%d"
                % (real_done[0], len(todo), max(0, (len(todo) - real_done[0]) * 110)))
        except Exception as e:
            failed[n0] = str(e)
            save_state()
            log("跳过 %s（写实失败）：%s" % (n0, e))

    for n in todo:
        try:
            pending.append((n, _retry(
                lambda: _real_submit(os.path.join(work, jobs[n]["name"] + "_filled.png"),
                                     jobs[n]["size"], seed), log=log, what="写实 " + n)))

            if len(pending) >= 2:
                drain_real()
        except Exception as e:
            failed[n] = str(e)
            save_state()
            log("跳过 %s（写实失败）：%s" % (n, e))
    while pending:
        drain_real()
    for n in names:
        if jobs[n].get("flat"):
            Image.open(os.path.join(work, jobs[n]["name"] + "_filled.png")).convert("RGB").save(
                os.path.join(work, jobs[n]["name"] + "_real.png"))
            if keep_versions:
                vdir = os.path.join(out_dir, "_versions", "real")
                os.makedirs(vdir, exist_ok=True)
                Image.open(os.path.join(work, jobs[n]["name"] + "_real.png")).save(os.path.join(vdir, n))
    save_state()

    # 阶段 C：贴字 + 超分（VOSR2 常驻，深度 2）
    results = []
    done_pages = state.setdefault("done_pages", {})
    pending = []
    up_done = [0]

    def prepare_final1x(n):
        j = jobs[n]
        W, H = j["size"]
        page = Image.open(j["page"]).convert("RGB")
        stroke = binary_dilation(j["seg"] & j["gate"], iterations=1)
        base_name = "filled" if style == "manga" else "real"
        base = Image.open(os.path.join(work, j["name"] + "_" + base_name + ".png")).convert("RGB").resize((W, H), Image.LANCZOS)
        alpha = gaussian_filter(stroke.astype(np.float32), 0.6)[..., None]
        out = np.asarray(page).astype(np.float32) * alpha + np.asarray(base).astype(np.float32) * (1 - alpha)
        p1 = os.path.join(work, j["name"] + "_final1x.png")
        Image.fromarray(np.clip(out, 0, 255).astype(np.uint8)).save(p1)
        return p1

    def drain_up():
        n0, pid0, fname0 = pending.pop(0)
        try:
            s = core.wait_upscale(pid0, fname0)
            Image.open(s).convert("RGB").save(os.path.join(out_dir, n0))
            core._cleanup_output(s)
            done_pages[n0] = True
            save_state()
            log("贴字+超分 %s" % n0)
            up_done[0] += 1
            log("[PROGRESS] progress stage=up done=%d total=%d eta=%d"
                % (up_done[0], len(names), max(0, (len(names) - up_done[0]) * 25)))
        except Exception as e:
            failed[n0] = str(e)
            save_state()
            log("跳过 %s（超分失败）：%s" % (n0, e))

    for n in names:
        if done_pages.get(n):
            results.append(os.path.join(out_dir, n))
            continue
        try:
            p1 = prepare_final1x(n)
            if not upscale:
                Image.open(p1).convert("RGB").save(os.path.join(out_dir, n))
                done_pages[n] = True
                save_state()
                log("贴字 %s（不超分）" % n)
                continue
            pid, fname = _retry(lambda: core.submit_upscale(p1, scale=float(upscale_factor or 2)),
                                log=log, what="超分 " + n)
            pending.append((n, pid, fname))
            if len(pending) >= 2:
                drain_up()
        except Exception as e:
            failed[n] = str(e)
            save_state()
            log("跳过 %s（贴字/超分失败）：%s" % (n, e))
    while pending:
        drain_up()
    state["done"] = True
    save_state()
    ok = sum(1 for n in names if done_pages.get(n))
    log("[PROGRESS] summary ok=%d fail=%d skip=0 cached=0 total=%d" % (ok, len(failed), len(names)))
    return [os.path.join(out_dir, n) for n in names if done_pages.get(n)]
