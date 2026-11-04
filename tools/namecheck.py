# -*- coding: utf-8 -*-
"""极简未定义名检查（替代 pyflakes，本机没有）。

只做一件事：把全模块里「任何地方被绑定过的名字」（函数名/参数/赋值/import/
except as/global）收集成白名单，再找出只被读取、从未绑定的 Name。它对作用域是
宽松的（可能漏报，不会误报），正好用来抓 _CZ_SUMMARY_RE 这类拼错/漏定义——
这类错误 py_compile 查不出来，只会在跑到那一行时炸 NameError。

跑法：python tools/namecheck.py comic_downloader_gui.py batch_colorize.py core.py
"""
import ast
import builtins
import sys


def collect_bound(tree):
    bound = set(dir(builtins)) | {"__file__", "__name__", "__doc__", "__package__"}
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            bound.add(n.name)
        elif isinstance(n, ast.Name) and isinstance(n.ctx, (ast.Store, ast.Del)):
            bound.add(n.id)
        elif isinstance(n, ast.arg):
            bound.add(n.arg)
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            for a in n.names:
                bound.add((a.asname or a.name).split(".")[0])
        elif isinstance(n, ast.ExceptHandler) and n.name:
            bound.add(n.name)
        elif isinstance(n, ast.Global):
            bound.update(n.names)
    return bound


def check(path):
    with open(path, encoding="utf-8") as f:
        src = f.read()
    tree = ast.parse(src, filename=path)
    star = any(isinstance(n, ast.ImportFrom)
               and any(a.name == "*" for a in n.names)
               for n in ast.walk(tree))
    bound = collect_bound(tree)
    if star:
        # from x import * 会引入看不见的名字，本检查失去意义
        return [], True
    bad = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id not in bound:
            bad.append((n.lineno, n.id))
    return bad, False


def main():
    files = sys.argv[1:]
    if not files:
        files = ["comic_downloader_gui.py", "batch_colorize.py", "core.py"]
    total = 0
    for p in files:
        bad, star = check(p)
        if star:
            print(f"{p}: 跳过（含 import *，无法静态判定）")
            continue
        if bad:
            total += len(bad)
            print(f"{p}: {len(bad)} 处可疑")
            for ln, name in bad:
                print(f"  line {ln}: {name}")
        else:
            print(f"{p}: ok")
    return 1 if total else 0


if __name__ == "__main__":
    sys.exit(main())
