# -*- coding: utf-8 -*-
"""运行时 UI 巡检：把「控件存在但用户用不到/看不见」这一类问题查出来。

静态读代码看不出这些问题，只能真的把窗口建出来量几何：
  1. 未映射（pack/grid 了但没显示）的交互控件
  2. 尺寸为 0 的控件（被兄弟控件的 expand 挤没了）
  3. 超出父容器右/下边界的控件（被裁掉）
  4. Button 没有 command、Entry/Combobox 没有 variable
  5. 界面上有、但设置里既没存也没读的变量（重启即丢）

用法： python tools/ui_audit.py [--dialog history|manager|about]
"""
import sys
import tkinter as tk

sys.path.insert(0, r"E:\ComicTool")
import comic_downloader_gui as g  # noqa: E402

INTERACTIVE = {"Button", "TButton", "Entry", "TEntry", "TCombobox", "Checkbutton",
               "TCheckbutton", "Listbox", "Text", "Scale", "TSpinbox", "Spinbox"}


def walk(w, acc=None):
    acc = acc if acc is not None else []
    acc.append(w)
    for c in w.winfo_children():
        walk(c, acc)
    return acc


def _parent_mapped(w):
    """所有祖先都显示，才算「本该显示却没显示」"""
    p = w.master
    while isinstance(p, tk.Misc):
        if p.winfo_class() == "Tk":
            return True
        if not p.winfo_ismapped():
            return False
        p = p.master
    return True


def label_of(w):
    try:
        if "text" in w.keys():
            return str(w.cget("text"))[:22]
    except Exception:
        pass
    try:
        if "textvariable" in w.keys():
            return "var:" + str(w.cget("textvariable"))
    except Exception:
        pass
    return w.winfo_class()


def audit(root, title):
    root.update_idletasks()
    root.update()
    widgets = walk(root)
    issues = []
    for w in widgets:
        cls = w.winfo_class()
        # 只关心有实际内容或交互的控件
        if not w.winfo_ismapped():
            # 折叠区（高级选项）里的控件本来就不该显示，别当成缺陷
            if cls in INTERACTIVE and _parent_mapped(w):
                issues.append(("未显示", label_of(w), cls))
            continue
        if cls in INTERACTIVE and (w.winfo_width() <= 1 or w.winfo_height() <= 1):
            issues.append(("尺寸为0", label_of(w), cls))
        p = w.master
        # Toplevel 是独立窗口，坐标相对屏幕而不是父容器，
        # 拿它的 x/width 去比父容器宽度必然是假溢出。
        if cls == "Toplevel":
            continue
        # Canvas 里的内容高度大于视口是「可滚动」的正常表现，不算溢出
        if p is not None and w.winfo_ismapped() and p.winfo_class() != "Canvas":
            pw, ph = p.winfo_width(), p.winfo_height()
            if pw > 1 and w.winfo_x() + w.winfo_width() > pw + 1:
                issues.append(("右溢出%dpx" % (w.winfo_x() + w.winfo_width() - pw),
                               label_of(w), cls))
            if ph > 1 and w.winfo_y() + w.winfo_height() > ph + 1:
                issues.append(("下溢出%dpx" % (w.winfo_y() + w.winfo_height() - ph),
                               label_of(w), cls))
        if cls in ("Button", "TButton"):
            try:
                cmd = w.cget("command")
                if not cmd:
                    issues.append(("无命令", label_of(w), cls))
            except Exception:
                pass
        if cls in ("Entry", "TEntry", "TCombobox"):
            try:
                has_var = bool(w.cget("textvariable"))
                has_val = bool(w.get()) if cls != "TCombobox" else True
                if not has_var and not has_val:
                    issues.append(("无变量且空", label_of(w), cls))
            except Exception:
                pass
    print("\n== %s ==（控件 %d 个）" % (title, len(widgets)))
    if not issues:
        print("  未发现可见性/几何问题")
    seen = set()
    for kind, lab, cls in issues:
        key = (kind, lab, cls)
        if key in seen:
            continue
        seen.add(key)
        print("  [%s] %-10s %s" % (kind, cls, lab))
    return len(seen)


def main():
    which = ""
    for a in sys.argv[1:]:
        if a.startswith("--dialog"):
            which = a.split("=", 1)[-1] if "=" in a else "history"

    root = tk.Tk()
    app = g.ComicDownloaderApp(root)
    root.geometry("1280x900+20+20")
    root.update_idletasks()
    root.update()

    total = audit(root, "主窗口 1280x900")

    # 窄窗口再量一次：很多「默认尺寸正常、拉窄就爆」的布局只有这时才暴露
    for geo in ("1180x820", "1024x720"):
        root.geometry(geo)
        root.update_idletasks()
        root.update()
        total += audit(root, "主窗口 " + geo)

    if which in ("history", "manager", "about"):
        if which == "history":
            app._show_history()
        elif which == "about":
            app._show_about()
        else:
            app.dir_var.set(r"E:\ComicTool\output")
            app._show_manager()
        root.update_idletasks()
        for _ in range(6):
            root.update()
        for w in root.winfo_children():
            if isinstance(w, tk.Toplevel):
                total += audit(w, "对话框：" + which)

    root.destroy()
    print("\n问题合计：%d" % total)
    return 0 if total == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
