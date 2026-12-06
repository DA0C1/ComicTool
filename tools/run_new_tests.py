# -*- coding: utf-8 -*-
"""新增功能测试统一入口：一次跑完 A/B/C 三个套件并汇总。

用法（在 E:\\ComicTool 下）
    python tools/run_new_tests.py            # 全部跑
    python tools/run_new_tests.py html       # 只跑名字里含 html 的套件

约束
    不需要 GUI、不需要 ComfyUI、不联网、不碰真实漫画目录：
    每个套件都在自己的 tempfile.mkdtemp() 里造夹具，跑完即删。
    退出码 0 = 无 FAIL（SKIP 不影响退出码），1 = 有 FAIL。

套件清单
    tools/test_html_reader.py      B HTML 三版本阅读器
    tools/test_library_organize.py C 系列自动归类 + 撤销
    tools/test_version_lifecycle.py D 残缺判定 / 清理回收 / 相似度判重（未落地时整体 SKIP）
"""

import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "tools")

SUITES = [
    ("B HTML 阅读器", "test_html_reader.py"),
    ("C 系列归类", "test_library_organize.py"),
    ("D 版本生命周期", "test_version_lifecycle.py"),
]

_SUMMARY = re.compile(r"SUMMARY passed=(\d+) failed=(\d+) skipped=(\d+)")


def run_one(path):
    """跑一个套件，返回 (passed, failed, skipped, 输出文本)。"""
    try:
        r = subprocess.run([sys.executable, path], capture_output=True, text=True,
                           cwd=ROOT, encoding="utf-8", errors="replace", timeout=900)
    except Exception as e:
        return 0, 1, 0, "无法运行 %s: %s" % (path, e)
    text = (r.stdout or "") + (("\n[stderr]\n" + r.stderr) if (r.stderr or "").strip() else "")
    m = _SUMMARY.search(text)
    if not m:
        detail = text.strip().splitlines()[-5:]
        return 0, 1, 0, text + "\n(没解析到 SUMMARY 行，退出码 %s)\n%s" % (
            r.returncode, "\n".join(detail))
    return int(m.group(1)), int(m.group(2)), int(m.group(3)), text


def main(argv):
    keyword = (argv[1] if len(argv) > 1 else "").strip().lower()
    picked = [(name, f) for name, f in SUITES
              if not keyword or keyword in f.lower() or keyword in name.lower()]
    if not picked:
        print("没有匹配的套件：%r" % keyword)
        return 2

    print("=" * 72)
    print("ComicTool 新增功能测试  |  根目录 %s" % ROOT)
    print("=" * 72)

    total = [0, 0, 0]
    rows = []
    fail_lines = []
    for name, fname in picked:
        path = os.path.join(TOOLS, fname)
        print("\n---- %s  (%s) ----" % (name, fname))
        p, f, s, text = run_one(path)
        # 只回显失败/跳过和汇总，避免刷屏；需要全量看就单独跑该套件
        for line in text.splitlines():
            if line.startswith(("FAIL", "SKIP", "SUMMARY", "N passed")):
                print(line)
        rows.append((name, p, f, s))
        total[0] += p
        total[1] += f
        total[2] += s
        if f:
            fail_lines.append((name, [ln for ln in text.splitlines() if ln.startswith("FAIL")]))

    print("\n" + "=" * 72)
    print("%-22s %8s %8s %8s" % ("套件", "passed", "failed", "skipped"))
    for name, p, f, s in rows:
        print("%-22s %8d %8d %8d" % (name, p, f, s))
    print("-" * 72)
    print("%-22s %8d %8d %8d" % ("合计", total[0], total[1], total[2]))
    print("=" * 72)

    if fail_lines:
        print("\n失败明细：")
        for name, lines in fail_lines:
            print("  [%s]" % name)
            for ln in lines:
                print("    " + ln)
        print("\n结论：%d 条断言失败，需要修（源码 Bug 交工程师，测试写错的自修）" % total[1])
        return 1
    print("\n结论：全部通过（%d 项断言，%d 项跳过）" % (total[0], total[2]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
