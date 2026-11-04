# -*- coding: utf-8 -*-
"""主入口：批量处理黑白漫画（命令行，结果输出到独立目录）

与 batch_colorize.py 的区别：这个入口不就地覆盖原图，而是把结果另存到
`<输出目录>/<原名>_color.png`，适合"先看看效果"或保留原图存档。
画质处理必须与主链路一致，所以同样经过 postproc（白点归一化 + 墨迹回注），
否则同一条命令在两边跑出来的图会差一档。

前置：ComfyUI 已在 8188 端口启动（这个入口不负责拉起实例）。
"""
import os, sys, time, argparse
from config import *
from core import colorize, make_realistic, _cleanup_output
from batch_colorize import _postproc_image


def _save_result(src, dst, ref_path, whiten, inject):
    """把 ComfyUI 输出写成本地文件：锁回原尺寸 + 后处理 + 正确的编码。"""
    from PIL import Image
    img = Image.open(src).convert("RGB")
    try:
        ref = Image.open(ref_path)
        if img.size != ref.size:
            # Qwen 的 latent 按 16 取整，1200x1800 会输出 1216x1792
            img = img.resize(ref.size, Image.LANCZOS)
    except Exception:
        pass
    img = _postproc_image(img, ref_path, whiten, inject)
    ext = os.path.splitext(dst)[1].lower()
    if ext in (".jpg", ".jpeg"):
        img.save(dst, "JPEG", quality=95, subsampling=0)
    elif ext == ".webp":
        img.save(dst, "WEBP", quality=95, method=6)
    else:
        img.save(dst)


def main():
    ap = argparse.ArgumentParser(description="漫画上色/转写实")
    ap.add_argument("input", nargs="?", default=INPUT_DIR, help="输入目录（黑白漫画）")
    ap.add_argument("-o", "--output", default=OUTPUT_DIR, help="输出目录")
    ap.add_argument("-r", "--realistic", action="store_true", help="上色后转写实")
    ap.add_argument("--seed", type=int, default=42)
    # 后处理：默认值来自 config.POSTPROC_*
    ap.add_argument("--post-whiten", type=float, default=None,
                    help="白点归一化强度（0=关，默认取 config）")
    ap.add_argument("--post-inject", type=float, default=None,
                    help="墨迹细节回注强度（0=关，默认取 config）")
    args = ap.parse_args()

    whiten = POSTPROC_WHITEN if args.post_whiten is None else args.post_whiten
    inject = POSTPROC_INJECT if args.post_inject is None else args.post_inject

    os.makedirs(args.output, exist_ok=True)
    os.makedirs(LOG_DIR, exist_ok=True)

    exts = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
    files = sorted([f for f in os.listdir(args.input)
                    if os.path.splitext(f)[1].lower() in exts])
    if not files:
        print(f"输入目录无图片: {args.input}")
        return 1

    print(f"共{len(files)}张图")
    t_start = time.time()
    ok = fail = 0

    for i, fname in enumerate(files, 1):
        inp = os.path.join(args.input, fname)
        stem = os.path.splitext(fname)[0]
        print(f"[{i}/{len(files)}] {fname}...")

        out_path = None
        try:
            out_path, el = colorize(inp, seed=args.seed)
            out1 = os.path.join(args.output, f"{stem}_color.png")
            _save_result(out_path, out1, inp, whiten, inject)
            print(f"  上色OK ({el:.0f}s)")
        except Exception as e:
            print(f"  上色失败: {e}")
            fail += 1
            continue
        finally:
            _cleanup_output(out_path)
        ok += 1

        if args.realistic:
            real_path = None
            try:
                real_path, el2 = make_realistic(out1, seed=args.seed)
                out2 = os.path.join(args.output, f"{stem}_real.png")
                # 写实阶段只做白点归一化：写实图的白底会再次偏暖，
                # 但它的卖点就是质感重绘，不该把原线稿的高频压回去
                _save_result(real_path, out2, inp, whiten, 0.0)
                print(f"  转写实OK ({el2:.0f}s)")
            except Exception as e:
                print(f"  转写实失败: {e}")
                fail += 1
            finally:
                _cleanup_output(real_path)

    total = time.time() - t_start
    print(f"\n全部完成：成功 {ok} 张，失败 {fail} 张，耗时 {total:.0f}s，输出到 {args.output}")
    return 0 if fail == 0 else 2


if __name__ == "__main__":
    sys.exit(main())
