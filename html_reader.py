# -*- coding: utf-8 -*-
"""三版本漫画 HTML 阅读器（纵向连续滚动 / 单文件内嵌 / 零外网依赖）。

为什么单独成模块：make_html 从「把一列图竖着塞进 HTML」升级成「封面 + 版本切换 +
纵向长条流 + 缩略图条 + 键盘操作 + 体积降级」之后，逻辑量已经不适合继续塞在
6000 行的 GUI 里——留在那里既没法单测，也没法在没装 Tk 的环境里跑。这里不 import
tkinter、不 import requests，可以脱离界面直接用：

    python -c "import html_reader; print(html_reader.write_reader(r'E:\\output\\某漫画', r'E:\\output\\某漫画.html'))"

版本模型（目录约定，由 batch_colorize.py --keep-versions 落盘）：

    <漫画目录>/0001.jpg                       ← 最终版本（补色/写实/超分就地覆盖的结果）
    <漫画目录>/_versions/original/0001.jpg    ← 覆盖前的原稿
    <漫画目录>/_versions/color/0001.jpg       ← 覆盖前的上色版
    <漫画目录>/_versions/real/0001.jpg        ← 覆盖前的写实版（超分会被放到主目录）

关键一点：**快照存的是「该阶段覆盖之前」的内容**，所以主目录里的图比最深的那份
快照深一格。把最深快照当成主目录的阶段会整体错位一格（只补色时主目录是彩色却
被标成「原版」，补色+写实时主目录是写实却被标成「上色版」），真正的原稿和上色版
就成了磁盘上有、HTML 里永远点不到的死图。见 _main_stage()。

历史目录（这次改动之前下载的）没有 _versions/：只输出它能提供的那一份，
不报错、不猜测、不假装有三版本。
"""

import base64
import json
import os
import shutil

# 与 comic_downloader_gui 保持同一套约定，但不 import 它（否则 GUI↔模块循环依赖）
VERSIONS_DIR = "_versions"
STAGES = ("original", "color", "real")
IMG_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp")

# 体积降级链（按 team-lead/PM 定的四级）：
#   L1  base64 内嵌原图      ≤ 60MB
#   L2  转 WebP q82 再估算   （分辨率不变，只换编码）
#   L3  压完仍 ≤ 150MB       → 仍是单文件，封面标「已压缩」
#   L4  压完仍 > 150MB       → 转文件夹包（index.html + assets/）
# 注意：压缩只影响**交付文件**，磁盘上的阶段产物保持原样（CBZ/PDF 还要用）。
MAX_EMBED_BYTES = 60 * 1024 * 1024
MAX_FOLDER_BYTES = 150 * 1024 * 1024
WEBP_QUALITY = 82
# 单页超过这个体积就先降采样再进 L2：一张 20MB 的页往往是一亿像素的扫描件，
# 直接转 WebP 也要几十秒，而阅读器根本用不到那个分辨率。
PAGE_MAX_BYTES = 20 * 1024 * 1024
PAGE_MAX_EDGE = 2400
# 缩略图宽度：底部条高 82px，168 给高 DPI 留一倍余量，再大只是白占体积
THUMB_MAX_W = 168

_MIME = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".bmp": "image/bmp",
}

# UI 文案永久固定：原版 → 上色版 → 写实版（顺序也不许变，见 STAGES）
_LABEL = {"original": "原版", "color": "上色版", "real": "写实版"}

# 版本「可用」线：页数覆盖率 ≥80% 就算能看（闭区间：正好 80% 也算）。
# 注意它和 note/missing 不互斥——缺 1 页仍是缺 1 页，只是"能看"。
COMPLETE_RATIO = 0.80
# 「与上一阶段几乎相同」的提示阈值（灰度 SSIM）。**只用来决定一行灰字**，
# 绝不据此隐藏/删除版本：误判删版本 = 用户永久丢图，漏判只是多一个按钮。
SIMILAR_SSIM = 0.985
SIMILAR_HINT = "与上一阶段几乎相同，可能未真正处理"
SIMILAR_SAMPLE_SIZE = 64      # SSIM 前先缩到这么小，纯色/条纹的相对关系不变

# 最终阶段标记（写端在 batch_colorize._mark_final_stage）：内容就是 stage 名。
# 有了它就不必猜「主目录属于哪一段」，也不会被收尾登记的快照骗过。
FINAL_MARKER = ".final_stage"
# 「源图本来就是彩色」标记（写端在 batch_colorize._write_source_colored）。
# 这些页没有黑白原稿可留 —— 「原版」就是那张彩色原图本身，不是"版本缺失"。
SOURCE_COLORED = ".source_colored.json"


# ================================================================ 目录扫描
def list_images(directory):
    """按页序返回目录内的图片文件名（cover 优先，数字页按数值，其余按名）。

    排序口径必须和 comic_downloader_gui._sorted_images 一致：CBZ/PDF/HTML 三种
    打包结果是同一本书，页序不一样等于三份内容不同的书。
    """
    try:
        names = [n for n in os.listdir(directory) if n.lower().endswith(IMG_EXTS)]
    except OSError:
        return []

    def _key(name):
        base = name.rsplit(".", 1)[0]
        if base.lower() == "cover":
            return (0, "")
        if base.isdigit():
            return (1, int(base))
        return (2, base.lower())

    return sorted(names, key=_key)


def _read_metadata(root):
    """读目录里的 metadata.json（下载时写的漫画名/译名）。

    读失败一律返回空 dict：元数据只是封面上的标题，不该让整本 HTML 生成失败。
    utf-8-sig 兼容旧版带 BOM 的文件。
    """
    for name in ("metadata.json", "漫画信息.json"):
        path = os.path.join(root, name)
        if not os.path.isfile(path):
            continue
        try:
            with open(path, "r", encoding="utf-8-sig") as f:
                data = json.load(f)
            if isinstance(data, dict):
                return data
        except Exception:
            continue
    return {}


def _read_final_marker(root):
    """读 _versions/.final_stage，返回阶段名或 None（老目录没有这个文件）。"""
    try:
        with open(os.path.join(root, VERSIONS_DIR, FINAL_MARKER),
                  "r", encoding="utf-8") as f:
            mark = f.read().strip()
    except Exception:
        return None
    return mark if mark in STAGES else None


