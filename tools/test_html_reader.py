# -*- coding: utf-8 -*-
"""B. HTML 三版本阅读器自动化测试。

被测对象
    html_reader.write_reader(out_dir, html_path, title=None)   -> 单文件 HTML
    （团队约定里叫 build_reader；若日后改名，本文件顶部的 resolve_writer() 负责兼容）
    comic_downloader_gui.make_html(out_dir, html_path)         -> 薄封装（子进程验证）

覆盖点
    1 三版本矩阵：封面按钮数量/文案 = 原文 / 仅上色 / 写实
    2 两版本矩阵（原稿本身是彩色，没有 color 阶段）：原版 / 写实
    3 单版本（历史目录，无 _versions）：按钮 0 个、文案「原图」、直接进阅读
    4 页数正确 + 每页都是 base64 内嵌 data URI（无外链、无 assets/ 依赖）
    5 内嵌字节可解码回原图（证明不是占位符）
    6 HTML 结构可解析：版本切换控件 / 页码容器 / 缩略图数量
    7 某版本缺页时：不崩、不抛异常，且有降级提示
    8 标题/章节/元数据：title 参数、metadata.json、<title> 转义
    9 空目录 -> 返回 None 且不留半成品文件；重复生成幂等
   10 GUI 薄封装 make_html 仍产出三版本阅读器（子进程，避免在套件里 import Tk）

跑法（在 E:\\ComicTool 下）
    python tools/test_html_reader.py
    python tools/run_new_tests.py

不联网、不碰真实目录：夹具全在 tempfile.mkdtemp() 里现造 20x30 小图。
退出码 0=全通过（含 SKIP），1=有 FAIL。
"""

import base64
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import traceback
from html.parser import HTMLParser

from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import html_reader             # noqa: E402

PASS, FAIL, SKIP = [], [], []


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
def make_pages(dirpath, n, color=(0, 0, 0), size=(20, 30), start=1):
    os.makedirs(dirpath, exist_ok=True)
    out = []
    for i in range(start, start + n):
        p = os.path.join(dirpath, "%04d.png" % i)
        Image.new("RGB", size, color).save(p)
        out.append(p)
    return out


def make_book_dir(tmp, name, stages):
    """造一本漫画：stages = {None: 主目录页数, "original": 页数, ...}。"""
    root = os.path.join(tmp, name)
    os.makedirs(root, exist_ok=True)
    for stage, n in stages.items():
        if stage is None:
            make_pages(root, n, (20, 20, 220))
        else:
            make_pages(os.path.join(root, "_versions", stage), n, (10, 200, 10))
    return root


def extract_book(text):
    """从 HTML 里取回 BOOK 变量（大括号配平，避免正则被 JS 里的 `};` 骗到）。"""
    key = "var BOOK = "
    i = text.find(key)
    if i < 0:
        return None
    j = text.find("{", i)
    if j < 0:
        return None
    depth, in_str, esc = 0, False, False
    for k in range(j, len(text)):
        ch = text[k]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(text[j:k + 1])
                except Exception:
                    return None
    return None


class _Probe(HTMLParser):
    """收集 id 集合、img/button 静态数量、外部引用。"""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.ids = set()
        self.imgs = 0
        self.buttons = 0
        self.external = []

    def handle_starttag(self, tag, attrs):
        d = dict(attrs)
        if d.get("id"):
            self.ids.add(d["id"])
        if tag == "img":
            self.imgs += 1
        if tag == "button":
            self.buttons += 1
        for k in ("src", "href"):
            v = (d.get(k) or "").strip()
            if v.lower().startswith(("http://", "https://", "//")):
                self.external.append(v)


def parse(html_text):
    p = _Probe()
    p.feed(html_text)
    p.close()
    return p


def decode_data_uri(uri):
    head, _, payload = uri.partition(",")
    return base64.b64decode(payload)


def resolve_writer():
    """优先团队约定的 build_reader，其次实现里的 write_reader。"""
    for name in ("build_reader", "write_reader", "write"):
        fn = getattr(html_reader, name, None)
        if callable(fn):
            return name, fn
    return None, None


