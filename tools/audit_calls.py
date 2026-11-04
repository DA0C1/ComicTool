# -*- coding: utf-8 -*-
"""静态审计：三类「只在特定分支才炸、而且炸了也常被吞掉」的缺陷。

  1) 函数调用与定义不匹配（TypeError）
  2) 用了但从没定义过的全局名（NameError）
  3) 对模块级名字做 `+=` 却漏写 global（UnboundLocalError）

外加一条本项目特有的契约检查：`_emit("status"/"log", ...)` 的 payload 必须是
(文本, 颜色) 二元组——只传裸字符串时界面会只显示一个字符，且不报错。

这些缺陷在 Tk 工程里最难靠人工发现：GUI 的异常常被 worker 的 except 吞成一行日志。

用法： python tools/audit_calls.py comic_downloader_gui.py
退出码：0 无问题 / 1 有问题
"""
import ast
import builtins
import io
import os
import sys


def collect_funcs(tree):
    """name -> 若干 FunctionDef（同名可能有多处定义）"""
    out = {}
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            out.setdefault(n.name, []).append(n)
    return out


def param_info(fn):
    a = fn.args
    pos = [x.arg for x in a.posonlyargs] + [x.arg for x in a.args]
    ndef = len(a.defaults)
    kwonly = [x.arg for x in a.kwonlyargs]
    kwonly_required = [x.arg for x, d in zip(a.kwonlyargs, a.kw_defaults) if d is None]
    return pos, ndef, kwonly, kwonly_required, a.vararg is not None, a.kwarg is not None


def check_call(call, defs, is_method):
    """返回问题描述列表"""
    fn = call.func
    name = fn.attr if isinstance(fn, ast.Attribute) else (
        fn.id if isinstance(fn, ast.Name) else None)
    if not name or name not in defs:
        return []
    # 同名多定义时取「最宽松」的那个签名，宁漏报不误报
    candidates = defs[name]
    problems = None
    for d in candidates:
        pos, ndef, kwonly, kwreq, has_var, has_kw = param_info(d)
        if is_method:
            pos = pos[1:]
        bounds = len(pos) - ndef       # 必填位置参数个数
        npos = len(call.args)
        inferred = any(isinstance(a, ast.Starred) for a in call.args)
        kws = [k.arg for k in call.keywords if k.arg]

        errs = []
        if not inferred:
            if npos > len(pos) and not has_var:
                errs.append(f"位置实参 {npos} 个 > 形参 {len(pos)} 个")
            if npos < bounds:
                missing = pos[npos:bounds]
                covered = [m for m in missing if m in kws]
                if len(covered) < len(missing):
                    errs.append("缺少必填参数 " + ",".join(
                        m for m in missing if m not in covered))
        if any(k.arg is None for k in call.keywords):
            errs.append("使用了 ** 展开（无法静态校验）")
        else:
            allowed = set(pos[bounds:]) | set(pos[:bounds]) | set(kwonly)
            for k in kws:
                if k not in allowed and not has_kw:
                    errs.append(f"未知关键字参数 {k!r}")
        if not errs:
            return []
        if problems is None:
            problems = errs
    return problems or []


BUILTINS = set(dir(builtins)) | {"__file__", "__name__", "__doc__", "__package__"}


def _star_import_names(tree, base_dir):
    """解析 `from X import *`：把 X 模块的顶层名也当成已定义。

    不做这一步，core.py 里所有 config 常量（DIT/VAE/COLORIZE_CFG…）都会被报成
    「未定义」——46 条全噪声，真问题会被埋掉。
    """
    names = set()
    for n in ast.walk(tree):
        if not isinstance(n, ast.ImportFrom):
            continue
        if not any(a.name == "*" for a in n.names):
            continue
        mod = n.module or ""
        cand = os.path.join(base_dir, mod.replace(".", os.sep) + ".py")
        if not os.path.isfile(cand):
            continue
        try:
            sub = ast.parse(io.open(cand, encoding="utf-8").read())
        except Exception:
            continue
        for node in sub.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                names.add(node.name)
            elif isinstance(node, ast.Assign):
                for t in node.targets:
                    if isinstance(t, ast.Name):
                        names.add(t.id)
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                names.add(node.target.id)
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                for a in node.names:
                    if a.name != "*":
                        names.add((a.asname or a.name).split(".")[0])
    return names


