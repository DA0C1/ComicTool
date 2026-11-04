# -*- coding: utf-8 -*-
"""核心：调用ComfyUI API上色/转写实"""
import json, math, urllib.request, urllib.error, time, os, shutil, uuid, random, subprocess, threading, atexit
from config import *

# 所有发往 ComfyUI 的请求都必须显式绕过系统代理。
# 本机（以及任何设置了 HTTP_PROXY 的环境）上，urllib 默认会走代理，于是
# http://127.0.0.1:8188/system_stats 被代理以 502 挡回来 —— 健康检查因此恒判
# "无响应"，进而误判成「卡死实例」，实际 ComfyUI 完全正常。代理只该用于外网。
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _local_open(req, timeout=10):
    """访问本机 ComfyUI 专用：不走代理。req 可以是 str 或 Request。"""
    return _OPENER.open(req, timeout=timeout)


COMFY_OUTPUT = os.path.join(COMFY_DIR, "output")
BOOT_LOG = os.path.join(LOG_DIR, "comfyui_boot.log")
# 所有权令牌：记下「这台 ComfyUI 的 pid 是本工具链起的」。
# 跨进程存活是必须的——GUI 每部漫画都新起一个 batch_colorize 子进程，只在内存里
# 记一个布尔值的话，第二个进程就完全不认得这台实例了。
OWNER_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".comfy_owner.json")

IDLE_SHUTDOWN_SEC = 300   # 空闲宽限：一批跑完还留 5 分钟接下一批
BOOT_TIMEOUT_SEC = 240    # 冷启动上限（一次加载 3.9GB DiT，实测 60~90s）
HUNG_PROBE_SEC = 30       # 自己起的实例活着但 HTTP 不回时，等这么久就判定卡死

_comfy_process = None     # 只有我们亲手 spawn 才有句柄
_started_by_us = False    # 语义：这台实例归我们管（可关闭）。不再被 ensure 调用抹掉
_notices = set()          # 见 _notice_once：复用/环境类提示每进程只打一次
_KREA2_ASSETS = None      # Krea2 四件套存在性检查结果（见 check_krea2_assets）
_inflight = 0             # 本进程正在跑的任务数，阻止关掉正在干活的实例
_idle_timer = None
_keep_alive = False       # True = 用户明确要求跑完不要关
_swept = False            # 本次进程是否已清扫过临时输入图
_spawn_lock = threading.Lock()   # 串行化「启动/关闭」这类改状态的动作
_state_lock = threading.Lock()   # 保护 _inflight / _idle_timer

# 跨进程互斥：_spawn_lock 只在本进程内有效，拦不住「GUI 预热线程」与
# 「batch_colorize 子进程」同时判定「没在跑」然后各 spawn 一个（后到的必然
# Port already in use）。这里用文件锁把「检查→拉起→端口就绪」整段串起来。
LOCK_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".comfy_spawn.lock")
LOCK_TIMEOUT_SEC = 300