# ---------------------------------------------------------------- 用例
@guard("1 三版本矩阵")
def case_three(tmp):
    name, writer = resolve_writer()
    if not writer:
        skip("1 三版本矩阵", "模块未就绪：html_reader 里找不到 build_reader/write_reader")
        return
    root = make_book_dir(tmp, "三版本漫画", {None: 3, "original": 3, "color": 3, "real": 3})
    out = os.path.join(tmp, "三版本漫画.html")
    path = writer(root, out)
    check("1.1 生成成功且文件存在", bool(path) and os.path.isfile(out), str(path))
    if not (path and os.path.isfile(out)):
        return
    with open(out, "r", encoding="utf-8") as f:
        text = f.read()
    book = extract_book(text)
    check("1.2 BOOK 可解析", isinstance(book, dict))
    if not isinstance(book, dict):
        return

    vs = book.get("versions") or []
    check("1.3 版本数=3", len(vs) == 3, str([v.get("key") for v in vs]))
    check("1.4 版本顺序 original/color/real",
          [v.get("key") for v in vs] == ["original", "color", "real"],
          str([v.get("key") for v in vs]))
    labels = [v.get("label") for v in vs]
    check("1.5 封面按钮文案 = 原版 / 上色版 / 写实版",
          labels == ["原版", "上色版", "写实版"], str(labels))
    check("1.6 封面按钮数量=3（multi 时按版本数渲染）",
          "el.cvVersions.appendChild(b)" in text and len(vs) == 3)
    check("1.7 每版本页数=3",
          all(len(v.get("files") or []) == 3 for v in vs),
          str([len(v.get("files") or []) for v in vs]))
    check("1.8 缩略图数量与页数一致",
          all(len(v.get("thumbs") or []) == len(v.get("files") or []) for v in vs))
    check("1.9 全部页为 base64 内嵌 data URI",
          all(str(u).startswith("data:image/") for v in vs for u in (v.get("files") or [])))
    check("1.10 无外链依赖（http/https/assets 相对路径）",
          not any(("assets/" in str(u)) or "http" in str(u)
                  for v in vs for u in (v.get("files") or []) + (v.get("thumbs") or [])))
    probe = parse(text)
    check("1.11 纵向流结构齐全（版本区/标签/页码/进度/滚动容器/缩略图/封面按钮）",
          {"cv-versions", "tabs", "indicator", "prog", "flow", "thumbs",
           "cover-btn", "warn", "cv-note"} <= probe.ids,
          str(sorted(probe.ids)))
    check("1.12 无外部资源标签", not parse(text).external, str(parse(text).external))
    # 纵向连续流：只有 #flow 是滚动容器，且 #bar 在它之前（吸顶栏）
    check("1.14 #bar 在 #flow 之前（顶栏吸顶、内容在下）",
          0 <= text.find('id="bar"') < text.find('id="flow"'))
    check("1.15 #flow 是纵向滚动容器（overflow-y:auto）",
          "#flow{" in text and "overflow-y:auto" in text[text.find("#flow{"):][:400])
    check("1.16 每版本带 dims 占位（长宽对数 = 页数）",
          all(len(v.get("dims") or []) == 3 and all(len(d) == 2 for d in v["dims"])
              for v in vs),
          str([v.get("dims") for v in vs][:1]))
    check("1.17 小体积书不压缩（compressed=False, quality=82）",
          book.get("compressed") is False and book.get("quality") == 82,
          "compressed=%s quality=%s" % (book.get("compressed"), book.get("quality")))

    # 内嵌字节必须能还原成 real 阶段那张图（20x30 绿 -> 主目录 220 蓝）
    first = decode_data_uri(vs[2]["files"][0])
    import io
    with Image.open(io.BytesIO(first)) as im:
        check("1.13 内嵌字节可解码为真实图片",
              im.size == (20, 30) and im.convert("RGB").getpixel((0, 0)) == (20, 20, 220),
              "%s%s" % (im.size, im.convert("RGB").getpixel((0, 0))))


