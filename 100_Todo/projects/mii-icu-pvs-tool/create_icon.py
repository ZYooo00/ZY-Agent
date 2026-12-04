"""產生 mii_icu_pvs.ico：PVS 圖示（紅外圈＋橘內圈）外面再加一圈咖啡色小點點。

用法：python create_icon.py [ico輸出路徑] [預覽png輸出路徑]
"""
import math
import os
import random
import sys

from PIL import Image, ImageDraw

BROWN = (141, 94, 60, 255)
BROWN_DARK = (110, 72, 48, 255)


def make_icon(size: int) -> Image.Image:
    scale = 4  # 放大 4 倍再縮小，邊緣才會平滑
    S = size * scale
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    pad = S * 0.03
    draw.rounded_rectangle([pad, pad, S - pad, S - pad], radius=S * 0.22, fill=(255, 255, 255, 255))

    cx, cy = S / 2, S / 2
    k = 0.78  # 原 PVS 雙圈整體縮小，騰出外圍放咖啡色點點

    def ring(r, w, color, ox=0.0, oy=0.0):
        outer, inner = (r + w / 2) * k, (r - w / 2) * k
        x, y = cx + ox, cy + oy
        draw.ellipse([x - outer, y - outer, x + outer, y + outer], fill=color)
        draw.ellipse([x - inner, y - inner, x + inner, y + inner], fill=(255, 255, 255, 255))
        return inner

    ring(S * 0.375, S * 0.075, (240, 85, 85, 255))                       # 外圈：珊瑚紅
    inner_in = ring(S * 0.265, S * 0.068, (255, 175, 0, 255),            # 內圈：琥珀橘（略偏心）
                    ox=S * 0.012 * k, oy=S * 0.010 * k)
    fill_r = inner_in - S * 0.005
    draw.ellipse([cx + S * 0.012 * k - fill_r, cy + S * 0.010 * k - fill_r,
                  cx + S * 0.012 * k + fill_r, cy + S * 0.010 * k + fill_r],
                 fill=(255, 246, 232, 255))                              # 中心：奶油色

    # 咖啡色點點：固定亂數種子，每次畫出來都一樣
    rnd = random.Random(7)
    n = 18
    for i in range(n):
        a = 2 * math.pi * i / n + rnd.uniform(-0.12, 0.12)
        r = S * rnd.uniform(0.425, 0.455)
        d = S * rnd.uniform(0.022, 0.040)
        x, y = cx + r * math.cos(a), cy + r * math.sin(a)
        draw.ellipse([x - d, y - d, x + d, y + d], fill=BROWN if i % 3 else BROWN_DARK)

    return img.resize((size, size), Image.LANCZOS)


def create_ico(out_path: str):
    sizes = [256, 128, 64, 48, 32, 16]
    images = [make_icon(s) for s in sizes]
    images[0].save(out_path, format="ICO", sizes=[(s, s) for s in sizes], append_images=images[1:])


if __name__ == "__main__":
    here = os.path.dirname(os.path.abspath(__file__))
    ico = sys.argv[1] if len(sys.argv) > 1 else os.path.join(here, "mii_icu_pvs.ico")
    create_ico(ico)
    print("ico:", ico)
    if len(sys.argv) > 2:
        make_icon(256).save(sys.argv[2])
        print("preview:", sys.argv[2])
