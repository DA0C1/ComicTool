# -*- coding: utf-8 -*-
"""C. 按漫画系列自动归类（library_organize）自动化测试。

被测对象（实际实现；团队文档里写的是 plan_organize/apply_organize/undo_organize，
本文件顶部的 do_plan/do_apply/do_undo 做了一层适配，两种命名都能跑）
    library_organize.plan(out_root)              -> [{src, series, series_dir, dst, ...}]
    library_organize.apply_plan(rows, out_root)  -> (moves, failed, skipped)
    library_organize.undo(out_root)              -> (restored, failed)
    library_organize.chapter_series(dirname)     -> 系列名 / ""

覆盖点
    1 正例：火影忍者 第12话 / 第13话 -> 归到 火影忍者/
    2 反例（必须不合并）：进击的巨人 vs 进击的巨人 外传、EVA vs EVA 新剧场版、纯作品名
    3 不同作品互不影响
    4 冲突：目标已存在同名章节目录 -> 加序号，两份都在，旧的不被覆盖
    5 回滚：apply 后 undo，目录结构逐字节恢复（内容 md5 对比），空系列目录被清理
    6 分批撤销：第二遍整理不会把第一批的撤销记录冲掉
    7 plan 只出计划不动文件
    8 保留目录（_versions/assets 等）不参与归类
    9 边界：无撤销记录 / 目标被同名文件占用 / 空目录

跑法（在 E:\\ComicTool 下）
    python tools/test_library_organize.py
    python tools/run_new_tests.py

只在 tempfile.mkdtemp() 里操作，绝不碰真实漫画目录。
退出码 0=全通过（含 SKIP），1=有 FAIL。
"""

import hashlib
import os
import shutil
import sys
import tempfile
import traceback

from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

PASS, FAIL, SKIP = [], [], []

try:
    import library_organize as org
    IMPORT_ERR = None
except Exception as e:                        # 模块还没落地时整份套件 SKIP
    org = None
    IMPORT_ERR = e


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


# ---------------------------------------------------------------- API 适配层
def _norm3(ret):
    """把 apply/undo 的各种返回形态统一成 (a, b, c) 三元组。"""
    if ret is None:
        return [], [], []
    if isinstance(ret, tuple):
        vals = list(ret) + [[], [], []]
        return vals[0] or [], vals[1] or [], vals[2] or []
    if isinstance(ret, list):
        return ret, [], []
    return [], [], []


def do_plan(out_root):
    fn = getattr(org, "plan", None) or getattr(org, "plan_organize", None)
    if fn is None:
        raise RuntimeError("library_organize 里没有 plan/plan_organize")
    return fn(out_root) or []


def undo_file(out_root):
    fn = getattr(org, "undo_path", None)
    if callable(fn):
        return fn(out_root)
    return os.path.join(os.path.abspath(out_root),
                        getattr(org, "UNDO_NAME", "_organize_undo.json"))


def do_apply(rows, out_root):
    fn = getattr(org, "apply_plan", None)
    if callable(fn):
        return _norm3(fn(rows, out_root))
    fn = getattr(org, "apply_organize", None)
    if callable(fn):
        return _norm3(fn(rows, undo_file(out_root)))
    raise RuntimeError("library_organize 里没有 apply_plan/apply_organize")


def do_undo(out_root):
    fn = getattr(org, "undo", None)
    if callable(fn):
        return _norm3(fn(out_root))
    fn = getattr(org, "undo_organize", None)
    if callable(fn):
        return _norm3(fn(undo_file(out_root)))
    raise RuntimeError("library_organize 里没有 undo/undo_organize")


UNDO_NAME = getattr(org, "UNDO_NAME", "_organize_undo.json") if org else "_organize_undo.json"


# ---------------------------------------------------------------- 夹具
def make_chapter(root, name, n=2, color=(10, 20, 30)):
    """在 root 下造一个章节目录，含 n 张 20x30 小图。"""
    d = os.path.join(root, name)
    os.makedirs(d, exist_ok=True)
    for i in range(1, n + 1):
        Image.new("RGB", (20, 30), color).save(os.path.join(d, "%04d.png" % i))
    return d


