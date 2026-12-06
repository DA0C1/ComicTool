# -*- coding: utf-8 -*-
"""本地素材导入 + 补色前预检（纯逻辑，不依赖 tkinter）。

GUI 与命令行共用这一份实现，避免两套口径。两个能力：

    inspect_dir(d)              扫一个目录出体检报告，只读，不改任何文件
    import_sources(srcs, dst)   把 目录/图片/PDF/CBZ 整理成一个批次目录

为什么需要它：补色管线对输入是「哑接受」的——给什么吃什么。于是踩过的坑全在
输入端：彩扉页被无差别转灰度（彩色信息被洗掉）、源图 1150×1700 用 1.0MP 预设
反而先缩后放（线条变软）、命名乱序导致页序错乱、跨页图被当单页切坏。这些在
GPU 跑起来之后才发现，一轮就是两小时。

饱和度口径必须与 batch_colorize._is_colored 完全一致（缩到 160×160 取 HSV 的
S 均值，阈值 0.10），否则「预检说彩页、管线说黑白」会互相打脸。
"""

import hashlib
import io
import json
import os
import zipfile

IMG_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff")
ZIP_EXTS = (".cbz", ".zip")
SAT_THRESHOLD = 0.10          # 与 batch_colorize._is_colored 同阈值
LOWRES_EDGE = 800             # 长边低于此值，超分也救不回细节
CROSS_RATIO = 1.25            # 宽/高 超过此值基本是跨页（横图）
TINY_EDGE = 300               # 长边低于此值多半是图标/广告条
RAW_KEEP_EXTS = (".png",)
# 递归列图时要跳过的子目录：_versions 是三版本留存（与 batch_colorize /
# html_reader 的约定同名），assets 是 HTML 外链图，都不是漫画页。
_SKIP_DIRS = {"_versions", "assets"}


# ------------------------------------------------------------------ 基础工具
def _natural_key(name):
    """a2 排在 a10 前面。下载器和解压工具常产出 1,10,11,2 这种顺序。"""
    base = os.path.basename(name).lower()
    out, num = [], ""
    for ch in base:
        if ch.isdigit():
            num += ch
        else:
            if num:
                out.append((1, int(num), ""))
                num = ""
            out.append((0, 0, ch))
    if num:
        out.append((1, int(num), ""))
    return out


def list_images(d, recursive=True):
    """列出目录里的图片，按自然序排好。

    recursive 只用于「本地素材导入」（一个根目录下多个章节目录一起导入），
    但必须跳过 _versions/：那是三版本留存目录（original/color/real 各一份整章），
    算进去会让预检报出 4 倍的页数、并把「原线稿 vs 放大后的写实图」当成同一本的
    页去做尺寸一致性检查，结论全是假的。
    """
    if not os.path.isdir(d):
        return []
    found = []
    if recursive:
        for root, dirs, files in os.walk(d):
            dirs[:] = [x for x in dirs if not x.startswith(".") and x not in _SKIP_DIRS]
            for f in files:
                if f.lower().endswith(IMG_EXTS) and not f.startswith("."):
                    found.append(os.path.join(root, f))
    else:
        for f in os.listdir(d):
            p = os.path.join(d, f)
            if os.path.isfile(p) and f.lower().endswith(IMG_EXTS) and not f.startswith("."):
                found.append(p)
    found.sort(key=_natural_key)
    return found


def page_saturation(im):
    """平均饱和度。与 batch_colorize._is_colored 逐字同口径。"""
    try:
        import numpy as np
    except Exception:
        return 0.0
    a = np.asarray(im.convert("RGB").resize((160, 160))).astype("float32") / 255.0
    mx, mn = a.max(-1), a.min(-1)
    sat = np.where(mx > 1e-6, (mx - mn) / np.maximum(mx, 1e-6), 0.0)
    return float(sat.mean())


def _md5(path, limit=None):
    h = hashlib.md5()
    with open(path, "rb") as f:
        while True:
            b = f.read(1 << 20)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


