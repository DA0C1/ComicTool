# -*- coding: utf-8 -*-
"""补色后处理：白点归一化 + 可选墨迹细节回注

为什么需要这个模块
------------------
E2 步数矩阵（15/20/28 步）实测结论：结构分 0.716 / 0.715 / 0.706，高频比
0.175 / 0.180 / 0.173，耗时 68.8 / 80.7 / 104.8 秒。也就是说加步数只花时间，
既救不回网点/线条，也救不回白底偏色。根因是补色走 denoise=1.0 的完全重绘
（见 core.colorize），VAE 编解码本身就把高频压掉了，这不是采样参数能补的。

所以在写回磁盘前补两步纯图像处理。两条都遵守同一个前提：
**只改亮度与白点，不改色相**，否则「只加颜色不动线稿」这个承诺就破了。

1) 白点归一化（paper white）
   原图近白像素是纯白 (1,1,1)，输出却是 (0.987, 0.962, 0.945)——偏暖的米黄，
   肉眼在大片白底上非常明显。做法：用原图纯白区的输出颜色估出白点，整图除以
   它，把这些地方拉回纯白。这是标准白平衡，没有硬边，越白的地方修正越多。

2) 墨迹细节回注（可选，默认关）
   把原图的拉普拉斯高频按「原图越黑、输出越灰」的权重加回到输出的 V 通道。
   权重同时受原图亮度（排除白底）与输出饱和度（排除已上色的彩色块）约束，
   所以彩页不会被叠成灰调。能明显拉回线条锐度和网点，代价是彩色区仍会略降饱和，
   所以默认关闭，只在纯线稿/厚网点页面上开。

调参依据：同一张模型输出（seed=12345、20 步、原生分辨率）上离线叠加后处理，
只有这样才能比较——补色默认 seed 随机，不同次跑出来的图本身就不一样。

| 方案 | 墨迹IoU | 边缘F1 | SSIM | 结构分 | white_flat | sat_need | 高频比 |
|---|---|---|---|---|---|---|---|
| 后处理关     | 0.772 | 0.619 | 0.791 | 0.715 | 0.0315 | 0.374 | 0.180 |
| 白化         | 0.781 | 0.621 | 0.836 | 0.728 | 0.0069 | 0.364 | 0.208 |
| 白化+回注0.6 | 0.808 | 0.663 | 0.855 | 0.760 | 0.0069 | 0.323 | 0.241 |
| 白化+回注1.0 | 0.824 | 0.690 | 0.866 | 0.779 | 0.0069 | 0.311 | 0.270 |
| 白化+回注1.4 | 0.839 | 0.713 | 0.873 | 0.795 | 0.0069 | 0.302 | 0.303 |

读法：
  - 白化把白底染色压掉 78%（0.0315 → 0.0069），而需上色区饱和度只掉 2.7%
    （0.374 → 0.364）——说明它确实只动白底，没碰彩色内容。
  - 回注是纯增益换饱和：结构分每档 +0.03 左右，需上色区饱和度同步下降
    （1.0 档 −17%，1.4 档 −19%）。彩色越重的页面代价越明显，所以默认关。
"""
import numpy as np


# --------------------------------------------------------------- 基础工具
def _box_blur(x, k):
    """盒子模糊（积分图实现，O(1)/像素）。x 为 2D float 数组。"""
    if k < 3:
        return x
    p = k // 2
    xp = np.pad(x, p, mode="edge")
    ii = np.pad(np.cumsum(np.cumsum(xp, 0), 1), ((1, 0), (1, 0)))
    return (ii[k:, k:] - ii[:-k, k:] - ii[k:, :-k] + ii[:-k, :-k]) / (k * k)


def _luma(rgb):
    return rgb @ np.array([0.299, 0.587, 0.114], dtype=np.float32)