def snapshot(root, exclude=()):
    """目录树快照：相对路径 -> 内容 md5（目录记为 None）。撤销清单本身不计入。"""
    snap = {}
    for dp, dns, fns in os.walk(root):
        dns.sort()
        rel_dir = os.path.relpath(dp, root).replace("\\", "/")
        snap[rel_dir + "/"] = None
        for fn in sorted(fns):
            if fn in exclude:
                continue
            p = os.path.join(dp, fn)
            with open(p, "rb") as f:
                digest = hashlib.md5(f.read()).hexdigest()
            snap[os.path.join(rel_dir, fn).replace("\\", "/")] = digest
    return snap


def diff_snap(a, b):
    added = sorted(set(b) - set(a))
    removed = sorted(set(a) - set(b))
    changed = sorted(k for k in set(a) & set(b) if a[k] != b[k])
    parts = []
    if removed:
        parts.append("缺 %s" % removed[:4])
    if added:
        parts.append("多 %s" % added[:4])
    if changed:
        parts.append("内容变 %s" % changed[:4])
    return "；".join(parts)


def dest_of(row):
    return str(row.get("dst") or row.get("destination") or "")


def series_of(row):
    return str(row.get("series") or row.get("series_dir") or "")


# ---------------------------------------------------------------- 用例
@guard("1 正例：同系列两章归到同一目录")
def case_positive(tmp):
    root = os.path.join(tmp, "正例")
    make_chapter(root, "火影忍者 第12话")
    make_chapter(root, "火影忍者 第13话")
    before = snapshot(root)

    rows = do_plan(root)
    check("1.1 计划 2 条", len(rows) == 2, str([os.path.basename(str(r.get("src"))) for r in rows]))
    check("1.2 系列名都剥成 火影忍者", {series_of(r) for r in rows} == {"火影忍者"},
          str({series_of(r) for r in rows}))
    check("1.3 目标路径在 火影忍者/ 下",
          all(os.path.basename(os.path.dirname(dest_of(r))) == "火影忍者" for r in rows),
          str([dest_of(r) for r in rows]))
    check("1.4 plan 不改动任何文件", snapshot(root) == before)

    moves, failed, skipped = do_apply(rows, root)
    check("1.5 apply 成功 2 条、无失败", len(moves) == 2 and not failed,
          "moves=%d failed=%s" % (len(moves), failed))
    series_dir = os.path.join(root, "火影忍者")
    check("1.6 系列目录生成", os.path.isdir(series_dir))
    check("1.7 两章都在系列目录下",
          {"火影忍者 第12话", "火影忍者 第13话"} <= set(os.listdir(series_dir)),
          str(sorted(os.listdir(series_dir))) if os.path.isdir(series_dir) else "缺失")
    check("1.8 根目录不再残留章节目录",
          not os.path.isdir(os.path.join(root, "火影忍者 第12话")))
    page = os.path.join(series_dir, "火影忍者 第12话", "0001.png")
    check("1.9 页图跟着一起搬走", os.path.isfile(page))
    check("1.10 已归类后再 plan 不会再动", do_plan(root) == [],
          str([r.get("series") for r in do_plan(root)]))


