from pathlib import Path
import math

from PIL import Image, ImageDraw

ACCENT = (139, 124, 246)
BG = (20, 18, 31)


def make(size: int) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    pad = size * 0.06
    d.rounded_rectangle((pad, pad, size - pad, size - pad), radius=size * 0.22, fill=BG)
    cx = cy = size / 2
    long_r, short_r = size * 0.36, size * 0.13
    pts = []
    for i in range(8):
        r = long_r if i % 2 == 0 else short_r
        a = math.pi * i / 4 - math.pi / 2
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    d.polygon(pts, fill=ACCENT)
    return img


if __name__ == "__main__":
    out = Path(__file__).with_name("nexus.ico")
    make(256).save(out, format="ICO", sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])
    print("ok", out)