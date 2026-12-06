# -*- coding: utf-8 -*-
"""ComfyUI批量补色脚本：桥接GUI参数到core.py的colorize()"""
import os, sys, argparse, time, shutil, json, atexit

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
# v2 是唯一管线：核心逻辑在 pipeline_v2，ComfyUI 生命周期由 GUI 持有。
# 不再导入 v1 的 colorize/krea2/upscale 旧接口（它们只服务于已删除的旧路径）。

_JPG_EXTS = (".jpg", ".jpeg")
_STATE_NAME = ".colorized.json"
_LOCK_NAME = ".colorize.lock"
# 版本留存目录（与 html_reader.py 的 VERSIONS_DIR 是同一份约定，改名要两边一起改）
_VERSION_DIR = "_versions"
# 最终阶段标记：写端记「主目录里的图属于哪一段」，读端据此定 main_stage，
# 不再靠「最深快照 +1」去猜（猜法在收尾登记存在时会多推一格）
_FINAL_MARKER = ".final_stage"
COLORED_SAT_THRESHOLD = 0.10      # 源页彩/灰阈值，写进 source_colored.json 供阅读器用
# 「源图本来就是彩色」标记（与 html_reader.SOURCE_COLORED 同名）：这些页没有
# 黑白原稿可留，写进标记就不会被读端当成"缺失的版本"。判定阈值记在文件里，
# 方便事后追溯是哪一档判定把它们划成了彩色。
_SOURCE_COLORED = ".source_colored.json"
# 单页补色耗时粗估（20 步 Qwen 实测 40–70s）。只用于"重跑预计多久"的提示，
# 不参与任何调度或超时判定——估错了最多是一句话不准。
COLOR_SEC_PER_PAGE_EST = 60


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


# ---------------------------------------------------------------- DRY 模式
# COMICTOOL_DRY_RUN=1 或 --dry-run：**一个任务都不提交、一个字节都不写**，
# 但把决策逻辑（跳过判定/指纹/页数统计）完整跑一遍。
#
# 为什么需要它：测试里的桩一旦名字过期（本仓真实发生过：krea2 分支换成
# submit_community_krea2 之后，桩还打在 submit_realistic_krea2 上），提交会
# 真的落到 ComfyUI 队列里——既不证明代码对，又白烧 GPU，还把别人的实验堵在后面。
# DRY 模式把"提交"这一步换成"只校验工作流结构"，工作流写错照样报错，但零副作用。
DRY_RUN_ENV = "COMICTOOL_DRY_RUN"
_DRY_RUN = False          # main() 按环境变量/开关置位；所有写盘点都要看它
_DRY_INSTALLED = False    # 同一进程内多次调用 main() 时不重复打补丁


_DRY_BACKUP = {}          # 原函数引用，供非 DRY 批次还原


def _store_version(src, stage):
    """低层留存：把 src 的当前内容复制到 <漫画目录>/_versions/<stage>/<同名>。

    幂等：目标已存在就跳过。这一条不是优化而是正确性——重跑时 src 可能已经是
    上一轮的上色输出，如果允许覆盖，original/ 就会被彩色页顶掉，再无原线稿可看。

    先写 .tmp 再 replace：中途被打断只会留下半张 .tmp，不会让半张图顶着正式
    文件名冒充整页（HTML 阅读器会原样内嵌它）。返回留存路径，失败返回 None。
    """
    if not src:
        return None
    if _DRY_RUN:
        print("[DRY] 跳过版本留存 %s@%s" % (os.path.basename(src), stage), flush=True)
        return None
    try:
        manga_dir = os.path.dirname(os.path.abspath(src))
        dst_dir = os.path.join(manga_dir, _VERSION_DIR, stage)
        dst = os.path.join(dst_dir, os.path.basename(src))
        if os.path.exists(dst):
            return dst
        os.makedirs(dst_dir, exist_ok=True)
        tmp = dst + ".tmp"
        shutil.copyfile(src, tmp)
        os.replace(tmp, dst)
        return dst
    except Exception as e:
        print(f"[PROGRESS] warn 版本留存失败 {os.path.basename(src)}@{stage}: {e}",
              flush=True)
        return None


def _keep_version(src, stage, enabled=True):
    """**覆盖前**把 src 留一份到 _versions/<stage>/，返回留存路径。

    为什么必须留：补色/写实/超分全是就地覆盖，覆盖之后中间版本就永久消失了，
    打包出来的 HTML 只能看到最末一份，用户想对比「原文 / 仅上色 / 写实」时无图可看。

    语义很具体：留的是「这一阶段覆盖之前」的内容，也就是下一阶段的输入。
    正因如此它必须紧挨在 _write_back 之前调用——放到写入之后，留下来的就是
    覆盖后的图，original/ 会变成彩色页。

    任何异常只告警不中断：留存是锦上添花，不能让它把整批补色任务带崩。
    """
    if not enabled:
        return None
    return _store_version(src, stage)