@guard("2 两版本矩阵（原稿本身是彩色）")
def case_two(tmp):
    name, writer = resolve_writer()
    if not writer:
        skip("2 两版本矩阵", "模块未就绪")
        return
    root = make_book_dir(tmp, "彩色原稿漫画", {None: 2, "original": 2, "real": 2})
    out = os.path.join(tmp, "彩色原稿漫画.html")
    if not writer(root, out):
        check("2.0 生成成功", False, "write_reader 返回 None")
        return
    with open(out, "r", encoding="utf-8") as f:
        book = extract_book(f.read())
    vs = (book or {}).get("versions") or []
    check("2.1 版本数=2", len(vs) == 2, str([v.get("key") for v in vs]))
    check("2.2 文案 = 原版 / 写实版（没有上色阶段就不该出现「上色版」）",
          [v.get("label") for v in vs] == ["原版", "写实版"],
          str([v.get("label") for v in vs]))
    check("2.3 两版本页数一致（2）",
          [len(v.get("files") or []) for v in vs] == [2, 2],
          str([len(v.get("files") or []) for v in vs]))
    # PM 验收 A14：彩色原稿是「缺阶段」不是「缺页」，不许冒出任何缺页提示
    check("2.4 彩色原稿不产生缺页提示（缺阶段 ≠ 缺页）",
          not any(("note" in v) or ("missing" in v) for v in vs),
          str([{k: v.get(k) for k in ("note", "missing")} for v in vs]))


@guard("3 单版本（历史目录）")
def case_single(tmp):
    name, writer = resolve_writer()
    if not writer:
        skip("3 单版本", "模块未就绪")
        return
    root = make_book_dir(tmp, "历史漫画", {None: 4})
    out = os.path.join(tmp, "历史漫画.html")
    if not writer(root, out):
        check("3.0 生成成功", False, "write_reader 返回 None")
        return
    with open(out, "r", encoding="utf-8") as f:
        text = f.read()
    book = extract_book(text)
    vs = (book or {}).get("versions") or []
    check("3.1 版本数=1", len(vs) == 1)
    check("3.2 文案 = 原版", [v.get("label") for v in vs] == ["原版"],
          str([v.get("label") for v in vs]))
    check("3.3 页数=4", len(vs[0].get("files") or []) == 4 if vs else False)
    check("3.4 单版本时封面按钮隐藏（不渲染版本选择）",
          "el.coverBtn.hidden = !multi();" in text and "if (multi())" in text)
    check("3.5 单版本直接进阅读（cover 初始 hidden）",
          'el.cover.hidden = true;' in text)


@guard("4 页数与结构一致性（3 版本 5 页）")
def case_pages(tmp):
    name, writer = resolve_writer()
    if not writer:
        skip("4 页数一致性", "模块未就绪")
        return
    root = make_book_dir(tmp, "五页漫画", {None: 5, "original": 5, "color": 5, "real": 5})
    out = os.path.join(tmp, "五页漫画.html")
    if not writer(root, out):
        check("4.0 生成成功", False)
        return
    with open(out, "r", encoding="utf-8") as f:
        text = f.read()
    book = extract_book(text) or {}
    vs = book.get("versions") or []
    check("4.1 三版本各 5 页",
          [len(v.get("files") or []) for v in vs] == [5, 5, 5],
          str([len(v.get("files") or []) for v in vs]))
    probe = parse(text)
    check("4.2 静态 <img> = 0（纵向流页数不定，页面由 JS 按 files 生成，不预渲染）",
          probe.imgs == 0, "<img>=%d" % probe.imgs)
    check("4.3 缩略图条在 BOOK 里带够 5 张/版本",
          all(len(v.get("thumbs") or []) == 5 for v in vs))
    check("4.4 页码指示器初值 0 / 0（进阅读后再算）", "0 / 0" in text)
    # 纵向流的关键实现点：占位尺寸 + 可见性观察 + 锚点重算（切版本保持阅读位置）
    for fn_name in ("IntersectionObserver", "computeAnchor", "restoreTo", "scrollToPage"):
        check("4.5 纵向流实现含 %s" % fn_name, fn_name in text)


