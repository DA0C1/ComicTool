# -*- coding: utf-8 -*-
"""ComfyUI 启停机制回归测试（不需要 GPU、不需要真 ComfyUI、不启动真实例）。

用一个假 HTTP 服务模拟 /system_stats 与 /queue，用一个 sleep 子进程冒充
ComfyUI 的进程 pid。覆盖此前实测出的四个缺陷：

  A 外部实例（用户手动开的）永远不该被关
  B 反复 ensure 不能把"归我们管"这个身份抹掉   <- 旧实现第二次调用就抹掉了
  C 未勾选自动关闭时，进程退出也不能杀实例      <- 旧实现 atexit 无条件杀
  D 队列里还有活时，空闲定时器必须顺延而不是硬关

跑法：python tools/test_lifecycle.py
"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import core  # noqa: E402

PASS, FAIL = [], []


def check(name, ok, detail=""):
    (PASS if ok else FAIL).append(name)
    print(f"{'PASS' if ok else 'FAIL'} {name}  {detail}")


class FakeComfy(BaseHTTPRequestHandler):
    busy = False

    def do_GET(self):
        if self.path.startswith("/system_stats"):
            body = b'{"system": {"comfyui_version": "fake"}}'
        elif self.path.startswith("/queue"):
            q = {"queue_running": ([[0, "fake", {}, {}, []]] if FakeComfy.busy else []),
                 "queue_pending": []}
            body = json.dumps(q).encode()
        else:
            body = b"{}"
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def free_port():
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def spawn_dummy():
    """冒充 ComfyUI 的进程：活着但不做任何事"""
    return subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def alive(pid):
    return core._pid_alive(pid)


def reset(owned=False, owner_pid=None, keep_alive=False, busy=False):
    core._cancel_timer()
    core._comfy_process = None
    core._started_by_us = owned
    core._keep_alive = keep_alive
    core._inflight = 0
    FakeComfy.busy = busy
    core._clear_owner()
    if owner_pid:
        core._write_owner(owner_pid)


def wait_dead(pid, timeout=8.0):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if not alive(pid):
            return True
        time.sleep(0.2)
    return False


def main():
    port = free_port()
    core.COMFY_HOST = "127.0.0.1"
    core.COMFY_PORT = port
    srv = HTTPServer(("127.0.0.1", port), FakeComfy)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    time.sleep(0.3)
    core.OWNER_FILE = os.path.join(tempfile.mkdtemp(prefix="ct_owner_"), ".comfy_owner.json")

    # ---------- A. 外部实例：只借用，绝不关 ----------
    reset()
    d_ext = spawn_dummy()
    ok = core.start_comfyui(timeout=5)
    check("A1 借用在跑的实例", ok is True)
    check("A2 无令牌时判定为非自有", core._started_by_us is False, str(core.comfy_state()))
    core.shutdown_now()
    check("A3 退出时不杀外部实例", alive(d_ext.pid))
    d_ext.kill()

    # ---------- B. 令牌指向活进程：认定自有，且反复 ensure 不丢身份 ----------
    d_own = spawn_dummy()
    reset(owner_pid=d_own.pid)
    ok = core.start_comfyui(timeout=5)
    check("B1 继承所有者身份", ok is True and core._started_by_us is True,
          str(core.comfy_state()))
    for _ in range(4):
        core.ensure_comfyui()
    check("B2 反复 ensure 身份不变", core._started_by_us is True)   # 旧实现此处变 False
    core._shutdown_comfyui(force=True)
    check("B3 自有实例可关闭", wait_dead(d_own.pid))
    check("B4 关闭后令牌清理", not os.path.isfile(core.OWNER_FILE))
    core._started_by_us = False

    # ---------- C. keep_alive：退出不杀 ----------
    d_keep = spawn_dummy()
    reset(owner_pid=d_keep.pid)
    core.start_comfyui(timeout=5)
    core.keep_comfyui_running()
    core.shutdown_now()
    check("C1 keep_alive 时退出不杀", alive(d_keep.pid))            # 旧实现此处被杀
    core._keep_alive = False
    core._shutdown_comfyui(force=True)
    check("C2 解除 keep_alive 后可关", wait_dead(d_keep.pid))

    # ---------- D. 队列有活时顺延 ----------
    d_busy = spawn_dummy()
    reset(owned=True, owner_pid=d_busy.pid, busy=True)
    core._on_idle_timeout()
    check("D1 队列忙时顺延不关", alive(d_busy.pid))
    check("D2 顺延后会重建定时器", core._idle_timer is not None)
    core._cancel_timer()
    FakeComfy.busy = False
    core._on_idle_timeout()
    check("D3 空闲到点真的关", wait_dead(d_busy.pid))

    # ---------- E. 本进程在跑任务时也不许关 ----------
    d_inf = spawn_dummy()
    reset(owned=True, owner_pid=d_inf.pid)
    with core._busy():
        core._on_idle_timeout()
        check("E1 inflight>0 时顺延", alive(d_inf.pid))
    core._cancel_timer()
    core._on_idle_timeout()
    check("E2 inflight 归零后关闭", wait_dead(d_inf.pid))

    # ---------- F. 过期令牌：视为外部，并清理残留 ----------
    reset(owner_pid=999999)
    ok = core.start_comfyui(timeout=5)
    check("F1 过期令牌不算自有", ok is True and core._started_by_us is False)
    check("F2 残留令牌被清理", not os.path.isfile(core.OWNER_FILE))

    # ---------- G. 关闭幂等：没有实例时不报错 ----------
    srv.shutdown()
    time.sleep(0.3)
    core._started_by_us = True
    core._comfy_process = None
    core._clear_owner()
    try:
        r = core._shutdown_comfyui(force=True)
        check("G1 实例已消失时关闭不抛错", r is True)
    except Exception as e:
        check("G1 实例已消失时关闭不抛错", False, repr(e))

    # ---------- H. 端口被占但 HTTP 不回（卡死实例）要立刻报准病因 ----------
    import socket as _socket
    hung = _socket.socket()
    hung.setsockopt(_socket.SOL_SOCKET, _socket.SO_REUSEADDR, 1)
    hung.bind(("127.0.0.1", 0))
    hung.listen(8)                     # 只手握不回 HTTP，模拟卡死的 ComfyUI
    hung_port = hung.getsockname()[1]
    core.COMFY_PORT = hung_port
    core._started_by_us = False
    core._comfy_process = None
    core._clear_owner()
    try:
        core.start_comfyui(timeout=3)
        check("H1 卡死端口应报错", False, "没有抛异常")
    except RuntimeError as e:
        check("H1 卡死端口应报错", "已被占用" in str(e), str(e)[:60])
    hung.close()

    # ---------- I. 自己起的实例「活着但不响应」要判卡死并重启，不能白等满超时 ----------
    # 模拟：句柄指向一个活着的哑进程，端口上没人应答。旧实现会一路走到
    # _wait_ready，白等满 BOOT_TIMEOUT_SEC(240s) 才报「启动超时」。
    core.COMFY_PORT = free_port()          # 这个端口没人监听
    d_hung = spawn_dummy()
    core._cancel_timer()
    core._started_by_us = True
    core._comfy_process = d_hung
    core._clear_owner()
    core.HUNG_PROBE_SEC = 2                # 把 30s 的判定窗口压到 2s
    spawned = []
    orig_spawn = core._spawn
    core._spawn = lambda: spawned.append(1)   # 不真的去拉 ComfyUI
    t_hung = time.time()
    try:
        core.start_comfyui(timeout=3)
    except RuntimeError:
        pass                                # 假 spawn 之后 _wait_ready 必然超时
    elapsed = time.time() - t_hung
    check("I1 卡死实例被判定并重启", bool(spawned), f"spawn 调用 {len(spawned)} 次")
    check("I2 卡死进程被结束", wait_dead(d_hung.pid, timeout=5))
    check("I3 没有白等满 240s", elapsed < 20, f"耗时 {elapsed:.1f}s")
    core._spawn = orig_spawn
    core._comfy_process = None
    core._started_by_us = False

    # ---------- J. 跨进程启动锁：另一个进程持锁时，本进程必须等而不是直接放行 ----------
    core.LOCK_FILE = os.path.join(tempfile.mkdtemp(prefix="ct_lock_"), ".comfy_spawn.lock")
    holder = subprocess.Popen(
        [sys.executable, "-c",
         "import sys,time;sys.path.insert(0,%r);import core;"
         "core.LOCK_FILE=%r;"
         "l=core._proc_lock(timeout=5);l.__enter__();"
         "print('held',flush=True);time.sleep(6)" % (ROOT, core.LOCK_FILE)],
        stdout=subprocess.PIPE, text=True)
    holder.stdout.readline()               # 等到子进程真的持锁
    t_lock = time.time()
    lk = core._proc_lock(timeout=1)
    with lk:
        pass
    waited = time.time() - t_lock
    check("J1 他进程持锁时会等待", waited >= 0.9, f"等待 {waited:.1f}s")
    check("J2 等不到锁不阻塞调用方", waited < 3, f"等待 {waited:.1f}s")
    holder.kill()

    print(f"\nlifecycle: {len(PASS)}/{len(PASS) + len(FAIL)} passed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
