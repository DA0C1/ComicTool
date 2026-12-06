# -*- coding: utf-8 -*-
"""按漫画系列自动归类：把 <根目录>/<章节目录> 归到 <根目录>/<系列名>/<章节目录>。

为什么单独成模块：这套东西是「猜目录名结构 + 移动用户文件」，风险高、必须能
单测和回滚；塞进 6000 行的 GUI 里只能靠点界面验证。这里不碰 Tk、不联网，
纯文件操作，可以直接 import 起来跑：

    import library_organize as org
    rows = org.plan(r"E:\\output")          # 出计划，不动文件
    org.apply_plan(rows, r"E:\\output")     # 执行，同时写 _organize_undo.json
    org.undo(r"E:\\output")                 # 撤销最近一批

设计约束（都是踩过的坑推出来的）：
  1. 只扫根目录的第一层。已经归好类的系列目录里没有图片文件，天然不会被当成
     章节再挪一次；递归扫描反而会把系列目录自己拆散。
  2. 剥不出系列名的目录保持原位。「猜不出就别动」比「猜错就挪走」代价低得多。
  3. 目标已存在绝不覆盖：同名目录加序号另开一个，两份都在。
  4. 每次执行都写撤销清单，且按批次保存——第二遍整理不会把第一批的撤销记录冲掉。
"""

import json
import os
import re
import unicodedata
import shutil
import time

IMG_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp")

# 根目录下这些目录不是漫画章节：_versions 是版本留存目录，assets 是 HTML 外链图，
# logs/回收站之类同理。列成黑名单，别指望「没有图片就不是章节」这一条能兜住
# （_versions 里的子目录确实有图片，只是它们在第一层之外）。
RESERVED_DIRS = {"_versions", "assets", "logs", "work", "output", "__pycache__", "deliver"}

# 和漫画目录同级的打包文件扩展名（必须与 GUI _PACK_MAP 的三项一致）：
# 目录搬家时这些包要一起搬，否则 _rebuild_existing_archives 永远找不到它们。
PACK_EXTS = (".cbz", ".pdf", ".html")

UNDO_NAME = "_organize_undo.json"

_WIN_RESERVED = {"con", "prn", "aux", "nul",
                 *("com%d" % i for i in range(1, 10)),
                 *("lpt%d" % i for i in range(1, 10))}

# 章节标记：中文（简体/日文异体）、英文、以及裸编号。
# 顺序有意义——先摘「第12话」这种完整形态，再摘残留的「12话」，
# 最后才收拾行尾的「_12 / - 12」裸编号（这条最容易误伤，放最后）。
_CN_NUM = "0-9一二三四五六七八九十百千零〇两"
_MARKER_RES = [
    # 范围标记必须在单编号之前：「第1-5卷」若先被「5卷」摘掉，会剩一个「第1-」
    re.compile(r"第\s*\d+(?:\.\d+)?\s*[-~—–至到]\s*\d+(?:\.\d+)?\s*[话話集回巻卷册冊部篇期季]"),
    re.compile(r"\d+(?:\.\d+)?\s*[-~—–至到]\s*\d+(?:\.\d+)?\s*[话話集回巻卷册冊季]"),
    re.compile(r"\b(?:vol|volume|ch|chapter|ep|episode)\s*\.?\s*\d+\s*[-~—–]\s*\d+", re.I),
    re.compile(r"第\s*\d+(?:\.\d+)?\s*[话話集回巻卷册冊部篇期季]", re.I),
    re.compile(r"第\s*[%s]+\s*[话話集回巻卷册冊部篇期季]" % _CN_NUM, re.I),
    re.compile(r"\bchapter\s*\.?\s*\d+(?:\.\d+)?", re.I),
    re.compile(r"\bchapt\s*\.?\s*\d+(?:\.\d+)?", re.I),
    re.compile(r"\bchap\s*\.?\s*\d+(?:\.\d+)?", re.I),
    re.compile(r"\bch\s*\.?\s*\d+(?:\.\d+)?", re.I),
    re.compile(r"\bepisode\s*\.?\s*\d+(?:\.\d+)?", re.I),
    re.compile(r"\bep\s*\.?\s*\d+(?:\.\d+)?", re.I),
    re.compile(r"\bvolume\s*\.?\s*\d+(?:\.\d+)?", re.I),
    re.compile(r"\bvol\s*\.?\s*\d+(?:\.\d+)?", re.I),
    re.compile(r"\bv\s*\.?\s*\d{1,4}(?:\.\d+)?\s*$", re.I),
    # 括号编号：(12) [12] 【12】 （12）
    re.compile(r"[\(（\[【]\s*\d+(?:\.\d+)?\s*[\)）\]】]"),
    # 裸中文标记：12话 / 12卷（前面没有「第」）
    re.compile(r"\d+\s*[话話集回巻卷册冊季]"),
    # 行尾裸编号：_12 / - 12 / 0012
    re.compile(r"[_\-\s—–~]+(?!19\d{2}|20\d{2})\d{1,4}(?:\.\d+)?\s*$"),
]

