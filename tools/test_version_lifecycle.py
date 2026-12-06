# -*- coding: utf-8 -*-
"""D. 版本生命周期：残缺判定（R7）/ 清理回收（R8）/ 相似度提示（V3）。

三项都是遗留项，源码可能还没落地；本套件的策略是：
    API 不存在        -> SKIP（不算失败，只提示缺什么）
    API 存在但行为错  -> FAIL（硬断言）
这样工程师落地后跑一次 `python tools/test_version_lifecycle.py` 就能验收，
也不会在没实现时把套件刷成一片红。

口径（team-lead 2026-12-03 定稿，勿擅自放宽）
    R7 完整度：覆盖率 ≥80%（**闭区间**，正好 80% 算可用）才 complete=True。
        complete 与缺页提示**不互斥**：complete=True 但缺 1 页时，仍然必须提示「缺 1 页」。
        全量失败（0 页）的版本不该出现在版本列表里。
    R8 清理：只动 `_versions/`；主目录成品名单与字节数不得变化；重复调用幂等；
        清理后仍能生成单版本 HTML。（R8 若本轮排不上，则只上 GUI 体积提示，本用例保持 SKIP）
    V3 相似度：**不做自动判定、不删不隐藏任何版本**。只取该版本与上一阶段各抽 3 页
        （首/中/末）算灰度 SSIM 中位数，≥0.985 时在封面按钮下加一行灰字
        「与上一阶段几乎相同，可能未真正处理」，按钮照常可点；该提示**不影响** complete。

跑法（在 E:\\ComicTool 下）
    python tools/test_version_lifecycle.py
    python tools/run_new_tests.py lifecycle

不启动 ComfyUI、不联网、不碰真实漫画目录。
退出码 0=无 FAIL（含 SKIP），1=有 FAIL。
"""

import inspect
import os
import shutil
import sys
import tempfile
import traceback

from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import html_reader             # noqa: E402
import batch_colorize          # noqa: E402

PASS, FAIL, SKIP = [], [], []

# 架构/team-lead 给定：覆盖率 ≥ 80%（闭区间）才算可用版本
MIN_COVERAGE = 0.80
# V3 提示阈值
SIMILAR_THRESHOLD = 0.985
# V3 提示文案的关键片段（任一命中即认为有提示）
SIMILAR_TEXT = ("几乎相同", "未真正处理")
# V3 可能使用的字段名（实现命名未定，全部兼容）
SIMILAR_KEYS = ("similar", "same_as_prev", "almost_same", "duplicate", "hint", "advisory")
# 「该版本还能点」不允许出现的字段（出现且为真 = 被禁用/隐藏）
DISABLED_KEYS = ("hidden", "disabled", "skip", "filtered", "dropped")


# ---------------------------------------------------------------- 迷你测试框架
def check(name, ok, detail=""):
    (PASS if ok else FAIL).append(name)
    print("%s %s%s" % ("PASS" if ok else "FAIL", name, ("  " + detail) if detail else ""))
    return ok


def skip(name, reason):
    SKIP.append(name)
    print("SKIP %s  %s" % (name, reason))


def summary():
    print("\nN passed, M failed  ->  %d passed, %d failed, %d skipped"
          % (len(PASS), len(FAIL), len(SKIP)))
    print("SUMMARY passed=%d failed=%d skipped=%d" % (len(PASS), len(FAIL), len(SKIP)))
    return 0 if not FAIL else 1


def guard(name):
    def deco(fn):
        def wrapper(*a, **kw):
            try:
                return fn(*a, **kw)
            except Exception as e:
                check(name, False, "异常: %s: %s" % (type(e).__name__, e))
                traceback.print_exc()
        wrapper.__name__ = fn.__name__
        return wrapper
    return deco


