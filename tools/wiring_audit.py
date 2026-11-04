# -*- coding: utf-8 -*-
"""GUI <-> 后端 契约审计工具（静态，不需要 ComfyUI 在线）

它回答四个问题，全部基于 AST + 真实正则模拟，而非猜测：
  1. GUI 到底把哪些 --flag 发给了 batch_colorize.py？分别在哪个函数、哪几行？
  2. batch_colorize.py 收了哪些参数，哪些收了但从不读（死参数），
     哪些只被 makedirs 这类"看起来用了"的操作碰过（惰性参数）？
  3. 后端 print 的 [PROGRESS] 标记，GUI 到底能结构化解析哪几个、只显示哪几个、丢弃哪几个？
  4. GUI 里声明的 Tk 变量，有多少从来没被 .get() 读过（死控件）？

用法：
    python tools/wiring_audit.py                  # 打印报告
    python tools/wiring_audit.py --json out.json  # 同时落盘 JSON
    python tools/wiring_audit.py --strict         # 有 CRITICAL 时退出码 1

退出码：0 = 无 CRITICAL；1 = 存在 CRITICAL（参数拼错 / 引用的脚本不存在）
"""
import argparse
import ast
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GUI = os.path.join(ROOT, "comic_downloader_gui.py")
BATCH = os.path.join(ROOT, "batch_colorize.py")
CORE = os.path.join(ROOT, "core.py")

# 给进度样本填空用的占位值，顺序对应 f-string 里的 {} 个数
FILLERS = ["1/2", "0001.png", "12.3", "2"]

# 后端支持但 GUI 有意不发的参数：给理由，避免它们每次都被算成「漏接」，
# 把真正的漏接淹在噪声里。新增这里之前先确认「有意」是真的有意。
INTENTIONAL_PARAMS = {
    "--auto-shutdown":
        "GUI 是长驻进程，跨部复用同一 ComfyUI 实例；逐部关会让每部都冷启动",
    "--only-files":
        "GUI 按整目录补色，逐页清单与续跑由后端 .colorized.json 自己决定",
    "--upscale-tile":
        "8GB 卡默认分块已够用；仅在命令行做显存排障时手动调",
    "--upscale-vae-tile":
        "同上，只在命令行排障时手动调",
    "--post-whiten":
        "白点归一化默认常开（config.POSTPROC_WHITEN=1.0），实测幂等且不伤彩色区；"
        "GUI 不做开关，需要关掉只在命令行排障时用",
}


def _read(path):
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def _src_lines(path):
    with open(path, "r", encoding="utf-8") as f:
        return f.readlines()