_EMPTY_BRACKETS = re.compile(r"[\(（\[【]\s*[\)）\]】]")
_SEP_RUN = re.compile(r"\s+")
# 卷末状态词：「第2卷 完结」如果留着「完结」，同一部会被拆成两个系列。
# 单字「全/完」要求前面有分隔符，避免误伤「安全」「完颜」这类正常标题。
_QUALIFIER_RES = [
    re.compile(r"[\s_\-—–·]*(?:完结|完結|全集|全卷|连载中|連載中)\s*$"),
    re.compile(r"[\s_\-—–·]+(?:全|完)\s*$"),
    re.compile(r"[\s_\-—–·]+(?:end|complete|completed|finished)\s*$", re.I),
    re.compile(r"[\s_\-—–·]+(?:汉化|漢化|扫描|掃描|高清|合集)\s*$"),
]
# 方括号里的加工标记（【合集】【汉化】等）不参与系列名
_QUALIFIER_BRACKETS = re.compile(
    r"[\(（\[【]\s*(?:合集|全集|完结|完結|全|完|汉化|漢化|扫描|掃描|高清)\s*[\)）\]】]")


def sanitize_name(name):
    """系列名 -> 合法目录名。规则与 GUI 的 sanitize_dirname 保持一致。"""
    n = re.sub(r'[\\/:*?"<>|]', "_", str(name or "")).strip().strip(".")
    if n and n.split(".")[0].lower() in _WIN_RESERVED:
        n = "_" + n
    return n[:120] if n else ""


def chapter_series(dirname):
    """从章节目录名里剥出系列名；剥不出（或剥完等于原名）返回 ""。

    「拳愿阿修罗 第12话」 -> 「拳愿阿修罗」
    「One Piece Ch.1090」 -> 「One Piece」
    「进击的巨人 Vol.3」  -> 「进击的巨人」
    「剑风传奇 (12)」      -> 「剑风传奇」
    「电锯人」            -> ""（没有章节标记，无法判断它属于哪个系列）
    """
    raw = str(dirname or "").strip()
    if not raw:
        return ""
    s = raw
    # 多轮：标题里可能叠着多种标记（「第3卷 第12话」「Vol.3 Ch.12」）
    for _ in range(4):
        before = s
        for rx in _MARKER_RES:
            s = rx.sub(" ", s)
        if s == before:
            break
    s = _EMPTY_BRACKETS.sub(" ", s)
    s = _QUALIFIER_BRACKETS.sub(" ", s)
    for rx in _QUALIFIER_RES:
        s = rx.sub("", s)
    s = _SEP_RUN.sub(" ", s).strip()
    s = s.strip(" -_—–·.．,，:：|/\\")
    s = s.strip()
    if not s or s == raw:
        return ""
    # 剥完只剩数字/标点的（目录本来就叫「12」这类）同样算无法归类
    if not re.search(r"[^\W\d_]", s, re.UNICODE):
        return ""
    if sanitize_name(s) == sanitize_name(raw):
        return ""
    return s


def is_chapter_dir(path):
    """目录里至少有一张图片才算章节目录（空目录/纯文档目录不参与归类）。"""
    try:
        with os.scandir(path) as it:
            for e in it:
                if e.is_file(follow_symlinks=False) and e.name.lower().endswith(IMG_EXTS):
                    return True
    except OSError:
        return False
    return False