# ------------------------------------------------------------------ 预检
def _sample_idx(n, limit):
    """抽样下标：务必含前几页（封面/扉页都在最前），其余均匀铺开。

    算饱和度必须先整页解码，2MP 的 PNG 一页约 0.1 秒；173 页全算要 17 秒，
    而这个检查是在用户点「补色」之后、GPU 启动之前跑的，卡十几秒很招人烦。
    """
    if n <= limit:
        return list(range(n))
    head = min(6, max(1, limit // 3))
    rest = limit - head
    step = max(1, (n - head) // max(rest, 1))
    idx = list(range(head)) + list(range(head, n, step))[:rest]
    return sorted(set(idx))


def inspect_dir(d, max_pages=24, progress=None):
    """扫目录出体检报告（只读）。

    返回 dict：
      ok        bool   没有 error 级问题
      pages     int    识别到的图片页数
      colored   list   彩色页的序号（1 起）
      issues    list   [{"level": "error"|"warn"|"info", "msg": str}]
      stats     dict   尺寸/像素分布
    """
    rep = {"ok": True, "pages": 0, "colored": [], "issues": [], "stats": {}}
    if not os.path.isdir(d):
        rep["ok"] = False
        rep["issues"].append({"level": "error", "msg": "目录不存在：%s" % d})
        return rep

    imgs = list_images(d)
    rep["pages"] = len(imgs)
    if not imgs:
        rep["ok"] = False
        rep["issues"].append({"level": "error", "msg": "目录里没有图片（支持 png/jpg/webp/bmp/tif）"})
        return rep

    try:
        from PIL import Image
    except Exception as e:
        rep["ok"] = False
        rep["issues"].append({"level": "error", "msg": "Pillow 不可用：%s" % e})
        return rep

    sizes, sats, lowres, cross, tiny, broken = [], [], [], [], [], []
    hashes = {}
    dups = []
    total_mp = 0.0

    # 查重先按文件大小分组，只对「大小完全一样」的候选算 md5。
    # 全量 md5 在 173 页上要 8 秒，而重复页必然字节数相同——这一层过滤能省掉
    # 99% 的读盘，正常目录等于零成本。
    by_size = {}
    for p in imgs:
        try:
            by_size.setdefault(os.path.getsize(p), []).append(p)
        except Exception:
            pass
    cand = set()
    for v in by_size.values():
        if len(v) > 1:
            cand.update(v)

    pool = set(imgs[i] for i in _sample_idx(len(imgs), max_pages)) if max_pages else set(imgs)

    for i, p in enumerate(imgs):
        if progress and (i % 20 == 0 or i == len(imgs) - 1):
            try:
                progress(i + 1, len(imgs))
            except Exception:
                pass
        try:
            with Image.open(p) as im:
                w, h = im.size
                if p in pool:
                    sat = page_saturation(im)
                    sats.append(sat)
                    if sat > SAT_THRESHOLD:
                        rep["colored"].append(i + 1)
        except Exception as e:
            broken.append((i + 1, os.path.basename(p), str(e)[:60]))
            continue
        sizes.append((w, h))
        total_mp += (w * h) / 1e6
        long_edge = max(w, h)
        if long_edge < LOWRES_EDGE:
            lowres.append((i + 1, os.path.basename(p), "%dx%d" % (w, h)))
        if h > 0 and (w / float(h)) > CROSS_RATIO:
            cross.append((i + 1, os.path.basename(p), "%dx%d" % (w, h)))
        if long_edge < TINY_EDGE:
            tiny.append((i + 1, os.path.basename(p), "%dx%d" % (w, h)))
        if p in cand:
            try:
                hh = _md5(p)
                if hh in hashes:
                    dups.append((i + 1, hashes[hh] + 1))
                else:
                    hashes[hh] = i
            except Exception:
                pass

    ws = [s[0] for s in sizes]
    hs = [s[1] for s in sizes]
    rep["stats"] = {
        "min_wh": (min(ws), min(hs)) if ws else (0, 0),
        "max_wh": (max(ws), max(hs)) if ws else (0, 0),
        "avg_mp": round(total_mp / max(len(sizes), 1), 2),
        "sat_max": round(max(sats), 3) if sats else 0.0,
    }

    def add(level, msg):
        rep["issues"].append({"level": level, "msg": msg})

    if broken:
        rep["ok"] = False
        add("error", "%d 页无法读取：%s" % (
            len(broken), "、".join("#%d %s" % (n, f) for n, f, _ in broken[:4])))
    if tiny:
        add("error" if len(tiny) > len(imgs) * 0.2 else "warn",
            "%d 页尺寸过小（长边<%d，多半是图标/广告条）：%s" % (
                len(tiny), TINY_EDGE,
                "、".join("#%d %s" % (n, wh) for n, _, wh in tiny[:5])))
    if dups:
        add("warn", "%d 组重复页（内容完全相同）：%s" % (
            len(dups), "、".join("#%d=#%d" % (a, b) for a, b in dups[:5])))
    if lowres:
        add("warn", "%d 页分辨率偏低（长边<%d）：%s —— 超分能放大但补不回细节" % (
            len(lowres), LOWRES_EDGE,
            "、".join("#%d %s" % (n, wh) for n, _, wh in lowres[:5])))
    if cross:
        add("warn", "%d 页疑似跨页横图（宽/高>%.2f）：%s —— 会被当单页处理，接缝可能错位" % (
            len(cross), CROSS_RATIO,
            "、".join("#%d %s" % (n, wh) for n, _, wh in cross[:5])))
    if rep["colored"]:
        scope = "" if len(pool) >= len(imgs) else "抽样 %d 页中，" % len(pool)
        add("info", "%s%d 页已是彩色（第 %s 页），补色会自动跳过、保留原彩%s" % (
            scope, len(rep["colored"]), "、".join(str(x) for x in rep["colored"][:12]),
            "" if len(pool) >= len(imgs) else "；以补色时逐页判定为准"))
    others = [f for f in os.listdir(d)
              if os.path.isfile(os.path.join(d, f))
              and not f.lower().endswith(IMG_EXTS) and not f.startswith(".")]
    if others:
        add("info", "目录里还有 %d 个非图片文件（会被忽略）：%s" % (
            len(others), "、".join(others[:4])))
    if len(sizes) > 1:
        ratios = set()
        for w, h in sizes:
            ratios.add(round(w / float(h), 2) if h else 0)
        if len(ratios) > 1:
            add("info", "页面比例有 %d 种（%s），通常是扉页与正文扫描尺寸不同，不影响流程"
                % (len(ratios), "、".join(str(r) for r in sorted(ratios)[:4])))

    rep["ok"] = not any(x["level"] == "error" for x in rep["issues"])
    return rep


def format_report(rep):
    """报告 -> 可直接塞进日志/弹窗的多行文本。"""
    lines = ["页数 %d ｜ 尺寸 %s–%s ｜ 平均 %.2f MP ｜ 彩页 %d" % (
        rep["pages"],
        "%dx%d" % rep["stats"].get("min_wh", (0, 0)),
        "%dx%d" % rep["stats"].get("max_wh", (0, 0)),
        rep["stats"].get("avg_mp", 0.0),
        len(rep["colored"]))]
    for it in rep["issues"]:
        tag = {"error": "✗", "warn": "!", "info": "·"}.get(it["level"], "·")
        lines.append("%s %s" % (tag, it["msg"]))
    if rep["ok"] and not rep["issues"]:
        lines.append("✓ 输入干净，可以直接跑")
    return "\n".join(lines)


# ------------------------------------------------------------------ 导入
def _open_pdf(pdf_path):
    """PDF 打开句柄。缺库时给出可直接照抄的安装命令，而不是 ImportError。"""
    try:
        import pymupdf as fitz
    except Exception:
        try:
            import fitz
        except Exception:
            raise RuntimeError(
                "PDF 导入需要 PyMuPDF。在 ComfyUI 的 Python 里执行：\n"
                "  python -m pip install pymupdf")
    return fitz.open(pdf_path)


def _pdf_scan(doc):
    """判断这本 PDF 是「扫描图集」还是「矢量排版」，并算出逻辑页数。

    calibre 之类工具把漫画转 PDF 时，会把一页图放一个 PDF 页、再夹一堆空白页
    （EVA 第 1 卷就是 349 个 PDF 页 = 174 个逻辑页）。对这类文件，没有大图的页
    必须跳过，否则页序全乱、还会混进一堆纯白页。
    矢量电子书则相反：每页都要按 dpi 渲染。两者只能二选一，看整本有没有大图。
    """
    raster_idx = []
    for i in range(len(doc)):
        best = 0
        for info in doc[i].get_images(full=True):
            # 元组里自带渲染宽高，不用抽图就能判大小
            try:
                best = max(best, int(info[2]), int(info[3]))
            except Exception:
                continue
        if best >= TINY_EDGE:
            raster_idx.append(i)
    if raster_idx:
        return True, raster_idx
    return False, list(range(len(doc)))


def _count_pdf(pdf_path):
    doc = _open_pdf(pdf_path)
    try:
        raster, idx = _pdf_scan(doc)
        return len(idx)
    finally:
        doc.close()


def _iter_pdf(pdf_path, dpi=200, progress=None):
    """逐页产出 (描述, PIL.Image)，流式，不把整本读进内存。

    扫描图集：抽内嵌原图（不重采样、不损细节），只导出真正有图的那 174 页。
    矢量排版：按 dpi 渲染每一页。
    """
    from PIL import Image
    doc = _open_pdf(pdf_path)
    try:
        raster, idx = _pdf_scan(doc)
        for k, i in enumerate(idx, 1):
            if progress:
                try:
                    progress(k, len(idx))
                except Exception:
                    pass
            page = doc[i]
            if raster:
                best, best_area = None, 0
                for info in page.get_images(full=True):
                    try:
                        d = doc.extract_image(info[0])
                        im = Image.open(io.BytesIO(d["image"]))
                    except Exception:
                        continue
                    if im.width * im.height > best_area:
                        best, best_area = im, im.width * im.height
                if best is None:
                    continue
                if best.mode not in ("L", "RGB"):
                    best = best.convert("RGB")
                yield ("p%d" % (i + 1), best)
            else:
                try:
                    pix = page.get_pixmap(dpi=dpi)
                    im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
                    yield ("p%d" % (i + 1), im)
                except Exception:
                    continue
    finally:
        doc.close()


def _zip_names(zip_path):
    with zipfile.ZipFile(zip_path) as z:
        return sorted((n for n in z.namelist() if n.lower().endswith(IMG_EXTS)),
                      key=_natural_key)


def _iter_zip(zip_path):
    from PIL import Image
    with zipfile.ZipFile(zip_path) as z:
        for n in _zip_names(zip_path):
            try:
                yield (os.path.basename(n), Image.open(io.BytesIO(z.read(n))))
            except Exception:
                continue


def _count_source(src, dpi=200):
    """只数页数，不读像素——用于先算总页数、再做范围切片。"""
    if os.path.isdir(src):
        return len(list_images(src))
    if src.lower().endswith(".pdf"):
        return _count_pdf(src)
    if src.lower().endswith(ZIP_EXTS):
        return len(_zip_names(src))
    if src.lower().endswith(IMG_EXTS):
        return 1
    return 0


def _iter_source(src, dpi=200, progress=None):
    """统一成 (描述, 路径或PIL.Image) 的流。目录给路径（省一次解码）。"""
    low = src.lower()
    if os.path.isdir(src):
        for f in list_images(src):
            yield (os.path.basename(f), f)
    elif low.endswith(".pdf"):
        for desc, im in _iter_pdf(src, dpi=dpi, progress=progress):
            yield (os.path.basename(src) + " " + desc, im)
    elif low.endswith(ZIP_EXTS):
        for desc, im in _iter_zip(src):
            yield (desc, im)
    elif low.endswith(IMG_EXTS):
        yield (os.path.basename(src), src)


def import_sources(sources, out_dir, mode="auto", start=None, end=None,
                   dpi=200, prefix_len=4, progress=None, log=None):
    """把若干 目录/图片/PDF/CBZ 整理进 out_dir，输出连续命名的 PNG。

    mode: auto=彩页保彩、黑白转灰度（与补色管线一致）
          gray=全部转灰度
          keep=全部保原色（彩色漫画直接跑写实+超分时用这个）

    返回 dict：{ok, pages, colored:[序号], skipped, errors:[str], out_dir}
    """
    from PIL import Image

    res = {"ok": True, "pages": 0, "colored": [], "skipped": [], "errors": [],
           "out_dir": out_dir}

    def say(msg):
        if log:
            try:
                log(msg)
            except Exception:
                pass

    # 1. 先数总页数（只读元数据），再按范围流式取图——大 PDF 不会被整本读进内存
    totals = []
    for src in sources:
        try:
            totals.append(_count_source(src, dpi=dpi))
        except Exception as e:
            res["errors"].append("%s 打不开：%s" % (os.path.basename(src), e))
            totals.append(0)
    total = sum(totals)
    if not total:
        res["ok"] = False
        if not res["errors"]:
            res["errors"].append("没有可导入的素材")
        return res

    # 2. 页范围：按逻辑页 1 起算，方便「只跑第一章」
    lo = max(1, int(start or 1))
    hi = int(end or total)
    if hi > total:
        hi = total
    if lo > hi:
        res["ok"] = False
        res["errors"].append("页范围无效：%d-%d（共 %d 页）" % (lo, hi, total))
        return res

    os.makedirs(out_dir, exist_ok=True)
    # 3. 落盘：idx 为全局序号（跨来源连续），只处理 [lo, hi] 区间
    n = 0
    idx = 0
    stop = False
    for src in sources:
        if stop:
            break
        if not os.path.exists(src):
            res["errors"].append("路径不存在：%s" % src)
            continue
        if os.path.isfile(src) and not src.lower().endswith((".pdf",) + ZIP_EXTS + IMG_EXTS):
            res["errors"].append("不支持的文件类型：%s" % os.path.basename(src))
            continue
        if os.path.isfile(src) and src.lower().endswith(".pdf"):
            say("拆 PDF：%s" % os.path.basename(src))
        elif os.path.isfile(src) and src.lower().endswith(ZIP_EXTS):
            say("拆压缩包：%s" % os.path.basename(src))
        try:
            iterator = _iter_source(src, dpi=dpi)
        except Exception as e:
            res["errors"].append("%s 打不开：%s" % (os.path.basename(src), e))
            continue
        for desc, item in iterator:
            idx += 1
            if idx < lo:
                # 范围外的页不解码也不保存，直接放掉
                try:
                    if hasattr(item, "close") and not isinstance(item, str):
                        item.close()
                except Exception:
                    pass
                continue
            if idx > hi:
                stop = True
                break
            if progress:
                try:
                    progress(idx - lo + 1, hi - lo + 1)
                except Exception:
                    pass
            try:
                im = item if hasattr(item, "convert") else Image.open(item)
            except Exception as e:
                res["errors"].append("%s 打不开：%s" % (desc, e))
                continue
            try:
                sat = page_saturation(im)
                if mode == "keep":
                    out_im, tag = im, "keep"
                elif mode == "gray":
                    out_im, tag = im.convert("L").convert("RGB"), "gray"
                else:
                    if sat > SAT_THRESHOLD:
                        out_im, tag = im, "color"
                    else:
                        out_im, tag = im.convert("L").convert("RGB"), "gray"
                if out_im.mode not in ("L", "RGB"):
                    out_im = out_im.convert("RGB")
                n += 1
                name = ("%%0%dd.png" % prefix_len) % n
                out_im.save(os.path.join(out_dir, name), compress_level=3)
                if tag == "color":
                    res["colored"].append(n)
            except Exception as e:
                res["errors"].append("%s 处理失败：%s" % (desc, e))
            finally:
                try:
                    if not isinstance(item, str):
                        item.close()
                except Exception:
                    pass

    res["pages"] = n
    if n == 0:
        res["ok"] = False
        res["errors"].append("一页都没有写出来")
    # 4. 留一份清单，便于回溯「这批图是从哪来的」
    try:
        with open(os.path.join(out_dir, "_intake.json"), "w", encoding="utf-8") as f:
            json.dump({"sources": [os.path.abspath(s) for s in sources],
                       "mode": mode, "range": [lo, hi], "pages": n,
                       "colored": res["colored"],
                       "errors": res["errors"]}, f, ensure_ascii=False, indent=1)
    except Exception:
        pass
    return res


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 2:
        print("用法:\n  python intake.py inspect <目录>\n"
              "  python intake.py import <源...> --out <目录> [--mode auto] [--start 5 --end 42]")
        raise SystemExit(0)
    cmd = sys.argv[1]
    if cmd == "inspect":
        r = inspect_dir(sys.argv[2])
        print(format_report(r))
        raise SystemExit(0 if r["ok"] else 2)
    if cmd == "import":
        args = sys.argv[2:]
        out, mode, start, end = None, "auto", None, None
        srcs = []
        i = 0
        while i < len(args):
            a = args[i]
            if a == "--out":
                out = args[i + 1]; i += 2
            elif a == "--mode":
                mode = args[i + 1]; i += 2
            elif a == "--start":
                start = int(args[i + 1]); i += 2
            elif a == "--end":
                end = int(args[i + 1]); i += 2
            else:
                srcs.append(a); i += 1
        if not out:
            print("缺 --out"); raise SystemExit(2)
        r = import_sources(srcs, out, mode=mode, start=start, end=end,
                           log=lambda m: print(m))
        print("导入 %d 页 -> %s（彩页 %d，错误 %d）"
              % (r["pages"], r["out_dir"], len(r["colored"]), len(r["errors"])))
        for e in r["errors"][:10]:
            print("  ✗", e)
        raise SystemExit(0 if r["ok"] else 1)
    print("未知命令", cmd)