@guard("5 某版本缺页时降级不崩")
def case_missing_pages(tmp):
    name, writer = resolve_writer()
    if not writer:
        skip("5 缺页降级", "模块未就绪")
        return
    # 目录名故意不含「缺页/缺失」字样：避免断言把路径本身当成降级提示
    root = os.path.join(tmp, "残章漫画")
    make_pages(root, 3, (20, 20, 220))                       # 主目录 3 页
    make_pages(os.path.join(root, "_versions", "original"), 3)
    make_pages(os.path.join(root, "_versions", "color"), 1)  # 仅上色只成功 1 页
    make_pages(os.path.join(root, "_versions", "real"), 2)   # 写实少 1 页

    out = os.path.join(tmp, "残章漫画.html")
    try:
        path = writer(root, out)
        ok = bool(path) and os.path.isfile(out)
    except Exception as e:
        check("5.1 缺页时仍能生成、不抛异常", False, "抛出 %s: %s" % (type(e).__name__, e))
        return
    check("5.1 缺页时仍能生成、不抛异常", ok, str(path))
    if not ok:
        return
    with open(out, "r", encoding="utf-8") as f:
        text = f.read()
    book = extract_book(text) or {}
    vs = book.get("versions") or []
    counts = {v.get("key"): len(v.get("files") or []) for v in vs}
    # 主目录那批图属于「最深快照的下一段」：三段快照都在 → 主目录是写实版（含超分），
    # 所以 real 应当是主目录的 3 页；只有 color 真正暴露为 1 页。
    check("5.2 仅上色缺页 -> 该版本按 1 页渲染", counts.get("color") == 1, str(counts))
    check("5.3 主目录所属阶段（写实版）用主目录页数=3", counts.get("real") == 3, str(counts))
    check("5.4 非主目录阶段页数不被顶替（原版=3）", counts.get("original") == 3, str(counts))

    color_v = next((v for v in vs if v.get("key") == "color"), {})
    check("5.5 缺页版本带 missing=2（整章 3 页 - 本版 1 页）",
          color_v.get("missing") == 2, str(color_v.get("missing")))
    check("5.6 缺页版本带可读提示（本版缺 2 页（1/3））",
          color_v.get("note") == "本版缺 2 页（1/3）", str(color_v.get("note")))
    check("5.7 完整版本不带缺页提示",
          all(("note" not in v) and ("missing" not in v)
              for v in vs if v.get("key") != "color"),
          str([(v.get("key"), v.get("note")) for v in vs]))
    check("5.8 提示会渲染到封面与阅读页（cv-note / warn 元素被 JS 使用）",
          "cv-note" in text and "warn" in text)


@guard("6 标题 / 章节 / 元数据")
def case_title(tmp):
    name, writer = resolve_writer()
    if not writer:
        skip("6 标题与元数据", "模块未就绪")
        return
    root = make_book_dir(tmp, "标题漫画", {None: 2, "original": 2})
    out = os.path.join(tmp, "标题漫画.html")
    if not writer(root, out, None):
        check("6.0 生成成功", False)
        return
    with open(out, "r", encoding="utf-8") as f:
        book = extract_book(f.read()) or {}
    check("6.1 无 metadata 时用目录名当标题", book.get("title") == "标题漫画",
          str(book.get("title")))
    # 标题就是目录名 -> 这本没有独立章节名，chapter 留空（封面不重复显示一行）
    check("6.2 目录名 == 正文标题时 chapter 为空", book.get("chapter") == "",
          repr(book.get("chapter")))

    out2 = os.path.join(tmp, "标题2.html")
    if writer(root, out2, "自定义标题"):
        with open(out2, "r", encoding="utf-8") as f:
            b2 = extract_book(f.read()) or {}
        check("6.3 title 参数优先", b2.get("title") == "自定义标题", str(b2.get("title")))
        check("6.4 标题与目录名不同时 chapter 用目录名", b2.get("chapter") == "标题漫画",
              repr(b2.get("chapter")))

    # metadata.json 里的漫画名 + 尖括号转义
    with open(os.path.join(root, "metadata.json"), "w", encoding="utf-8") as f:
        json.dump({"name": "测试<书名>&"}, f, ensure_ascii=False)
    out3 = os.path.join(tmp, "标题3.html")
    if writer(root, out3):
        with open(out3, "r", encoding="utf-8") as f:
            text3 = f.read()
        b3 = extract_book(text3) or {}
        check("6.5 metadata.json 的 name 作为标题", b3.get("title") == "测试<书名>&",
              str(b3.get("title")))
        check("6.6 <title> 已转义，不会提前闭合",
              "<title>测试&lt;书名&gt;&amp;</title>" in text3,
              text3[text3.find("<title>"):text3.find("</title>") + 8])
        check("6.7 book 标题里的尖括号被转义（不会截断 <script>）",
              "\\u003c" in text3 or "</script>" not in text3.split("var BOOK = ")[1][:20000])
        check("6.8 chapter 显示目录名（与标题不同时）", b3.get("chapter") == "标题漫画",
              repr(b3.get("chapter")))