def _read_source_colored(root):
    """读 _versions/.source_colored.json -> set(页名)；没有/坏掉返回空集。"""
    try:
        with open(os.path.join(root, VERSIONS_DIR, SOURCE_COLORED),
                  "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return set()
    pages = data.get("pages") if isinstance(data, dict) else None
    if not isinstance(pages, list):
        return set()
    return {str(x) for x in pages if x}


def _looks_like_copy(root, stage, main_imgs, stage_imgs):
    """_versions/<stage> 是不是主目录的副本（抽查首页/中间/末页三张即可）。

    为什么需要这一步：`_commit_final_versions` 收尾登记时是把主目录 copy 进
    `_versions/<stage>/`，那份快照与主目录**内容一致**；而 `_keep_version` 存的是
    覆盖前的内容，必然与主目录不同。不区分这两种快照，单靠「最深快照 +1」会把
    「只跑补色」判成还多一段写实（封面上两个按钮点开是同一张图）。
    抽三张而不是全量：一本 200 页的书全读一遍要几百 MB IO，而这只是生成 HTML
    时的一次推断；真有偏差也只是版本标签错，不会丢图。
    """
    names = stage_imgs.get(stage) or []
    if not names or not main_imgs:
        return False
    sample = {main_imgs[0], main_imgs[len(main_imgs) // 2], main_imgs[-1]}
    checked = 0
    for name in sample:
        if name not in names:
            return False
        try:
            a = os.path.join(root, name)
            b = os.path.join(root, VERSIONS_DIR, stage, name)
            if os.path.getsize(a) != os.path.getsize(b):
                return False
            with open(a, "rb") as fa, open(b, "rb") as fb:
                if fa.read() != fb.read():
                    return False
            checked += 1
        except OSError:
            return False
    return checked > 0


def _main_stage(stage_imgs, root=None, main_imgs=()):
    """返回「主目录里那批图属于哪个阶段」。

    判定顺序（越靠前越权威）：
      1. 写端盖的 _versions/.final_stage —— batch_colorize 跑完就写，最准；
      2. 最深快照与主目录内容一致 → 它是收尾登记的那份副本，主目录就是该阶段；
      3. 否则「最深快照 + 1」——快照存的是覆盖前的内容（= 下一阶段的输入）；
         没有快照 = 历史目录 = 主目录就是原稿；三段快照都在 = 主目录是超分后的
         写实版（超分不单独占版本位）。
    """
    if root:
        mark = _read_final_marker(root)
        if mark:
            return mark
    deepest = None
    for idx, stage in enumerate(STAGES):
        if stage_imgs.get(stage):
            deepest = idx
    if deepest is None:
        return "original"
    if root and _looks_like_copy(root, STAGES[deepest], main_imgs, stage_imgs):
        return STAGES[deepest]
    return STAGES[min(deepest + 1, len(STAGES) - 1)]


# ================================================================ 相似度（仅提示）
def _gray_small(path, size=SIMILAR_SAMPLE_SIZE):
    """读图 -> 缩到 size×size 的灰度字节串；读不出返回 None。

    先缩小再算 SSIM：一本 200 页的书逐页全分辨率算结构相似度要好几分钟，
    而这里只决定要不要加一行"可能没真正处理"的灰字。缩小不改变两幅图的
    相对关系（同图缩完几乎全等，反相缩完仍反相）。
    """
    try:
        from PIL import Image
        with Image.open(path) as im:
            g = im.convert("L")
            if g.size != (size, size):
                g = g.resize((size, size))
            return g.tobytes()
    except Exception:
        return None


def ssim_gray(a, b):
    """两幅同尺寸灰度图（bytes）的整幅 SSIM，返回 [-1, 1]。

    为什么用整幅单窗口而不是逐窗平均：调用点只做"要不要提示"的判断，整幅版
    对「同图/反相/换色」的分离度和逐窗版同向（实测同图≈1.0、反相为负），
    却不需要引入 numpy/卷积实现。均匀色块本身算不出高 SSIM（方差为 0 时全靠
    亮度项），这是 SSIM 的定义决定的，不是实现问题——所以自测要用条纹图。
    """
    n = float(len(a)) or 1.0
    if len(a) != len(b):
        return 0.0
    sa = float(sum(a))
    sb = float(sum(b))
    ma, mb = sa / n, sb / n
    va = vb = cov = 0.0
    for x, y in zip(a, b):
        dx = x - ma
        dy = y - mb
        va += dx * dx
        vb += dy * dy
        cov += dx * dy
    va /= n
    vb /= n
    cov /= n
    c1 = (0.01 * 255) ** 2
    c2 = (0.03 * 255) ** 2
    den = (ma * ma + mb * mb + c1) * (va + vb + c2)
    if den <= 0:
        return 1.0
    return ((2 * ma * mb + c1) * (2 * cov + c2)) / den


def _sample_files(files):
    """抽首/中/末三页（去重）。采样而不是全量：见 ssim_gray 注释。"""
    if not files:
        return []
    picks = {0, len(files) // 2, len(files) - 1}
    return [files[i] for i in sorted(picks) if 0 <= i < len(files)]


def _similarity_advisory(versions):
    """给「与上一阶段几乎相同」的版本挂一条灰字提示。

    **只加提示，不隐藏、不禁用、不删版本**：误判删版本等于用户永久丢图，
    漏判只是多一个按钮，代价不对称（team-lead 定稿）。
    上一阶段缺这一页时跳过比较——拿不存在的图去比会算出无意义的 0 分，
    反而给正常页挂上错误提示。
    """
    # 阈值要按**整章页数**定，不能按"这个版本有几页"：上色只成功 1 页时，
    # 采样自然只剩 1 页，拿它跟原稿第 1 页比完就下结论等于用 1 页代表性整版。
    max_n = max((len(v["files"]) for v in versions), default=0)
    need = 1 if max_n <= 1 else 2
    prev = None
    for v in versions:
        if prev is not None:
            prev_by_name = {os.path.basename(p): p for p in prev["files"]}
            scores = []
            for path in _sample_files(v["files"]):
                other = prev_by_name.get(os.path.basename(path))
                if not other:
                    continue
                ga = _gray_small(other)
                gb = _gray_small(path)
                if not ga or not gb or len(ga) != len(gb):
                    continue
                scores.append(ssim_gray(ga, gb))
            if scores:
                scores.sort()
                # 能比的页太少就不下结论：3 页的书只比到 1 页时，单页相同
                # 不足以给整版挂"没真正处理"（上一阶段缺页、本版残缺都会这样）
                median = scores[len(scores) // 2]
                if len(scores) >= need and median >= SIMILAR_SSIM:
                    v["advisory"] = SIMILAR_HINT
                    v["similar"] = round(median, 4)
        prev = v
    return versions


def build_book(out_dir, title=None):
    """扫描漫画目录，返回 {title, chapter, versions:[{key,label,files}]}。

    files 是绝对路径（渲染阶段才决定内嵌还是外链）。没有可用页时返回 None。
    """
    root = os.path.abspath(str(out_dir))
    main_imgs = list_images(root)
    vroot = os.path.join(root, VERSIONS_DIR)
    stage_imgs = {s: list_images(os.path.join(vroot, s)) for s in STAGES}

    main_stage = _main_stage(stage_imgs, root, main_imgs)
    if root and not _read_final_marker(root) and any(stage_imgs.values()):
        # 有 _versions 但没标记：说明是这次改动之前生成的目录，正在走「副本比对 /
        # +1」推断。留一行日志，方便以后排查「某个老目录的版本标签看着不对」——
        # 重新补一次色就会写上新标记，这条路只是过渡期的兜底。
        print(f"[HTML] {os.path.basename(root)}：无 _versions/.final_stage，"
              f"按快照推断主目录阶段 = {main_stage}")
    versions = []
    for stage in STAGES:
        have_stage = bool(stage_imgs[stage])
        # 主目录那一份优先：那里可能还叠了超分，比 _versions 里的更新
        use_main = (stage == main_stage and bool(main_imgs))
        if not have_stage and not use_main:
            continue
        if use_main:
            files = [os.path.join(root, n) for n in main_imgs]
        else:
            files = [os.path.join(vroot, stage, n) for n in stage_imgs[stage]]
        if files:
            versions.append({"key": stage, "files": files})

    if not versions:
        # 老目录 / 还没跑过补色的目录：没有 _versions，就当单版本处理
        if not main_imgs:
            return None
        versions = [{"key": "original",
                     "files": [os.path.join(root, n) for n in main_imgs]}]

    for v in versions:
        v["label"] = _LABEL.get(v["key"], str(v["key"]))

    # 版本缺页必须明说：一版少几页时页码会从「3 / 38」跳到「3 / 36」，用户切过去
    # 只会以为图丢了或翻页坏了——这正是补色中途失败最常见的残留形态。
    # 注意只按「同一版本页数比整章少」判，不按「缺少某个阶段」判：彩色原稿本来
    # 就没有上色版，那是预期结果，不是缺失（PM 验收 A14）。
    max_pages = max(len(v["files"]) for v in versions)
    for v in versions:
        n = len(v["files"])
        # complete 与 note/missing **互斥关系不成立**：缺 1 页就是缺 1 页，
        # 覆盖率够只是让它"能看"，提示还得留着（QA R7.4 专门钉这条）。
        # 80% 是闭区间：正好 80% 也算完整。
        v["complete"] = bool(max_pages and n >= max_pages * COMPLETE_RATIO)
        if n < max_pages:
            v["missing"] = max_pages - n
            v["note"] = "本版缺 %d 页（%d/%d）" % (v["missing"], n, max_pages)

    # 「与上一阶段几乎相同」的灰字提示（V3）。只提示不删版本，且不影响 complete。
    if len(versions) > 1:
        _similarity_advisory(versions)

    # 彩色原稿：这些页的「原版」就是彩色原图本身，没有黑白线稿可看。
    # 单独暴露出来，既不虚报"版本缺失"，也能在排查时解释清楚。
    source_colored = _read_source_colored(root)
    if source_colored:
        print(f"[HTML] {os.path.basename(root)}：{len(source_colored)} 页源图本身是彩色"
              f"（无黑白原稿，见 {VERSIONS_DIR}/{SOURCE_COLORED}）")

    meta = _read_metadata(root)
    base = os.path.basename(root.rstrip("/\\")) or "漫画"
    name = str(meta.get("name") or meta.get("zh_name") or "").strip()
    book_title = str(title or "").strip() or name or base
    # 标题和目录名相同说明这个目录就是「一本」，没有单独的章节名可显示
    chapter = base if book_title != base else ""
    return {"title": book_title, "chapter": chapter, "versions": versions,
            "source_colored": sorted(source_colored)}


# ================================================================ 图片编码
def _read_bytes(path):
    try:
        with open(path, "rb") as f:
            return f.read()
    except Exception as e:
        print(f"[HTML] 读取图片失败，跳过该页 {os.path.basename(path)}: {e}")
        return None


def _img_size(raw, fallback=(2, 3)):
    """只读文件头拿尺寸——给 aspect-ratio 用，避免图片加载前后页面高度乱跳。"""
    try:
        from io import BytesIO
        from PIL import Image
        with Image.open(BytesIO(raw)) as im:
            return (int(im.size[0]) or fallback[0], int(im.size[1]) or fallback[1])
    except Exception:
        return fallback


def _thumb_uri(raw):
    """把整页缩成一格缩略图的 data URI。

    为什么不直接用整图的 base64 当缩略图：底部条一次挂 200 个 <img>，整图 data URI
    会让浏览器解码 200 张 1.4MP 的位图（几百 MB 常驻），手机上直接白屏。缩略图
    单独压成 168px JPEG，一本 200 页大约只多 1.2MB。
    失败时返回空串，前端回退到整图 URI。
    """
    try:
        from io import BytesIO
        from PIL import Image
        with Image.open(BytesIO(raw)) as im:
            # draft 让 JPEG 直接按 1/2、1/4、1/8 解码，比全解码再缩快一个量级
            try:
                im.draft("RGB", (THUMB_MAX_W * 2, THUMB_MAX_W * 4))
            except Exception:
                pass
            im.thumbnail((THUMB_MAX_W, THUMB_MAX_W * 4))
            if im.mode not in ("RGB", "L"):
                im = im.convert("RGB")
            buf = BytesIO()
            im.save(buf, "JPEG", quality=68, optimize=True)
        return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
    except Exception:
        return ""


def _shrink(raw, quality=WEBP_QUALITY, max_edge=None):
    """重编码成 WebP（可选先降采样），返回 bytes；PIL 不支持 WebP 时退回 JPEG。

    为什么不改磁盘上的原图：这三份阶段产物还要给 CBZ/PDF 用，改了就双重损失
    （分辨率掉了、原格式也没了）。压缩只作用于**交付出去的那份 HTML**。
    """
    try:
        from io import BytesIO
        from PIL import Image
        with Image.open(BytesIO(raw)) as src:
            im = src.convert("RGB") if src.mode not in ("RGB", "L") else src.copy()
        if max_edge and max(im.size) > max_edge:
            im.thumbnail((max_edge, max_edge), Image.LANCZOS)
        buf = BytesIO()
        try:
            im.save(buf, "WEBP", quality=int(quality), method=4)
        except Exception:
            buf = BytesIO()
            im.save(buf, "JPEG", quality=88, subsampling=0)
        return buf.getvalue()
    except Exception as e:
        print(f"[HTML] 压缩失败，改用原图: {e}")
        return None


def _deliver(path, compress, mime_hint=None):
    """产出一页的交付数据：{bytes, mime, w, h, thumb}；读不出返回 None。

    单页超 20MB 先降采样（在 L2 之前，按 PM D4），再按 need_webp 决定编码。
    """
    raw = _read_bytes(path)
    if raw is None:
        return None
    w, h = _img_size(raw)
    thumb = _thumb_uri(raw)
    data, mime = raw, (mime_hint or _MIME.get(os.path.splitext(path)[1].lower(),
                                              "image/jpeg"))
    too_big = len(raw) > PAGE_MAX_BYTES
    if compress or too_big:
        shrunk = _shrink(raw, WEBP_QUALITY, PAGE_MAX_EDGE if too_big else None)
        if shrunk is not None:
            data, mime = shrunk, "image/webp"
    return {"data": data, "mime": mime, "w": w, "h": h, "thumb": thumb}


def _rel_url(path, base_dir):
    """绝对路径 -> 相对 URL（含 URL 编码）。

    必须 quote：漫画目录名里的 `#` 会被浏览器当片段标识符（`某漫画 #1_files/x.png`
    直接 404）、`%` 变成非法转义、`?` 被当查询串截断。只在文件夹包模式下会用到，
    而恰好是那些名字最脏的大部头书才会走到这里。
    跨盘符时 os.path.relpath 无解，退化成绝对路径（此时只能本机打开）。
    """
    from urllib.parse import quote
    try:
        rel = os.path.relpath(os.path.abspath(path), os.path.abspath(base_dir))
    except ValueError:
        rel = os.path.abspath(path)
    return quote(rel.replace(os.sep, "/"), safe="/:")


def _write_file(path, data):
    """原子写：先写同目录临时文件再 replace，进程中途被杀不会留下半张图。

    文件夹包模式下 assets 里是外链图片，半截 PNG 会让阅读器一直显示破图，
    而且下次生成前用户看到的就是坏的那一版。
    """
    try:
        parent = os.path.dirname(path)
        if parent and not os.path.isdir(parent):
            os.makedirs(parent, exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
        return True
    except Exception as e:
        print(f"[HTML] 外链图片写入失败 {path}: {e}")
        return False


# ================================================================ HTML 渲染
_TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>__TITLE__</title>
<style>
*{box-sizing:border-box}
[hidden]{display:none!important}
html,body{margin:0;height:100%}
body{background:#14161b;color:#e8ebf2;overflow:hidden;
     font:15px/1.5 "Microsoft YaHei UI","PingFang SC","Hiragino Sans GB",system-ui,sans-serif;
     -webkit-text-size-adjust:100%}
/* ---------- 封面 ---------- */
#cover{position:fixed;inset:0;display:flex;flex-direction:column;align-items:center;
       justify-content:center;padding:28px 20px;text-align:center;overflow:auto;
       background:radial-gradient(circle at 50% 0%,#252a3b 0%,#14161b 72%)}
#cv-title{margin:0 0 8px;font-size:26px;font-weight:700;letter-spacing:.5px}
#cv-chapter{margin:0 0 6px;font-size:15px;color:#9aa3b8;word-break:break-all}
#cv-meta{margin:0 0 6px;font-size:13px;color:#6f778c}
#cv-note{margin:0 0 20px;font-size:12px;color:#f5c451}
#cv-versions{display:flex;flex-wrap:wrap;gap:12px;justify-content:center;max-width:560px}
.hint{flex-basis:100%;margin:0 0 6px;font-size:12px;color:#6f778c}
.vbtn{min-width:120px;padding:11px 22px;border:1px solid #333a4d;border-radius:10px;
      background:#1d2230;color:#e8ebf2;font-size:15px;font-family:inherit;
      cursor:pointer;transition:background .15s,border-color .15s,transform .1s}
.vbtn:hover{background:#2a3145;border-color:#6f5cf5}
.vbtn:active{transform:scale(.97)}
.vbtn.primary{background:#6f5cf5;border-color:#6f5cf5;font-weight:600}
.vbtn.primary:hover{background:#8f7dff}
.vsub{display:block;margin-top:2px;font-size:11px;font-weight:400;opacity:.75}
.vsub-note{opacity:.6;font-weight:400;max-width:200px}
.cvwarn{margin:18px 0 0;font-size:12px;color:#f5c451;max-width:560px;line-height:1.6;
        white-space:pre-line}
/* 封面背景：首版第一页做模糊底图，前景压一层渐变保证文字可读 */
#cv-bg{position:fixed;inset:0;background-position:center;background-size:cover;
       background-repeat:no-repeat;filter:blur(24px) brightness(.46) saturate(1.05);
       transform:scale(1.08);z-index:0;pointer-events:none}
#cover::after{content:"";position:fixed;inset:0;pointer-events:none;z-index:0;
       background:linear-gradient(180deg,rgba(20,22,27,.18) 0%,#14161b 86%)}
#cover > *{position:relative;z-index:1}
.vbtn{display:flex;align-items:center;gap:10px;text-align:left;padding:8px 14px}
.vthumb{width:42px;height:60px;object-fit:cover;border-radius:5px;
        background:#0d0f14;flex:0 0 auto}
.vtext{display:flex;flex-direction:column;gap:2px}
#cv-continue{margin:0 0 16px;padding:11px 26px;border:0;border-radius:999px;
      background:#6f5cf5;color:#fff;font-size:15px;font-weight:600;font-family:inherit;
      cursor:pointer;box-shadow:0 6px 20px rgba(111,92,245,.35)}
#cv-continue:hover{background:#8f7dff}
#cv-keys{margin:18px 0 0;font-size:12px;color:#6f778c;letter-spacing:.3px}
#pager{margin-left:auto;display:flex;align-items:center;gap:6px}
.pbtn{padding:2px 9px;border:1px solid #333a4d;border-radius:7px;background:#20252f;
      color:#9aa3b8;font-size:16px;line-height:1.4;font-family:inherit;cursor:pointer}
.pbtn:hover{color:#e8ebf2;border-color:#4a5470}
#fit-btn{padding:4px 10px;border:1px solid #333a4d;border-radius:7px;background:#20252f;
         color:#9aa3b8;font-size:12px;font-family:inherit;cursor:pointer;margin-left:6px}
#fit-btn:hover{color:#e8ebf2;border-color:#4a5470}
/* 百分比高度在 flex 滚动容器里会退化成 auto，用视口高度减掉上下栏更可靠 */
#flow.fit-h .page{height:calc(100vh - 178px)!important;display:flex!important;align-items:center;justify-content:center}
#flow.fit-h .page img{width:100%!important;height:100%!important;object-fit:contain!important}
/* ---------- 阅读页（纵向连续流） ---------- */
#reader{position:fixed;inset:0;display:flex;flex-direction:column}
/* 版本条固定在顶部：它是外层 flex 的第一行，下面的 #flow 才有自己的滚动条，
   所以滚动时长条怎么滚都不会把它带走（不依赖 position:sticky 的兼容性） */
#bar{flex:0 0 auto;display:flex;align-items:center;gap:10px;padding:8px 12px;
     background:#1b1e26;border-bottom:1px solid #262b38;z-index:5}
#hd-title{flex:0 1 auto;max-width:34%;font-size:13px;color:#9aa3b8;
          overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
#tabs{display:flex;gap:6px;flex-wrap:wrap}
.tab{padding:5px 13px;border:1px solid #333a4d;border-radius:999px;background:#20252f;
     color:#9aa3b8;font-size:13px;font-family:inherit;cursor:pointer;
     transition:background .15s,color .15s,border-color .15s}
.tab:hover{color:#e8ebf2;border-color:#4a5470}
.tab.on{background:#6f5cf5;border-color:#6f5cf5;color:#fff;font-weight:600}
#cover-btn{padding:5px 12px;border:1px solid #333a4d;border-radius:8px;background:#20252f;
           color:#9aa3b8;font-size:13px;font-family:inherit;cursor:pointer}
#cover-btn:hover{color:#e8ebf2;border-color:#4a5470}
#indicator{margin-left:auto;font-size:13px;color:#9aa3b8;
           font-variant-numeric:tabular-nums;white-space:nowrap}
/* 细进度条：纵向流看不到「还剩多少」，靠它给一个整体位置感 */
#prog{flex:0 0 auto;height:3px;background:#262b38}
#prog i{display:block;height:100%;width:0;background:#6f5cf5;
        transition:width .1s linear}
#warn{flex:0 0 auto;padding:6px 12px;background:#3a2b12;color:#f5c451;
      font-size:12px;border-bottom:1px solid #4a3a1a}
/* position:relative 必须加：否则 .page 的 offsetTop 是相对 #reader（fixed）算的，
   比 #flow 内的真实偏移多出顶栏那一截，页码会少算一页、切版本时每次多漂 60px */
#flow{position:relative;flex:1 1 auto;overflow-y:auto;overflow-x:hidden;background:#14161b;
      -webkit-overflow-scrolling:touch;overscroll-behavior:contain}
#flow .page{display:block;width:100%;max-width:920px;margin:0 auto;background:#0d0f14}
#flow .page img{display:block;width:100%;height:auto}
#thumbs{flex:0 0 auto;height:96px;padding:6px;overflow-x:auto;overflow-y:hidden;
        white-space:nowrap;background:#1b1e26;border-top:1px solid #262b38;
        -webkit-overflow-scrolling:touch;scrollbar-width:thin;
        scrollbar-color:#333a4d #14161b}
/* 默认滚动条在 Windows 上高 17px，会压掉一格缩略图，这里压到 8px */
#thumbs::-webkit-scrollbar{height:8px}
#thumbs::-webkit-scrollbar-track{background:#14161b}
#thumbs::-webkit-scrollbar-thumb{background:#333a4d;border-radius:4px}
#thumbs img{height:82px;width:auto;margin-right:6px;vertical-align:top;opacity:.5;
            border:2px solid transparent;border-radius:4px;cursor:pointer;
            transition:opacity .15s,border-color .15s;background:#0d0f14}
#thumbs img:hover{opacity:.85}
#thumbs img.on{opacity:1;border-color:#6f5cf5}
@media (max-width:640px){
  #cv-title{font-size:21px}
  #hd-title{display:none}
  #flow .page{max-width:100%}
  #thumbs{height:84px}
  #thumbs img{height:70px}
}
</style>
</head>
<body>
<div id="cover">
  <div id="cv-bg" hidden></div>
  <h1 id="cv-title"></h1>
  <p id="cv-chapter"></p>
  <p id="cv-meta"></p>
  <p id="cv-note" hidden></p>
  <button id="cv-continue" type="button" hidden></button>
  <div id="cv-versions"></div>
  <p id="cv-keys">← → 翻页 · 空格 下滚 · F 适宽/适高 · Esc 回封面</p>
</div>
<div id="reader" hidden>
  <header id="bar">
    <span id="hd-title"></span>
    <div id="tabs"></div>
    <button id="cover-btn" type="button" title="回到封面（Esc）">封面</button>
    <div id="pager">
      <button id="prev" class="pbtn" type="button" title="上一页（←）">‹</button>
      <div id="indicator">0 / 0</div>
      <button id="next" class="pbtn" type="button" title="下一页（→）">›</button>
      <button id="fit-btn" type="button" title="切换适宽/适高（F）">适宽</button>
    </div>
  </header>
  <div id="prog"><i></i></div>
  <div id="warn" hidden></div>
  <div id="flow" tabindex="0"></div>
  <footer id="thumbs"></footer>
</div>
<script>
var BOOK = __BOOK__;
(function () {
  "use strict";
  var V = (BOOK && BOOK.versions) || [];
  /* anchor：当前阅读位置 = 第 i 页 + 页内相对偏移 r（0~1）。
     切版本、回封面再进来、点缩略图都靠它对齐，不用「滚到顶部」这种粗暴做法。 */
  var state = { v: 0, anchor: { i: 0, r: 0 }, ticking: false };
  var saveTimer = null;
  /* 上次阅读位置：键里带「标题+章+最大页数」，不同书互不干扰。
     存的是「最后一次阅读的版本 + 页码 + 页内偏移」——重新打开时回到离开的地方；
     点封面上的其他版本则从第 1 页开始。不存像素高度，换字号/窗口宽度也能落回同一页。 */
  var POS_KEY = "ct.reader:" + (BOOK.title || "") + "|" + (BOOK.chapter || "") + "|" +
    (function () {
      var m = 0;
      for (var i = 0; i < V.length; i++) { m = Math.max(m, (V[i].files || []).length); }
      return m;
    })();
  function loadPos() {
    try {
      var s = JSON.parse(window.localStorage.getItem(POS_KEY));
      return (s && typeof s.i === "number") ? s : null;
    } catch (e) { return null; }
  }
  function savePos() {
    try {
      window.localStorage.setItem(POS_KEY, JSON.stringify({
        v: state.v, i: state.anchor.i, r: state.anchor.r, t: Date.now()
      }));
    } catch (e) { /* 隐私模式禁用 localStorage：静默降级为「不记忆」 */ }
  }
  var savedPos = loadPos();
  if (savedPos && savedPos.v >= 0 && savedPos.v < V.length) {
    state.v = savedPos.v;
    state.anchor = { i: savedPos.i || 0, r: savedPos.r || 0 };
  }
  var el = {
    cover: document.getElementById("cover"),
    reader: document.getElementById("reader"),
    cvTitle: document.getElementById("cv-title"),
    cvChapter: document.getElementById("cv-chapter"),
    cvMeta: document.getElementById("cv-meta"),
    cvNote: document.getElementById("cv-note"),
    cvVersions: document.getElementById("cv-versions"),
    cvContinue: document.getElementById("cv-continue"),
    hdTitle: document.getElementById("hd-title"),
    tabs: document.getElementById("tabs"),
    indicator: document.getElementById("indicator"),
    cvBg: document.getElementById("cv-bg"),
    prev: document.getElementById("prev"),
    next: document.getElementById("next"),
    fitBtn: document.getElementById("fit-btn"),
    prog: document.querySelector("#prog i"),
    warn: document.getElementById("warn"),
    flow: document.getElementById("flow"),
    thumbs: document.getElementById("thumbs"),
    coverBtn: document.getElementById("cover-btn")
  };
  var io = null;          /* 正文页懒加载观察器 */
  var thumbIO = null;     /* 缩略图懒加载观察器（横向） */
  var tipTimer = null;

  function ver() { return V[state.v] || { files: [], thumbs: [], dims: [] }; }
  function pageCount() { return (ver().files || []).length; }
  function multi() { return V.length > 1; }
  function pages() { return el.flow.children; }

  /* 页码一定夹在有效范围内：缺页版本切过去时不能让 scrollTop 指到不存在的页 */
  function clampPage(i) {
    var n = pageCount();
    if (n <= 0) { return 0; }
    return Math.min(Math.max(i, 0), n - 1);
  }

  /* ---------- 封面 ---------- */
  function buildCover() {
    el.cvTitle.textContent = BOOK.title || "漫画阅读";
    /* 首版第一页做模糊底图；没有缩略图就保持纯色背景 */
    var bg = (V[0] && V[0].thumbs && V[0].thumbs[0]) || "";
    if (bg) { el.cvBg.style.backgroundImage = 'url("' + bg + '")'; el.cvBg.hidden = false; }
    el.cvChapter.textContent = BOOK.chapter || "";
    el.cvChapter.hidden = !BOOK.chapter;
    var pages_max = 1, i;
    for (i = 0; i < V.length; i++) {
      pages_max = Math.max(pages_max, (V[i].files || []).length);
    }
    el.cvMeta.textContent = "共 " + pages_max + " 页 · " + V.length + " 个版本" +
      (savedPos && savedPos.i > 0 ? " · 上次读到第 " + (savedPos.i + 1) + " 页" : "");
    el.cvNote.textContent = BOOK.compressed
      ? "已压缩以控制体积（WebP " + BOOK.quality + "），页数与分辨率不变" : "";
    el.cvNote.hidden = !BOOK.compressed;
    if (savedPos && savedPos.i > 0 && V[savedPos.v]) {
      el.cvContinue.textContent = "继续阅读 · 第 " + (savedPos.i + 1) + " 页";
      el.cvContinue.hidden = false;
      el.cvContinue.onclick = function () { open(savedPos.v); };
    } else {
      el.cvContinue.hidden = true;
    }
    el.cvVersions.textContent = "";
    if (multi()) {
      var hint = document.createElement("p");
      hint.className = "hint";
      hint.textContent = "选择阅读版本（切换时保持当前阅读位置）";
      el.cvVersions.appendChild(hint);
    }
    for (i = 0; i < V.length; i++) {
      var b = document.createElement("button");
      b.type = "button";
      b.className = "vbtn" + (i === 0 ? " primary" : "");
      var th = (V[i].thumbs && V[i].thumbs[0]) || "";
      if (th) {
        var im = document.createElement("img");
        im.className = "vthumb"; im.src = th; im.alt = "";
        b.appendChild(im);
      }
      var tx = document.createElement("span");
      tx.className = "vtext";
      var lb = document.createElement("span");
      lb.textContent = V[i].label;
      tx.appendChild(lb);
      b.appendChild(tx);
      /* data-v 是给自动化用的稳定标识（中文按钮文案以后可能改），不参与渲染 */
      if (V[i].key) { b.dataset.v = V[i].key; }
      if (V[i].missing) {
        var s = document.createElement("span");
        s.className = "vsub";
        s.textContent = "缺 " + V[i].missing + " 页";
        tx.appendChild(s);
      }
      /* 只提示、不禁用：那是「可能没真处理」，不是「不可用」 */
      if (V[i].advisory) {
        var a = document.createElement("span");
        a.className = "vsub vsub-note";
        a.textContent = V[i].advisory;
        tx.appendChild(a);
      }
      b.addEventListener("click", (function (k) {
        return function () { open(k); };
      })(i));
      el.cvVersions.appendChild(b);
    }
    /* 哪个版本缺页，在封面上就说清：等用户切过去才发现页码变少已经太晚 */
    var notes = [];
    for (i = 0; i < V.length; i++) {
      if (V[i].note) { notes.push(V[i].label + " · " + V[i].note); }
    }
    if (notes.length) {
      var w = document.createElement("p");
      w.className = "cvwarn";
      w.textContent = notes.join("\n");
      el.cvVersions.appendChild(w);
    }
  }

  function showCover() {
    state.anchor = computeAnchor();     /* 记住位置，从封面回来接着看 */
    el.flow.textContent = "";
    if (io) { io.disconnect(); io = null; }
    el.thumbs.textContent = "";
    el.reader.hidden = true;
    el.cover.hidden = false;
    el.warn.hidden = true;
    document.title = (BOOK.title || "漫画阅读");
  }

  /* ---------- 纵向流 ---------- */
  function buildTabs() {
    el.tabs.textContent = "";
    if (!multi()) { return; }
    for (var i = 0; i < V.length; i++) {
      var t = document.createElement("button");
      t.type = "button";
      t.className = "tab" + (i === state.v ? " on" : "");
      t.textContent = V[i].label;
      if (V[i].key) { t.dataset.v = V[i].key; }
      if (V[i].note) { t.title = V[i].note; }
      t.addEventListener("click", (function (k) {
        return function () { setVersion(k); };
      })(i));
      el.tabs.appendChild(t);
    }
  }

  function buildFlow() {
    var v = ver(), files = v.files || [], dims = v.dims || [];
    if (io) { io.disconnect(); io = null; }
    el.flow.textContent = "";
    var frag = document.createDocumentFragment();
    for (var i = 0; i < files.length; i++) {
      var box = document.createElement("div");
      box.className = "page";
      box.dataset.i = String(i);
      if (v.key) { box.dataset.v = v.key; }
      var im = document.createElement("img");
      im.alt = "第 " + (i + 1) + " 页";
      im.loading = "lazy";
      im.decoding = "async";
      var d = dims[i] || [2, 3];
      /* 先把高度占住：不占的话图片陆续加载会把下面的页顶来顶去，
         页码和 scrollTop 全在跳，切版本的定位也就没法准 */
      im.style.aspectRatio = d[0] + " / " + d[1];
      im.dataset.src = files[i];
      box.appendChild(im);
      frag.appendChild(box);
    }
    el.flow.appendChild(frag);
    observeImages();
    updateHud();
  }

  /* 只给「快要进入视口」的页赋 src：一本 200 页的书一次性解码会直接把手机打爆 */
  function observeImages() {
    var imgs = el.flow.querySelectorAll("img");
    if (typeof IntersectionObserver !== "function") {
      for (var k = 0; k < imgs.length; k++) {
        if (imgs[k].dataset.src) { imgs[k].src = imgs[k].dataset.src; }
      }
      return;
    }
    io = new IntersectionObserver(function (entries) {
      for (var j = 0; j < entries.length; j++) {
        if (!entries[j].isIntersecting) { continue; }
        var im = entries[j].target;
        if (!im.getAttribute("src") && im.dataset.src) { im.src = im.dataset.src; }
        io.unobserve(im);
      }
    }, { root: el.flow, rootMargin: "150% 0px 150% 0px" });
    for (var i = 0; i < imgs.length; i++) { io.observe(imgs[i]); }
  }

  function computeAnchor() {
    var list = pages(), top = el.flow.scrollTop;
    if (!list.length) { return { i: 0, r: 0 }; }
    var i = 0;
    for (var k = 0; k < list.length; k++) {
      if (list[k].offsetTop <= top + 2) { i = k; } else { break; }
    }
    var box = list[i], h = box.offsetHeight || 1;
    return { i: i, r: Math.min(1, Math.max(0, (top - box.offsetTop) / h)) };
  }

  function restoreTo(i, r) {
    var list = pages();
    if (!list.length) { return; }
    var idx = clampPage(i || 0);
    var box = list[idx];
    var off = box.offsetTop + (r || 0) * (box.offsetHeight || 0);
    el.flow.scrollTop = off;
    state.anchor = { i: idx, r: r || 0 };
    updateHud();
  }

  function scrollToPage(i, smooth) {
    var list = pages();
    if (!list.length) { return; }
    var idx = clampPage(i);
    var box = list[idx];
    if (smooth && el.flow.scrollTo) {
      el.flow.scrollTo({ top: box.offsetTop, behavior: "smooth" });
    } else {
      el.flow.scrollTop = box.offsetTop;
    }
    state.anchor = { i: idx, r: 0 };
  }

  function updateHud() {
    var n = pageCount();
    var a = state.anchor;
    el.indicator.textContent = (n ? (a.i + 1) : 0) + " / " + n;
    var pct = n ? ((a.i + a.r) / n) * 100 : 0;
    el.prog.style.width = Math.min(100, Math.max(0, pct)) + "%";
    var kids = el.thumbs.children;
    for (var i = 0; i < kids.length; i++) {
      if (i === a.i) { kids[i].classList.add("on"); } else { kids[i].classList.remove("on"); }
    }
  }

  function onScroll() {
    if (state.ticking) { return; }
    state.ticking = true;
    var run = function () {
      state.ticking = false;
      state.anchor = computeAnchor();
      updateHud();
      /* 滚动很密，800ms 防抖：只记最后一次停下来的位置 */
      if (saveTimer) { clearTimeout(saveTimer); }
      saveTimer = setTimeout(savePos, 800);
    };
    if (window.requestAnimationFrame) { window.requestAnimationFrame(run); } else { run(); }
  }

  function renderThumbs() {
    var v = ver(), files = v.files || [], thumbs = v.thumbs || [];
    el.thumbs.textContent = "";
    var frag = document.createDocumentFragment();
    for (var i = 0; i < files.length; i++) {
      var im = document.createElement("img");
      im.className = "th";
      im.alt = String(i + 1);
      im.title = "第 " + (i + 1) + " 页";
      /* 只写 data-src：非当前版本的缩略图永远不会被赋值，首屏不解码 */
      im.dataset.src = thumbs[i] || files[i];
      im.addEventListener("click", (function (k) {
        return function () { scrollToPage(k, true); };
      })(i));
      frag.appendChild(im);
    }
    el.thumbs.appendChild(frag);
    hydrateThumbs();
  }

  function hydrateThumbs() {
    var kids = el.thumbs.children;
    if (thumbIO) { thumbIO.disconnect(); thumbIO = null; }
    if (typeof IntersectionObserver !== "function") {
      for (var i = 0; i < kids.length; i++) {
        if (!kids[i].getAttribute("src") && kids[i].dataset.src) {
          kids[i].src = kids[i].dataset.src;
        }
      }
      return;
    }
    /* 缩略图条是横向滚动：只解码视口左右各 2 屏内的缩略图 */
    thumbIO = new IntersectionObserver(function (entries) {
      for (var j = 0; j < entries.length; j++) {
        if (!entries[j].isIntersecting) { continue; }
        var im = entries[j].target;
        if (!im.getAttribute("src") && im.dataset.src) { im.src = im.dataset.src; }
        thumbIO.unobserve(im);
      }
    }, { root: el.thumbs, rootMargin: "0px 200% 0px 200%" });
    for (var k = 0; k < kids.length; k++) { thumbIO.observe(kids[k]); }
  }

  function tip(msg) {
    el.warn.textContent = msg;
    el.warn.hidden = false;
    if (tipTimer) { clearTimeout(tipTimer); }
    var note = ver().note;
    tipTimer = setTimeout(function () {
      if (note) { el.warn.textContent = note; el.warn.hidden = false; }
      else { el.warn.hidden = true; }
    }, 2600);
  }

  function open(vIdx) {
    var target = (vIdx >= 0 && vIdx < V.length) ? vIdx : 0;
    var same = (target === state.v);
    /* 同一版本 → 用当前锚点；否则若上次读的就是这个版本 → 用上次的位置 */
    var keep = same ? state.anchor
                    : (savedPos && savedPos.v === target
                       ? { i: savedPos.i || 0, r: savedPos.r || 0 }
                       : { i: 0, r: 0 });
    state.v = target;
    el.cover.hidden = true;
    el.reader.hidden = false;
    buildTabs();
    buildFlow();
    renderThumbs();
    var note = ver().note;
    el.warn.textContent = note || "";
    el.warn.hidden = !note;
    /* 建好 DOM 后下一帧再定位：aspect-ratio 已经占住高度，但 Safari 需要一帧 */
    var apply = function () { restoreTo(keep.i, keep.r); el.flow.focus(); };
    if (window.requestAnimationFrame) { window.requestAnimationFrame(apply); } else { apply(); }
    document.title = (BOOK.title || "漫画阅读") + (BOOK.chapter ? " · " + BOOK.chapter : "");
  }

  function setVersion(idx) {
    if (idx === state.v || idx < 0 || idx >= V.length) { return; }
    var keep = computeAnchor();          /* 切之前把「第几页 + 页内偏移」拍下来 */
    state.v = idx;
    buildTabs();
    buildFlow();
    renderThumbs();
    var note = ver().note;
    el.warn.textContent = note || "";
    el.warn.hidden = !note;
    var n = pageCount();
    var lost = keep.i > n - 1;           /* 该版本页数不够：夹到末页并说明一句 */
    if (lost) { tip("该版本只有 " + n + " 页，已停在末页"); }
    var apply = function () { restoreTo(keep.i, keep.r); savePos(); };
    if (window.requestAnimationFrame) { window.requestAnimationFrame(apply); } else { apply(); }
  }

  /* ---------- 交互 ---------- */
  el.flow.addEventListener("scroll", onScroll, { passive: true });
  el.coverBtn.addEventListener("click", showCover);
  el.prev.addEventListener("click", function () { scrollToPage(state.anchor.i - 1, true); });
  el.next.addEventListener("click", function () { scrollToPage(state.anchor.i + 1, true); });
  el.fitBtn.addEventListener("click", function () {
    var on = el.flow.classList.toggle("fit-h");
    el.fitBtn.textContent = on ? "适高" : "适宽";
    restoreTo(state.anchor.i, state.anchor.r);
  });

  document.addEventListener("keydown", function (e) {
    if (el.reader.hidden) { return; }
    var h = el.flow.clientHeight || 600;
    /* 用即时滚动而不是 smooth：连按 PageDown 时，后一次平滑滚动会把前一次
       还没跑完的动画打断，结果是「按了三下只走了一页」——看着像卡住 */
    var step = function (f) { el.flow.scrollTop += h * f; };
    switch (e.key) {
      case "ArrowDown": step(0.12); break;
      case "ArrowUp": step(-0.12); break;
      case "PageDown": step(0.9); break;
      case "PageUp": step(-0.9); break;
      case " ":
      case "Spacebar": step(0.9); break;
      /* 左右不是主交互，但留着顺手：整页跳到上一页/下一页的顶部 */
      case "ArrowRight": scrollToPage(state.anchor.i + 1, true); break;
      case "ArrowLeft": scrollToPage(state.anchor.i - 1, true); break;
      case "Home": scrollToPage(0, true); break;
      case "End": scrollToPage(pageCount() - 1, true); break;
      case "f":
      case "F": el.fitBtn.click(); break;
      case "Escape": showCover(); return;
      default: return;
    }
    e.preventDefault();
  });

  el.hdTitle.textContent = (BOOK.title || "") + (BOOK.chapter ? " · " + BOOK.chapter : "");

  /* ---------- 启动 ---------- */
  if (!V.length) {
    el.cvTitle.textContent = "没有可显示的页面";
    el.cvVersions.textContent = "";
    return;
  }
  /* 单版本没有封面可回：留一个点了没反应的「封面」按钮比没有更糟 */
  el.coverBtn.hidden = !multi();
  if (multi()) {
    buildCover();
    showCover();
  } else {
    /* 单版本：没有版本可挑，直接进阅读，标题仍在顶栏显示 */
    el.cover.hidden = true;
    open(0);
  }
})();
</script>
</body>
</html>
"""


def _json_for_script(payload):
    """把 payload 塞进 <script> 里的 JSON。

    转义 < > &：JSON 里的字符串可能带 "</script>"（标题里带尖括号时），
    直接内联会把脚本标签提前截断，整个阅读器变成一段裸文本。
    """
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return (text.replace("<", "\\u003c")
                .replace(">", "\\u003e")
                .replace("&", "\\u0026"))


def _escape_title(text):
    return (str(text).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;"))


def render_html(payload):
    """payload -> 完整 HTML 文本。"""
    title = _escape_title(payload.get("title") or "漫画阅读")
    return (_TEMPLATE.replace("__TITLE__", title)
                     .replace("__BOOK__", _json_for_script(payload)))


def write_reader(out_dir, html_path, title=None):
    """生成 HTML 阅读器并落盘，返回 html 路径；失败返回 None。

    签名与旧 make_html(out_dir, html_path) 兼容（title 有默认值），
    _PACK_MAP / _rebuild_existing_archives 都不需要改。

    体积策略见文件头注释（L1 内嵌 / L2 WebP / L3 压缩后仍单文件 / L4 文件夹包）。
    """
    root = os.path.abspath(str(out_dir))
    target = os.path.abspath(str(html_path))
    try:
        book = build_book(root, title=title)
        if not book:
            print(f"[HTML] 目录内没有可用图片：{root}")
            return None
        # 单版本 + 目录里没有 _versions = 用户很可能以为"存了三版本其实没存"。
        # 这是最容易蒙混过去的一种失败：HTML 打得开、看着正常，只是少了两个按钮。
        if len(book["versions"]) == 1 and not os.path.isdir(os.path.join(root, VERSIONS_DIR)):
            print(f"[HTML] 警告：{os.path.basename(root)} 没有 {VERSIONS_DIR}/，"
                  f"这份 HTML 只有单版本——补色时是否关掉了版本留存"
                  f"（--no-keep-versions）或从未跑过补色？")

        # L1/L2 的第一道判断：先按「原图 base64 后」的体积算，超了就得压缩
        raw_total = 0
        for v in book["versions"]:
            for path in v["files"]:
                try:
                    raw_total += os.path.getsize(path)
                except OSError:
                    pass
        compress = (raw_total * 4.0 / 3.0) > MAX_EMBED_BYTES
        if compress:
            print(f"[HTML] 原图约 {raw_total / 1048576.0:.0f}MB，超过单文件内嵌上限"
                  f"（{MAX_EMBED_BYTES // 1048576}MB），转 WebP q{WEBP_QUALITY} 后再估")

        html_dir = os.path.dirname(target) or "."
        stem = os.path.splitext(os.path.basename(target))[0]
        # 外链目录带上 HTML 文件名：多本漫画的页都叫 0001.png，
        # 共用 assets/ 根会互相覆盖（这也是不要把整库图片放进同一个目录的原因）
        asset_root = os.path.join(html_dir, "assets", stem + "_files")

        delivered = []          # [(version_dict, [page_dict...])]
        delivered_total = 0
        for v in book["versions"]:
            page_items = []
            for path in v["files"]:
                item = _deliver(path, compress)
                if item is None:
                    continue        # 读不出来的页直接不出现，别在阅读器里留破图
                delivered_total += len(item["data"])
                page_items.append(item)
            if page_items:
                delivered.append((v, page_items))

        if not delivered:
            return None

        embed = (delivered_total * 4.0 / 3.0) <= MAX_FOLDER_BYTES
        if not embed:
            print(f"[HTML] 压缩后仍有 {delivered_total * 4.0 / 3.0 / 1048576.0:.0f}MB，"
                  f"超过单文件上限（{MAX_FOLDER_BYTES // 1048576}MB），"
                  f"改为文件夹包：图片写入 {os.path.join('assets', stem + '_files')}/，"
                  f"移动 HTML 时要连 assets 一起移动")

        payload = {"title": book["title"], "chapter": book["chapter"],
                   "embedded": embed, "compressed": bool(compress),
                   "quality": WEBP_QUALITY, "versions": []}
        for v, page_items in delivered:
            files, thumbs, dims = [], [], []
            page_no = 0
            for item in page_items:
                page_no += 1
                dims.append([item["w"], item["h"]])
                thumbs.append(item["thumb"] or "")
                if embed:
                    files.append("data:%s;base64,%s"
                                 % (item["mime"],
                                    base64.b64encode(item["data"]).decode("ascii")))
                else:
                    ext = {"image/webp": ".webp", "image/png": ".png",
                           "image/gif": ".gif", "image/bmp": ".bmp"}.get(item["mime"], ".jpg")
                    name = "%04d%s" % (page_no, ext)
                    dst = os.path.join(asset_root, v["key"], name)
                    if _write_file(dst, item["data"]):
                        files.append(_rel_url(dst, html_dir))
                    else:
                        files.append("data:%s;base64,%s"
                                     % (item["mime"],
                                        base64.b64encode(item["data"]).decode("ascii")))
            entry = {"key": v["key"], "label": v["label"], "files": files,
                     "thumbs": thumbs, "dims": dims,
                     "complete": bool(v.get("complete", True))}
            if v.get("note"):
                entry["note"] = v["note"]
            if v.get("missing"):
                entry["missing"] = v["missing"]
            if v.get("advisory"):
                entry["advisory"] = v["advisory"]
            if v.get("similar") is not None:
                entry["similar"] = v["similar"]
            payload["versions"].append(entry)

        text = render_html(payload)
        tmp = target + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, target)
        return target
    except Exception as e:
        print(f"HTML生成失败: {e}")
        return None


# ================================================================ 版本缓存回收（R8）
def prune_versions(out_dir, stages=None, dry_run=False):
    """删除 `_versions/`（或其中指定阶段）回收磁盘，返回统计 dict。

    为什么必须有回收入口：版本留存默认开启，一本 200 页的书要多占 0.8–1.2GB，
    500 本库就是几百 GB。磁盘吃满时的表现是「下载莫名中止」（abort 分支不写
    .done），用户根本联想不到是版本缓存——必须能一键清掉。

    **只删 `_versions` 子树，主目录一个字节都不动**（那是成品，删掉就是事故）。
    幂等：没有 `_versions` 时返回全 0，不报错。
    dry_run=True 只统计将要删的体积，不落盘（界面"先预演再确认"用）。

    stages：None=清空整个 `_versions`（含最终阶段标记）；给元组则只删这些阶段，
    剩下的阶段目录若已空，连 `_versions` 一起清掉，避免留空壳。
    """
    root = os.path.abspath(str(out_dir))
    vroot = os.path.join(root, VERSIONS_DIR)
    rep = {"ok": True, "root": root, "dry_run": bool(dry_run),
           "removed_files": 0, "removed_other": 0, "removed_bytes": 0,
           "removed_stages": [], "kept_stages": [], "error": ""}
    if not os.path.isdir(vroot):
        return rep

    def _count(path):
        """返回 (页数, 其它文件数, 字节数)。

        removed_files 只数**页图**：用户看到的"省了多少"是按页算的，
        把 .final_stage 这类标记文件算进去会让数字对不上（"我明明 4 页"）。
        字节数照实全算——那才是真正回收的磁盘空间。
        """
        pages = others = size = 0
        for base, _dirs, names in os.walk(path):
            for name in names:
                if name.lower().endswith(IMG_EXTS):
                    pages += 1
                else:
                    others += 1
                try:
                    size += os.path.getsize(os.path.join(base, name))
                except OSError:
                    pass
        return pages, others, size

    try:
        wanted = None
        if stages:
            wanted = {str(s) for s in stages if str(s) in STAGES}
            targets = [os.path.join(vroot, s) for s in STAGES
                       if s in wanted and os.path.isdir(os.path.join(vroot, s))]
            rep["removed_stages"] = sorted(wanted)
            rep["kept_stages"] = [s for s in STAGES if s not in wanted
                                  and os.path.isdir(os.path.join(vroot, s))]
        else:
            targets = [vroot]
            rep["removed_stages"] = sorted(
                n for n in os.listdir(vroot)
                if os.path.isdir(os.path.join(vroot, n)))
        for path in targets:
            pages, others, size = _count(path)
            rep["removed_files"] += pages
            rep["removed_other"] += others
            rep["removed_bytes"] += size
        if not dry_run:
            for path in targets:
                shutil.rmtree(path, ignore_errors=True)
            # 指定阶段清理后可能只剩一个空壳 + 标记文件：一起收拾干净
            if wanted is not None:
                left = [n for n in os.listdir(vroot) if n != FINAL_MARKER]
                if not left:
                    shutil.rmtree(vroot, ignore_errors=True)
                elif not any(os.path.isdir(os.path.join(vroot, s)) for s in STAGES):
                    shutil.rmtree(vroot, ignore_errors=True)
    except Exception as e:
        rep["ok"] = False
        rep["error"] = str(e)
    return rep
