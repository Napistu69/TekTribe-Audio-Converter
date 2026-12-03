"""Render assets/icon.png + assets/icon.ico (gold ring, cyan waveform on void). Run once; outputs are committed."""
import os

from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
S = 512
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
d.rounded_rectangle((0, 0, S - 1, S - 1), radius=110, fill="#07090C")
d.ellipse((60, 60, S - 60, S - 60), outline="#D9A441", width=34)
pts = [0.22, 0.5, 0.34, 0.5, 0.42, 0.28, 0.52, 0.72, 0.6, 0.38, 0.67, 0.5, 0.78, 0.5]
xy = [(pts[i] * S, pts[i + 1] * S) for i in range(0, len(pts), 2)]
d.line(xy, fill="#3FD8E6", width=30, joint="curve")
for x, y in (xy[0], xy[-1]):
    d.ellipse((x - 15, y - 15, x + 15, y + 15), fill="#3FD8E6")
os.makedirs(os.path.join(HERE, "assets"), exist_ok=True)
img.resize((256, 256), Image.LANCZOS).save(os.path.join(HERE, "assets", "icon.png"))
img.save(os.path.join(HERE, "assets", "icon.ico"), sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
print("icon written")