def module_defined(tree):
    names = set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(n.name)
        elif isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
            names.add(n.id)
        elif isinstance(n, ast.arg):
            names.add(n.arg)
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            for a in n.names:
                names.add((a.asname or a.name).split(".")[0])
        elif isinstance(n, ast.ExceptHandler) and n.name:
            names.add(n.name)
        elif isinstance(n, ast.Global):
            names.update(n.names)
    return names


def check_global_missing(tree):
    """找出「对模块级名字做 += / -= 但漏写 global」的函数。

    `x += 1` 等价于 `x = x + 1`，读在前。没声明 global 时 Python 会把 x 绑成
    局部变量，于是读的那一步就抛 UnboundLocalError。这类错误极度隐蔽：
      · 若写在 try 里，会被同一函数的 except 吞成「一次失败重试」；
      · 若写在 except 里，会直接冲出函数，让调用方把整页当成拉取失败。
    实测就是这样：备选接口轮换（P2-34）因为漏了一个 global，从来没生效过。
    """
    module_names = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            module_names.add(node.name)
        elif isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name):
                    module_names.add(t.id)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            module_names.add(node.target.id)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for a in node.names:
                if a.name != "*":
                    module_names.add((a.asname or a.name).split(".")[0])
        elif isinstance(node, ast.Try):
            pass

    out = []
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        declared = set()
        for n in ast.walk(fn):
            if isinstance(n, ast.Global):
                declared.update(n.names)
        # 该函数内所有赋值位置（用于排除「先赋值再 +=」的合法写法）
        stored = {}
        for n in ast.walk(fn):
            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
                stored.setdefault(n.id, []).append(n.lineno)
            elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n is not fn:
                stored.setdefault(n.name, []).append(n.lineno)
        for n in ast.walk(fn):
            if not isinstance(n, ast.AugAssign):
                continue
            tgt = n.target
            if not isinstance(tgt, ast.Name):
                continue
            name = tgt.id
            if name not in module_names or name in declared:
                continue
            earlier = [ln for ln in stored.get(name, []) if ln < n.lineno]
            if earlier:
                continue          # 函数内先赋值过，是局部变量，不算错
            out.append((n.lineno, "全局",
                        f"{name}：对模块级名字做了 {type(n.op).__name__} 但没有 global"))
    return out


def _own_nodes(fn):
    """只遍历函数自身的节点，不下钻到嵌套函数/类/lambda 内部。"""
    stack = list(fn.body)
    while stack:
        n = stack.pop()
        yield n
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        stack.extend(ast.iter_child_nodes(n))


def _module_level_names(tree):
    names = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name):
                    names.add(t.id)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for a in node.names:
                if a.name != "*":
                    names.add((a.asname or a.name).split(".")[0])
    return names