@guard("2 反例：名字相近但不该合并")
def case_negative(tmp):
    root = os.path.join(tmp, "反例")
    make_chapter(root, "进击的巨人")
    make_chapter(root, "进击的巨人 外传")
    make_chapter(root, "EVA")
    make_chapter(root, "EVA 新剧场版")
    before = snapshot(root)
    rows = do_plan(root)
    names = sorted(os.path.basename(str(r.get("src"))) for r in rows)
    check("2.1 没有章节标记的目录一条都不动", rows == [], "计划: %s" % names)
    moves, failed, skipped = do_apply(rows, root)
    check("2.2 apply 之后目录结构不变", snapshot(root) == before,
          diff_snap(before, snapshot(root)))
    check("2.3 没有被套娃成新目录（进击的巨人/进击的巨人…）",
          not os.path.isdir(os.path.join(root, "进击的巨人", "进击的巨人"))
          and not os.path.isdir(os.path.join(root, "EVA", "EVA 新剧场版")))

    # 「进击的巨人 Vol.3」这种带明确卷号的，系列名不能把「外传」吞掉
    check("2.4 系列名剥离不误伤：进击的巨人 Vol.3 -> 进击的巨人",
          org.chapter_series("进击的巨人 Vol.3") == "进击的巨人",
          repr(org.chapter_series("进击的巨人 Vol.3")))
    check("2.5 外传/新剧场版不被认成同系列",
          org.chapter_series("进击的巨人 外传") == ""
          and org.chapter_series("EVA 新剧场版") == "",
          "%r / %r" % (org.chapter_series("进击的巨人 外传"),
                       org.chapter_series("EVA 新剧场版")))
    # 卷末状态词不能把同一部拆成两个系列（现实里极常见）
    check("2.6 卷末「完结/全」不参与系列名",
          org.chapter_series("新世纪福音战士 第2卷 完结") == "新世纪福音战士"
          and org.chapter_series("EVA01 第1卷 全") == "EVA01"
          and org.chapter_series("电锯人 完结") == "电锯人",
          "%r / %r" % (org.chapter_series("新世纪福音战士 第2卷 完结"),
                       org.chapter_series("EVA01 第1卷 全")))
    # 合集范围「第1-5卷」必须整段剥掉，不能剩「第1-」
    check("2.7 合集范围标记整段剥离",
          org.chapter_series("【合集】EVA01 第1-5卷") == "EVA01"
          and org.chapter_series("EVA01 Vol.1-5") == "EVA01",
          "%r / %r" % (org.chapter_series("【合集】EVA01 第1-5卷"),
                       org.chapter_series("EVA01 Vol.1-5")))
    # 单字「全/完」必须带分隔符才剥，不能误伤正常标题
    check("2.8 正常标题不被误伤（安全/完颜）",
          org.chapter_series("安全") == "" and org.chapter_series("完颜") == "",
          "%r / %r" % (org.chapter_series("安全"), org.chapter_series("完颜")))


@guard("3 不同作品互不影响")
def case_different_works(tmp):
    root = os.path.join(tmp, "多作品")
    make_chapter(root, "龙珠 第5话")
    make_chapter(root, "火影忍者 第1话")
    rows = do_plan(root)
    check("3.1 计划 2 条", len(rows) == 2, str(len(rows)))
    dirs = {os.path.basename(os.path.dirname(dest_of(r))) for r in rows}
    check("3.2 归到两个不同系列目录", dirs == {"龙珠", "火影忍者"}, str(dirs))
    moves, failed, skipped = do_apply(rows, root)
    check("3.3 执行成功", len(moves) == 2 and not failed, str(failed))
    check("3.4 两棵系列目录各自独立",
          os.path.isdir(os.path.join(root, "龙珠", "龙珠 第5话"))
          and os.path.isdir(os.path.join(root, "火影忍者", "火影忍者 第1话")))


@guard("4 冲突：目标已存在同名章节")
def case_conflict(tmp):
    root = os.path.join(tmp, "冲突")
    make_chapter(root, "火影忍者 第12话", color=(1, 1, 1))
    keep_dir = os.path.join(root, "火影忍者", "火影忍者 第12话")
    os.makedirs(keep_dir, exist_ok=True)
    with open(os.path.join(keep_dir, "旧版本说明.txt"), "w", encoding="utf-8") as f:
        f.write("原有内容")

    rows = do_plan(root)
    check("4.1 计划 1 条", len(rows) == 1, str(len(rows)))
    row = rows[0] if rows else {}
    check("4.2 标记为冲突", bool(row.get("conflict")), str(row.get("conflict")))
    check("4.3 目标名加序号（不覆盖）",
          os.path.basename(dest_of(row)).endswith("(2)"),
          os.path.basename(dest_of(row)))

    moves, failed, skipped = do_apply(rows, root)
    check("4.4 执行成功", len(moves) == 1 and not failed, str(failed))
    check("4.5 旧目录内容原封不动",
          os.path.isfile(os.path.join(keep_dir, "旧版本说明.txt"))
          and not os.path.isfile(os.path.join(keep_dir, "0001.png")))
    new_dir = os.path.join(root, "火影忍者", os.path.basename(dest_of(row)))
    check("4.6 新目录带着新页图", os.path.isfile(os.path.join(new_dir, "0001.png")), new_dir)


