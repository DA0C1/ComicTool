# -*- coding: utf-8 -*-
"""生成应用图标 comictool.ico（深色圆角 + 漫 + 三版本色条）。"""
import ctypes

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

S = 256
TOP, BOT = (35, 40, 64), (20, 22, 27)

# 纵向渐变底
grad = np.zeros((S, S, 3), np.uint8)
for y in range(S):
    t = y / (S - 1)
    grad[y, :] = [int(TOP[i] + (BOT[i] - TOP[i]) * t) for i in range(3)]
img = Image.fromarray(grad, "RGB").convert("RGBA")

# 左上紫色光晕
glow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
ImageDraw.Draw(glow).ellipse((-70, -100, 190, 160), fill=(111, 92, 245, 95))
glow = glow.filter(ImageFilter.GaussianBlur(42))
img = Image.alpha_composite(img, glow)

# 圆角裁切 + 描边
mask = Image.new("L", (S, S), 0)
ImageDraw.Draw(mask).rounded_rectangle((8, 8, S - 8, S - 8), radius=54, fill=255)
img.putalpha(mask)
d = ImageDraw.Draw(img)
d.rounded_rectangle((8, 8, S - 8, S - 8), radius=54, outline=(111, 92, 245, 170), width=2)

# 主字「漫」
font = ImageFont.truetype(r"C:\Windows\Fonts\msyhbd.ttc", 132)
d.text((S / 2, 110), "漫", font=font, fill=(242, 244, 250, 255), anchor="mm")

# 三版本色条：原版 / 上色 / 写实
bars = [(232, 235, 242), (111, 92, 245), (57, 208, 196)]
bw, bh, gap = 34, 10, 10
total = 3 * bw + 2 * gap
x0, y0 = (S - total) // 2, 198
for i, c in enumerate(bars):
    x = x0 + i * (bw + gap)
    d.rounded_rectangle((x, y0, x + bw, y0 + bh), radius=5, fill=c + (255,))

img.save(r"E:\ComicTool\work\_icon_preview.png")
img.save(r"E:\ComicTool\comictool.ico",
         sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
print("icon saved", img.size)

# 通知资源管理器刷新图标缓存
try:
    ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)
except Exception as e:
    print("refresh skip", e)