def _const_str(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _norm_regex(s):
    """把源码里的原始正则字面量还原成可匹配的形式：\\[PROGRESS\\] -> [PROGRESS]"""
    return s.replace("\\[", "[").replace("\\]", "]").replace("\\\\", "\\")


class FuncIndex:
    def __init__(self, tree):
        self.spans = []
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.spans.append((node.lineno, node.end_lineno or node.lineno, node.name))

    def of(self, lineno):
        best = None
        for start, end, name in self.spans:
            if start <= lineno <= end:
                if best is None or (end - start) < (best[1] - best[0]):
                    best = (start, end, name)
        return best[2] if best else "<module>"


def parent_map(tree):
    parents = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[child] = node
    return parents


# ----------------------------------------------------------------- 1. GUI 发送面
def gui_emitted_flags(tree):
    idx = FuncIndex(tree)
    merged = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            targets, value = node.targets, node.value
        elif isinstance(node, ast.AugAssign):
            targets, value = [node.target], node.value
        else:
            continue
        if not isinstance(value, (ast.List, ast.Tuple)):
            continue
        if "cmd" not in [t.id for t in targets if isinstance(t, ast.Name)]:
            continue
        flags = [c for c in (_const_str(e) for e in value.elts) if c and c.startswith("--")]
        if not flags:
            continue
        key = idx.of(node.lineno)
        slot = merged.setdefault(key, {"func": key, "lines": [], "flags": []})
        slot["lines"].append(node.lineno)
        slot["flags"].extend(flags)
    for v in merged.values():
        v["line"] = min(v["lines"])
        v["flags"] = list(dict.fromkeys(v["flags"]))
    return sorted(merged.values(), key=lambda x: x["line"])


# ------------------------------------------------- 2. 后端 argparse 声明 / 消费
def backend_args(tree_batch):
    parents = parent_map(tree_batch)
    declared = []
    for node in ast.walk(tree_batch):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                and node.func.attr == "add_argument" and node.args:
            s = _const_str(node.args[0])
            if s and s.startswith("--"):
                declared.append({"flag": s, "line": node.lineno,
                                 "attr": s.lstrip("-").replace("-", "_")})

    usage = {d["attr"]: [] for d in declared}
    for node in ast.walk(tree_batch):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) \
                and node.value.id == "args" and node.attr in usage:
            # 往上找最近一次调用，判断是不是 makedirs 这类"惰性消费"
            ctx, cur = "read", node
            for _ in range(4):
                cur = parents.get(cur)
                if cur is None:
                    break
                if isinstance(cur, ast.Call) and isinstance(cur.func, ast.Attribute):
                    ctx = cur.func.attr
                    break
            usage[node.attr].append({"line": node.lineno, "ctx": ctx})

    for d in declared:
        uses = usage.get(d["attr"], [])
        d["uses"] = uses
        if not uses:
            d["consumed"] = False
            d["inert"] = False
        elif all(u["ctx"] == "makedirs" for u in uses):
            d["consumed"] = True
            d["inert"] = True   # 只建目录，从不写文件
        else:
            d["consumed"] = True
            d["inert"] = False
    return declared


# ----------------------------------------------------------- 3. 进度标记对应关系
def progress_emitters(paths):
    out = []
    for p in paths:
        tree = ast.parse(_read(p))
        lines = _src_lines(p)
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                    and node.func.id == "print"):
                continue
            text = None
            for a in node.args:
                if isinstance(a, ast.Constant) and isinstance(a.value, str) and "[PROGRESS]" in a.value:
                    text = a.value
                    break
                if isinstance(a, ast.JoinedStr):
                    s = "".join(v.value if isinstance(v, ast.Constant) else "{}" for v in a.values)
                    if "[PROGRESS]" in s:
                        text = s
                        break
            if not text:
                continue
            body = text.replace("[PROGRESS]", "").strip()
            out.append({
                "file": os.path.basename(p),
                "line": node.lineno,
                "text": text.strip(),
                "token": body.split()[0] if body else "",
                "src": lines[node.lineno - 1].strip()[:110],
            })
    return out


def _sample_from(text):
    """把 f-string 模板填成一条真实可能出现的行"""
    parts = text.split("{}")
    out, i = parts[0], 0
    for p in parts[1:]:
        out += FILLERS[i % len(FILLERS)] + p
        i += 1
    return out