def check_local_uninit(tree):
    """找出「对从未赋值过的局部名字做 += / -=」——必抛 UnboundLocalError。

    与 check_global_missing 互补：那条查的是「模块级名字漏写 global」，
    这条查的是「函数里根本没人给它赋过值」。

    实测案例：_manager_colorize_run 里 ok_pages / fail_dirs 只有 `+=`，没有
    `= 0`。第一个目录跑完就抛 UnboundLocalError，worker 线程直接死掉、永远
    发不出 done 消息——进度窗停在「[1/N]」一动不动，GPU 其实白跑，用户只会
    以为卡死。这类错误静态一眼能看出来，运行时却要真跑一次补色才暴露。
    """
    module_names = _module_level_names(tree)
    out = []
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        args = fn.args
        bound = {a.arg for a in list(args.posonlyargs) + list(args.args)
                 + list(args.kwonlyargs)}
        if args.vararg:
            bound.add(args.vararg.arg)
        if args.kwarg:
            bound.add(args.kwarg.arg)
        # `x += 1` 的 target 本身也是 Name(Store)，不能拿它证明「x 已被赋值」，
        # 否则这类 bug 一个都查不出来（自己的赋值证明自己初始化过）。
        aug_ids = {id(n.target) for n in _own_nodes(fn)
                   if isinstance(n, ast.AugAssign)}
        for n in _own_nodes(fn):
            if isinstance(n, (ast.Global, ast.Nonlocal)):
                # nonlocal 挂在**外层**函数名下，这里只负责别把它当本地未初始化。
                # 外层到底有没有赋值是另一回事（真正的 UnboundLocal 仍会在外层报）。
                bound.update(n.names)
            elif isinstance(n, (ast.Import, ast.ImportFrom)):
                for a in n.names:
                    bound.add((a.asname or a.name).split(".")[0])
            elif isinstance(n, ast.ExceptHandler) and n.name:
                bound.add(n.name)
            elif (isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)
                  and id(n) not in aug_ids):
                bound.add(n.id)
        for n in _own_nodes(fn):
            if not isinstance(n, ast.AugAssign) or not isinstance(n.target, ast.Name):
                continue
            name = n.target.id
            if name in bound or name in module_names:
                continue
            out.append((n.lineno, "未初始化",
                        f"{name}：函数内对 {name} 做 {type(n.op).__name__}，"
                        f"但从未赋值（会抛 UnboundLocalError）"))
    return out


def check_emit_payload(tree):
    """`_emit("status"/"log", ...)` 的 payload 必须是 (文本, 颜色) 二元组。

    _flush_loop 直接按 payload[0] / payload[1] 解包。若某个调用点只传了裸字符串，
    解出来的就是「第一个字符」和「第二个字符」，界面只显示一个字——
    不报错、不崩、极难察觉。
    """
    out = []
    for n in ast.walk(tree):
        if not isinstance(n, ast.Call):
            continue
        f = n.func
        if not (isinstance(f, ast.Attribute) and f.attr == "_emit"):
            continue
        if len(n.args) < 2:
            out.append((n.lineno, "_emit", "参数不足 2 个"))
            continue
        kind = n.args[0]
        if not (isinstance(kind, ast.Constant) and kind.value in ("status", "log")):
            continue
        if isinstance(n.args[1], ast.Tuple) or len(n.args) >= 3:
            continue
        out.append((n.lineno, "_emit",
                    f"{kind.value} 的 payload 不是 (文本, 颜色) 二元组：{ast.unparse(n.args[1])[:50]}"))
    return out


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else "comic_downloader_gui.py"
    src = io.open(path, encoding="utf-8").read()
    tree = ast.parse(src)
    defs = collect_funcs(tree)

    issues = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Call):
            is_method = isinstance(n.func, ast.Attribute)
            if is_method:
                # 只校验 self.xxx()：归属可确定。p.wait() 这种属性调用的接收者
                # 类型无法静态推断（Popen.wait 与 RateLimiter.wait 同名不同签名），
                # 一律按名字比对只会制造误报。
                recv = n.func.value
                if not (isinstance(recv, ast.Name) and recv.id == "self"):
                    continue
            for p in check_call(n, defs, is_method):
                label = n.func.attr if is_method else getattr(n.func, "id", "?")
                issues.append((n.lineno, "调用", f"{label}(): {p}"))

    defined = module_defined(tree) | BUILTINS | _star_import_names(tree,
                                                                  os.path.dirname(os.path.abspath(path)))
    for n in ast.walk(tree):
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load):
            if n.id not in defined:
                issues.append((n.lineno, "未定义", n.id))

    issues.extend(check_global_missing(tree))
    issues.extend(check_local_uninit(tree))
    issues.extend(check_emit_payload(tree))

    # 去重（同一行重复报告只留一条）
    seen, out = set(), []
    for ln, kind, msg in sorted(issues):
        key = (ln, kind, msg)
        if key in seen:
            continue
        seen.add(key)
        out.append(key)

    if not out:
        print("OK：调用签名与全局名均未发现问题")
        return 0
    for ln, kind, msg in out:
        print("%-5d [%s] %s" % (ln, kind, msg))
    print("共 %d 条" % len(out))
    return 1


if __name__ == "__main__":
    sys.exit(main())