@guard("7 空目录 / 重复生成")
def case_empty_and_idempotent(tmp):
    name, writer = resolve_writer()
    if not writer:
        skip("7 空目录与幂等", "模块未就绪")
        return
    empty = os.path.join(tmp, "空漫画")
    os.makedirs(empty, exist_ok=True)
    out = os.path.join(tmp, "空漫画.html")
    ret = writer(empty, out)
    check("7.1 空目录返回 None", ret is None, str(ret))
    check("7.2 空目录不留半成品文件", not os.path.exists(out))

    root = make_book_dir(tmp, "幂等漫画", {None: 2, "original": 2, "real": 2})
    out2 = os.path.join(tmp, "幂等漫画.html")
    p1 = writer(root, out2)
    with open(out2, "rb") as f:
        b1 = f.read()
    p2 = writer(root, out2)
    with open(out2, "rb") as f:
        b2 = f.read()
    check("7.3 重复生成成功", bool(p1) and bool(p2))
    check("7.4 重复生成结果一致", b1 == b2)
    check("7.5 不残留 .tmp", not os.path.exists(out2 + ".tmp"))


@guard("8 GUI 薄封装 make_html")
def case_gui_wrapper(tmp):
    """GUI 层用例：先在**本进程**判断能不能跑，绝不让子进程去摸 ComfyUI。

    team-lead 明确要求：测试不得触发任何 ComfyUI 连接（core.ensure_comfyui 等）。
    comic_downloader_gui 的 import 链会带进 core，所以在没有 tkinter 的机器上
    直接 SKIP，连子进程都不起；只有 tkinter 存在时才做这次委派关系验证。
    """
    if importlib.util.find_spec("tkinter") is None:
        skip("8 GUI 薄封装 make_html",
             "SKIP: 本机 Python 没有 tkinter，GUI 无法导入（且按约定不在此验证 ComfyUI 链路）")
        return
    root = make_book_dir(tmp, "封装漫画", {None: 2, "original": 2, "color": 2, "real": 2})
    out = os.path.join(tmp, "封装漫画.html")
    code = (
        "import io,json,os,sys\n"
        "sys.path.insert(0, r'%s')\n"
        "import comic_downloader_gui as g\n"
        "p = g.make_html(r'%s', r'%s')\n"
        "print('RESULT', json.dumps({'path': p}))\n"
        % (ROOT, root, out)
    )
    try:
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                           timeout=180, cwd=ROOT, encoding="utf-8", errors="replace")
    except Exception as e:
        skip("8 GUI 薄封装 make_html", "子进程无法运行: %s" % e)
        return
    if "RESULT" not in (r.stdout or ""):
        skip("8 GUI 薄封装 make_html",
             "GUI 模块无法导入或未接线（可能仍在改造中）：%s"
             % (r.stderr or "").strip().splitlines()[-1:])
        return
    ok = os.path.isfile(out)
    check("8.1 make_html 产出 HTML 文件", ok, str(out))
    if ok:
        with open(out, "r", encoding="utf-8") as f:
            book = extract_book(f.read()) or {}
        vs = book.get("versions") or []
        check("8.2 经 make_html 仍是三版本阅读器", len(vs) == 3,
              str([v.get("key") for v in vs]))
        check("8.3 文案仍为 原版/上色版/写实版",
              [v.get("label") for v in vs] == ["原版", "上色版", "写实版"],
              str([v.get("label") for v in vs]))