# ---------------------------------------------------------------- 夹具
def make_pages(dirpath, n, color, size=(20, 30)):
    os.makedirs(dirpath, exist_ok=True)
    out = []
    for i in range(1, n + 1):
        p = os.path.join(dirpath, "%04d.png" % i)
        Image.new("RGB", size, color).save(p)
        out.append(p)
    return out


def build(root, total, stages, colors=None):
    """造一本：主目录 total 页 + 指定阶段目录页数。stages={"original":3,...}"""
    colors = colors or {"original": (10, 10, 10), "color": (200, 40, 40),
                        "real": (20, 160, 60)}
    make_pages(root, total, (30, 30, 200))
    for stage, n in stages.items():
        make_pages(os.path.join(root, "_versions", stage), n, colors.get(stage, (0, 0, 0)))
    return root


def make_stripes(dirpath, n, invert=False, dot=False, size=(60, 90)):
    """造 n 张竖条纹页（可选反相 / 加一个 2px 黑点）。

    为什么不用纯色图：SSIM 的亮度项对**均匀图**极敏感——纯黑 vs 纯黑(2,2,2) 只有
    0.62，纯黑 vs 纯红 0.0008，根本造不出「0.985 以上」的相似样本（我自己第一版就
    踩了这个坑）。有纹理的图才符合真实场景：同样的条纹 + 一个 2px 点 ≈ 0.997，
    反相条纹 ≈ -0.59，两侧都很干净。

    ⚠️ 改这个函数前必读：黑点必须落在**白条**上，否则像素根本没变化，两张图会
    **逐字节相同**——那时 html_reader._looks_like_copy 会把快照判成「主目录副本」，
    用例会假绿（走不到 SSIM 分支）。当前周期 6px、白条起始，实测各列：
    x∈[0,5] 白、[6,11] 黑、[12,17] 白……所以点画在 x=0..1 是安全的（已验证会改字节），
    画在 x=6..11 则完全无效。函数里带了自检，改坏会直接抛异常而不是悄悄假绿。
    """
    os.makedirs(dirpath, exist_ok=True)

    def render(draw_dot):
        im = Image.new("L", size, 0)
        px = im.load()
        for x in range(size[0]):
            v = 235 if (x // 6) % 2 == 0 else 0
            if invert:
                v = 235 - v
            for y in range(size[1]):
                px[x, y] = v
        if draw_dot:
            for y in (0, 1):
                for x in (0, 1):
                    px[x, y] = 0
        return im

    if dot:
        # 自检：点必须真的改变像素。否则「相似」夹具会退化成两张一模一样的图，
        # 用例照样能绿，但根本不是在被测的代码路径上——这类假绿最难发现。
        from io import BytesIO
        a, b = BytesIO(), BytesIO()
        render(False).convert("RGB").save(a, "PNG")
        render(True).convert("RGB").save(b, "PNG")
        if a.getvalue() == b.getvalue():
            raise AssertionError(
                "make_stripes(dot=True) 没有改变任何像素：黑点落进了黑条。"
                "请把点挪到白条（当前周期 6px 下 x∈[0,5] 是白条）")

    out = []
    for i in range(1, n + 1):
        p = os.path.join(dirpath, "%04d.png" % i)
        render(dot).convert("RGB").save(p)
        out.append(p)
    return out


def find_prune():
    for mod in (batch_colorize, html_reader):
        for name in ("prune_versions", "prune_version", "clean_versions", "prune"):
            fn = getattr(mod, name, None)
            if callable(fn):
                return "%s.%s" % (mod.__name__, name), fn
    return None, None


def call_prune(fn, root, **kw):
    names = [p.name for p in inspect.signature(fn).parameters.values()]
    kwargs = {k: v for k, v in kw.items() if k in names}
    return fn(root, **kwargs)


def versions_of(root):
    return (html_reader.build_book(root) or {}).get("versions", [])


def v3_hint(version):
    """该版本是否带「几乎相同」提示，返回 (是否有提示, 证据文本)。"""
    for key in SIMILAR_KEYS:
        val = version.get(key)
        if isinstance(val, str) and any(t in val for t in SIMILAR_TEXT):
            return True, "%s=%r" % (key, val)
        if key != "hint" and key != "advisory" and val:
            return True, "%s=%r" % (key, val)
    for key, val in version.items():
        if key in ("files", "thumbs", "dims", "key", "label", "note", "missing"):
            continue
        if isinstance(val, str) and any(t in val for t in SIMILAR_TEXT):
            return True, "%s=%r" % (key, val)
    return False, ""


def v3_available(root):
    """判断 V3 是否已实现：模块级辅助函数，或版本字典里出现候选字段。"""
    for name in ("_ssim", "ssim", "similarity", "gray_ssim", "psnr", "_similar_to_prev"):
        if callable(getattr(html_reader, name, None)):
            return True, "html_reader.%s" % name
    for v in versions_of(root):
        for key in SIMILAR_KEYS:
            if key in v:
                return True, "BOOK 字段 %s" % key
    return False, ""


# ---------------------------------------------------------------- R7 完整度
@guard("R7 残缺版本语义")
def case_r7(tmp):
    # 1) 覆盖 1/3（33%）——远低于 80%，应判残缺
    low = build(os.path.join(tmp, "覆盖33"), 3, {"original": 3, "color": 1, "real": 3})
    color_v = next((v for v in versions_of(low) if v["key"] == "color"), None)
    if color_v is None or "complete" not in color_v:
        skip("R7 残缺版本语义",
             "SKIP: 模块未就绪：build_book 还没输出 complete 字段（现有字段 %s）"
             % (sorted(color_v.keys()) if color_v else "color 版本缺失"))
        return

    check("R7.1 覆盖 33% -> complete=False", color_v.get("complete") is False,
          "complete=%r" % color_v.get("complete"))
    check("R7.2 残缺版本仍带 missing 数量与提示",
          color_v.get("missing") == 2 and bool(color_v.get("note")),
          "missing=%r note=%r" % (color_v.get("missing"), color_v.get("note")))

    # 2) 覆盖 10/11（91%）——满足 80%，应判可用，但缺页提示不能消失
    high = build(os.path.join(tmp, "覆盖91"), 11, {"original": 11, "color": 10, "real": 11})
    color_v2 = next((v for v in versions_of(high) if v["key"] == "color"), None)
    check("R7.3 覆盖 91% -> complete=True",
          bool(color_v2) and color_v2.get("complete") is True,
          "complete=%r" % (color_v2 or {}).get("complete"))
    check("R7.4 complete=True 时仍提示缺 1 页（两字段不互斥）",
          bool(color_v2) and color_v2.get("missing") == 1 and bool(color_v2.get("note")),
          "missing=%r note=%r" % ((color_v2 or {}).get("missing"),
                                  (color_v2 or {}).get("note")))

    # 3) 边界 4/5（正好 80%）——team-lead 定稿为闭区间，应通过
    edge = build(os.path.join(tmp, "覆盖80"), 5, {"original": 5, "color": 4, "real": 5})
    edge_v = next((v for v in versions_of(edge) if v["key"] == "color"), None)
    check("R7.5 正好 80% -> complete=True（闭区间，不能误判为残缺）",
          bool(edge_v) and edge_v.get("complete") is True,
          "complete=%r missing=%r" % ((edge_v or {}).get("complete"),
                                      (edge_v or {}).get("missing")))

    # 4) 全覆盖版本：complete=True 且没有任何缺页提示
    full = build(os.path.join(tmp, "全覆盖"), 3, {"original": 3, "color": 3, "real": 3})
    full_vs = versions_of(full)
    check("R7.6 全覆盖版本 complete=True 且无缺页提示",
          all(v.get("complete") is True and "note" not in v for v in full_vs),
          str([(v["key"], v.get("complete"), v.get("note")) for v in full_vs]))

    # 5) 全量失败（0 页）的版本不该出现在列表里
    dead = build(os.path.join(tmp, "全失败"), 3, {"original": 3, "real": 3})
    keys = [v["key"] for v in versions_of(dead)]
    check("R7.7 全量失败的版本不展示", "color" not in keys, str(keys))


# ---------------------------------------------------------------- R8 清理回收
@guard("R8 清理入口 prune_versions")
def case_r8(tmp):
    label, fn = find_prune()
    if not fn:
        skip("R8 清理入口 prune_versions",
             "SKIP: 本轮未排期（team-lead：R8 排不上就先只上 GUI 体积提示）"
             "：batch_colorize / html_reader 里都还没有 prune_versions")
        return
    root = build(os.path.join(tmp, "待清理"), 4, {"original": 4, "color": 4, "real": 4})
    main_before = sorted(n for n in os.listdir(root) if n.lower().endswith(".png"))
    sizes_before = {n: os.path.getsize(os.path.join(root, n)) for n in main_before}

    try:
        ret = call_prune(fn, root)
    except TypeError as e:
        skip("R8 清理入口 prune_versions",
             "SKIP: %s 的签名与测试不兼容（%s），请确认调用口径" % (label, e))
        return
    check("R8.1 调用不抛异常且返回结果", ret is not None, "%s -> %r" % (label, ret))

    vdir = os.path.join(root, "_versions")
    check("R8.2 _versions 被清空/移除",
          not os.path.isdir(vdir) or not os.listdir(vdir),
          str(os.listdir(vdir)) if os.path.isdir(vdir) else "已移除")
    check("R8.3 主目录成品一个不少（名单不变）",
          sorted(n for n in os.listdir(root) if n.lower().endswith(".png")) == main_before,
          str(os.listdir(root)))
    check("R8.4 主目录成品字节数不变",
          all(os.path.getsize(os.path.join(root, n)) == s for n, s in sizes_before.items()))
    try:
        ret2 = call_prune(fn, root)
        check("R8.5 重复调用幂等", ret2 is not None, repr(ret2))
    except Exception as e:
        check("R8.5 重复调用幂等", False, "第二次抛 %s" % e)

    out = os.path.join(tmp, "清理后.html")
    p = html_reader.write_reader(root, out)
    check("R8.6 清理后阅读器仍能生成（退化为单版本）",
          bool(p) and os.path.isfile(out) and len(versions_of(root)) == 1,
          "版本数 %d" % len(versions_of(root)))

    # ---- dry_run：只统计不落盘（管理窗口"先预演再确认"依赖它）----
    root2 = build(os.path.join(tmp, "预演"), 3, {"original": 3, "color": 3, "real": 3})
    try:
        dry = call_prune(fn, root2, dry_run=True)
    except TypeError as e:
        skip("R8.7 dry_run 预演不落盘", "SKIP: 不支持 dry_run 参数（%s）" % e)
    else:
        d = dry if isinstance(dry, dict) else {}
        check("R8.7 dry_run 标记为 True 且统计非空",
              d.get("dry_run") is True and (d.get("removed_bytes") or 0) > 0,
              "dry_run=%r removed_bytes=%r" % (d.get("dry_run"), d.get("removed_bytes")))
        check("R8.8 dry_run 不落盘（三个阶段目录原样还在）",
              all(os.path.isdir(os.path.join(root2, "_versions", s))
                  for s in ("original", "color", "real")),
              str(sorted(os.listdir(os.path.join(root2, "_versions")))))

    # ---- stages 过滤：只删指定阶段，其余保留 ----
    root3 = build(os.path.join(tmp, "只删上色"), 2, {"original": 2, "color": 2, "real": 2})
    try:
        part = call_prune(fn, root3, stages=("color",))
    except TypeError as e:
        skip("R8.9 stages 过滤只删指定阶段", "SKIP: 不支持 stages 参数（%s）" % e)
    else:
        pd = part if isinstance(part, dict) else {}
        check("R8.9 stages=('color',) 只删上色版，其余保留",
              not os.path.isdir(os.path.join(root3, "_versions", "color"))
              and os.path.isdir(os.path.join(root3, "_versions", "original")),
              str(sorted(os.listdir(os.path.join(root3, "_versions"))))
              if os.path.isdir(os.path.join(root3, "_versions")) else "整目录被删")
        check("R8.10 返回保留信息（kept_stages 含 original）",
              "original" in (pd.get("kept_stages") or []), str(pd.get("kept_stages")))

    # ---- 计数口径：removed_files 只数页图，标记文件进 removed_other ----
    root4 = build(os.path.join(tmp, "计数口径"), 2, {"original": 2, "color": 2})
    try:
        batch_colorize._mark_final_stage(root4, "color")
    except Exception:
        pass
    cnt = call_prune(fn, root4)
    cd = cnt if isinstance(cnt, dict) else {}
    check("R8.11 removed_files 只数页图（2 页 × 2 阶段 = 4）",
          cd.get("removed_files") == 4, str(cd.get("removed_files")))
    check("R8.12 标记文件计入 removed_other（不被算成一页图）",
          (cd.get("removed_other") or 0) >= 1, str(cd.get("removed_other")))
    check("R8.13 removed_bytes 照实全算（含标记文件，> 0）",
          (cd.get("removed_bytes") or 0) > 0, str(cd.get("removed_bytes")))


# ---------------------------------------------------------------- V3 相似度提示
@guard("V3 相似度提示（只提示，不删版本）")
def case_v3(tmp):
    """team-lead 定稿：**不做自动判定、不删不隐藏**，只在封面按钮下给灰字提示。

    为什么这么定：判错代价不对称——误判成「没处理过」而删掉版本 = 用户永久丢失；
    漏判只是多一个按钮。所以断言重点从「版本被过滤」改成
    「版本还在、按钮还能点、提示存在、且不影响 complete」。
    """
    # 相似夹具：原稿条纹 vs 上色版「同条纹 + 2px 点」（实测 SSIM≈0.997，稳过 0.985）
    near = os.path.join(tmp, "疑似未处理")
    make_stripes(near, 4, dot=False)
    make_stripes(os.path.join(near, "_versions", "original"), 4, dot=False)
    make_stripes(os.path.join(near, "_versions", "color"), 4, dot=True)

    # 不相似夹具：原稿条纹 vs 上色版反相条纹（实测 SSIM≈-0.59，远低于阈值）
    diff = os.path.join(tmp, "确实处理过")
    make_stripes(diff, 4, invert=True)
    make_stripes(os.path.join(diff, "_versions", "original"), 4, dot=False)
    make_stripes(os.path.join(diff, "_versions", "color"), 4, invert=True)

    ready, why = v3_available(near)
    if not ready:
        skip("V3 相似度提示（只提示，不删版本）",
             "SKIP: 模块未就绪：没找到 SSIM 辅助函数，版本字典里也没有 %s 之类字段"
             % "/".join(SIMILAR_KEYS[:4]))
        return

    near_vs = versions_of(near)
    color_v = next((v for v in near_vs if v["key"] == "color"), None)
    check("V3.1 疑似未处理的版本**没有被删除**（策略：只提示不删）",
          color_v is not None, str([v["key"] for v in near_vs]))
    if color_v is None:
        return
    has_hint, evidence = v3_hint(color_v)
    check("V3.2 该版本带「几乎相同 / 可能未真正处理」提示", has_hint,
          evidence or "版本字段里没有相似度提示（实现依据 %s）" % why)

    bad = [k for k in DISABLED_KEYS if color_v.get(k)]
    check("V3.3 按钮仍然可点（没有被 hidden/disabled/过滤）", not bad, str(bad))
    check("V3.4 页数不受提示影响（4 页仍在）",
          len(color_v.get("files") or []) == 4,
          str(len(color_v.get("files") or [])))

    # 提示与 complete 互相独立：全覆盖但相似 -> complete 仍应为 True
    if "complete" in color_v:
        check("V3.5 相似提示不影响 complete（全覆盖仍为 True）",
              color_v.get("complete") is True, "complete=%r" % color_v.get("complete"))

    # 负例：确实处理过的版本不该有提示
    diff_v = next((v for v in versions_of(diff) if v["key"] == "color"), None)
    if diff_v is not None:
        has_hint2, ev2 = v3_hint(diff_v)
        check("V3.6 内容确实不同的版本不带相似提示", not has_hint2, ev2)


@guard("V3 边界：缺页与样本不足")
def case_v3_edges(tmp):
    """相似度比较必须能处理「上一阶段缺页」和「可比较页数太少」。

    真实场景：补色只成功 1 页，original 有 3 页。若实现按页索引硬配，要么
    拿不存在的图算 0 分（误报"已处理"），要么直接抛异常。team-lead 要的是
    「不比较、不下结论」。
    """
    ready, _why = v3_available(os.path.join(tmp, "疑似未处理"))
    if not ready:
        skip("V3 边界：缺页与样本不足", "SKIP: 模块未就绪（同上）")
        return

    # 上色版只有 1 页，原稿 3 页
    short = os.path.join(tmp, "上色只有一页")
    make_stripes(short, 3, dot=True)
    make_stripes(os.path.join(short, "_versions", "original"), 3, dot=False)
    make_stripes(os.path.join(short, "_versions", "color"), 1, dot=True)
    try:
        vs = versions_of(short)
    except Exception as e:
        check("V3.7 上一阶段缺页时不崩", False, "build_book 抛 %s" % e)
        return
    color_v = next((v for v in vs if v["key"] == "color"), None)
    check("V3.7 上一阶段缺页时不崩且有该版本", color_v is not None,
          str([v["key"] for v in vs]))
    if color_v is None:
        return
    has_hint, ev = v3_hint(color_v)
    check("V3.8 可比较页数 <2 时不下结论（不给相似提示）", not has_hint, ev)
    check("V3.9 缺页信息照常保留（与相似度互不干扰）",
          color_v.get("missing") == 2, str(color_v.get("missing")))


@guard("阈值常量与口径一致")
def case_constants(tmp):
    """把「80% 闭区间」「0.985」钉在常量上：改阈值必须显式改常量并让这条红。

    这类魔法数字散在实现里时，最容易被顺手调成 0.75/0.99 而没人发现——
    调宽了误标可用版本，调严了用户白跑一遍。
    """
    ratio = getattr(html_reader, "COMPLETE_RATIO", None)
    if ratio is None:
        skip("阈值常量与口径一致", "SKIP: html_reader 没有 COMPLETE_RATIO 常量")
        return
    check("常量.1 COMPLETE_RATIO == 0.80（80% 闭区间）",
          abs(float(ratio) - MIN_COVERAGE) < 1e-9, repr(ratio))
    ssim_th = getattr(html_reader, "SIMILAR_SSIM", None)
    check("常量.2 SIMILAR_SSIM == 0.985", ssim_th is not None
          and abs(float(ssim_th) - SIMILAR_THRESHOLD) < 1e-9, repr(ssim_th))
    hint = getattr(html_reader, "SIMILAR_HINT", "")
    check("常量.3 提示文案含「几乎相同」或「未真正处理」",
          any(t in str(hint) for t in SIMILAR_TEXT), repr(hint))


def main():
    print("=" * 72)
    print("D. 版本生命周期（R7 残缺判定 / R8 清理回收 / V3 相似度提示）")
    print("=" * 72)
    tmp = tempfile.mkdtemp(prefix="qa_lifecycle_")
    try:
        for fn in (case_r7, case_r8, case_v3, case_v3_edges, case_constants):
            fn(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return summary()


if __name__ == "__main__":
    sys.exit(main())