def _mark_final_stage(line_dir, stage, enabled=True):
    """把「主目录里的图属于哪个阶段」写进 _versions/.final_stage。

    为什么必须有这个标记：_keep_version 存的是**覆盖前**的内容，所以「主目录 = 最深
    快照的下一段」这条推断只对 _keep_version 写的快照成立。而 _commit_final_versions
    存的是**最终阶段自己的产物**，它一落盘就成了「最深的快照」，+1 规则再推一格就会
    凭空多出一段——只跑补色时封面会冒出第三个「写实版」按钮，点开和「上色版」是同一张
    图（QA 已按五种产物形态枚举验证）。与其让读端去猜，不如写端一次说清。

    同名约定见 html_reader.FINAL_MARKER，两边一致由自检钉住。
    """
    if _DRY_RUN:
        return False
    if not enabled or not stage or stage not in ("original", "color", "real"):
        return False
    try:
        d = os.path.join(os.path.abspath(str(line_dir)), _VERSION_DIR)
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, _FINAL_MARKER)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(str(stage))
        os.replace(tmp, path)
        return True
    except Exception as e:
        print(f"[PROGRESS] warn 最终阶段标记写入失败（不影响图片）: {e}", flush=True)
        return False


def _write_source_colored(line_dir, pages):
    """记录「这些页的源图本来就是彩色，没有黑白原稿可留」。

    为什么值得单独记一笔：彩色原稿的「原版」和「上色版」是同一张图，读端如果按
    "缺少 original 阶段"去理解，就会认为版本不完整；而实际上它本来就完整。
    有了这份标记，HTML 既不虚报缺失，也能在排查时回答"这页为什么没有黑白原稿"。
    """
    pages = sorted({str(x) for x in (pages or []) if x})
    if not pages or _DRY_RUN:
        return None
    try:
        d = os.path.join(os.path.abspath(str(line_dir)), _VERSION_DIR)
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, _SOURCE_COLORED)
        data = {"pages": pages, "threshold": COLORED_SAT_THRESHOLD,
                "time": time.strftime("%Y-%m-%d %H:%M:%S")}
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
        return path
    except Exception as e:
        print(f"[PROGRESS] warn 彩色原稿标记写入失败（不影响图片）: {e}", flush=True)
        return None


def _commit_final_versions(files, line_dir, stage, enabled=True, only=None):
    """整批收尾：把主目录里的最终产物登记成 _versions/<stage>/，并盖最终阶段标记。

    为什么需要额外一步：_keep_version 留的是「覆盖前」的内容，而**最后一个阶段
    之后没有下一个阶段**，没人替它留影。不开超分时写实就是最后一棒——缺了这一步
    _versions 里永远不会出现 real/，三版本阅读器只能给出「原版 / 上色版」，
    而且用户点「上色版」看到的其实是写实图（主目录里的最终图）。

    only：允许登记的页名集合（调用方传「本批没有失败的页」）。失败页的主目录内容
    还停在上一个阶段，按最终阶段盖章等于把上色图标成写实图。传 None 表示不过滤。
    """
    if not enabled or not stage or not files:
        return 0
    n = 0
    for fname in files:
        if only is not None and fname not in only:
            continue
        path = os.path.join(line_dir, fname)
        if os.path.isfile(path) and _store_version(path, stage):
            n += 1
    # 登记了就顺手盖章：凡是走到这里的调用方（含测试直接调用）都意图声明
    # 「主目录这段内容就是 <stage>」，漏盖会让读端按 +1 规则多推一格
    if n:
        _mark_final_stage(line_dir, stage, enabled)
    return n


# ------------------------------------------------------------ 断点续跑状态
# 为什么需要：补色是就地覆盖原图，一旦重跑，已经彩色的页会被再染一遍；若开了
# 超分，还会对已经放大的图再放大（×2 变 ×4）。状态文件把「哪个阶段用哪组参数
# 跑过、跑完之后的文件指纹」记下来，重跑时按指纹比对决定是否跳过。
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--line-dir", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--style", default="realistic", choices=["manga", "realistic"])
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--steps", type=int, default=None)
    ap.add_argument("--upscale", default="")
    ap.add_argument("--upscale-factor", type=float, default=2)
    ap.add_argument("--keep-versions", action=argparse.BooleanOptionalAction, default=True)
    ap.add_argument("--only-files", default="")
    ap.add_argument("--auto-shutdown", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    # v2 是唯一管线：保留参数只为兼容旧命令行
    ap.add_argument("--v2", action="store_true", default=True)
    args = ap.parse_args()

    if args.dry_run:
        print("[DRY] v2 管线不支持演练，本次跳过（零副作用）", flush=True)
        return

    lock, holder = _acquire_batch_lock(args.line_dir)
    if lock is None:
        print("[PROGRESS] warn 该目录已有补色进程在跑（pid=%s），本次退出"
              % holder.get("pid"), flush=True)
        print("[PROGRESS] summary ok=0 fail=0 skip=0 cached=0 total=0", flush=True)
        sys.exit(2)
    atexit.register(_release_batch_lock, lock)

    os.makedirs(args.out_dir, exist_ok=True)
    import core
    import pipeline_v2
    # 检测在独立的 PyTorch/CUDA worker 里跑；ComfyUI 由 GUI 预热，
    # 不再有同进程 ONNX Runtime 的线程死锁问题。
    pipeline_v2.run_batch(
        args.line_dir, args.line_dir,
        seed=(args.seed or 12345),
        keep_versions=bool(args.keep_versions),
        style=args.style,
        upscale=args.upscale,
        upscale_factor=args.upscale_factor,
        only_files=args.only_files,
        steps=args.steps,
        log=lambda m: print("[V2] " + m, flush=True))
    # 告诉 HTML 阅读器主目录属于哪个阶段（只跑上色时不能冒充写实版）
    _mark_final_stage(args.line_dir, "real" if args.style == "realistic" else "color")
    if args.auto_shutdown:
        core.done_comfyui()


if __name__ == "__main__":
    main()