def _series_key(name):
    """系列名归一化键：全半角/大小写/空格/标点都不敏感，用于合并同一系列的变体。"""
    s = unicodedata.normalize("NFKC", str(name or "")).casefold()
    return re.sub(r"[\s_\-—–·.,，。:：|/\\()\[\]【】《》<>\"']+", "", s)


def _dedupe_target(target_dir, name):
    """目标已存在时给目录名加序号，返回 (新路径, 新目录名)。绝不覆盖。"""
    base = name
    n = 2
    while os.path.exists(os.path.join(target_dir, base)):
        base = "%s (%d)" % (name, n)
        n += 1
    return os.path.join(target_dir, base), base


def _archive_siblings(chapter_dir):
    """章节目录旁边的同名打包文件（.cbz/.pdf/.html）。

    为什么必须跟着目录一起搬：`_rebuild_existing_archives` 是按「目录名 + 扩展名」
    在同级找包的。目录进了 系列/ 而包留在根目录，这个包就永远找不到了——补完色
    点开它还是黑白页，而且再没有任何代码路径会更新它。这是归类功能最隐蔽的一次
    打包回归，所以计划里必须把包当成一等公民。
    """
    root = os.path.dirname(chapter_dir)
    base = os.path.basename(chapter_dir)
    out = []
    for ext in PACK_EXTS:
        path = os.path.join(root, base + ext)
        if os.path.isfile(path):
            out.append(path)
    return out


def plan(out_root):
    """扫描根目录，生成迁移计划（不落盘、不改动任何文件）。

    返回 [{kind, src, series, series_dir, dst, target_name, conflict, blocked, reason}]
      kind="dir"     → 章节目录行
      kind="archive" → 紧跟在该目录行之后的同名包（.cbz/.pdf/.html）
      conflict=True  → 目标已存在，执行时自动改名加序号（预览里标红）
      blocked=True   → 这条不能执行（系列目录被同名文件占住等），预览里标红
    """
    root = os.path.abspath(str(out_root))
    rows = []
    try:
        entries = [e for e in os.scandir(root)
                   if e.is_dir(follow_symlinks=False) and not e.name.startswith(".")]
    except OSError:
        return rows
    entries.sort(key=lambda e: e.name.lower())
    # 已存在的系列目录：按归一化键索引，避免「ONE PIECE / One Piece / ＯＮＥ ＰＩＥＣＥ」
    # 各建一个目录。只收「不含图片」的目录，章节目录不能当系列。
    series_dirs = {}
    for e in entries:
        if e.name in RESERVED_DIRS or is_chapter_dir(e.path):
            continue
        series_dirs.setdefault(_series_key(e.name), e.name)

    for e in entries:
        if e.name in RESERVED_DIRS:
            continue
        # 系列目录本身没有图片，is_chapter_dir 会返回 False，递归不会被重复归类
        if not is_chapter_dir(e.path):
            continue
        series = chapter_series(e.name)
        if not series:
            continue
        series_dir = sanitize_name(series)
        if not series_dir:
            continue
        # 命中已有的变体目录（大小写/全半角/标点不同）就并进去，不再新建
        _key = _series_key(series)
        if _key in series_dirs:
            series_dir = series_dirs[_key]
        else:
            series_dirs[_key] = series_dir
        # 系列目录恰好和章节同名（只加了个后缀标记）时，别自己套自己
        if series_dir.lower() == e.name.lower():
            continue
        target_dir = os.path.join(root, series_dir)
        blocked, reason = False, ""
        if os.path.exists(target_dir) and not os.path.isdir(target_dir):
            blocked, reason = True, "目标位置被同名文件占用"
        dst = os.path.join(target_dir, e.name)
        conflict = False
        target_name = e.name
        if not blocked:
            conflict = os.path.exists(dst)
            if conflict:
                dst, target_name = _dedupe_target(target_dir, e.name)
        rows.append({
            "kind": "dir",
            "src": e.path,
            "series": series,
            "series_dir": series_dir,
            "dst": dst,
            "target_name": target_name,
            "conflict": conflict,
            "blocked": blocked,
            "reason": reason,
        })
        # 包的落点必须和目录的**最终**名字一致（冲突改名后也要跟着改），
        # 否则包里外对不上，_rebuild_existing_archives 依然找不到它
        for pack in _archive_siblings(e.path):
            pack_name = os.path.basename(pack)
            pack_dst = os.path.join(os.path.dirname(dst),
                                    target_name + pack_name[len(e.name):])
            rows.append({
                "kind": "archive",
                "src": pack,
                "series": series,
                "series_dir": series_dir,
                "dst": pack_dst,
                "target_name": os.path.basename(pack_dst),
                "conflict": os.path.exists(pack_dst),
                "blocked": blocked,
                "reason": reason,
                "parent": e.path,
            })
    return rows