# ------------------------------------------------------------ 1) 白点归一化
def estimate_white_point(rgb, ref_gray, thr=0.92, min_px=100):
    """输出图在「原图纯白处」的实际颜色。返回 (r,g,b) 或 None。"""
    wm = ref_gray > thr
    if int(wm.sum()) < min_px:
        return None
    return rgb[wm].mean(axis=0)


def normalize_white(rgb, ref_gray, thr=0.92, max_gain=1.25, strength=1.0):
    """按原图纯白区估白点，整图做白平衡，把这些区域拉回纯白。

    max_gain 卡住上限：白点估歪时（例如整页没有真正的白）增益会很大，
    不设上限会把暗部轰成高光。1.25 对应「白点不低于 0.80」，够修偏色。
    strength 为 0 时原样返回。
    """
    if strength <= 0:
        return rgb
    wp = estimate_white_point(rgb, ref_gray, thr=thr)
    if wp is None:
        return rgb
    gain = np.clip(1.0 / np.maximum(wp, 1e-3), 1.0, max_gain)
    gain = 1.0 + strength * (gain - 1.0)
    return np.clip(rgb * gain, 0.0, 1.0)


# ------------------------------------------------------- 2) 墨迹细节回注
def reinject_ink_detail(rgb, ref_gray, alpha=1.0, ink_lo=0.80, ink_hi=0.98,
                        sat_gate=0.20, feather=1, radius=5):
    """把原图高频按「原图越黑、输出越灰」权重加回输出的亮度。

    两道权重相乘，缺一不可：
      1) 原图亮度（ink_lo / ink_hi）：原图白处权重 0。只看这个的话，浅网点
         （灰度 0.6~0.8）只能拿到半权重，回注效果被白白削掉一半。
      2) 输出饱和度（sat_gate）：已经上了色的地方不回注。原图是黑白的，没有
         任何色彩信息能区分「网点」和「彩色块」，但输出有——彩色块饱和度远高于
         网点。所以用输出的饱和度做门控，才是保护真实彩页的正确依据。

    实测（同上表，alpha=1.0 一档）：
        alpha=1.0 sat_gate=0.20   hf 0.270  结构分 0.779  需上色区饱和 0.311
        只按原图亮度加权 alpha=0.6  hf 0.299  结构分 0.784  需上色区饱和 0.279
    ——同等线条恢复下，饱和度门控版把颜色多留住了约 11%。

    重建走 HSV 语义：保持 S 不变，只动 V，色相不会漂移。
    """
    if alpha <= 0:
        return rgb
    hf = ref_gray - _box_blur(ref_gray, radius)
    w = np.clip((ink_hi - ref_gray) / max(ink_hi - ink_lo, 1e-6), 0.0, 1.0)

    mx = rgb.max(axis=2)
    mn = rgb.min(axis=2)
    sat = np.where(mx > 1e-6, (mx - mn) / np.maximum(mx, 1e-6), 0.0)
    w = w * np.clip(1.0 - sat / max(sat_gate, 1e-6), 0.0, 1.0)

    for _ in range(max(0, feather)):
        w = _box_blur(w, 3)

    v2 = np.clip(mx + alpha * hf * w, 0.0, 1.0)
    mn2 = v2 * (1.0 - sat)
    span = np.maximum(mx - mn, 1e-6)
    t = (rgb - mn[..., None]) / span[..., None]
    return np.clip(mn2[..., None] + t * (v2 - mn2)[..., None], 0.0, 1.0)


# --------------------------------------------------------------- 组合入口
def apply(rgb, ref_gray, whiten=1.0, inject=0.0):
    """按顺序做白点归一化与细节回注。rgb 为 HxWx3 float，ref_gray 为 HxW float。

    尺寸不一致时直接返回原图：超分阶段输出比参考大，回注无从对齐。
    """
    if rgb is None or ref_gray is None:
        return rgb
    if rgb.shape[0] != ref_gray.shape[0] or rgb.shape[1] != ref_gray.shape[1]:
        return rgb
    out = normalize_white(rgb, ref_gray, strength=whiten)
    out = reinject_ink_detail(out, ref_gray, alpha=inject)
    return out