def progress_matchers(gui_tree):
    """GUI 侧真正用于识别的正则与子串关键字（含转义还原），标注所在函数"""
    idx = FuncIndex(gui_tree)
    regexes, substrings = [], []
    for node in ast.walk(gui_tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                and node.func.attr in ("search", "match", "fullmatch", "findall", "compile"):
            for a in node.args:
                s = _const_str(a)
                if s and "[PROGRESS]" in _norm_regex(s):
                    regexes.append({"line": node.lineno, "func": idx.of(node.lineno),
                                    "pattern": _norm_regex(s)})
        if isinstance(node, ast.Compare) and isinstance(node.left, ast.Constant) \
                and isinstance(node.left.value, str):
            s = node.left.value
            if s.startswith("[PROGRESS]") or any(k in s for k in ("done", "model_ready", "error")):
                substrings.append({"line": node.lineno, "func": idx.of(node.lineno),
                                   "pattern": s})
    return regexes, substrings


def progress_coverage(emitters, regexes, substrings, shows_any):
    """三态判定：结构化解析 / 仅原样显示 / 完全丢弃"""
    rows = []
    for e in emitters:
        sample = _sample_from(e["text"])
        structured = False
        for m in regexes:
            try:
                if re.search(m["pattern"], sample):
                    structured = True
                    break
            except re.error:
                continue
        if not structured:
            for m in substrings:
                if m["pattern"] in sample:
                    structured = True
                    break
        state = "STRUCT" if structured else ("SHOW" if shows_any else "DROP")
        rows.append({
            "token": e["token"], "text": e["text"], "file": e["file"], "line": e["line"],
            "sample": sample, "state": state,
        })
    return rows


# ------------------------------------------------------------- 4. Tk 变量死活
def tk_vars(tree):
    defined, used = {}, set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
            fn = node.value.func
            name = fn.attr if isinstance(fn, ast.Attribute) else (fn.id if isinstance(fn, ast.Name) else "")
            if name in ("StringVar", "BooleanVar", "IntVar", "DoubleVar"):
                for t in node.targets:
                    if isinstance(t, ast.Attribute):
                        defined.setdefault(t.attr, node.lineno)
        # getattr(self, "xxx_var") 也是真实读取：防御性写法不该被判成死控件
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
                and node.func.id == "getattr" and len(node.args) >= 2:
            s = _const_str(node.args[1])
            if s:
                used.add(s)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                and node.func.attr in ("get", "set", "trace_add", "trace") \
                and isinstance(node.func.value, ast.Attribute):
            used.add(node.func.value.attr)
    return defined, {k: v for k, v in defined.items() if k not in used}


# --------------------------------------------------------- 5. 外部文件存在性
def external_refs(tree):
    refs = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            t = node.targets[0]
            if isinstance(t, ast.Name) and isinstance(node.value, ast.Constant):
                val = node.value.value
                if isinstance(val, str) and (":\\" in val or val.lower().endswith((".py", ".ps1", ".exe"))):
                    refs.append({"name": t.id, "value": val, "line": node.lineno,
                                 "exists": os.path.exists(val)})
    return refs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", default="")
    ap.add_argument("--strict", action="store_true")
    args = ap.parse_args()

    gui_tree = ast.parse(_read(GUI))
    batch_tree = ast.parse(_read(BATCH))

    sites = gui_emitted_flags(gui_tree)
    declared = backend_args(batch_tree)
    decl_map = {d["flag"]: d for d in declared}

    emitters = progress_emitters([BATCH, CORE])
    regexes, substrings = progress_matchers(gui_tree)
    shows_any = any(isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                    and n.func.attr == "startswith" for n in ast.walk(gui_tree))
    coverage = progress_coverage(emitters, regexes, substrings, shows_any)

    tv_defined, tv_dead = tk_vars(gui_tree)
    refs = external_refs(gui_tree)

    W = 78
    print("=" * W)
    print("GUI -> 后端 契约审计")
    print("=" * W)

    print("\n[1] GUI 的命令行构造点")
    for s in sites:
        print(f"  {s['func']}()  行 {s['lines']}  发 {len(s['flags'])} 个参数")
        print(f"      {', '.join(s['flags'])}")

    all_sent = set()
    for s in sites:
        all_sent |= set(s["flags"])

    print("\n[2] 参数真伪矩阵  (GUI 发送 × 后端消费)")
    print(f"  {'参数':<22}{'发送':<6}{'消费':<6}判定")
    print("  " + "-" * 62)
    verdicts = []
    for flag in sorted(all_sent | set(decl_map)):
        sent = flag in all_sent
        d = decl_map.get(flag)
        consumed = bool(d and d["consumed"])
        inert = bool(d and d.get("inert"))
        if flag not in decl_map:
            v, kind = "CRITICAL 后端无此参数", "CRITICAL"
        elif sent and consumed and inert:
            v, kind = "INERT 只被 makedirs 碰过，不写文件", "INERT"
        elif sent and consumed:
            v, kind = "LIVE", "LIVE"
        elif sent and not consumed:
            v, kind = "DEAD 后端收了但从不读", "DEAD"
        elif not sent and consumed:
            note = INTENTIONAL_PARAMS.get(flag)
            if note:
                v, kind = "INTENT 有意不暴露 — " + note, "INTENT"
            else:
                v, kind = "ORPHAN 后端支持但 GUI 从不发", "ORPHAN"
        else:
            v, kind = "DEAD 双方都不通", "DEAD"
        verdicts.append({"flag": flag, "sent": sent, "consumed": consumed,
                         "kind": kind, "verdict": v})
        print(f"  {flag:<22}{'是' if sent else '否':<6}{'是' if consumed else '否':<6}{v}")

    print("\n[3] [PROGRESS] 标记：后端发出 vs GUI 处理")
    print(f"  {'标记':<18}{'来源':<22}{'处理'}")
    print("  " + "-" * 56)
    for c in coverage:
        label = {"STRUCT": "结构化解析", "SHOW": "仅原样显示", "DROP": "完全丢弃"}[c["state"]]
        print(f"  {c['token']:<18}{c['file'] + ':' + str(c['line']):<22}{label}")
    print(f"\n  GUI 侧识别规则 {len(regexes)} 条正则 + {len(substrings)} 条子串：")
    for m in regexes[:12]:
        print(f"    line {m['line']:<6} [{m.get('func','')}]  {m['pattern']}")
    for m in substrings[:12]:
        print(f"    line {m['line']:<6} [{m.get('func','')}]  {m['pattern']!r}")

    print(f"\n[4] Tk 变量存活  (声明 {len(tv_defined)} 个)")
    if tv_dead:
        print(f"  从未被读取（死控件）{len(tv_dead)} 个：")
        for k, v in sorted(tv_dead.items(), key=lambda x: x[1]):
            print(f"    line {v:<6} self.{k}")
    else:
        print("  无死控件")

    print("\n[5] 外部文件引用")
    for r in refs:
        if r["value"].lower().endswith((".ps1", ".py", ".exe")) or "pipeline" in r["value"]:
            print(f"  {r['name']:<24}{'OK' if r['exists'] else 'MISSING <-- CRITICAL':<22}{r['value']}")

    crit = [v for v in verdicts if v["kind"] == "CRITICAL"]
    missing = [r for r in refs if not r["exists"] and r["value"].lower().endswith((".ps1", ".py"))]
    stats = {k: sum(1 for v in verdicts if v["kind"] == k)
             for k in ("LIVE", "INERT", "DEAD", "ORPHAN", "INTENT", "CRITICAL")}
    stats["dropped"] = sum(1 for c in coverage if c["state"] == "DROP")
    stats["show_only"] = sum(1 for c in coverage if c["state"] == "SHOW")
    stats["dead_tk_vars"] = len(tv_dead)
    stats["missing_files"] = len(missing)

    print("\n" + "=" * W)
    print(f"汇总：LIVE {stats['LIVE']} · INERT {stats['INERT']} · DEAD {stats['DEAD']} · "
          f"ORPHAN {stats['ORPHAN']} · INTENT {stats['INTENT']} · CRITICAL {stats['CRITICAL']} | "
          f"进度标记 仅显示 {stats['show_only']} / 丢弃 {stats['dropped']} | "
          f"死控件 {stats['dead_tk_vars']} | 缺失文件 {stats['missing_files']}")
    print("=" * W)

    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump({"sites": sites, "verdicts": verdicts, "progress": coverage,
                       "dead_tk_vars": tv_dead, "external_refs": refs, "summary": stats},
                      f, ensure_ascii=False, indent=2)
        print(f"JSON -> {args.json}")

    return 1 if (args.strict and (crit or missing)) else 0


if __name__ == "__main__":
    sys.exit(main())