@guard("5 回滚：apply 后 undo 逐字节恢复")
def case_undo(tmp):
    root = os.path.join(tmp, "回滚")
    make_chapter(root, "海贼王 第1话", n=3)
    make_chapter(root, "海贼王 第2话", n=2)
    make_chapter(root, "无关作品", n=1)
    before = snapshot(root, exclude=(UNDO_NAME,))

    rows = do_plan(root)
    moves, failed, skipped = do_apply(rows, root)
    check("5.1 先成功归类 2 条", len(moves) == 2 and not failed, str(failed))
    check("5.2 撤销清单已写", os.path.isfile(undo_file(root)), undo_file(root))
    mid = snapshot(root, exclude=(UNDO_NAME,))
    check("5.3 归类确实改变了目录结构", mid != before)

    restored, rfailed, _skipped = do_undo(root)
    check("5.4 撤销成功 2 条", len(restored) == 2 and not rfailed,
          "restored=%d failed=%s" % (len(restored), rfailed))
    after = snapshot(root, exclude=(UNDO_NAME,))
    check("5.5 目录结构逐字节恢复（路径+内容 md5 全一致）", after == before,
          diff_snap(before, after))
    check("5.6 空系列目录被清理（不留空壳）",
          not os.path.isdir(os.path.join(root, "海贼王")),
          str(sorted(os.listdir(root))))
    check("5.7 撤销后清单里该批次已移除", do_undo(root)[0] == [],
          str(do_undo(root)[0]))


@guard("6 分批撤销：第二遍不冲掉第一批记录")
def case_batches(tmp):
    root = os.path.join(tmp, "分批")
    make_chapter(root, "钢之炼金术师 第1话")
    make_chapter(root, "钢之炼金术师 第2话")

    rows1 = [r for r in do_plan(root)
             if os.path.basename(str(r.get("src"))) == "钢之炼金术师 第1话"]
    moves1, f1, _ = do_apply(rows1, root)
    check("6.1 第一批执行成功", len(moves1) == 1 and not f1, str(f1))

    rows2 = do_plan(root)
    moves2, f2, _ = do_apply(rows2, root)
    check("6.2 第二批执行成功", len(moves2) == 1 and not f2, str(f2))

    restored, rfailed, _skipped = do_undo(root)
    check("6.3 只回滚最后一批", len(restored) == 1 and not rfailed,
          "restored=%s" % restored)
    check("6.4 第一批仍留在系列目录里",
          os.path.isdir(os.path.join(root, "钢之炼金术师", "钢之炼金术师 第1话")),
          str(sorted(os.listdir(os.path.join(root, "钢之炼金术师"))))
          if os.path.isdir(os.path.join(root, "钢之炼金术师")) else "系列目录没了")
    check("6.5 第二批回到根目录",
          os.path.isdir(os.path.join(root, "钢之炼金术师 第2话")))