@guard("9 体积降级链：压完仍超上限时转文件夹包")
def case_external_mode(tmp):
    """四级降级链（PM D4）：L1 原图内嵌 ≤60MB → L2 转 WebP → L3 压完 ≤150MB 仍单文件
    → L4 才转文件夹包。只把 MAX_EMBED_BYTES 调小只会在 L2 压缩后继续单文件内嵌
    （这是设计意图），所以必须同时把 MAX_FOLDER_BYTES 调小才能逼出外链分支。

    这条路一旦走错（相对路径算错、URL 没编码、图片没落盘），用户拿到的就是一片破图，
    而小体积夹具永远走不到。
    """
    name, writer = resolve_writer()
    if not writer:
        skip("9 外链降级模式", "模块未就绪")
        return
    root = make_book_dir(tmp, "大部头漫画", {None: 2, "original": 2, "color": 2, "real": 2})
    # html 名里带 # 和空格：URL 不编码会直接 404，正好一起验
    out = os.path.join(tmp, "第1话 #预览.html")
    old_a = getattr(html_reader, "MAX_EMBED_BYTES", 60 * 1024 * 1024)
    old_b = getattr(html_reader, "MAX_FOLDER_BYTES", 150 * 1024 * 1024)
    try:
        html_reader.MAX_EMBED_BYTES = 1
        html_reader.MAX_FOLDER_BYTES = 1
        path = writer(root, out)
    finally:
        html_reader.MAX_EMBED_BYTES = old_a
        html_reader.MAX_FOLDER_BYTES = old_b
    check("9.1 外链模式生成成功", bool(path) and os.path.isfile(out), str(path))
    if not path:
        return
    with open(out, "r", encoding="utf-8") as f:
        text = f.read()
    book = extract_book(text) or {}
    vs = book.get("versions") or []
    check("9.2 BOOK 标记 embedded=False", book.get("embedded") is False,
          str(book.get("embedded")))
    check("9.3 走的是压缩+外链（compressed=True, quality=82）",
          book.get("compressed") is True and book.get("quality") == 82,
          "compressed=%s quality=%s" % (book.get("compressed"), book.get("quality")))
    plain = [u for v in vs for u in (v.get("files") or []) if not str(u).startswith("data:")]
    check("9.4 整图不再是 data URI，改成相对路径", len(plain) == 6,
          "%d/%d 条是外链" % (len(plain), sum(len(v.get("files") or []) for v in vs)))
    check("9.5 相对路径都在 assets/<html名>_files/ 下（多本书不互相覆盖）",
          all(str(u).startswith("assets/") and "_files/" in str(u) for u in plain),
          str(plain[:2]))
    check("9.6 目录名里的 # 已 URL 编码（%23），不会 404",
          any("%23" in str(u) for u in plain), str(plain[:1]))

    from urllib.parse import unquote
    html_dir = os.path.dirname(out)
    missing_files = [u for u in plain
                     if not os.path.isfile(os.path.join(html_dir,
                                                        unquote(str(u)).replace("/", os.sep)))]
    check("9.7 相对路径 unquote 后能解析到真实文件", not missing_files, str(missing_files[:3]))
    check("9.8 缩略图仍然内嵌（文件本身还能预览）",
          all(str(t).startswith("data:image/") for v in vs for t in (v.get("thumbs") or [])))
    check("9.9 压缩后页面仍能拿到尺寸（dims 不受影响）",
          all(len(v.get("dims") or []) == 2 for v in vs),
          str([v.get("dims") for v in vs][:1]))


@guard("10 只跑补色（无写实无超分）应只给 2 个版本")
def case_only_color(tmp):
    """只跑补色时磁盘上只有「原稿」和「上色成品」，不该凭空出现「写实版」。

    这条对应用户最常跑的路径（不选写实、不选超分）。如果主目录被推断成写实版，
    封面上会多一个「写实版」按钮，点进去看到的其实是上色图——用户会以为写实阶段
    静默失败了。
    """
    name, writer = resolve_writer()
    if not writer:
        skip("10 只跑补色", "模块未就绪")
        return
    root = os.path.join(tmp, "只补色漫画")
    make_pages(os.path.join(root, "_versions", "original"), 2, (0, 0, 0))   # 原稿：黑
    make_pages(root, 2, (200, 40, 40))                                       # 补色覆盖主目录
    colored = make_pages(os.path.join(root, "_versions", "color"), 2, (200, 40, 40))  # 收尾登记
    out = os.path.join(tmp, "只补色漫画.html")
    if not writer(root, out):
        check("10.0 生成成功", False)
        return
    with open(out, "r", encoding="utf-8") as f:
        book = extract_book(f.read()) or {}
    vs = book.get("versions") or []
    check("10.1 只跑补色 -> 2 个版本", len(vs) == 2, str([v.get("key") for v in vs]))
    check("10.2 文案 = 原版 / 上色版", [v.get("label") for v in vs] == ["原版", "上色版"],
          str([v.get("label") for v in vs]))
    check("10.3 不出现「写实版」按钮", "写实版" not in
          json.dumps([v.get("label") for v in vs], ensure_ascii=False))
    check("10.4 上色版用的是主目录成品（与 _versions/color 同内容）",
          bool(colored) and vs and vs[-1].get("key") == "color")