class _proc_lock(object):
    """跨进程文件锁（Windows 用 msvcrt，其它平台用 fcntl）。

    拿不到就等；等到超时也照常放行——宁可偶尔撞一次端口，也不要死等把整条
    补色链路挂住。超时会打一行日志，便于事后判断是不是并发导致的。
    """

    def __init__(self, path=None, timeout=LOCK_TIMEOUT_SEC):
        self.path = path or LOCK_FILE
        self.timeout = timeout
        self.fh = None
        self.held = False

    def __enter__(self):
        try:
            self.fh = open(self.path, "a+b")
        except Exception as e:
            print(f"无法打开启动锁（不影响运行）: {e}")
            return self
        t0 = time.time()
        while True:
            try:
                if os.name == "nt":
                    import msvcrt
                    self.fh.seek(0)
                    msvcrt.locking(self.fh.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(self.fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                self.held = True
                return self
            except Exception:
                if time.time() - t0 > self.timeout:
                    print(f"等待其它进程的启动锁超过 {self.timeout}s，继续执行（可能撞端口）")
                    return self
                time.sleep(0.3)

    def __exit__(self, *exc):
        try:
            if self.held:
                if os.name == "nt":
                    import msvcrt
                    self.fh.seek(0)
                    msvcrt.locking(self.fh.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(self.fh.fileno(), fcntl.LOCK_UN)
        except Exception:
            pass
        try:
            if self.fh:
                self.fh.close()
        except Exception:
            pass
        return False

def _check_comfyui():
    """检查ComfyUI是否在运行且能响应"""
    try:
        _local_open(f"http://{COMFY_HOST}:{COMFY_PORT}/system_stats", timeout=5)
        return True
    except Exception:
        return False

def _pid_alive(pid):
    """进程是否还活着（不依赖 psutil）。用于判断所有权令牌是否已过期。"""
    try:
        pid = int(pid)
    except Exception:
        return False
    if pid <= 0:
        return False
    if os.name != "nt":
        try:
            os.kill(pid, 0)
            return True
        except Exception:
            return False
    import ctypes
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    STILL_ACTIVE = 259
    k32 = ctypes.windll.kernel32
    h = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return False
    try:
        code = ctypes.c_ulong(0)
        ok = k32.GetExitCodeProcess(h, ctypes.byref(code))
        return bool(ok) and code.value == STILL_ACTIVE
    finally:
        k32.CloseHandle(h)


def _read_owner():
    try:
        with open(OWNER_FILE, "r", encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _write_owner(pid):
    try:
        with open(OWNER_FILE, "w", encoding="utf-8") as f:
            json.dump({"pid": int(pid), "started_at": time.time(),
                       "cwd": COMFY_DIR}, f)
    except Exception as e:
        print(f"写所有权令牌失败（不影响运行）: {e}")


def _clear_owner():
    try:
        _safe_rm(OWNER_FILE)
    except BaseException:
        pass


def _clear_owner_if(pid):
    """只清掉指向这个 pid 的令牌，避免误删别的进程的声明"""
    try:
        if int(_read_owner().get("pid") or 0) == int(pid):
            _clear_owner()
    except Exception:
        pass


def _kill_pid(pid, tree=True):
    """按 pid 结束进程（跨进程接手时没有句柄，只能这样）"""
    try:
        pid = int(pid)
    except Exception:
        return
    if pid <= 0:
        return
    try:
        if os.name == "nt":
            cmd = ["taskkill", "/PID", str(pid), "/F"]
            if tree:
                cmd.insert(3, "/T")
            subprocess.run(cmd, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=15)
        else:
            import signal
            os.kill(pid, signal.SIGTERM)
    except Exception:
        pass


def _boot_log_tail(lines=12):
    """ComfyUI 用 pythonw 启动，没有控制台；它的死因只能从这个日志里看"""
    try:
        if not os.path.isfile(BOOT_LOG):
            return "（无启动日志）"
        with open(BOOT_LOG, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - 8192))
            raw = f.read()
        text = raw.decode("utf-8", "replace").strip().splitlines()
        if not text:
            return "（启动日志为空）"
        return "启动日志尾部：\n" + "\n".join(text[-lines:])
    except Exception as e:
        return f"（读取启动日志失败: {e}）"


def _proc_alive():
    return _comfy_process is not None and _comfy_process.poll() is None


def _port_listening(host=None, port=None, timeout=1.0):
    """端口是否已被占用（不管对面是不是健康的 ComfyUI）

    必须和 _check_comfyui 分开判断：卡死的 ComfyUI 会照常完成 TCP 握手，却永远
    不回 HTTP。这时 _check_comfyui 是 False、端口却是 LISTENING，直接 spawn 只会
    得到「Port 8188 is already in use」然后白等 45 秒退出。
    """
    import socket
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect((host or COMFY_HOST, int(port or COMFY_PORT)))
        return True
    except Exception:
        return False
    finally:
        s.close()


def _spawn():
    """拉起 ComfyUI，并把 stdout/stderr 落到日志文件（否则崩了完全没线索）"""
    global _comfy_process, _started_by_us
    print("启动ComfyUI...")
    venv_pythonw = os.path.join(COMFY_DIR, ".venv", "Scripts", "pythonw.exe")
    venv_python = os.path.join(COMFY_DIR, ".venv", "Scripts", "python.exe")
    exe = venv_pythonw if os.path.isfile(venv_pythonw) else venv_python
    os.makedirs(os.path.dirname(BOOT_LOG), exist_ok=True)
    try:
        if os.path.getsize(BOOT_LOG) > 8 * 1024 * 1024:   # 别无限长
            os.replace(BOOT_LOG, BOOT_LOG + ".1")
    except Exception:
        pass
    logf = open(BOOT_LOG, "ab", buffering=0)
    try:
        logf.write(f"\n=== {time.strftime('%Y-%m-%d %H:%M:%S')} spawn {exe} ===\n"
                   .encode("utf-8", "replace"))
        _comfy_process = subprocess.Popen(
            [exe, "main.py"],
            cwd=COMFY_DIR,
            stdout=logf, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    finally:
        logf.close()
    _started_by_us = True
    _write_owner(_comfy_process.pid)


def _terminate_proc(wait=10):
    """结束进程并回收句柄与令牌。没有句柄（跨进程继承）时按 pid 处理。"""
    global _comfy_process
    p, _comfy_process = _comfy_process, None
    if p is not None:
        pid = p.pid
        try:
            if p.poll() is None:
                p.terminate()
                try:
                    p.wait(timeout=wait)
                except Exception:
                    _kill_pid(pid)
                    try:
                        p.wait(timeout=5)
                    except Exception:
                        pass
        except Exception:
            _kill_pid(pid)
        _clear_owner_if(pid)
        return
    pid = int(_read_owner().get("pid") or 0)
    if pid:
        _kill_pid(pid)
        _clear_owner_if(pid)


def _notice_once(key, msg):
    """同一条提示只打一次。

    ensure_comfyui() 每次提交都会走一遍（_queue 里调的），复用提示原本每页打印
    一次，200 页的批次日志里这行占掉 200 行，真正的报错被冲到很后面。
    """
    global _notices
    if key in _notices:
        return
    _notices.add(key)
    print(msg)


class ComfyLost(RuntimeError):
    """ComfyUI 进程没了（崩溃 / 被别的程序关掉 / 端口连不上）。

    必须和普通执行失败区分开：这一页本身没问题，是环境没了。批处理据此可以
    「重连后把这一页重排一次」；如果一律当页失败，一次闪崩就会让剩下几十页全部
    超时（它们排在死任务后面），整批报废。
    """


def _queue_busy():
    """ComfyUI 自己的队列里还有活吗——跨进程唯一可靠的「有人在用」信号"""
    try:
        raw = _local_open(
            f"http://{COMFY_HOST}:{COMFY_PORT}/queue", timeout=5).read()
        q = json.loads(raw)
    except Exception:
        return False
    return bool(q.get("queue_running")) or bool(q.get("queue_pending"))


def _wait_ready(timeout):
    global _started_by_us
    t0 = time.time()
    while time.time() - t0 < timeout:
        if _check_comfyui():
            print("ComfyUI已就绪")
            return True
        if _comfy_process is not None and _comfy_process.poll() is not None:
            code = _comfy_process.returncode
            tail = _boot_log_tail()
            _terminate_proc(wait=0)
            _started_by_us = False
            raise RuntimeError(f"ComfyUI 启动即退出(exit={code})。{tail}")
        time.sleep(2)
    tail = _boot_log_tail()
    with _spawn_lock:
        if _comfy_process is not None:
            _terminate_proc()
            _started_by_us = False
    raise RuntimeError(f"ComfyUI 启动超时({timeout}s)。{tail}")


def _probe_ready(seconds):
    """在 seconds 内轮询「HTTP 能应答」，不抛异常（与 _wait_ready 的区别）。"""
    t0 = time.time()
    while time.time() - t0 < seconds:
        if _check_comfyui():
            return True
        if _comfy_process is not None and _comfy_process.poll() is not None:
            return False
        time.sleep(1)
    return _check_comfyui()


def _probe_listen(seconds):
    """等刚 spawn 的进程把端口听上（或提前死掉）。

    这一步必须发生在「放开跨进程锁」之前：否则另一个进程会在我们已 spawn、
    但端口还没起来的缝隙里判定「没在跑」，然后再 spawn 一个。
    """
    t0 = time.time()
    while time.time() - t0 < seconds:
        if _port_listening():
            return True
        if _comfy_process is None or _comfy_process.poll() is not None:
            return False
        time.sleep(0.5)
    return _port_listening()


def start_comfyui(timeout=None):
    """确保有可用的 ComfyUI。

    所有权规则：
      1. 我们自己 spawn 的进程还活着  -> 归我们，复用；
      2. 端口有响应且令牌指向一个活着的 pid -> 归我们（跨进程继承），可后续关闭；
      3. 端口有响应但没有有效令牌   -> 用户手动开的，只借用，绝不关闭；
      4. 都没有                      -> 自己拉起，写令牌。
    旧实现只要「端口已经响应」就把 _started_by_us 抹成 False，导致第 2 张图开始
    （_queue 每次都调 ensure）就认定「这是用户开的」，自动关闭从此永不生效。
    """
    global _started_by_us
    timeout = BOOT_TIMEOUT_SEC if timeout is None else timeout
    with _spawn_lock:
        with _proc_lock():
            # ① 自己 spawn 的进程还活着
            if _proc_alive():
                _started_by_us = True
                if _check_comfyui():
                    return True
                # 活着但 HTTP 不回（加载卡住/显存抖动）。旧实现会一路落到
                # _wait_ready 白等满 timeout 才报「启动超时」，看不出真因。
                if _probe_ready(HUNG_PROBE_SEC):
                    return True
                print(f"ComfyUI 进程存活但 {HUNG_PROBE_SEC}s 内无响应，判定卡死，重启实例")
                _terminate_proc(wait=5)
                _started_by_us = False
            elif _comfy_process is not None:
                # 句柄已死：回收。此刻端口若有响应，那是别人（或残留）的实例
                _terminate_proc(wait=0)
                _started_by_us = False

            if _check_comfyui():
                info = _read_owner()
                pid = info.get("pid")
                if pid and _pid_alive(pid):
                    _started_by_us = True
                    _notice_once("reuse_own", f"复用本工具此前启动的 ComfyUI (pid={pid})")
                else:
                    _started_by_us = False
                    if info:
                        _clear_owner()   # 令牌指向的进程已死，是残留
                    _notice_once("reuse_other",
                                 "复用已在运行的 ComfyUI（非本工具启动，结束后不会关闭）")
                return True

            # 端口被占但没有 HTTP 响应：卡死的实例。再 spawn 必然 port in use，
            # 只会白等一轮然后吐一个看不出病因的 exit=1。
            if _port_listening():
                # 也可能是别人刚 spawn、正在加载。给一个宽限再下结论。
                if _probe_ready(HUNG_PROBE_SEC):
                    _started_by_us = bool(_read_owner().get("pid")
                                          and _pid_alive(_read_owner().get("pid")))
                    return True
                raise RuntimeError(
                    f"{COMFY_HOST}:{COMFY_PORT} 已被占用，但 /system_stats 无响应——"
                    f"疑似卡死的 ComfyUI（TCP 能连上，HTTP 永不回）。"
                    f"请用 netstat -ano | findstr :{COMFY_PORT} 找到 pid 后结束它，"
                    f"或改用其它端口。")
            _spawn()
            _probe_listen(BOOT_TIMEOUT_SEC)
    return _wait_ready(timeout)


class _busy(object):
    """标记「本进程有任务在跑」，空闲定时器到点时会因此顺延而不是硬关"""

    def __enter__(self):
        global _inflight
        with _state_lock:
            _inflight += 1
        return self

    def __exit__(self, *exc):
        global _inflight
        with _state_lock:
            _inflight = max(0, _inflight - 1)
        return False


def _cancel_timer():
    global _idle_timer
    with _state_lock:
        t, _idle_timer = _idle_timer, None
    if t:
        t.cancel()


def _schedule_shutdown(delay=None):
    """安排空闲关闭（重复调用会重置倒计时）"""
    global _idle_timer
    delay = IDLE_SHUTDOWN_SEC if delay is None else max(1, int(delay))
    with _state_lock:
        old, _idle_timer = _idle_timer, None
    if old:
        old.cancel()
    t = threading.Timer(delay, _on_idle_timeout)
    t.daemon = True
    with _state_lock:
        _idle_timer = t
    t.start()


def _on_idle_timeout():
    global _idle_timer
    with _state_lock:
        _idle_timer = None
    if not _started_by_us:
        return
    # 有任务在跑就顺延：这批可能是另一个进程在推进，靠 ComfyUI 队列判断
    if _inflight > 0 or _queue_busy():
        print("ComfyUI 仍有任务，关闭顺延")
        _schedule_shutdown()
        return
    _shutdown_comfyui()


def _shutdown_comfyui(force=False):
    """关闭归我们管的 ComfyUI；外部实例一律不碰"""
    global _started_by_us
    with _spawn_lock:
        # 与启动同一把跨进程锁：避免"A 正在 spawn"和"B 正在关"撞在一起
        # （B 关掉之后 A 以为实例还在，后续每页都超时）。退出路径只等 15s。
        with _proc_lock(timeout=15):
            return _shutdown_locked(force)


def _shutdown_locked(force=False):
    global _started_by_us
    if not _started_by_us:
        print("ComfyUI 不是本工具启动的，不关闭")
        return False
    if _inflight > 0 or _queue_busy():
        if force:
            # atexit 阶段强行关闭会打断另一个进程正在跑的一批（例如 GUI 被关掉
            # 时 batch_colorize 子进程还在补色）。宁可留着，也不要毁掉别人的任务。
            print("ComfyUI 仍有任务在跑，退出时不关闭（避免打断进行中的批次）")
            return False
        print("ComfyUI 仍有任务，关闭顺延")
        _schedule_shutdown()
        return False
    _cancel_timer()
    if not _check_comfyui():
        # 已经自己没了：只清理状态，别按可能被复用的 pid 去杀
        _terminate_proc(wait=0)
        _clear_owner()
        _started_by_us = False
        return True
    _terminate_proc()
    _clear_owner()
    _started_by_us = False
    print("ComfyUI已关闭")
    return True


def shutdown_now():
    """atexit：进程退出时兑现关闭承诺

    旧实现有两个致命点：① 倒计时是 daemon 线程，主进程一退定时器就被丢弃，关闭
    永远不执行；② atexit 无条件调用，导致「没勾选自动关闭」也会被杀掉。
    """
    if _keep_alive:
        if _started_by_us:
            print("ComfyUI 设为保持运行，退出时不关闭")
        return
    if not _started_by_us:
        return
    try:
        _shutdown_comfyui(force=True)
    except Exception as e:
        print(f"退出时关闭 ComfyUI 失败: {e}")


atexit.register(shutdown_now)


def ensure_comfyui():
    """确保ComfyUI就绪，并取消待执行的关闭倒计时"""
    _cancel_timer()
    _sweep_stale_inputs()
    return start_comfyui()


def done_comfyui():
    """一批任务跑完后调用：留 5 分钟宽限，本进程退出时立即兑现"""
    global _keep_alive
    # 上一批可能设过「保持运行」，这一批勾了自动关闭就要把它解除，
    # 否则 atexit 会因为 _keep_alive 而拒绝关闭，勾选框等于失效。
    _keep_alive = False
    if not _started_by_us:
        print("ComfyUI 不是本工具启动的，不自动关闭")
        return False
    print(f"ComfyUI 将在空闲 {IDLE_SHUTDOWN_SEC}s 后关闭；本进程退出时立即关闭")
    _schedule_shutdown()
    return True


def keep_comfyui_running():
    """明确要求：跑完不要关（未勾选自动关闭时必须调用）

    这是「不勾选 → ComfyUI 保持运行」这条承诺真正生效的地方：只靠不调
    done_comfyui 是不够的，因为 atexit 照样会把我们启动的实例杀掉。
    """
    global _keep_alive
    _keep_alive = True
    _cancel_timer()


def refresh_ownership():
    """重新对账「这台实例归不归我们管」。

    GUI 是长驻进程，ComfyUI 可能由它自己预热拉起，也可能是某个 batch_colorize
    子进程代它拉起（预热门失败等情况）。子进程退出后内存里的状态就断了，只能
    靠令牌（OWNER_FILE）重新认领，否则整批跑完根本关不掉。
    """
    global _started_by_us
    with _spawn_lock:
        if _proc_alive():
            _started_by_us = True
            return _started_by_us
        if _check_comfyui():
            pid = _read_owner().get("pid")
            _started_by_us = bool(pid and _pid_alive(pid))
        else:
            _started_by_us = False
    return _started_by_us


def comfy_state():
    """给 GUI/实验脚本看的只读状态快照"""
    return {
        "running": _check_comfyui(),
        "owned": _started_by_us,
        "keep_alive": _keep_alive,
        "inflight": _inflight,
        "has_handle": _proc_alive(),
        "owner_pid": _read_owner().get("pid"),
        "pid": _comfy_process.pid if _proc_alive() else None,
    }

def _failure_detail(history):
    """从 /history 里挖出真实报错。

    ComfyUI 把每个 prompt 的 status.messages 塞在 history 里，其中
    execution_error 条目带有 node_id / node_type / exception_message / traceback。
    原来只抛一句「ComfyUI执行错误」，等于把 OOM、权重缺失、输入名拼错全部揉成
    同一个不可诊断的黑箱——这是排查效率最大的杀手。
    """
    st = history.get("status") or {}
    msgs = st.get("messages") or []
    for item in reversed(msgs):
        try:
            event, data = item[0], item[1]
        except Exception:
            continue
        if event == "execution_interrupted":
            return f"被中断（node {data.get('node_id')} {data.get('node_type')}）"
        if event != "execution_error":
            continue
        node = f"{data.get('node_id')}:{data.get('node_type')}"
        exc_type = data.get("exception_type", "")
        exc_msg = (data.get("exception_message") or "").strip().splitlines()
        head = exc_msg[0] if exc_msg else ""
        detail = f"节点 {node} · {exc_type}: {head}"
        # OOM 单独标出来，方便上层决定是否降级重试
        blob = " ".join(exc_msg).lower()
        if "out of memory" in blob or "allocation" in blob:
            detail += " [OOM]"
        return detail
    if st.get("status_str") == "error":
        return "ComfyUI 报告失败但未给出 error 消息"
    return ""


def _http_error_body(e):
    """urllib 的 HTTPError 带响应体，/prompt 的 400 里就是 node_errors —— 必须读出来"""
    try:
        body = e.read().decode("utf-8", "replace")
    except Exception:
        return str(e)
    try:
        j = json.loads(body)
    except Exception:
        return body[:500]
    err = j.get("error") or {}
    lines = []
    if isinstance(err, dict) and err.get("message"):
        lines.append(f"{err.get('type','error')}: {err['message']}")
    elif isinstance(err, str):
        lines.append(err)
    for node_id, ne in (j.get("node_errors") or {}).items():
        for one in ne.get("errors", []):
            lines.append(f"节点 {node_id}({ne.get('class_type','?')}) "
                         f"{one.get('message')} — {one.get('details','')}".strip())
    return " | ".join(lines) or body[:500]


def _queue(workflow, max_retries=3):
    """提交工作流到ComfyUI，带重试"""
    ensure_comfyui()
    data = json.dumps({"prompt": workflow, "client_id": str(uuid.uuid4())}).encode()
    for attempt in range(max_retries):
        try:
            req = urllib.request.Request(f"http://{COMFY_HOST}:{COMFY_PORT}/prompt",
                data=data, headers={"Content-Type": "application/json"})
            return json.loads(_local_open(req, timeout=60).read())["prompt_id"]
        except urllib.error.HTTPError as e:
            # 400 是契约错误（节点名/输入名/取值非法），重试毫无意义，直接抛出可读原因
            detail = _http_error_body(e)
            if 400 <= e.code < 500:
                raise RuntimeError(f"提交被拒(HTTP {e.code}): {detail}")
            if attempt < max_retries - 1:
                print(f"提交失败，重试{attempt+1}/{max_retries}: {detail}")
                time.sleep(5)
            else:
                raise RuntimeError(f"提交失败(HTTP {e.code}): {detail}")
        except Exception as e:
            if attempt < max_retries - 1:
                print(f"提交失败，重试{attempt+1}/{max_retries}: {e}")
                time.sleep(5)
            else:
                raise RuntimeError(f"提交失败: {e}")

def _abort_job(pid):
    """把超时的任务从 ComfyUI 里撤掉，别让它拖着后面所有页。

    超时后如果只是本地抛异常，ComfyUI 那边照样在跑：后续每一页都排在这条死任务
    后面，表现为「从第 N 页开始全部超时」。所以先看 /queue 再决定怎么撤。
    """
    base = f"http://{COMFY_HOST}:{COMFY_PORT}"
    try:
        q = json.loads(_local_open(base + "/queue", timeout=5).read())
    except Exception:
        return
    running = [it[1] for it in (q.get("queue_running") or []) if len(it) > 1]
    pending = [it[1] for it in (q.get("queue_pending") or []) if len(it) > 1]
    if pid in pending:
        try:
            req = urllib.request.Request(base + "/queue",
                                         data=json.dumps({"delete": [pid]}).encode(),
                                         headers={"Content-Type": "application/json"})
            _local_open(req, timeout=10).read()
        except Exception:
            pass
    if pid in running:
        try:
            req = urllib.request.Request(base + "/interrupt", data=b"{}",
                                         headers={"Content-Type": "application/json"})
            _local_open(req, timeout=10).read()
        except Exception:
            pass


def clear_comfy_queue():
    """清空 ComfyUI 队列：撤掉排队中的任务 + 打断正在跑的那个。

    用途：用户点「取消补色」时只 kill 子进程是不够的——已经提交到 ComfyUI 的
    任务不受子进程生死影响，会继续跑完（13GB 模型、几十秒一页）。表现为「我明明
    取消了，显卡还在转，而且新任务排在那条后面要等它」。GUI 取消/超时收尾时必须
    调这个，否则取消只是个界面动作。

    返回撤掉的任务数（拿不到队列信息时返回 0）；失败不抛——清理是尽力而为，
    不能因为它让「取消」本身变成一次崩溃。
    """
    base = f"http://{COMFY_HOST}:{COMFY_PORT}"
    n = 0
    try:
        q = json.loads(_local_open(base + "/queue", timeout=5).read())
    except Exception:
        q = None
    if q is not None:
        pids = [it[1] for it in (q.get("queue_pending") or []) if len(it) > 1]
        running = [it[1] for it in (q.get("queue_running") or []) if len(it) > 1]
        n = len(pids) + len(running)
        if pids:
            try:
                req = urllib.request.Request(
                    base + "/queue", data=json.dumps({"delete": pids}).encode(),
                    headers={"Content-Type": "application/json"})
                _local_open(req, timeout=10).read()
            except Exception:
                pass
        if running:
            try:
                req = urllib.request.Request(base + "/interrupt", data=b"{}",
                                             headers={"Content-Type": "application/json"})
                _local_open(req, timeout=10).read()
            except Exception:
                pass
    return n


def _wait(pid, timeout=600):
    """等待完成，返回历史，超时抛出可诊断错误

    原来连接失败只是 sleep 后 continue，ComfyUI 掉线时会白等满整个 timeout，
    对外表现为「超时」，与「跑得慢」无法区分。这里区分两种情况：
    连续约 20s 连不上 -> 立刻报掉线；任务在跑但没结束 -> 继续等到 timeout。

    轮询间隔：1s。原来是 2s，任务完成的时刻在两次轮询之间均匀分布，平均要多等
    1s 才被发现；一页 45s 时不显眼，但整批 200 页就是白白 200s。本地 HTTP 轮询
    的开销可以忽略，所以这里直接收紧到 1s（掉线判据同步从 6 次改 18 次，
    保证「连续多久算掉线」这件事本身不变）。
    """
    t0 = time.time()
    dead_links = 0
    last_err = ""
    while True:
        elapsed = time.time() - t0
        if elapsed > timeout:
            _abort_job(pid)   # 先撤掉这条死任务，否则后续页全部排队超时
            raise RuntimeError(f"ComfyUI执行超时({timeout}s)，已尝试撤销任务 {pid}")
        try:
            h = json.loads(_local_open(
                f"http://{COMFY_HOST}:{COMFY_PORT}/history/{pid}", timeout=10).read())
            dead_links = 0
        except Exception as e:
            dead_links += 1
            last_err = str(e)
            if dead_links >= 18:  # 约 20s 内一次都没连上
                raise ComfyLost(f"ComfyUI 掉线（连续 {dead_links} 次连接失败：{last_err}）")
            time.sleep(1.5)
            continue
        if pid in h:
            return h[pid]
        time.sleep(1.0)

def _save_output(history):
    """从历史中提取输出图路径，并清理临时文件"""
    for _, o in history.get("outputs", {}).items():
        for im in o.get("images", []):
            src = os.path.join(COMFY_OUTPUT, im["filename"])
            if os.path.isfile(src):
                return src
    raise RuntimeError("ComfyUI未输出图片")

def _safe_rm(path):
    """删除单个文件，**任何失败都不许抛出去**。清理是尽力而为的收尾动作，
    绝不能因为它把整批任务打死。

    必须捕获 BaseException 而不是 Exception：环境里的删除保护在命中批量门槛后
    抛的是 SystemExit(1)，它继承自 BaseException 而非 Exception，
    用 except Exception 拦不住，会把进程直接掀掉（10-30 那轮就是跑到 23/38 被这样中断的）。
    """
    try:
        if path and os.path.isfile(path):
            os.remove(path)
            return True
    except BaseException:
        pass
    return False


def _cleanup_output(path):
    """删除ComfyUI output里的临时文件（失败忽略，见 _safe_rm）"""
    _safe_rm(path)

def _sweep_stale_inputs(max_age_sec=86400):
    """清理上次崩溃留下的临时输入图（只认 ct_ 前缀且超过 24 小时）。

    _cleanup_input 只在正常路径/异常路径的 finally 里跑；解释器被强杀、断电、
    或者像 09:5x 那几次「启动即崩」都不会走到 finally，输入目录会一直堆积。
    """
    global _swept
    if _swept:
        return
    _swept = True
    try:
        if not os.path.isdir(COMFY_INPUT):
            return
        now = time.time()
        for name in os.listdir(COMFY_INPUT):
            if not name.startswith("ct_"):
                continue
            p = os.path.join(COMFY_INPUT, name)
            try:
                if now - os.path.getmtime(p) > max_age_sec and os.path.isfile(p):
                    _safe_rm(p)
            except BaseException:
                pass
    except BaseException:
        pass


def _copy_input(img_path):
    """复制到ComfyUI input目录，用唯一前缀避免同名冲突"""
    ext = os.path.splitext(img_path)[1] or ".png"
    os.makedirs(COMFY_INPUT, exist_ok=True)
    uname = f"ct_{int(time.time())}_{uuid.uuid4().hex[:8]}{ext}"
    dst = os.path.join(COMFY_INPUT, uname)
    shutil.copy(img_path, dst)
    return uname

def _cleanup_input(fname):
    """删除input目录临时文件（失败忽略，见 _safe_rm）"""
    try:
        _safe_rm(os.path.join(COMFY_INPUT, fname))
    except BaseException:
        pass

def _ref_latent_size(w, h, resolution=0):
    """复刻 TextEncodeQwenImage21 的参考图缩放规则，算出它会用多大的 latent。

    节点源码（comfy_extras/nodes_qwen.py:155-160）：resolution>0 时按「面积
    resolution²、保持宽高比、宽高取 32 的倍数」缩放；resolution=0 时保持原尺寸
    但按 32 取整。写实流必须把输入图缩到**完全一样**的尺寸再 VAEEncode，否则
    latent 与条件里的参考图尺寸不一致，编辑模型的位移会直接变成整页错位。
    """
    if resolution and int(resolution) > 0:
        ratio = float(w) / float(h or 1)
        tw = round(math.sqrt(resolution * resolution * ratio) / 32) * 32
        th = round(math.sqrt(resolution * resolution / ratio) / 32) * 32
    else:
        tw = round(w / 32.0) * 32
        th = round(h / 32.0) * 32
    return max(32, int(tw)), max(32, int(th))


def colorize(img_path, seed=None, steps=None, resolution=0):
    """同步版上色（兼容旧调用）：提交 + 等待，返回 (输出路径, 耗时秒)。

    批量场景请直接用 submit_colorize() / wait_colorize() 做流水线，别用这个——
    它一次只占一个队列位，ComfyUI 等结果期间是空转的。
    """
    t0 = time.time()
    pid, temp_fname = submit_colorize(img_path, seed=seed, steps=steps,
                                      resolution=resolution)
    src = wait_colorize(pid, temp_fname)
    el = time.time() - t0
    return src, el


def submit_colorize(img_path, seed=None, steps=None, resolution=0):
    """只上传图片+提交工作流，返回 (pid, temp_fname)。
    配合 wait_colorize() 做流水线，让队列里永远有任务在跑。

    resolution 语义来自 TextEncodeQwenImage21（comfy_extras/nodes_qwen.py）：
      参考图会被缩放到「面积约 resolution × resolution 像素」、宽高取 32 的倍数，
      且 latent 尺寸 = 第一张参考图的尺寸。所以它同时决定输出分辨率与显存峰值。
      resolution=0 表示保持原图尺寸（只按 32 取整）。

    护栏：输出面积超过 MAX_LATENT_MP 直接拒绝。这不是保守——实测 1200×1800
    (2.16MP) 上色峰值 7.32GB / 可用 7.37GB，再往上就是 OOM，而不是变慢。
    """
    if seed is None:
        seed = random.randint(1, 2**31)
    if steps is None:
        steps = COLORIZE_STEPS
    resolution = int(resolution or 0)
    if resolution > 0:
        mp = (resolution / 1000.0) ** 2
        if mp > MAX_LATENT_MP:
            raise ValueError(
                f"目标分辨率过大：{resolution}px ≈ {mp:.2f}MP，"
                f"超过 8GB 卡的安全上限 {MAX_LATENT_MP}MP（会 OOM）")
    fname = _copy_input(img_path)

    wf = {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": DIT, "weight_dtype": "default"}},
        "11": {"class_type": "PathchSageAttentionKJ", "inputs": {
            "model": ["1", 0], "sage_attention": "auto", "allow_compile": False
        }},
        "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": TE, "type": "qwen_image"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": VAE}},
        "4": {"class_type": "LoadImage", "inputs": {"image": fname}},
        "5": {"class_type": "QwenImage21Cache", "inputs": {"model": ["11", 0], "device": "auto", "dtype": "default"}},
        "6": {"class_type": "TextEncodeQwenImage21", "inputs": {
            "clip": ["2", 0], "prompt": COLORIZE_PROMPT, "negative_prompt": "",
            "vae": ["3", 0], "resolution": resolution, "images.image_1": ["4", 0],
        }},
        "7": {"class_type": "KSampler", "inputs": {
            "model": ["5", 0], "seed": seed, "steps": steps, "cfg": COLORIZE_CFG,
            "sampler_name": "euler", "scheduler": "simple",
            "positive": ["6", 0], "negative": ["6", 1],
            "latent_image": ["6", 2], "denoise": 1.0,
        }},
        "8": {"class_type": "VAEDecode", "inputs": {"samples": ["7", 0], "vae": ["3", 0]}},
        "9": {"class_type": "SaveImage", "inputs": {"images": ["8", 0], "filename_prefix": "ct_color"}},
    }

    with _busy():
        pid = _queue(wf)
    return pid, fname

def _exec_seconds(history):
    """从 /history 的状态消息里取 ComfyUI **真实执行**时长（秒）。

    为什么不能用「提交→返回」当耗时：流水线里队列深度是 2，后提交的页会在
    ComfyUI 里排队，它等的就是前一页的运行时间。实测 0004 报 195.2s，其中
    约 150s 是排队、真实推理只有 45s 左右——用户据此判断「变慢了/参数变差了」
    完全是误读，而且调参时这一列根本不可比。

    ComfyUI 自己在 status.messages 里写了毫秒时间戳：
      ["execution_start", {"prompt_id":..., "timestamp": 1793271839236}]
      ["execution_success", {"prompt_id":..., "timestamp": 1793271940136}]
    取不到（老版本 / 被中断 / 结构变化）时返回 None，调用方负责回退。
    """
    try:
        msgs = ((history or {}).get("status") or {}).get("messages") or []
        ts = {}
        for m in msgs:
            if isinstance(m, (list, tuple)) and len(m) >= 2 and isinstance(m[1], dict):
                ts.setdefault(m[0], m[1].get("timestamp"))
        start = ts.get("execution_start")
        # 成功/报错/被中断都算「执行阶段结束」，否则失败页会取不到值
        end = (ts.get("execution_success") or ts.get("execution_error")
               or ts.get("execution_interrupted"))
        if start and end and end >= start:
            return (end - start) / 1000.0
    except Exception:
        pass
    return None


def _fill_timing(timing, history):
    """把真实执行耗时写进调用方传进来的 dict（timing["exec_s"]）。"""
    if isinstance(timing, dict):
        timing["exec_s"] = _exec_seconds(history)
    return timing


def wait_colorize(pid, temp_fname, timing=None):
    """等工作流跑完，下载结果，返回输出路径。

    timing：可选 dict，回填空后 timing["exec_s"] 是 ComfyUI 真实执行秒数
    （来源见 _exec_seconds），拿不到时是 None。
    """
    try:
        with _busy():
            h = _wait(pid)
        err = _failure_detail(h)
        if err:
            raise RuntimeError(f"ComfyUI执行错误：{err}")
        _fill_timing(timing, h)
        src = _save_output(h)
        return src
    finally:
        _cleanup_input(temp_fname)

def make_realistic(colorized_img_path, seed=None, denoise=None, strength=None, steps=None,
                   lora=None, lora2=None, lora2_strength=None, prompt=None,
                   resolution=0, cfg=None, use_ref=True, cache_device="auto"):
    """两阶段转写实：输入必须是上色后的彩色图，低denoise保持构图

    denoise 越低越保构图/文字/人脸，越高照片感越强但越容易重绘五官。
    默认取 config（0.35，实测这是「照片感」与「不毁字」的折中起点）。

    ⚠ 必须走 VAEEncode 的真 img2img，不能拿 TextEncodeQwenImage21 的 latent 输出：
       那个输出是 torch.zeros(...)（nodes_qwen.py:181，docstring 写着 "Empty latent"），
       上色流 denoise=1.0 用它恰好正确，但接 denoise<1 就等于「从纯噪声跑几步」。
       曾经的写实流就是这么接的：denoise 0.35 实际只跑 5 步 txt2img，参考图沦为软条件，
       输出必然是一片灰糊——人脸没有五官、文字没有字形，而且 denoise/LoRA 怎么调都
       一模一样（因为每次都是同样的噪声起点）。改用 VAEEncode 的输入 latent 之后，
       denoise 才真正表示「保留多少原图」。

    lora / lora2：写实 LoRA 与可选的「第二个 LoRA」（链式叠加）。
        第二个位置留给「无位移一致性」这类结构锁 LoRA——整页重绘时文字被改写成
        伪字形、五官被搬位置，很大一部分是编辑模型本身的位移倾向，靠调 denoise
        只能二选一（要么没照片感，要么结构乱），加一层一致性 LoRA 才有机会兼得。
    prompt：覆盖 REALISTIC_PROMPT（A/B 用）。
        ⚠ cfg=1.0 时 prompt 基本不起作用（负向条件被完全绕过，正向也只有一条），
        实测「强写实 prompt」和默认 prompt 跑出逐位相同的结果。要 prompt 真正生效
        必须同时把 cfg 提到 2.0~4.0。
    cfg：CFG 强度。None = 沿用 COLORIZE_CFG(1.0)。改 prompt 而不改 cfg 等于白改。
    use_ref：是否把输入图作为「参考图」塞进文本编码条件里（reference_latents）。
        True = 编辑模型的常规用法，参考图会把**画风**一起锁住——实测 denoise 0.55、
        cfg 3.5、强写实 prompt 下输出仍是动画平涂。要真正换画风得关掉它，只靠
        img2img 的 latent 提供结构，让 prompt 主导质感。
    resolution：与 colorize 同义；0 = 跟随参考图（唯一实测验证过的路径）。
        注意它同时决定 latent 尺寸，所以输入图必须缩到同一尺寸再编码。
    """
    if seed is None:
        seed = random.randint(1, 2**31)
    if denoise is None:
        denoise = REALISTIC_DENOISE
    if strength is None:
        strength = REALISTIC_STRENGTH
    if steps is None:
        steps = REALISTIC_STEPS
    if lora is None:
        lora = REALISTIC_LORA
    # lora="" / "none" 表示不挂写实 LoRA（排障用：用来区分「LoRA 与底模不匹配」
    # 和「整条 img2img 链路本身有问题」这两种完全不同的病因）
    use_lora = bool(lora) and str(lora).lower() not in ("none", "无", "-")
    if prompt is None:
        prompt = REALISTIC_PROMPT
    # 输入图必须先缩到「编码器会用的那个尺寸」再编码，否则 latent 与条件里的
    # 参考图尺寸不一致（nodes_qwen.py 的注释原话：any other size shifts the edit）
    try:
        from PIL import Image as _PILImage
        with _PILImage.open(colorized_img_path) as _im:
            _iw, _ih = _im.size
    except Exception as e:
        raise RuntimeError(f"读取写实输入图尺寸失败：{colorized_img_path}（{e}）")
    tw, th = _ref_latent_size(_iw, _ih, resolution)
    mp = (tw * th) / 1e6
    if mp > MAX_LATENT_MP:
        raise ValueError(
            f"写实目标分辨率过大：{tw}x{th} ≈ {mp:.2f}MP，"
            f"超过 8GB 卡的安全上限 {MAX_LATENT_MP}MP（会 OOM）")
    fname = _copy_input(colorized_img_path)
    # 注意 steps 的语义（comfy/samplers.py:1427 set_steps）：
    #   new_steps = int(steps / denoise); sigmas = sigmas[-(steps+1):]
    # 也就是说传进去的 steps 就是**实际执行步数**，denoise 只决定从 sigma 序列的
    # 哪一段开始。绝不能再自己除一次 denoise——那会把执行步数放大 1/denoise 倍
    # （15 步/0.35 变成 43 步），单页耗时从 26s 涨到 68s 却什么也没换来。
    total_steps = max(1, int(steps))

    wf = {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": DIT, "weight_dtype": "default"}},
        "11": {"class_type": "PathchSageAttentionKJ", "inputs": {
            "model": ["1", 0], "sage_attention": "auto", "allow_compile": False
        }},
        "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": TE, "type": "qwen_image"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": VAE}},
        "4": {"class_type": "LoadImage", "inputs": {"image": fname}},
    }
    model_src = ["11", 0]
    clip_src = ["2", 0]
    if use_lora:
        wf["10"] = {"class_type": "LoraLoader", "inputs": {
            "model": ["11", 0], "clip": ["2", 0],
            "lora_name": lora, "strength_model": strength, "strength_clip": strength
        }}
        model_src, clip_src = ["10", 0], ["10", 1]
    # 第二个 LoRA 链在第一个之后（可选的「一致性/结构锁」层）
    if lora2:
        s2 = float(lora2_strength if lora2_strength is not None else 0.6)
        wf["12"] = {"class_type": "LoraLoader", "inputs": {
            "model": model_src, "clip": clip_src,
            "lora_name": lora2, "strength_model": s2, "strength_clip": s2,
        }}
        model_src, clip_src = ["12", 0], ["12", 1]
    wf.update({
        "5": {"class_type": "QwenImage21Cache", "inputs": {"model": model_src,
                                                           "device": cache_device,
                                                           "dtype": "default"}},
        "6": {"class_type": "TextEncodeQwenImage21", "inputs": {
            "clip": clip_src, "prompt": prompt, "negative_prompt": "",
            "vae": ["3", 0], "resolution": int(resolution or 0), "images.image_1": ["4", 0],
        }} if use_ref else {
            "class_type": "TextEncodeQwenImage21",
            "inputs": {"clip": clip_src, "prompt": prompt, "negative_prompt": "",
                       "resolution": 0},
        },
        # 真 img2img 的起点：把输入图编码成 latent。缺了这两个节点，KSampler 拿到的
        # 就是 "6" 的全零 latent，denoise<1 变成「从噪声跑几步」，整页必成灰糊。
        "13": {"class_type": "ImageScale", "inputs": {
            "image": ["4", 0], "upscale_method": "lanczos",
            "width": tw, "height": th, "crop": "disabled",
        }},
        "14": {"class_type": "VAEEncode", "inputs": {"pixels": ["13", 0], "vae": ["3", 0]}},
        "7": {"class_type": "KSampler", "inputs": {
            "model": ["5", 0], "seed": seed, "steps": total_steps,
            "cfg": float(cfg if cfg is not None else COLORIZE_CFG),
            "sampler_name": "euler", "scheduler": "simple",
            "positive": ["6", 0], "negative": ["6", 1],
            "latent_image": ["14", 0], "denoise": denoise,
        }},
        "8": {"class_type": "VAEDecode", "inputs": {"samples": ["7", 0], "vae": ["3", 0]}},
        "9": {"class_type": "SaveImage", "inputs": {"images": ["8", 0], "filename_prefix": "ct_real"}},
    })

    t0 = time.time()
    try:
        with _busy():
            pid = _queue(wf)
            h = _wait(pid)
        el = time.time() - t0
        err = _failure_detail(h)
        if err:
            raise RuntimeError(f"ComfyUI执行错误：{err}")
        src = _save_output(h)
        return src, el
    finally:
        _cleanup_input(fname)


def _krea2_encode_nodes(wf, encode, clip_src, vae_src, img_src, prompt, ref_method,
                        vl_size=None):
    """生成 Krea2 的 conditioning 子图，返回 (positive_src, negative_src, latent_src)。

    两种编码节点的差别只有参考图的摆放方式：
      - ostris：参考图按面积缩到 ≤1024²、宽高比不变，尺寸与输出无关
      - easy  ：参考图按输出尺寸 crop 对齐，并额外塞 concat_latent_image
    对 Krea2 而言 system/user 前缀会被文本编码器整段剥掉（comfy/text_encoders/
    krea2.py:template_end），所以 easy 节点那套 Qwen-Edit 模板文案不起作用。
    """
    if encode == "easy":
        wf["6"] = {"class_type": "Easy_QwenEdit2509", "inputs": {
            "clip": clip_src, "vae": vae_src,
            "image1": img_src, "latent_image": img_src,
            "auto_resize": "crop", "vl_size": int(vl_size or KREA2_VL_SIZE),
            "prompt": prompt,
            "system_prompt": "",
        }}
        pos, neg, lat = ["6", 0], ["6", 1], ["6", 2]
    else:
        wf["6"] = {"class_type": "TextEncodeKrea2OstrisEdit", "inputs": {
            "clip": clip_src, "vae": vae_src, "prompt": prompt, "image1": img_src,
        }}
        # 该节点只出正向；negative 必须显式零化（不能让 KSampler 复用正向）
        wf["20"] = {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["6", 0]}}
        pos, neg, lat = ["6", 0], ["20", 0], ["14", 0]
    if ref_method:
        wf["8"] = {"class_type": "FluxKontextMultiReferenceLatentMethod",
                   "inputs": {"conditioning": pos, "reference_latents_method": ref_method}}
        wf["9"] = {"class_type": "FluxKontextMultiReferenceLatentMethod",
                   "inputs": {"conditioning": neg, "reference_latents_method": ref_method}}
        pos, neg = ["8", 0], ["9", 0]
    return pos, neg, lat


def check_krea2_assets(force=False):
    """确认 Krea2 的四个模型文件都在盘上，返回缺失项列表（空 = 齐全）。

    为什么要有这道检查：文件缺失时 ComfyUI 给的报错是
    `Value not in list: unet_name: 'Krea2\\xxx.safetensors'`——既不说该放哪个目录，
    也不是启动时报，而是排队轮到这个节点才炸（整批可能已经跑掉十几页）。
    模型文件被误删/误移过一次之后，这里是唯一能在开跑前拦住的地方。
    只在「齐全」时缓存结果：文件补回来后要能立刻恢复正常，不能记着旧的缺失结论。
    """
    global _KREA2_ASSETS
    if _KREA2_ASSETS is not None and not force:
        return _KREA2_ASSETS
    missing = []
    for sub, name in (("diffusion_models", KREA2_DIT), ("text_encoders", KREA2_TE),
                      ("vae", KREA2_VAE), ("loras", KREA2_LORA)):
        # config 里的名字用的是 Windows 反斜杠子目录（如 Krea2\xxx.safetensors），
        # 直接 os.path.join 在非 Windows 或混用分隔符时会拼错，统一拆成段再拼。
        rel = str(name or "").replace("\\", "/").lstrip("/")
        p = os.path.join(COMFY_DIR, "models", sub, *rel.split("/"))
        if not os.path.isfile(p):
            missing.append((sub, name, p))
    if not missing:
        _KREA2_ASSETS = []
    return missing


def check_krea2_node(encode=None):
    """确认编码节点在 ComfyUI 里已注册，返回 (ok, 节点名)；连不上返回 (None, 名)。

    默认编码切成 easy 之后必须有这道检查：插件没装或节点改名时，ComfyUI 要等
    排到那个节点才报 `Node not found: Easy_QwenEdit2509`——第一页已经废了，
    而且报错看不出是「环境缺插件」还是「这张图有问题」。
    连不上 ComfyUI（还没起来）时返回 None：那不是缺失，别误报。
    """
    encode = str(encode or KREA2_ENCODE or "ostris").lower()
    name = ("Easy_QwenEdit2509" if encode == "easy"
            else "TextEncodeKrea2OstrisEdit")
    try:
        raw = _local_open(f"http://{COMFY_HOST}:{COMFY_PORT}/object_info/{name}",
                          timeout=5).read()
        return bool(json.loads(raw).get(name)), name
    except Exception:
        return None, name


def make_realistic_krea2(colorized_img_path, seed=None, steps=None, cfg=None,
                         lora=None, strength=None, prompt=None, resolution=0,
                         encode=None, refine=None, refine_steps=None,
                         refine_denoise=None, refine_scale=None,
                         kv_cache=None, ref_method="index_timestep_zero",
                         denoise=None, vl_size=None):
    """Krea2 「漫转真」重画：编辑模型 + Anything2Real LoRA（**同步版**）。

    工作流本体在 `submit_realistic_krea2()` 里，这里只是「提交 + 等待」的包装，
    返回 (输出路径, 耗时秒)。A/B 脚本（experiments/k2_ab.py）与一次性调用走这里；
    批量处理请直接用 submit/wait 做流水线，别用这个（一次只占一个队列位）。

    ⚠ 这里曾经被改坏过：函数体只剩参数解析和显存护栏，**没有构造工作流、
    也没有 return**，调用方拿到 None（A/B 脚本 `p, el = ...` 直接 TypeError，
    而且异常被 except 吃掉后只显示 FAIL，看不出是函数被截断了）。
    两处实现同一套工作流还容易漂移，所以同步版一律委托给 submit 版，
    不再自己拼图——参数与护栏的唯一出处都在 submit_realistic_krea2。

    与 make_realistic（Qwen 低 denoise img2img）的本质区别：
      这里 denoise 固定 1.0，原图内容全部经 reference_latents 注入。所以不存在
      「denoise 调到 0.95 还是动画味」那个天花板——画风由 LoRA 决定。

    代价（必须清楚）：
      - 参考图只给内容/版面，不给逐像素。文字是**重画**出来的，不是贴回去的，
        字形一定会有出入；能不能读只能靠 8 步采样和 LoRA 本身的学力。
      - 13.1GB fp8 底模放不进 8GB 显存，ComfyUI 会逐层换出，单页耗时远高于
        Qwen 链路（实测见 logs）。
    """
    t0 = time.time()
    pid, temp_fname = submit_realistic_krea2(
        colorized_img_path, seed=seed, steps=steps, cfg=cfg, lora=lora,
        strength=strength, prompt=prompt, resolution=resolution, encode=encode,
        refine=refine, refine_steps=refine_steps, refine_denoise=refine_denoise,
        refine_scale=refine_scale, kv_cache=kv_cache, ref_method=ref_method,
        denoise=denoise, vl_size=vl_size)
    src = wait_realistic_krea2(pid, temp_fname)
    return src, time.time() - t0


def submit_realistic_krea2(colorized_img_path, seed=None, steps=None, cfg=None,
                         lora=None, strength=None, prompt=None, resolution=0,
                         encode=None, refine=None, refine_steps=None,
                         refine_denoise=None, refine_scale=None,
                         kv_cache=None, ref_method="index_timestep_zero",
                         denoise=None, vl_size=None):
    """Krea2 提交：只上传图片+提交工作流，返回 (pid, temp_fname)。"""
    _missing = check_krea2_assets()
    if _missing:
        raise RuntimeError(
            "Krea2 模型文件缺失：" +
            "、".join(f"{sub}/{name}" for sub, name, _ in _missing) +
            "。请确认文件放在 ComfyUI/models/ 对应子目录下（路径见 config.KREA2_*），"
            "缺失时 ComfyUI 只会在执行到该节点时报 'Value not in list'")
    if seed is None:
        seed = random.randint(1, 2**31)
    if steps is None:
        steps = KREA2_STEPS
    if cfg is None:
        cfg = KREA2_CFG
    if lora is None:
        lora = KREA2_LORA
    if strength is None:
        strength = KREA2_LORA_STRENGTH
    if prompt is None:
        prompt = KREA2_PROMPT
    if encode is None:
        encode = KREA2_ENCODE
    if refine is None:
        refine = KREA2_REFINE
    if refine_steps is None:
        refine_steps = KREA2_REFINE_STEPS
    if refine_denoise is None:
        refine_denoise = KREA2_REFINE_DENOISE
    if refine_scale is None:
        refine_scale = KREA2_REFINE_SCALE
    if kv_cache is None:
        kv_cache = KREA2_KV_CACHE
    if denoise is None:
        denoise = KREA2_DENOISE
    if vl_size is None:
        vl_size = KREA2_VL_SIZE
    denoise = max(0.05, min(1.0, float(denoise)))
    use_lora = bool(lora) and str(lora).lower() not in ("none", "无", "-")

    try:
        from PIL import Image as _PILImage
        with _PILImage.open(colorized_img_path) as _im:
            _iw, _ih = _im.size
    except Exception as e:
        raise RuntimeError(f"读取写实输入图尺寸失败：{colorized_img_path}（{e}）")
    tw, th = _ref_latent_size(_iw, _ih, resolution)
    mp = (tw * th) / 1e6
    if mp > MAX_LATENT_MP:
        # 跟随原图（KREA2_RESOLUTION=0）时不能像显式指定那样直接拒绝：那等于
        # 「原图稍微大一点就整页失败」，而大页恰恰是最常见的。降到安全上限并
        # 告警——降质换不崩，且用户能从日志看见是哪一页被降了。
        k = math.sqrt(MAX_LATENT_MP / mp)
        tw = max(32, int(round(tw * k / 32) * 32))
        th = max(32, int(round(th * k / 32) * 32))
        mp = (tw * th) / 1e6
        print(f"[WARN] Krea2 目标 {mp:.2f}MP 超过 8GB 卡安全上限 {MAX_LATENT_MP}MP，"
              f"已降采样到 {tw}x{th}", flush=True)
    scale = float(refine_scale or 1.0)
    if refine and scale > 1.0 and mp * scale * scale > MAX_LATENT_MP:
        print(f"[WARN] 精修放大 {scale}x 后 {mp * scale * scale:.2f}MP 超过 "
              f"{MAX_LATENT_MP}MP，自动降为同尺寸精修", flush=True)
        scale = 1.0

    fname = _copy_input(colorized_img_path)

    # SageAttention 常开（社区原版没有这一节，是后加的提速补丁，单页省十几秒）
    wf = {
        "1": {"class_type": "UNETLoader",
              "inputs": {"unet_name": KREA2_DIT, "weight_dtype": "default"}},
        "21": {"class_type": "PathchSageAttentionKJ", "inputs": {
            "model": ["1", 0], "sage_attention": "auto", "allow_compile": False
        }},
        "2": {"class_type": "CLIPLoader",
              "inputs": {"clip_name": KREA2_TE, "type": "krea2", "device": "default"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": KREA2_VAE}},
        "4": {"class_type": "LoadImage", "inputs": {"image": fname}},
        "13": {"class_type": "ImageScale", "inputs": {
            "image": ["4", 0], "upscale_method": "lanczos",
            "width": tw, "height": th, "crop": "disabled",
        }},
        "14": {"class_type": "VAEEncode", "inputs": {"pixels": ["13", 0], "vae": ["3", 0]}},
    }
    model_src = ["21", 0]
    if use_lora:
        wf["5"] = {"class_type": "LoraLoaderModelOnly", "inputs": {
            "model": model_src, "lora_name": lora, "strength_model": float(strength),
        }}
        model_src = ["5", 0]
    wf["15"] = {"class_type": "Krea2OstrisEditModelPatch", "inputs": {
        "model": model_src, "kv_cache": bool(kv_cache),
    }}

    pos, neg, lat = _krea2_encode_nodes(
        wf, encode, ["2", 0], ["3", 0], ["13", 0], prompt, ref_method,
        vl_size=vl_size)

    wf["10"] = {"class_type": "KSampler", "inputs": {
        "model": ["15", 0], "seed": seed, "steps": max(1, int(steps)),
        "cfg": float(cfg), "sampler_name": KREA2_SAMPLER,
        "scheduler": KREA2_SCHEDULER,
        "positive": pos, "negative": neg,
        "latent_image": lat, "denoise": denoise,
    }}
    final_lat = ["10", 0]
    wf["11"] = {"class_type": "VAEDecode", "inputs": {"samples": final_lat, "vae": ["3", 0]}}
    out_src = ["11", 0]

    if refine:
        cur = out_src
        if abs(scale - 1.0) > 1e-6:
            wf["16"] = {"class_type": "ImageScaleBy", "inputs": {
                "image": cur, "upscale_method": "lanczos", "scale_by": scale,
            }}
            cur = ["16", 0]
        wf["17"] = {"class_type": "VAEEncode", "inputs": {"pixels": cur, "vae": ["3", 0]}}
        wf["18"] = {"class_type": "KSampler", "inputs": {
            # 这一段是 hires 精修（解码→放大→重编码），不是社区工作流里的东西，
            # 默认关闭（config.KREA2_REFINE=False），只在 --krea2-refine on 时才出现。
            "model": ["15", 0], "seed": seed, "steps": max(1, int(refine_steps)),
            "cfg": float(cfg), "sampler_name": KREA2_REFINE_SAMPLER,
            "scheduler": KREA2_SCHEDULER,
            "positive": pos, "negative": neg,
            "latent_image": ["17", 0], "denoise": float(refine_denoise),
        }}
        wf["19"] = {"class_type": "VAEDecode", "inputs": {"samples": ["18", 0], "vae": ["3", 0]}}
        out_src = ["19", 0]

    wf["12"] = {"class_type": "SaveImage",
                "inputs": {"images": out_src, "filename_prefix": "ct_k2"}}

    with _busy():
        pid = _queue(wf)
    return pid, fname

def community_workflow_prompt(img_name, seed=None, prompt=None):
    """K2 漫转真 V3 工作流（用户下载的整合包原文件）→ ComfyUI API 图。

    图存在 workflows/k2_v3_api.json，节点编号与原 JSON 一致，只转写了 mode=0 的
    17 个启用节点（SeedVR2 组在原作者保存状态里就是旁路）。
    采样参数一律照抄：首采 347 = 8 步 euler/simple/denoise 1，
    二采 343 = 4 步 er_sde/denoise 0.18，中间 346 放大 1.2 倍；
    编码 345 Easy_QwenEdit2509 crop/vl 384；输入先过 349 缩到 1.5MP。
    这里只做三件事：
      1. 换输入图文件名（351）
      2. 注入 seed（347/343 两处共用一个）与 prompt（345）
      3. 底模 358 换成本机已有的文件（工作流指定 Krea2-ultra_v16_int8 本机没有）
    """
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "workflows", "k2_v3_api.json")
    with open(path, encoding="utf-8") as f:
        wf = {k: v for k, v in json.load(f).items() if not k.startswith("_")}
    wf["351"]["inputs"]["image"] = img_name
    if prompt is not None:
        wf["345"]["inputs"]["prompt"] = prompt
    if seed is not None:
        wf["347"]["inputs"]["seed"] = int(seed)
        wf["343"]["inputs"]["seed"] = int(seed)
    wf["358"]["inputs"]["unet_name"] = KREA2_DIT
    return wf


def submit_community_krea2(img_path, seed=None, prompt=None):
    """按 K2 V3 工作流原样提交，返回 (pid, temp_fname)。"""
    _missing = check_krea2_assets()
    if _missing:
        raise RuntimeError("Krea2 模型文件缺失：" +
                           "、".join(f"{sub}/{name}" for sub, name, _ in _missing))
    fname = _copy_input(img_path)
    wf = community_workflow_prompt(fname, seed=seed,
                                   prompt=KREA2_PROMPT if prompt is None else prompt)
    with _busy():
        pid = _queue(wf)
    return pid, fname


def wait_realistic_krea2(pid, temp_fname, timing=None):
    """Krea2 等待：等工作流跑完，下载结果，返回输出路径。

    timing：同 wait_colorize，回填 timing["exec_s"]（真实执行秒数）。
    """
    try:
        with _busy():
            h = _wait(pid, timeout=3600)
        err = _failure_detail(h)
        if err:
            raise RuntimeError(f"ComfyUI执行错误：{err}")
        _fill_timing(timing, h)
        src = _save_output(h)
        return src
    finally:
        _cleanup_input(temp_fname)


def submit_upscale(img_path, scale=2, tile_size=512, vae_tile_size=1024, seed=42):
    """VOSR2 提交：只上传图片+提交工作流，返回 (pid, temp_fname)。"""
    try:
        scale_i = int(round(float(scale)))
    except (TypeError, ValueError):
        scale_i = 2
    scale_i = max(1, scale_i)

    fname = _copy_input(img_path)

    wf = {
        "1": {"class_type": "LoadImage", "inputs": {"image": fname}},
        "2": {"class_type": "VOSR2ModelLoader", "inputs": {"model": "VOSR2", "dtype": "bf16"}},
        "3": {"class_type": "VOSR2Upscale", "inputs": {
            "model": ["2", 0], "image": ["1", 0],
            "upscale": scale_i, "seed": seed, "color_alignment": "wavelet",
            "tile_size": int(tile_size), "tile_overlap": 32,
            "vae_tile_size": int(vae_tile_size), "vae_tile_overlap": 32,
        }},
        "4": {"class_type": "SaveImage", "inputs": {"images": ["3", 0], "filename_prefix": "ct_up"}},
    }

    with _busy():
        pid = _queue(wf)
    return pid, fname

def wait_upscale(pid, temp_fname, timing=None):
    """VOSR2 等待：等工作流跑完，下载结果，返回输出路径。

    timing：同 wait_colorize，回填 timing["exec_s"]（真实执行秒数）。
    """
    try:
        with _busy():
            h = _wait(pid, timeout=1800)
        err = _failure_detail(h)
        if err:
            raise RuntimeError(f"ComfyUI执行错误：{err}")
        _fill_timing(timing, h)
        src = _save_output(h)
        return src
    finally:
        _cleanup_input(temp_fname)

def upscale(img_path, scale=2, tile_size=512, vae_tile_size=1024, seed=42):
    """VOSR2超分（同步版本，兼容旧调用）"""
    t0 = time.time()
    pid, temp_fname = submit_upscale(img_path, scale=scale,
                                       tile_size=tile_size,
                                       vae_tile_size=vae_tile_size,
                                       seed=seed)
    src = wait_upscale(pid, temp_fname)
    el = time.time() - t0
    return src, el