def format_row(row):
    """计划行 -> 单行展示文本（GUI 预览与日志共用，口径只有一份）。"""
    src_name = os.path.basename(str(row.get("src") or "").rstrip("/\\"))
    target = os.path.join(str(row.get("series_dir") or ""),
                          str(row.get("target_name") or ""))
    if row.get("blocked"):
        note = "（跳过：%s）" % (row.get("reason") or "目标不可用")
    elif row.get("conflict"):
        note = "（冲突：目标已存在 → 自动改名为 %s）" % target
    else:
        note = ""
    prefix = "　└ 打包 " if row.get("kind") == "archive" else ""
    return "%s%s  →  %s%s" % (prefix, src_name, target, note)


# ---------------------------------------------------------------- 撤销清单
def undo_path(out_root):
    return os.path.join(os.path.abspath(str(out_root)), UNDO_NAME)


def _load_undo(out_root):
    """读撤销清单，统一成 {"batches": [{"time","moves"}]}。

    兼容早期写法（顶层直接放一个 moves 列表）：老文件不该让撤销功能直接报废。
    """
    path = undo_path(out_root)
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            data = json.load(f)
    except Exception:
        return {"batches": []}
    if isinstance(data, dict) and isinstance(data.get("batches"), list):
        batches = [b for b in data["batches"] if isinstance(b, dict)]
        return {"batches": batches}
    if isinstance(data, dict) and isinstance(data.get("moves"), list):
        return {"batches": [{"time": data.get("time", ""), "moves": data["moves"]}]}
    return {"batches": []}


def _write_undo(out_root, data):
    path = undo_path(out_root)
    try:
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
        return True
    except Exception as e:
        print(f"[ORGANIZE] 撤销清单写入失败（本次迁移将无法一键撤销）：{e}")
        return False


def last_batch(out_root):
    """最近一批迁移记录（供 GUI 显示「上次整理 N 条，可撤销」）。"""
    data = _load_undo(out_root)
    batches = data.get("batches") or []
    return batches[-1] if batches else None


def _journal_append(out_root, move):
    """把一条已完成的移动立刻写进撤销清单（相当于 journal）。

    为什么不能等全部搬完再写：把 200 页的目录搬到网络盘可能几十秒，中途被强杀／
    断网就停了。只在最后写一次的话，已搬过去的那些条目一条记录都没有，目录被
    拆散还无从还原。open=True 标记「这批还没收尾」，undo 照样能处理。
    """
    data = _load_undo(out_root)
    batches = data.setdefault("batches", [])
    if not batches or not batches[-1].get("open"):
        batches.append({"time": time.strftime("%Y-%m-%d %H:%M:%S"),
                        "open": True, "moves": []})
    batches[-1].setdefault("moves", []).append(move)
    _write_undo(out_root, data)


def _journal_close(out_root):
    """收尾：去掉 open 标记；一条都没搬成就不留空批次。

    连清单文件本身都不该留下：一份「什么都没记」的清单会让预览窗显示
    「上次整理：N 条可撤销」，撤销时却什么都不做，比没有清单更迷惑；
    也让「执行前后目录树逐字节一致」这条验收直接失效。
    """
    if not os.path.isfile(undo_path(out_root)):
        return
    data = _load_undo(out_root)
    batches = data.get("batches") or []
    if batches and batches[-1].get("open"):
        batches[-1].pop("open", None)
        if not batches[-1].get("moves"):
            batches.pop()
    data["batches"] = batches
    if not batches:
        try:
            os.remove(undo_path(out_root))
        except OSError:
            pass
        return
    _write_undo(out_root, data)