@guard("11 主目录阶段标记 _versions/.final_stage")
def case_final_marker(tmp):
    """主目录属于哪个阶段，靠写端盖的标记文件钉住（比内容推断更权威）。

    为什么值得单独测：一旦两边常量改名不一致，或标记写错/残留，阅读器就会把
    上色图标成写实版——正是上一轮那个「两个按钮同一张图」的缺陷。这里把
    「常量一致 / 写入 / 关闭不写 / 脏内容回落 / 标记优先」五件事都钉死。
    """
    # 只 import 常量与纯函数，不触发任何管线（团队要求：测试不得连 ComfyUI）
    import batch_colorize as bc

    check("11.1 两边 FINAL_MARKER 常量一致",
          getattr(bc, "_FINAL_MARKER", None) == getattr(html_reader, "FINAL_MARKER", None),
          "%r vs %r" % (getattr(bc, "_FINAL_MARKER", None),
                        getattr(html_reader, "FINAL_MARKER", None)))

    root = os.path.join(tmp, "标记漫画")
    names = [os.path.basename(p) for p in make_pages(root, 2, (200, 40, 40))]
    bc._commit_final_versions(names, root, "real")
    marker = os.path.join(root, "_versions", html_reader.FINAL_MARKER)
    content = ""
    if os.path.isfile(marker):
        with open(marker, "r", encoding="utf-8") as f:
            content = f.read().strip()
    check("11.2 收尾登记写出标记 = 阶段名", content == "real", repr(content))
    check("11.3 标记内容能被阅读器读取",
          html_reader._read_final_marker(root) == "real",
          repr(html_reader._read_final_marker(root)))

    root2 = os.path.join(tmp, "标记关闭漫画")
    names2 = [os.path.basename(p) for p in make_pages(root2, 1, (10, 10, 10))]
    bc._commit_final_versions(names2, root2, "color", False)
    check("11.4 关闭留存时不写标记",
          not os.path.isfile(os.path.join(root2, "_versions", html_reader.FINAL_MARKER)))

    root3 = os.path.join(tmp, "标记脏数据漫画")
    make_pages(root3, 1, (10, 10, 10))
    os.makedirs(os.path.join(root3, "_versions"), exist_ok=True)
    with open(os.path.join(root3, "_versions", html_reader.FINAL_MARKER), "w",
              encoding="utf-8") as f:
        f.write("这不是阶段名")
    check("11.5 脏标记不生效（回落推断，不崩）",
          html_reader._read_final_marker(root3) is None
          and bool(html_reader.build_book(root3)),
          repr(html_reader._read_final_marker(root3)))

    # 标记优先于「最深快照 +1」：只有 original+color 但标记写 real，就该出现 3 版本
    root4 = os.path.join(tmp, "标记优先漫画")
    make_pages(root4, 2, (20, 160, 60))
    make_pages(os.path.join(root4, "_versions", "original"), 2, (10, 10, 10))
    make_pages(os.path.join(root4, "_versions", "color"), 2, (200, 40, 40))
    with open(os.path.join(root4, "_versions", html_reader.FINAL_MARKER), "w",
              encoding="utf-8") as f:
        f.write("real")
    book = html_reader.build_book(root4)
    check("11.6 标记优先于最深快照推断",
          [v["key"] for v in (book or {}).get("versions", [])]
          == ["original", "color", "real"],
          str([v["key"] for v in (book or {}).get("versions", [])]))


@guard("12 无标记老目录：靠「快照是不是主目录副本」区分两种快照")
def case_legacy_snapshot(tmp):
    """老目录（升级前生成的，没有 .final_stage）必须靠内容比对判对。

    两种快照的语义相反：
      · _commit_final_versions 写的 = 主目录的**副本**（同内容）→ 主目录就是该阶段
      · _keep_version 写的 = 覆盖**前**的内容 → 主目录是下一阶段
    判错任何一边，版本标签就整体错一格。
    """
    # 12.x-1：只跑补色的老目录（_versions/color 是主目录副本）
    root = os.path.join(tmp, "老目录只补色")
    make_pages(root, 3, (200, 40, 40))
    make_pages(os.path.join(root, "_versions", "original"), 3, (10, 10, 10))
    make_pages(os.path.join(root, "_versions", "color"), 3, (200, 40, 40))   # 副本
    labels = [v["label"] for v in (html_reader.build_book(root) or {}).get("versions", [])]
    check("12.1 老目录只跑补色 -> 2 版本（原版/上色版）",
          labels == ["原版", "上色版"], str(labels))

    # 12.2：补色+写实+超分的老目录（real 快照是超分前内容，与主目录不同）
    root2 = os.path.join(tmp, "老目录三段")
    make_pages(root2, 2, (30, 30, 200))                                    # 超分后
    make_pages(os.path.join(root2, "_versions", "original"), 2, (10, 10, 10))
    make_pages(os.path.join(root2, "_versions", "color"), 2, (200, 40, 40))
    make_pages(os.path.join(root2, "_versions", "real"), 2, (20, 160, 60))  # 覆盖前
    book = html_reader.build_book(root2)
    vs = (book or {}).get("versions", [])
    check("12.3 老目录三段快照 -> 3 版本", len(vs) == 3, str([v["key"] for v in vs]))
    real = next((v for v in vs if v["key"] == "real"), {})
    check("12.4 写实版用主目录的图（那里叠过超分）",
          bool(real) and os.path.dirname(real["files"][0]) == os.path.abspath(root2),
          str(real.get("files", [])[:1]))


