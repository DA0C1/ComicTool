# -*- coding: utf-8 -*-
"""ComfyUI批量补色脚本：桥接GUI参数到core.py的colorize()"""
import os, sys, argparse, time, shutil, json, hashlib, atexit

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config
from core import (colorize, submit_colorize, wait_colorize,
                  make_realistic, submit_realistic_krea2, submit_community_krea2,
                  wait_realistic_krea2,
                  upscale, submit_upscale, wait_upscale,
                  check_krea2_assets, check_krea2_node,
                  ComfyLost,
                  _cleanup_output,
                  ensure_comfyui, done_comfyui, keep_comfyui_running, MAX_LATENT_MP)

_JPG_EXTS = (".jpg", ".jpeg")
_STATE_NAME = ".colorized.json"
_LOCK_NAME = ".colorize.lock"


def _acquire_batch_lock(line_dir):
    """同一目录同时只允许一个补色进程。返回 (锁路径, 占用者信息)。

    踩过的坑：两个同参数进程同时跑同一目录时，会互相覆盖 .colorized.json、
    抢同一条 ComfyUI 队列，其中一方还会把对方造成的等待判成「掉线」——
    重排又被对方挤掉，最后两小时白跑，日志还看不出是谁在抢。

    判定「占用者还活着」要同时满足：pid 存活 + 命令行里确实是 batch_colorize。
    pid 会被系统复用，只看存活会永久锁死目录；只看文件存在则崩溃后必须手动删。
    """
    lock = os.path.join(line_dir, _LOCK_NAME)
    try:
        if os.path.exists(lock):
            try:
                with open(lock, encoding="utf-8") as f:
                    info = json.load(f)
            except Exception:
                info = {}
            pid = int(info.get("pid") or 0)
            if pid and pid != os.getpid():
                alive = False
                try:
                    import psutil
                    p = psutil.Process(pid)
                    cmd = " ".join(p.cmdline())
                    alive = p.is_running() and "batch_colorize" in cmd
                except Exception:
                    alive = False
                if alive:
                    return None, info
        tmp = lock + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"pid": os.getpid(), "ts": time.time()}, f)
        os.replace(tmp, lock)
        return lock, {}
    except Exception:
        return "", {}


def _release_batch_lock(lock):
    # 捕获 BaseException：环境删除保护命中门槛时抛的是 SystemExit，
    # 用 except Exception 拦不住，会在 atexit 里再掀一次进程。
    try:
        if lock and os.path.exists(lock):
            os.remove(lock)
    except BaseException:
        pass


# ---------------------------------------------------------------- 进度与计时
# 机器可读进度行（GUI 拿它画确定进度条 + ETA）：
#   [PROGRESS] progress stage=color done=4 total=12 eta=312