@guard("7 保留目录 / 空目录不参与归类")
def case_reserved(tmp):
    root = os.path.join(tmp, "保留目录")
    make_chapter(root, "火影忍者 第7话")
    res = os.path.join(root, "_versions", "original")
    os.makedirs(res, exist_ok=True)
    Image.new("RGB", (20, 30), (9, 9, 9)).save(os.path.join(res, "0001.png"))
    assets = os.path.join(root, "assets")
    os.makedirs(assets, exist_ok=True)
    Image.new("RGB", (20, 30), (9, 9, 9)).save(os.path.join(assets, "a.png"))
    empty = os.path.join(root, "空目录 第1话")
    os.makedirs(empty, exist_ok=True)

    rows = do_plan(root)
    srcs = {os.path.basename(str(r.get("src"))) for r in rows}
    check("7.1 只出 1 条计划（只有真章节）", srcs == {"火影忍者 第7话"}, str(srcs))
    check("7.2 _versions 不会被当成章节", "_versions" not in srcs)
    check("7.3 assets 不会被当成章节", "assets" not in srcs)
    check("7.4 空目录不参与", "空目录 第1话" not in srcs)
    check("7.5 保留目录仍在原位",
          os.path.isdir(res) and os.path.isdir(assets))


@guard("8 边界：无撤销记录 / 目标被文件占用")
def case_edges(tmp):
    root = os.path.join(tmp, "边界")
    os.makedirs(root, exist_ok=True)
    try:
        restored, failed, _skipped = do_undo(root)
        check("8.1 无撤销记录时 undo 不抛异常且什么都不做",
              list(restored) == [] and list(failed) == [],
              "restored=%s failed=%s" % (restored, failed))
    except Exception as e:
        check("8.1 无撤销记录时 undo 不抛异常且什么都不做", False, "抛出 %s" % e)

    root2 = os.path.join(tmp, "被占用")
    make_chapter(root2, "灌篮高手 第1话")
    with open(os.path.join(root2, "灌篮高手"), "w", encoding="utf-8") as f:
        f.write("这里是个文件，不是目录")
    rows = do_plan(root2)
    row = rows[0] if rows else {}
    check("8.2 目标被同名文件占住 -> 标记 blocked", bool(row.get("blocked")),
          str(row.get("blocked")))
    moves, failed, skipped = do_apply(rows, root2)
    check("8.3 不执行该条（skipped）", not moves and skipped,
          "moves=%d skipped=%s" % (len(moves), skipped))
    check("8.4 源目录保持原样",
          os.path.isfile(os.path.join(root2, "灌篮高手 第1话", "0001.png")))
    check("8.5 占用文件没被删",
          os.path.isfile(os.path.join(root2, "灌篮高手")))


@guard("9 chapter_series 剥离规则表")
def case_series_table(tmp):
    cases = [
        ("火影忍者 第12话", "火影忍者"),
        ("海贼王 第1080回", "海贼王"),
        ("拳愿阿修罗 第十二话", "拳愿阿修罗"),
        ("One Piece Ch.1090", "One Piece"),
        ("Attack on Titan Chapter 12", "Attack on Titan"),
        ("进击的巨人 Vol.3", "进击的巨人"),
        ("剑风传奇 (12)", "剑风传奇"),
        ("电锯人", ""),
        ("进击的巨人 外传", ""),
        ("EVA 新剧场版", ""),
        ("12", ""),
        ("第3卷 第12话", ""),
    ]
    bad = []
    for raw, want in cases:
        got = org.chapter_series(raw)
        if got != want:
            bad.append("%r -> %r（期望 %r）" % (raw, got, want))
    check("9.1 剥离规则逐条符合预期", not bad, "；".join(bad[:5]))


def main():
    print("=" * 72)
    print("C. 系列自动归类测试（只用临时目录，不碰真实漫画库）")
    print("=" * 72)
    if org is None:
        for name in ("1 正例", "2 反例", "3 不同作品", "4 冲突", "5 回滚",
                     "6 分批撤销", "7 保留目录", "8 边界", "9 剥离规则"):
            skip(name, "SKIP: 模块未就绪（import library_organize 失败：%s）" % IMPORT_ERR)
        return summary()

    tmp = tempfile.mkdtemp(prefix="qa_organize_")
    try:
        for fn in (case_positive, case_negative, case_different_works, case_conflict,
                   case_undo, case_batches, case_reserved, case_edges, case_series_table):
            fn(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return summary()


if __name__ == "__main__":
    sys.exit(main())