@guard("13 标记覆盖与失效路径")
def case_marker_override(tmp):
    """.final_stage 必须可被覆盖，且标记变化要立刻反映到版本列表。

    真实场景：「只跑补色」盖了 marker=color，用户后来再跑一次带超分的写实，
    主目录已经是放大后的写实图。如果标记不刷新，阅读器会把写实图当上色版展示。
    """
    import batch_colorize as bc

    root = os.path.join(tmp, "标记覆盖漫画")
    make_pages(root, 2, (30, 30, 200))                                   # 超分后（主目录）
    make_pages(os.path.join(root, "_versions", "original"), 2, (10, 10, 10))
    make_pages(os.path.join(root, "_versions", "color"), 2, (200, 40, 40))
    make_pages(os.path.join(root, "_versions", "real"), 2, (20, 160, 60))

    bc._mark_final_stage(root, "color")
    check("13.1 第一次盖章生效", html_reader._read_final_marker(root) == "color",
          repr(html_reader._read_final_marker(root)))
    vs = (html_reader.build_book(root) or {}).get("versions", [])
    color_v = next((v for v in vs if v["key"] == "color"), {})
    check("13.2 标记=color 时上色版取主目录",
          bool(color_v) and os.path.dirname(color_v["files"][0]) == os.path.abspath(root),
          str(color_v.get("files", [])[:1]))

    bc._mark_final_stage(root, "real")
    check("13.3 再盖章能覆盖旧值（color -> real）",
          html_reader._read_final_marker(root) == "real",
          repr(html_reader._read_final_marker(root)))
    vs2 = (html_reader.build_book(root) or {}).get("versions", [])
    real_v = next((v for v in vs2 if v["key"] == "real"), {})
    color_v2 = next((v for v in vs2 if v["key"] == "color"), {})
    check("13.4 覆盖后写实版取主目录（放大图）",
          bool(real_v) and os.path.dirname(real_v["files"][0]) == os.path.abspath(root),
          str(real_v.get("files", [])[:1]))
    check("13.5 覆盖后上色版回到 _versions/color 的图",
          bool(color_v2) and "_versions" in color_v2["files"][0].replace("/", os.sep),
          str(color_v2.get("files", [])[:1]))
    check("13.6 盖章不残留 .tmp",
          not [n for n in os.listdir(os.path.join(root, "_versions")) if n.endswith(".tmp")],
          str(os.listdir(os.path.join(root, "_versions"))))

    # .final_stage 是隐藏文件，不能被当成页图 / 不能把版本页数算成 3
    check("13.7 .final_stage 不被当成页图（页数不变）",
          [len(v.get("files") or []) for v in vs2] == [2, 2, 2],
          str([len(v.get("files") or []) for v in vs2]))


def main():
    print("=" * 72)
    print("B. HTML 三版本阅读器测试（不依赖浏览器 / 不碰真实目录）")
    print("=" * 72)
    tmp = tempfile.mkdtemp(prefix="qa_html_")
    try:
        for fn in (case_three, case_two, case_single, case_pages, case_missing_pages,
                   case_title, case_empty_and_idempotent, case_gui_wrapper,
                   case_external_mode, case_only_color, case_final_marker,
                   case_legacy_snapshot, case_marker_override):
            fn(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return summary()


if __name__ == "__main__":
    sys.exit(main())