def _fmt_eta(sec):
    """秒 -> mm:ss / h:mm:ss。ETA 未知返回 "--"。"""
    try:
        sec = int(max(0, float(sec)))
    except (TypeError, ValueError):
        return "--"
    if sec < 3600:
        return "%02d:%02d" % (sec // 60, sec % 60)
    return "%d:%02d:%02d" % (sec // 3600, (sec % 3600) // 60, sec % 60)


class _StageProgress:
    """一个阶段（上色/写实/超分）的进度与耗时统计。

    耗时口径必须用 ComfyUI 自己给的 execution_start→execution_success
    （core._exec_seconds）：流水线里后提交的页在队列里等前一页，拿「提交→返回」
    当耗时会把别人的运行时间算到自己头上——实测 0004 报 195.2s，其中约 150s 是
    排队。用错口径时用户看到的是「时间忽长忽短」，根本无法用来判断参数好坏。
    """

    def __init__(self, stage, total):
        self.stage = stage
        self.total = max(0, int(total or 0))
        self.done = 0            # 已完成（成功+失败都算，进度条要往前走）
        self.execs = []          # 真实执行秒数

    def emit_start(self):
        # 先发一条 done=0：GUI 这才知道总数，否则第一批进度条只能走不确定模式
        print(f"[PROGRESS] progress stage={self.stage} done=0 total={self.total} eta=0",
              flush=True)

    def eta(self):
        """剩余页 ETA：用已完成页的**平均真实耗时**外推。"""
        left = self.total - self.done
        if left <= 0 or not self.execs:
            return 0
        avg = sum(self.execs) / float(len(self.execs))
        return avg * left

    def tick(self, exec_s=None):
        self.done += 1
        if exec_s:
            self.execs.append(float(exec_s))
        print(f"[PROGRESS] progress stage={self.stage} done={self.done} "
              f"total={self.total} eta={int(self.eta())}", flush=True)

    def timing_line(self, elapsed, exec_s):
        """单页耗时文本：真实执行时间为主，排队时间单独标出来。

        排队时间不混进执行时间，是为了让这一列可比——否则第 1 页永远比后面的页
        「快」，看起来像「越跑越慢」。
        """
        if exec_s:
            q = max(0.0, float(elapsed) - float(exec_s))
            s = f"{exec_s:.1f}s"
            if q >= 5:
                s += f" (排队{q:.0f}s)"
            return s
        return f"{elapsed:.1f}s"

    def summary(self):
        if not self.execs:
            return ""
        avg = sum(self.execs) / len(self.execs)
        return (f"[PROGRESS] perf stage={self.stage} pages={len(self.execs)} "
                f"avg={avg:.1f}s min={min(self.execs):.1f}s max={max(self.execs):.1f}s")


def _is_comfy_lost(e):
    """ComfyUI 没了（不是这一页有问题）。

    掉线必须重试：整批是串在一条 ComfyUI 队列上的，进程一没，后面几十页会全部
    以「超时」收场，一次闪崩就整批报废。反过来，节点报错/OOM 重试毫无意义
    （同样的输入必然同样的错），所以只认掉线这一种。
    """
    return isinstance(e, ComfyLost) or ("ComfyUI 掉线" in str(e))


def _requeue_lost(fname, item_of, queue, lost_retry):
    """掉线的页重排到队尾一次；返回是否接受重排（否则按失败记账）。"""
    if fname in lost_retry or fname not in item_of:
        return False
    lost_retry.add(fname)
    queue.append(item_of.pop(fname))
    print(f"[PROGRESS] warn {fname} ComfyUI 掉线，重连后本页重排一次", flush=True)
    try:
        ensure_comfyui()
    except Exception as e2:
        print(f"[PROGRESS] warn ComfyUI 重启失败：{e2}", flush=True)
    return True


def _retry_submit(fn, item, tries=3, gap=3.0):
    """提交重试：瞬时失败（ComfyUI 正在加载模型 / 上传被拒）不该判整页死刑。

    只重试「提交」这一步——推理中途失败重试没有意义（同样的输入会拿到同样的
    报错），但提交失败往往是 ComfyUI 刚被拉起、还没听完端口。重试期间明确打印，
    否则用户看到 3 秒停顿会以为卡死。最终仍失败就抛最后一个异常，交给调用方
    现有的失败记账逻辑处理（口径不变）。
    """
    last = None
    for k in range(tries):
        try:
            return fn(item)
        except Exception as e:
            last = e
            if k < tries - 1:
                print(f"[PROGRESS] retry_submit {item[1]} 第{k + 1}次失败（{e}），"
                      f"{gap:.0f}秒后重试", flush=True)
                time.sleep(gap)
    raise last


def _postproc_image(img, ref_path, whiten, inject):
    """覆盖前用 ref_path（重绘前的图）做白点归一化与墨迹回注。

    必须在写回之前读参考图：dst 就是原图，写完就被覆盖了。
    尺寸不一致直接跳过（超分阶段输出比参考大，回注无从对齐）。
    任何异常都只告警不中断——后处理是画质优化，不该让整批任务失败。
    """
    if not whiten and not inject:
        return img
    try:
        import numpy as np
        import postproc
        from PIL import Image
        if not (ref_path and os.path.isfile(ref_path)):
            return img
        # 用 with 关句柄：ref_path 就是 dst，马上要就地覆盖写入。
        # 不关的话每页留一个读句柄，200 页一本就是 200 个，
        # 而且 Windows 上「自己正在读这个文件又去覆盖它」全凭 MSVCRT 的共享标志兜着。
        with Image.open(ref_path) as ref:
            if ref.size != img.size:
                return img
            arr = np.asarray(img, dtype=np.float32) / 255.0
            rg = np.asarray(ref.convert("L"), dtype=np.float32) / 255.0
        arr = postproc.apply(arr, rg, whiten=whiten or 0.0, inject=inject or 0.0)
        return Image.fromarray((arr * 255.0).round().astype(np.uint8), "RGB")
    except Exception as e:
        print(f"[WARN] 后处理跳过 {os.path.basename(ref_path)}: {e}", flush=True)
        return img


def _write_back(dst_path, out_path, keep_size=None, whiten=None, inject=None):
    """把 ComfyUI 输出写回原图路径，并保证「内容格式 == 扩展名」。

    SaveImage 永远吐 PNG 字节，直接 copy 到 .jpg 上会出现「内容是PNG、后缀是jpg」，
    后续 CBZ/PDF/HTML 与再次 LoadImage 全靠 PIL 嗅探兜着，属于埋雷。

    keep_size：Qwen 的 latent 按 16 的倍数取整，实测 1200x1800 会输出 1216x1792。
    就地覆盖等于逐页改变页面尺寸，CBZ 里页与页尺寸不一致，构图也被轻微拉伸。
    传入原始尺寸即可锁回去（超分阶段不要传，那是故意放大）。

    whiten / inject：见 postproc.py。补色走 denoise=1.0 完全重绘，白底会泛米黄、
    线条会变淡，这两步在写回前把它修回来。为 None 表示不做。
    """
    ext = os.path.splitext(dst_path)[1].lower()
    if keep_size or ext != ".png":
        # 非 png 一律重编码：SaveImage 吐的是 PNG 字节，直接 copy 到 .jpg/.webp
        # 上就是「内容格式与扩展名不一致」。
        from PIL import Image
        # with + copy：ComfyUI 输出文件也要关句柄（每页一个，整本下来是几百个，
        # 全压在 GC 上，输出目录在批任务期间会一直处于「被占用」状态）
        with Image.open(out_path) as src:
            img = src.copy()
        if keep_size and tuple(img.size) != tuple(keep_size):
            img = img.resize(tuple(keep_size), Image.LANCZOS)
        if img.mode != "RGB":
            img = img.convert("RGB")
        img = _postproc_image(img, dst_path, whiten, inject)
        if ext in _JPG_EXTS:
            img.save(dst_path, "JPEG", quality=95, subsampling=0)
        elif ext == ".webp":
            img.save(dst_path, "WEBP", quality=95, method=6)
        else:
            img.save(dst_path)
    else:
        shutil.copy(out_path, dst_path)


def _img_size(path):
    try:
        from PIL import Image
        with Image.open(path) as im:
            return im.size
    except Exception:
        return None


# ------------------------------------------------------------ 断点续跑状态
# 为什么需要：补色是就地覆盖原图，一旦重跑，已经彩色的页会被再染一遍；若开了
# 超分，还会对已经放大的图再放大（×2 变 ×4）。状态文件把「哪个阶段用哪组参数
# 跑过、跑完之后的文件指纹」记下来，重跑时按指纹比对决定是否跳过。
def _sig(path, params):
    """文件指纹：size+mtime_ns+参数摘要。比内容哈希快几个数量级，够用。"""
    try:
        st = os.stat(path)
    except OSError:
        return ""
    raw = f"{st.st_size}:{st.st_mtime_ns}:{params}"
    return hashlib.md5(raw.encode("utf-8")).hexdigest()[:16]


def _load_state(out_dir):
    p = os.path.join(out_dir, _STATE_NAME)
    try:
        with open(p, "r", encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict) and isinstance(d.get("files"), dict):
            return p, d
    except Exception:
        pass
    return p, {"version": 1, "files": {}}


def _save_state(path, state):
    if not path:
        return
    try:
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False)
        os.replace(tmp, path)
    except Exception as e:
        print(f"[PROGRESS] warn 状态文件写入失败: {e}", flush=True)


def _is_colored(path):
    """没有状态记录时的兜底判断：输入是黑白页，平均饱和度超过 0.10 即已上色。

    只认「色相真的散开了」这一点，不用阈值卡细节——它只在旧版本产出的目录上
    生效一次，之后就会补登记进状态文件。
    """
    try:
        from PIL import Image
        import numpy as np
        with Image.open(path) as im:
            a = np.asarray(im.convert("RGB").resize((160, 160))).astype(np.float32) / 255.0
        mx, mn = a.max(-1), a.min(-1)
        sat = np.where(mx > 1e-6, (mx - mn) / np.maximum(mx, 1e-6), 0.0)
        return float(sat.mean()) > 0.10
    except Exception:
        return False


def _parse_resolution(text):
    """把分辨率选项解析成 TextEncodeQwenImage21 的 resolution 像素值。

    接受三种写法，都返回「面积约 X 百万像素」对应的整数边长（32 的倍数）：
      "原生" / "" / "0" / "native"  -> 0   （保持原图尺寸，只按 32 取整）
      "1.5MP" / "1.5"               -> 1225 附近
      "1024"                        -> 1024
    数值口径与节点一致：节点把参考图缩放到 area≈resolution² 再取 32 的倍数。
    """
    s = str(text or "").strip().lower().replace("mp", "").strip()
    if s in ("", "0", "原生", "native", "none", "原图"):
        return 0
    try:
        v = float(s)
    except ValueError:
        print(f"[PROGRESS] warn 无法识别的分辨率 {text!r}，退回原生尺寸", flush=True)
        return 0
    if v <= 0:
        return 0
    # 输入 1.5 这类小数视为 MP；输入 1024 这类整数视为像素
    px = int(round((v ** 0.5) * 1000)) if v < 16 else int(round(v))
    return max(32, (px // 32) * 32)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--line-dir", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--style", default="manga", choices=["manga", "realistic"])
    # 原生=0 保持原图尺寸（唯一实测验证过的路径）；给具体值会改 latent 尺寸，
    # 因而同时改显存峰值与耗时。上限由 config.MAX_LATENT_MP 兜住。
    ap.add_argument("--resolution", default="原生",
                    help="原生 / 1.0MP / 1.5MP / 2.0MP / 3.0MP，或直接给像素")
    ap.add_argument("--seed", type=int, default=0)  # 0=随机
    ap.add_argument("--only-files", default="")
    ap.add_argument("--skip-color", action="store_true",
                    help="已完成的阶段不重跑（按参数+文件指纹判断，可安全重复执行）")
    ap.add_argument("--steps", type=int, default=20)
    ap.add_argument("--upscale", default="")
    ap.add_argument("--upscale-factor", type=float, default=2)
    # VOSR2 分块参数：0 = 不分块。输出超 512px 不分块必降质，8GB 卡整图解码易 OOM
    ap.add_argument("--upscale-tile", type=int, default=512)
    ap.add_argument("--upscale-vae-tile", type=int, default=1024)
    # 写实管线可调（不传就用 config 默认值，便于 A/B 对比不同参数组合）
    ap.add_argument("--realistic-denoise", type=float, default=None)
    ap.add_argument("--realistic-strength", type=float, default=None)
    ap.add_argument("--realistic-steps", type=int, default=None)
    # cfg：prompt 是否真的生效的开关。默认 1.0 时模型基本不听 prompt，
    # 换「照片级写实」这类描述跟不换逐位相同；要写实感必须配合 >1 的 cfg。
    ap.add_argument("--realistic-cfg", type=float, default=None,
                    help="CFG 强度，None/1.0 表示 prompt 基本不起作用")
    ap.add_argument("--realistic-lora", default=None,
                    help="写实 LoRA 文件名；none 表示不挂（排障用）")
    # 写实后端分叉：qwen = 低 denoise img2img（旧链路）；krea2 = 编辑模型全量重画。
    # 两者的参数集合不通用（denoise 在 krea2 里恒为 1.0），所以只报参数不给后端等于没说。
    ap.add_argument("--real-engine", default=None, choices=["qwen", "krea2"],
                    help="转写实后端；不传用 config.REAL_ENGINE")
    ap.add_argument("--krea2-encode", default=None, choices=["ostris", "easy"],
                    help="Krea2 参考图编码节点；不传用 config.KREA2_ENCODE")
    ap.add_argument("--krea2-refine", default=None, choices=["on", "off"],
                    help="Krea2 第二遍精修开关；不传用 config.KREA2_REFINE")
    # 档位名而不是数值：两个引擎的 denoise 口径完全不同（Krea2 的 0.30 等于没动），
    # GUI 只传「用户选了哪一档」，由后端按引擎取对应的数值表。
    ap.add_argument("--real-preset", default=None,
                    help="写实档位名（config.REALISTIC_PRESETS 的键）")
    ap.add_argument("--auto-shutdown", action="store_true", help="任务完成后自动关闭ComfyUI")
    # 后处理（见 postproc.py）：不传就用 config.POSTPROC_*。0 表示该步不做。
    ap.add_argument("--post-whiten", type=float, default=None,
                    help="白点归一化强度（0=关，1=按原图白区拉回纯白）")
    ap.add_argument("--post-inject", type=float, default=None,
                    help="墨迹细节回注强度（0=关，0.6 约可把高频比 0.18→0.57）")
    args = ap.parse_args()

    # 单目录单进程：同目录并发跑会互相覆盖状态文件、抢队列，还会把对方判成掉线
    lock, holder = _acquire_batch_lock(args.line_dir)
    if lock is None:
        print("[PROGRESS] warn 该目录已有补色进程在跑（pid=%s），本次直接退出，"
              "避免两个进程互相踩" % holder.get("pid"), flush=True)
        print("[PROGRESS] summary ok=0 fail=0 skip=0 cached=0 total=0", flush=True)
        sys.exit(2)
    atexit.register(_release_batch_lock, lock)

    whiten = (config.POSTPROC_WHITEN if args.post_whiten is None
              else args.post_whiten)
    inject = (config.POSTPROC_INJECT if args.post_inject is None
              else args.post_inject)

    os.makedirs(args.out_dir, exist_ok=True)

    # ComfyUI 改成「第一次真正要推理时」才拉起。
    # 原先无条件在开头 ensure：续跑一个全部命中缓存的目录也要先冷启动约 20 秒，
    # 然后立刻判定"无需处理"。GUI 每次点补色都会等这一下。
    _comfy = {"ready": False}

    def _ensure_comfy_once():
        if _comfy["ready"]:
            return
        print("[PROGRESS] starting_comfyui", flush=True)
        ensure_comfyui()
        _comfy["ready"] = True

    if args.only_files:
        files = [f for f in args.only_files.split(",") if f.strip()]
    else:
        files = sorted(
            f for f in os.listdir(args.line_dir)
            if f.lower().endswith((".png", ".jpg", ".jpeg", ".webp"))
        )

    total = len(files)
    fail_n = skip_n = cached_n = 0
    ok_files = set()          # 成功页集合（按页去重，见文末 summary 的口径说明）
    failed_files = []
    failed_files = []
    resume = bool(args.skip_color)
    state_path, state = _load_state(args.out_dir) if resume else (None, {"files": {}})

    do_real = (args.style == "realistic")
    # 写实参数在此一次性落实成具体值：指纹与推理必须用同一组数，否则改 config
    # 默认值时指纹仍是 "None"，旧缓存会被误判成「参数没变」而跳过重跑。
    # 记录用户是否**显式**给了 denoise：Krea2 和 Qwen 的 denoise 口径完全不同，
    # 这里统一兜底成 Qwen 的值(0.35)会把 Krea2 变成「只重画三成」的半调色。
    _denoise_given = args.realistic_denoise is not None
    _steps_given = args.realistic_steps is not None
    if args.realistic_denoise is None:
        args.realistic_denoise = config.REALISTIC_DENOISE

    if args.realistic_strength is None:
        args.realistic_strength = config.REALISTIC_STRENGTH
    if args.realistic_steps is None:
        args.realistic_steps = config.REALISTIC_STEPS
    if args.realistic_cfg is None:
        args.realistic_cfg = config.REALISTIC_CFG
    if args.realistic_lora is None:
        args.realistic_lora = config.REALISTIC_LORA
    do_up = bool(args.upscale and args.upscale != "none")
    res_px = _parse_resolution(args.resolution)
    if res_px:
        mp = (res_px / 1000.0) ** 2
        print(f"[PROGRESS] resolution {args.resolution} -> {res_px}px ≈ {mp:.2f}MP", flush=True)
        if mp > MAX_LATENT_MP:
            print(f"[PROGRESS] warn 目标 {mp:.2f}MP 超过安全上限 {MAX_LATENT_MP}MP，"
                  f"本批退回原生尺寸（否则必 OOM）", flush=True)
            res_px = 0
        else:
            # 目标小于原图 = 先降采样推理再放大回原尺寸，线条必然变软。
            # 实测同一页：原生 structure_score 0.727 / 1.5MP 0.544（视角变小 36%）。
            # 这是「降质换显存」而不是画质旋钮，必须让用户看见。
            try:
                from PIL import Image as _Img
                _first = files[0] if files else None
                if _first:
                    with _Img.open(os.path.join(args.line_dir, _first)) as _im:
                        _src_mp = (_im.size[0] * _im.size[1]) / 1e6
                    if mp < _src_mp * 0.95:
                        print(f"[PROGRESS] warn 目标 {mp:.2f}MP 小于原图 {_src_mp:.2f}MP，"
                              f"会先降采样再放大，线条会变软（仅建议给超大页用来压显存）",
                              flush=True)
            except Exception:
                pass

    # 参数摘要。注意必须按「整页」合成一个总摘要：三个阶段是链式的，后一阶段会
    # 改写文件，如果各阶段各记各的指纹，后阶段一跑就把前阶段的记录变成过期，
    # 每次重跑都会全量重来（实测「重跑不再放大」这条直接失败，×2 变 ×4）。
    #
    # 后处理参数**故意不进 p_color**：补色是就地覆盖原图，参考线稿在上色后就没了。
    # 若把 pw/pi 放进指纹，用户在界面上改「线条增强」档位会让这一页重跑一遍 GPU，
    # 而那时 src 已经是彩色图——等于把已经上过色的页再染一遍，颜色变浓不可逆。
    # 所以这里只记录、不参与判定，档位变化时明确告警（见下面的 warn 分支）。
    p_color = f"color:steps={args.steps}:res={res_px}"
    post_sig = f"pw={whiten:.2f}:pi={inject:.2f}"
    real_engine = (args.real_engine or config.REAL_ENGINE or "qwen").lower()
    # 档位名优先：按当前引擎取各自校准过的数值。没有档位名（纯 CLI 调用）时才用
    # 命令行显式给的数值，再兜底 config 默认。
    # Krea2 只认 denoise 一个参数（其余 8步/cfg1.0/LoRA1.0 固定，见 config 注释）。
    # denoise 必须真正下发到 submit（见 :782），否则会回落到 config 的 1.0：
    #   1.0 = 整页从噪声重画，压在满版插画上的白描边细字会被当纹理抹掉（001 实测笔画重合 0.076）；
    #   0.6 = 保留原图结构，文字能留住（同页 0.256，026 气泡逐字清晰）；
    # 档位名（--real-preset）仍然只给 Qwen 用，别把 0.35 这种 Qwen 口径套到 krea2 上。
    if args.real_preset and real_engine != "krea2":
        _ps = (getattr(config, "REALISTIC_PRESETS", {}) or {}).get(args.real_preset)
        if _ps:
            args.realistic_denoise = _ps.get("denoise", args.realistic_denoise)
            args.realistic_strength = _ps.get("strength", args.realistic_strength)
            args.realistic_steps = _ps.get("steps", args.realistic_steps)
    enc_k = args.krea2_encode or config.KREA2_ENCODE
    ref_on = ("on" if (config.KREA2_REFINE if args.krea2_refine is None
                       else args.krea2_refine == "on") else "off")
    if real_engine == "krea2":
        # 开跑前先确认四件套在盘上。放在这里而不是等每页调 make_realistic_krea2：
        # 缺文件时那一页会抛异常，但前面的上色/超分已经白跑，而且日志里只是每页
        # 一句同义报错，看不出是「环境缺文件」还是「这张图有问题」。
        _miss = check_krea2_assets()
        if _miss:
            raise SystemExit(
                "Krea2 模型文件缺失，已中止：" +
                "、".join(f"{sub}/{nm}" for sub, nm, _ in _miss) +
                "\n请确认文件位于 ComfyUI/models/ 对应子目录（路径见 config.KREA2_*）")
        # 编码节点也要先确认在：默认走社区同款 Easy_QwenEdit2509，插件缺失时
        # ComfyUI 要到排到那个节点才报 Node not found，第一页就白跑了。
        _node_ok, _node_name = check_krea2_node(enc_k)
        if _node_ok is False:
            raise SystemExit(
                f"Krea2 编码节点 {_node_name} 在 ComfyUI 里不存在（插件未安装或节点改名），"
                f"已中止。当前 encode={enc_k}；"
                f"确认 ComfyUI-Apt_Preset 已安装，或把 config.KREA2_ENCODE 改回 ostris。")
        # 指纹必须反映**真正下发给模型的值**。denoise 是从 args 传进来的，
        # 不能用 config 的默认值，否则调 --realistic-denoise 缓存不失效。
        # Krea2 的 denoise 只有两种有意义的取值：社区原值 1.0（编辑模型从噪声起步，
        # 原图靠 reference_latents 参与，这是它的正常态），或用户显式指定的值。
        # 绝不能沿用 :437 那个 Qwen 口径的兜底 0.35 —— 那会让整页只重画三成，
        # 出来是「半调色 + 塑料感」，而且指纹会记成 0.35 让缓存判定一起错。
        real_denoise = (args.realistic_denoise if _denoise_given
                        else config.KREA2_DENOISE)
        # 步数同理：config.KREA2_STEPS=8 是社区给 krea2_turbo 的值，非 turbo 底模
        # 8 步画不准字形（密小字会掉字）。用户显式指定就跟随，否则用 config。
        real_steps = (args.realistic_steps if _steps_given else config.KREA2_STEPS)
        # 现在真正下发的是整合包里的 V3 工作流文件，采样参数不再由命令行决定，
        # 所以指纹改为「工作流文件内容哈希 + 底模名」：改任何一个节点/数值都会失效，
        # 不会出现「界面显示一套、实际跑另一套」。
        import hashlib as _hl
        _wfp = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "workflows", "k2_v3_api.json")
        try:
            with open(_wfp, "rb") as _f:
                _wh = _hl.md5(_f.read()).hexdigest()[:10]
        except Exception:
            _wh = "missing"
        p_real = f"real:k2v3:{_wh}:unet={config.KREA2_DIT}"
    else:
        p_real = (f"real:qwen:{args.realistic_denoise}:{args.realistic_strength}:"
                  f"{args.realistic_steps}:cfg={args.realistic_cfg}:lora={args.realistic_lora}")
    # vae_tile 也必须进指纹：它是 VOSR2 的分块尺寸，改它会改变输出，
    # 不进指纹就会被判成「超分参数没变」而永远命中缓存。
    p_up = (f"up:{args.upscale}:{args.upscale_factor}:{args.upscale_tile}:"
            f"vt={args.upscale_vae_tile}")
    p_all = "|".join([p_color, p_real if do_real else "-", p_up if do_up else "-"])
    want = {"color": p_color}
    if do_real:
        want["real"] = p_real
    if do_up:
        want["up"] = p_up

    # ===== 阶段1：全部上色（流水线提交，队列不空等） =====
    print("[PROGRESS] stage_color_start", flush=True)
    # 先收集需要跑上色的页
    color_queue = []
    for i, fname in enumerate(files, 1):
        src = os.path.join(args.line_dir, fname)
        if not os.path.isfile(src):
            print(f"[PROGRESS] skip {i}/{total} {fname} (not found)", flush=True)
            skip_n += 1
            continue
        rec = state["files"].setdefault(fname, {})
        sig_now = _sig(src, p_all)
        same = resume and rec.get("sig") == sig_now
        if same:
            done = dict(rec.get("stages") or {})
            # 旧格式迁移：给「最后完成的阶段」补记当前文件指纹（只有它的输出
            # 就是当前文件；前面阶段的输出已被覆盖，补不了）。下一次哪怕写实/
            # 超分参数变化，分阶段判定也有依据可用。
            for st in ("up", "real", "color"):
                if done.get(st):
                    rec["f_" + st] = _sig(src, done[st])
                    break
        else:
            # 旧版这里直接把阶段记录全部作废：写实/超分参数一变（p_all 变），
            # 连「上色参数没变、文件就是上色输出」的页也判成未知状态，落到
            # _is_colored 饱和度兜底——灰调/素雅的上色输出会被误判成线稿
            # **再染色一遍**，文字平白多挨一次全重画（本次成品文字崩坏的
            # 加重因素就是这个）。改为分阶段核对：当前文件指纹与某阶段完成
            # 时刻记录的 f_* 一致 → 该阶段及之前全部有效。
            done = {}
            stages_rec = rec.get("stages") or {}
            hit = -1
            for idx, st in enumerate(("color", "real", "up")):
                fv = rec.get("f_" + st)
                if fv and stages_rec.get(st) and fv == _sig(src, stages_rec[st]):
                    hit = idx
            for idx, st in enumerate(("color", "real", "up")):
                if idx <= hit and stages_rec.get(st):
                    done[st] = stages_rec[st]
        if same:
            hit = 2 if done.get("up") else 1 if done.get("real") else \
                0 if done.get("color") else -1
        color_done = bool(resume and done.get("color") == p_color)

        if not color_done and hit >= 1:
            # 文件已被写实/超分覆盖而 color 判定不成立 = 上色参数变了。
            # 不能把写实输出当线稿再染色——明确说清，跳过。
            color_done = True
            print(f"[PROGRESS] warn {fname} 上色参数已变，但本页已被写实/超分覆盖，"
                  f"无法重上色（如需重上色请先恢复原线稿），跳过", flush=True)

        if not color_done and _is_colored(src):
            color_done = True
            _had_color_rec = bool((rec.get("stages") or {}).get("color"))
            _param_changed = _had_color_rec and (rec["stages"]["color"] != p_color)
            # 只在「没有记录」时登记 p_color（旧版本目录首次纳管）。
            # 有记录且参数已变时**必须保留原记录**：文件是按旧参数染的色，
            # 把新参数冒充成已完成参数写进去，之后每次跑都会重复「参数已变」
            # 的误报，且分阶段指纹再也补不上。
            if resume and not _had_color_rec:
                rec.setdefault("stages", {})["color"] = p_color
            # 只说「跳过了」不够：用户看到的是参数改了却没生效，必须同时讲清
            # 为什么不能重做、以及想重做该先做什么（恢复原线稿）。
            _why = ("上色参数已变，但原线稿已被覆盖，无法按新参数重上色"
                    "（如需重上色请先恢复原线稿）"
                    if _param_changed else "源图已是彩页")
            print(f"[PROGRESS] warn {fname} {_why}，本页跳过上色", flush=True)

        if color_done:
            cached_n += 1
            print(f"[PROGRESS] skip_color {fname} (已上色)", flush=True)
            if resume:
                merged = dict(rec.get("stages") or {})
                for k, v in want.items():
                    if k not in merged and done.get(k) == v:
                        merged[k] = v
                rec["stages"] = merged
                # sig 只在「上色记录与本次参数一致」时才刷新：warn 跳过时文件
                # 是按别的参数处理的，按本次 p_all 记 sig 会污染状态（下次必
                # 然失配，分阶段指纹也补不上）。
                if done.get("color") == p_color:
                    rec["sig"] = sig_now
                rec["post"] = post_sig
        else:
            seed = args.seed if args.seed > 0 else None
            size0 = _img_size(src)
            color_queue.append((i, fname, src, seed, size0, rec, sig_now, done))

    # 流水线：提前提交前2页，然后边提交边等
    _ensure_comfy_once()
    pending = []  # [(pid, temp_fname, fname, src, size0, rec, sig_now, done, t0)]
    MAX_IN_FLIGHT = 2  # 队列里最多2个任务：1个在跑，1个在等

    def _submit_one(item):
        i, fname, src, seed, size0, rec, sig_now, done = item
        print(f"[PROGRESS] color_submit {i}/{total} {fname}", flush=True)
        _item_of[fname] = item      # 掉线重排要用原 item（里面才有 seed）
        pid, temp_fname = submit_colorize(src, seed=seed, steps=args.steps,
                                         resolution=res_px)
        return (pid, temp_fname, fname, src, size0, rec, sig_now, done, time.time())

    # 先填满队列。提交本身也可能抛（ComfyUI 中途挂了、图片上传失败），
    # 而这里是 while 循环**外面**——不接住的话一次提交失败会让整批直接崩，
    # 前面的页全部白跑。记这一页失败，后面的页照常继续。
    # 提交走 _retry_submit：ComfyUI 刚被拉起时端口还没听完，第一次提交失败很常见。
    stg_color = _StageProgress("color", len(color_queue))
    stg_color.emit_start()
    _item_of = {}      # fname -> 原始队列项（掉线重排用）
    _lost_retry = set()
    for _ in range(min(MAX_IN_FLIGHT, len(color_queue))):
        if color_queue:
            item = color_queue.pop(0)
            try:
                pending.append(_retry_submit(_submit_one, item))
            except Exception as e:
                fail_n += 1
                failed_files.append(item[1])
                print(f"[PROGRESS] error_color {item[1]}: {e}", flush=True)

    # 边提交边等。条件必须带上 color_queue：如果上面两页都提交失败，
    # pending 会是空的，只判 pending 的话剩下的页就全被丢下不处理了。
    while pending or color_queue:
        if not pending:
            item = color_queue.pop(0)
            try:
                pending.append(_retry_submit(_submit_one, item))
            except Exception as e:
                fail_n += 1
                failed_files.append(item[1])
                stg_color.tick()
                print(f"[PROGRESS] error_color {item[1]}: {e}", flush=True)
            continue
        pid, temp_fname, fname, src, size0, rec, sig_now, done, t0 = pending.pop(0)
        elapsed = 0.0
        out_path = None
        did = []
        _tm = {}
        try:
            out_path = wait_colorize(pid, temp_fname, timing=_tm)
            elapsed = time.time() - t0
            _write_back(src, out_path, keep_size=size0,
                        whiten=whiten, inject=inject)
            did.append("color")
        except Exception as e:
            if _requeue_lost(fname, _item_of, color_queue, _lost_retry):
                continue
            fail_n += 1
            failed_files.append(fname)
            print(f"[PROGRESS] error_color {fname}: {e}", flush=True)
        finally:
            if out_path:
                _cleanup_output(out_path)
        # 先 tick 再打印：ETA 要排除刚完成的这一页，否则最后一页也会显示还剩一页的时间
        stg_color.tick(_tm.get("exec_s"))
        if did:
            print(f"[PROGRESS] done_color {fname} "
                  f"{stg_color.timing_line(elapsed, _tm.get('exec_s'))} "
                  f"[{stg_color.done}/{stg_color.total}] ETA {_fmt_eta(stg_color.eta())}",
                  flush=True)

        if resume:
            merged = dict(rec.get("stages") or {})
            for k in did:
                merged[k] = want[k]
            for k, v in want.items():
                if k not in merged and done.get(k) == v:
                    merged[k] = v
            rec["stages"] = merged
            # 写回之后重新算签名（_write_back 就地覆盖原图，size/mtime 都变）。
            # 沿用 sig_now 会让下次跑对不上，整页被判成没处理过 → 二次染色。
            rec["sig"] = _sig(src, p_all)
            # 分阶段指纹：本页本循环完成的阶段，记录「完成时刻」的文件指纹。
            # 读取端据此在写实/超分参数变化时仍能确认上色缓存有效。
            if did:
                rec["f_" + did[-1]] = _sig(src, want[did[-1]])
            rec["post"] = post_sig
            _save_state(state_path, state)
        if did:
            ok_files.add(fname)

        # 提交下一页
        if color_queue:
            item = color_queue.pop(0)
            try:
                pending.append(_retry_submit(_submit_one, item))
            except Exception as e:
                fail_n += 1
                failed_files.append(item[1])
                stg_color.tick()
                print(f"[PROGRESS] error_color {item[1]}: {e}", flush=True)

    print("[PROGRESS] stage_color_done", flush=True)
    if stg_color.summary():
        print(stg_color.summary(), flush=True)

    # ===== 阶段2：全部转写实（流水线提交） =====
    if do_real:
        print("[PROGRESS] stage_real_start", flush=True)
        # 先收集需要跑写实的页
        real_queue = []
        for i, fname in enumerate(files, 1):
            src = os.path.join(args.line_dir, fname)
            if not os.path.isfile(src):
                continue
            rec = state["files"].setdefault(fname, {})
            sig_now = _sig(src, p_all)
            same = resume and rec.get("sig") == sig_now
            done = dict(rec.get("stages") or {}) if same else {}

            _had_real = bool((rec.get("stages") or {}).get("real"))
            _real_changed = _had_real and (rec["stages"]["real"] != p_real)
            if resume and done.get("real") == p_real:
                cached_n += 1
                print(f"[PROGRESS] skip_real {fname} (已写实)", flush=True)
                if resume:
                    merged = dict(rec.get("stages") or {})
                    for k, v in want.items():
                        if k not in merged and done.get(k) == v:
                            merged[k] = v
                    rec["stages"] = merged
                    rec["sig"] = sig_now
            elif resume and _had_real:
                cached_n += 1
                if _real_changed:
                    print(f"[PROGRESS] warn {fname} 写实参数已变，无法重做，本页保留旧结果",
                          flush=True)
                else:
                    print(f"[PROGRESS] skip_real {fname} (已写实)", flush=True)
            else:
                seed = args.seed if args.seed > 0 else None
                size0 = _img_size(src)
                real_queue.append((i, fname, src, seed, size0, rec, sig_now, done))

        # 流水线：提前提交前2页
        _ensure_comfy_once()
        pending_real = []
        MAX_IN_FLIGHT = 2

        def _submit_real(item):
            i, fname, src, seed, size0, rec, sig_now, done = item
            _t_start = time.time()      # Qwen 同步分支在提交阶段就把活干完了，
            _item_of[fname] = item
            print(f"[PROGRESS] real_submit {i}/{total} {fname}", flush=True)
            if real_engine == "krea2":
                # 直接跑整合包里的 K2 漫转真 V3 工作流（workflows/k2_v3_api.json），
                # 8 步首采 + 1.2 倍 + 4 步 er_sde/0.18 二采，参数不再由命令行覆盖。
                pid, temp_fname = submit_community_krea2(src, seed=seed)
            else:
                # Qwen 旧链路没有拆分提交/等待，只能同步跑。之前这里直接
                # raise RuntimeError，等于把 config 里写着的「可回退 qwen」变成了
                # 一条一点就炸的死路——要么就别宣称支持。同步跑虽然享受不到流水线，
                # 但至少回退路径是真的能用的。约定 pid=None 表示「结果已在
                # temp_fname 里，不要再等」。
                out_sync, _ = make_realistic(
                    src, seed=seed,
                    denoise=args.realistic_denoise,
                    strength=args.realistic_strength,
                    steps=args.realistic_steps,
                    cfg=args.realistic_cfg,
                    lora=args.realistic_lora,
                )
                pid, temp_fname = None, out_sync
            return (pid, temp_fname, fname, src, size0, rec, sig_now, done, _t_start)

        stg_real = _StageProgress("real", len(real_queue))
        stg_real.emit_start()
        _item_of = {}
        _lost_retry = set()
        for _ in range(min(MAX_IN_FLIGHT, len(real_queue))):
            if real_queue:
                item = real_queue.pop(0)
                try:
                    pending_real.append(_retry_submit(_submit_real, item))
                except Exception as e:
                    fail_n += 1
                    failed_files.append(item[1])
                    stg_real.tick()
                    print(f"[PROGRESS] error_real {item[1]}: {e}", flush=True)

        while pending_real or real_queue:
            if not pending_real:
                item = real_queue.pop(0)
                try:
                    pending_real.append(_retry_submit(_submit_real, item))
                except Exception as e:
                    fail_n += 1
                    failed_files.append(item[1])
                    stg_real.tick()
                    print(f"[PROGRESS] error_real {item[1]}: {e}", flush=True)
                continue
            pid, temp_fname, fname, src, size0, rec, sig_now, done, t0 = pending_real.pop(0)
            elapsed = 0.0
            out_path = None
            did = []
            _tm = {}
            try:
                # pid 为 None = Qwen 同步分支，结果已经在 temp_fname 里了
                out_path = (temp_fname if pid is None
                            else wait_realistic_krea2(pid, temp_fname, timing=_tm))
                elapsed = time.time() - t0
                _write_back(src, out_path, keep_size=size0,
                            whiten=whiten, inject=inject)
                did.append("real")
            except Exception as e:
                if _requeue_lost(fname, _item_of, real_queue, _lost_retry):
                    continue
                fail_n += 1
                failed_files.append(fname)
                print(f"[PROGRESS] error_real {fname}: {e}", flush=True)
            finally:
                if out_path:
                    _cleanup_output(out_path)
            stg_real.tick(_tm.get("exec_s"))
            if did:
                print(f"[PROGRESS] done_real {fname} "
                      f"{stg_real.timing_line(elapsed, _tm.get('exec_s'))} "
                      f"[{stg_real.done}/{stg_real.total}] ETA {_fmt_eta(stg_real.eta())}",
                      flush=True)

            if resume:
                merged = dict(rec.get("stages") or {})
                for k in did:
                    merged[k] = want[k]
                for k, v in want.items():
                    if k not in merged and done.get(k) == v:
                        merged[k] = v
                rec["stages"] = merged
                # 必须**写回之后**重新算签名：_write_back 就地覆盖原图，size/mtime 都变。
                # 沿用循环开始时算的 sig_now（旧文件指纹）会让下次 _sig(src) 对不上，
                # 于是 same=False、整页判成没处理过——续跑护栏形同虚设，每页每次重跑。
                # 上色/写实都不可逆，这种静默重跑等于二次染色。
                rec["sig"] = _sig(src, p_all)
                # 分阶段指纹：见 color 循环内注释。写实/超分参数变化不再
                # 连坐作废上色缓存，靠这里的 f_* 对照。
                if did:
                    rec["f_" + did[-1]] = _sig(src, want[did[-1]])
                _save_state(state_path, state)
            if did:
                ok_files.add(fname)

            if real_queue:
                item = real_queue.pop(0)
                try:
                    pending_real.append(_retry_submit(_submit_real, item))
                except Exception as e:
                    fail_n += 1
                    failed_files.append(item[1])
                    stg_real.tick()
                    print(f"[PROGRESS] error_real {item[1]}: {e}", flush=True)

        print("[PROGRESS] stage_real_done", flush=True)
        if stg_real.summary():
            print(stg_real.summary(), flush=True)

    # ===== 阶段3：全部超分（流水线提交） =====
    if do_up:
        print("[PROGRESS] stage_up_start", flush=True)
        # 先收集需要超分的页
        up_queue = []
        for i, fname in enumerate(files, 1):
            src = os.path.join(args.line_dir, fname)
            if not os.path.isfile(src):
                continue
            rec = state["files"].setdefault(fname, {})
            sig_now = _sig(src, p_all)
            same = resume and rec.get("sig") == sig_now
            done = dict(rec.get("stages") or {}) if same else {}

            _had_up = bool((rec.get("stages") or {}).get("up"))
            _up_changed = _had_up and (rec["stages"]["up"] != p_up)
            if resume and done.get("up") == p_up:
                cached_n += 1
                print(f"[PROGRESS] skip_up {fname} (已超分)", flush=True)
                if resume:
                    merged = dict(rec.get("stages") or {})
                    for k, v in want.items():
                        if k not in merged and done.get(k) == v:
                            merged[k] = v
                    rec["stages"] = merged
                    rec["sig"] = sig_now
            elif resume and _had_up:
                cached_n += 1
                if _up_changed:
                    print(f"[PROGRESS] warn {fname} 超分参数已变，无法重做，本页保留旧结果",
                          flush=True)
                else:
                    print(f"[PROGRESS] skip_up {fname} (已超分)", flush=True)
            else:
                up_queue.append((i, fname, src, rec, sig_now, done))

        # 流水线：提前提交前2页
        _ensure_comfy_once()
        pending_up = []
        MAX_IN_FLIGHT = 2

        def _submit_up(item):
            i, fname, src, rec, sig_now, done = item
            _item_of[fname] = item
            print(f"[PROGRESS] up_submit {i}/{total} {fname}", flush=True)
            scale = float(args.upscale_factor)
            pid, temp_fname = submit_upscale(src, scale=scale,
                                             tile_size=args.upscale_tile,
                                             vae_tile_size=args.upscale_vae_tile)
            return (pid, temp_fname, fname, src, rec, sig_now, done, time.time())

        stg_up = _StageProgress("up", len(up_queue))
        stg_up.emit_start()
        _item_of = {}
        _lost_retry = set()
        for _ in range(min(MAX_IN_FLIGHT, len(up_queue))):
            if up_queue:
                item = up_queue.pop(0)
                try:
                    pending_up.append(_retry_submit(_submit_up, item))
                except Exception as e:
                    fail_n += 1
                    failed_files.append(item[1])
                    stg_up.tick()
                    print(f"[PROGRESS] error_up {item[1]}: {e}", flush=True)

        while pending_up or up_queue:
            if not pending_up:
                item = up_queue.pop(0)
                try:
                    pending_up.append(_retry_submit(_submit_up, item))
                except Exception as e:
                    fail_n += 1
                    failed_files.append(item[1])
                    stg_up.tick()
                    print(f"[PROGRESS] error_up {item[1]}: {e}", flush=True)
                continue
            pid, temp_fname, fname, src, rec, sig_now, done, t0 = pending_up.pop(0)
            elapsed = 0.0
            out_path = None
            did = []
            _tm = {}
            try:
                out_path = wait_upscale(pid, temp_fname, timing=_tm)
                elapsed = time.time() - t0
                _write_back(src, out_path)
                did.append("up")
            except Exception as e:
                if _requeue_lost(fname, _item_of, up_queue, _lost_retry):
                    continue
                fail_n += 1
                failed_files.append(fname)
                print(f"[PROGRESS] error_up {fname}: {e}", flush=True)
            finally:
                if out_path:
                    _cleanup_output(out_path)
            stg_up.tick(_tm.get("exec_s"))
            if did:
                print(f"[PROGRESS] done_up {fname} "
                      f"{stg_up.timing_line(elapsed, _tm.get('exec_s'))} "
                      f"[{stg_up.done}/{stg_up.total}] ETA {_fmt_eta(stg_up.eta())}",
                      flush=True)

            if resume:
                merged = dict(rec.get("stages") or {})
                for k in did:
                    merged[k] = want[k]
                for k, v in want.items():
                    if k not in merged and done.get(k) == v:
                        merged[k] = v
                rec["stages"] = merged
                # 必须**写回之后**重新算签名：_write_back 就地覆盖原图，size/mtime 都变。
                # 沿用循环开始时算的 sig_now（旧文件指纹）会让下次 _sig(src) 对不上，
                # 于是 same=False、整页判成没处理过——续跑护栏形同虚设，每页每次重跑。
                # 上色/写实都不可逆，这种静默重跑等于二次染色。
                rec["sig"] = _sig(src, p_all)
                # 分阶段指纹：见 color 循环内注释。写实/超分参数变化不再
                # 连坐作废上色缓存，靠这里的 f_* 对照。
                if did:
                    rec["f_" + did[-1]] = _sig(src, want[did[-1]])
                _save_state(state_path, state)
            if did:
                ok_files.add(fname)

            if up_queue:
                item = up_queue.pop(0)
                try:
                    pending_up.append(_retry_submit(_submit_up, item))
                except Exception as e:
                    fail_n += 1
                    failed_files.append(item[1])
                    stg_up.tick()
                    print(f"[PROGRESS] error_up {item[1]}: {e}", flush=True)

        print("[PROGRESS] stage_up_done", flush=True)
        if stg_up.summary():
            print(stg_up.summary(), flush=True)

    # 计数口径必须是**页**，不是「阶段×页」。三个阶段原本各有一份 ok_n += 1，
    # 一页跑满上色+写实+超分会被记成 3 张，GUI 上「成功 N 张」直接翻三倍。
    # 另：某页只要在任何阶段失败过，就不能再算成功——三阶段是链式的，
    # 中间断了这一页的成品就是不完整的。
    ok_files = ok_files - set(failed_files)
    print(f"[PROGRESS] summary ok={len(ok_files)} fail={len(set(failed_files))} "
          f"skip={skip_n + cached_n} "
          f"cached={cached_n} total={total}", flush=True)
    if failed_files:
        print("[PROGRESS] failed_files " + ",".join(failed_files), flush=True)
    print("[PROGRESS] all_done", flush=True)

    # 收尾语义（与 core 的新启停契约对齐）：
    #   --auto-shutdown  本批跑完就关（CLI 用户的显式要求）
    #   否则             显式声明「保持运行」——只靠"不调 done_comfyui"是不够的，
    #                    atexit 照样会杀掉我们启动的实例（这正是旧版把
    #                    「不勾选自动关闭」变成「照样关闭」的原因）
    # 全程没推理过（整目录命中缓存）：不要碰实例状态。done_comfyui() 会去查所有权
    # 令牌、keep_comfyui_running() 会去写令牌，两者都不该发生在"本轮没起过服务"时。
    if not _comfy["ready"]:
        print("[PROGRESS] comfyui untouched (本次无需推理)", flush=True)
    elif args.auto_shutdown:
        done_comfyui()
    else:
        keep_comfyui_running()
        print("[PROGRESS] auto_shutdown disabled, ComfyUI kept running", flush=True)

    # 退出码反映真实结果：0 全成功 / 2 有失败页 / 1 启动失败等致命错误
    if fail_n:
        sys.exit(2)


if __name__ == "__main__":
    main()