def apply_plan(rows, out_root):
    """执行迁移计划，返回 (moves, failed, skipped)。

    moves:   [{"src","dst"}] 且已写入撤销清单
    failed:  [(src, 原因)]
    skipped: [(src, 原因)]  blocked 行 / 源已消失
    """
    root = os.path.abspath(str(out_root))
    moves, failed, skipped = [], [], []
    failed_dirs = set()
    for row in rows or []:
        kind = str(row.get("kind") or "dir")
        src = str(row.get("src") or "")
        dst = str(row.get("dst") or "")
        if row.get("blocked"):
            skipped.append((src, row.get("reason") or "目标不可用"))
            continue
        if row.get("kind") == "archive" and row.get("parent") in failed_dirs:
            # 目录没搬成，包单独搬过去只会变成「系列目录里一个孤零零的包」，
            # 既不能刷新也没有对应目录，不如留在原地等下次一起搬
            skipped.append((src, "所属目录未迁移"))
            continue
        exists = os.path.isfile(src) if kind == "archive" else os.path.isdir(src)
        if not src or not dst or not exists:
            skipped.append((src, "源已不存在"))
            continue
        if os.path.exists(dst):
            # 计划生成到执行之间被别的进程抢了位置：报错，不覆盖
            failed.append((src, "目标已存在：%s" % dst))
            if kind == "dir":
                failed_dirs.add(src)
            continue
        try:
            parent = os.path.dirname(dst)
            if parent and not os.path.isdir(parent):
                os.makedirs(parent, exist_ok=True)
            try:
                # 同盘 rename：瞬间完成，不复制几个 GB 的图
                os.replace(src, dst)
            except OSError:
                shutil.move(src, dst)   # 跨盘/被占用的兜底路径
            moves.append({"kind": kind, "src": src, "dst": dst})
            # 每成功一条就落盘一次：大目录搬到网络盘时进程可能被杀，
            # 事后没有记录就等于「文件被拆散且无从还原」
            _journal_append(root, {"kind": kind, "src": src, "dst": dst})
        except Exception as e:
            failed.append((src, str(e)))
            if kind == "dir":
                failed_dirs.add(src)

    _journal_close(root)
    return moves, failed, skipped


def _prune_empty_series(path, root):
    """撤销后如果系列目录空了就删掉，别在根目录留一堆空壳。

    只删根目录的直接子目录：万一 dst 的父级不是我们建的，宁可留着。
    """
    try:
        p = os.path.abspath(path)
        r = os.path.abspath(root)
        if p == r or os.path.dirname(p) != r:
            return
        if os.path.isdir(p) and not os.listdir(p):
            os.rmdir(p)
    except OSError:
        pass


def undo(out_root):
    """撤销最近一批整理，返回 (restored, failed)。

    撤销后这批记录一律从清单里移除：其中失败的条目位置已经乱了，留在清单里
    只会让「撤销」反复报同一批错，用户还以为撤销按钮坏了。失败原因照样返回，
    由界面告诉用户哪几条需要手工搬回去。
    """
    root = os.path.abspath(str(out_root))
    restored, failed = [], []
    data = _load_undo(root)
    batches = data.get("batches") or []
    if not batches:
        return restored, failed
    batch = batches.pop()
    for mv in reversed(batch.get("moves") or []):
        kind = str(mv.get("kind") or "dir")
        src = str(mv.get("src") or "")
        dst = str(mv.get("dst") or "")
        # 包是文件、目录是目录：一律用 isdir 判断会把包里所有条目判成「已不在目标位置」
        here = os.path.isfile(dst) if kind == "archive" else os.path.isdir(dst)
        if not dst or not here:
            failed.append((dst or src, "已不在目标位置"))
            continue
        if os.path.exists(src):
            failed.append((dst, "原位置已被占用：%s" % src))
            continue
        try:
            parent = os.path.dirname(src)
            if parent and not os.path.isdir(parent):
                os.makedirs(parent, exist_ok=True)
            try:
                os.replace(dst, src)
            except OSError:
                shutil.move(dst, src)
            restored.append(src)
            if kind == "dir":
                _prune_empty_series(os.path.dirname(dst), root)
        except Exception as e:
            failed.append((dst, str(e)))
    data["batches"] = batches
    _write_undo(root, data)
    return restored, failed
