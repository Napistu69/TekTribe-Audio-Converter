"""Draws the TekShift icon from scratch (no third-party icon assets) and writes every size.

Design (TekTribe Ember): a dark warm rounded tile with a soft ember glow at the lower right. On the left a gold
sound wave (five rounded bars), on the right an ember video frame with a play mark. Two arrows shift between
them: gold on top pointing right, ember below pointing left (audio and video, converted either way).
Small sizes (16-24 px) drop the inner details and keep a bolder wave, frame and arrows so it still reads.

Outputs (under assets/):
  icon.svg                 vector source (same geometry as the PNGs)
  icon.png                 256 px (window and About logo)
  icon/icon-<N>.png        16, 20, 24, 32, 40, 48, 64, 128, 256, 512 px
  icon.ico                 multi-size Windows icon (16-256)
  icon/contact-sheet.png   every size side by side, for checking by eye

Run:  python tools/make_icon.py
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
OUT = ASSETS / "icon"
SIZES = [16, 20, 24, 32, 40, 48, 64, 128, 256, 512]
SS = 8                                   # supersampling

BASE, GLOW = (0x1A, 0x0D, 0x07), (0x5A, 0x1E, 0x0C)
GOLD, EMBER, CREAM = (0xD9, 0xA4, 0x41), (0xE5, 0x57, 0x3B), (0xFF, 0xF1, 0xE0)
EDGE = (0x3A, 0x1A, 0x0E)
G = 512                                   # design grid

BARS = [(116, 64), (152, 120), (188, 160), (224, 104), (260, 56)]   # (x centre, height) of the sound wave
SMALL_BARS = [(132, 100), (190, 170), (248, 100)]      # fewer, wider-spaced bars for 16-24 px
FRAME = (298, 190, 418, 322)              # video frame box
TOP_ARROW = ((136, 110), (380, 110))      # gold, pointing right
BOT_ARROW = ((376, 402), (132, 402))      # ember, pointing left


def geometry(small: bool) -> dict:
    return {"bar_w": 34 if small else 22, "stroke": 30 if small else 20, "arrow_w": 34 if small else 24,
            "head": 58 if small else 46, "bars": SMALL_BARS if small else BARS, "play": not small}


def svg(small: bool = False) -> str:
    g = geometry(small)
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {G} {G}" width="{G}" height="{G}">',
           '<defs><radialGradient id="glow" cx="0.82" cy="0.86" r="0.75">'
           f'<stop offset="0" stop-color="#{GLOW[0]:02X}{GLOW[1]:02X}{GLOW[2]:02X}"/>'
           f'<stop offset="1" stop-color="#{BASE[0]:02X}{BASE[1]:02X}{BASE[2]:02X}"/></radialGradient></defs>',
           f'<rect x="8" y="8" width="496" height="496" rx="112" fill="url(#glow)" stroke="#3A1A0E" stroke-width="6"/>']
    for x, h in g["bars"]:
        out.append(f'<line x1="{x}" y1="{256 - h / 2}" x2="{x}" y2="{256 + h / 2}" stroke="#D9A441" '
                   f'stroke-width="{g["bar_w"]}" stroke-linecap="round"/>')
    x0, y0, x1, y1 = FRAME
    out.append(f'<rect x="{x0}" y="{y0}" width="{x1 - x0}" height="{y1 - y0}" rx="22" fill="none" stroke="#E5573B" '
               f'stroke-width="{g["stroke"]}"/>')
    if g["play"]:
        cx, cy = (x0 + x1) / 2 + 4, (y0 + y1) / 2
        out.append(f'<path d="M{cx - 20} {cy - 26} L{cx + 26} {cy} L{cx - 20} {cy + 26} Z" fill="#FFF1E0"/>')
    for (a, b), col in ((TOP_ARROW, "#D9A441"), (BOT_ARROW, "#E5573B")):
        d = 1 if b[0] > a[0] else -1
        hx, h = b[0], g["head"]
        out.append(f'<line x1="{a[0]}" y1="{a[1]}" x2="{hx - d * h * 0.5}" y2="{b[1]}" stroke="{col}" '
                   f'stroke-width="{g["arrow_w"]}" stroke-linecap="round"/>')
        out.append(f'<path d="M{hx - d * h} {b[1] - h * 0.8} L{hx + d * 6} {b[1]} L{hx - d * h} {b[1] + h * 0.8} Z" '
                   f'fill="{col}" stroke="{col}" stroke-width="10" stroke-linejoin="round"/>')
    out.append("</svg>")
    return "\n".join(out) + "\n"


def draw(size: int) -> Image.Image:
    small = size <= 24
    g = geometry(small)
    S = size * SS
    k = S / G
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    # tile with a radial ember glow at the lower right
    glow = Image.new("RGBA", (S, S))
    gp = glow.load()
    cx, cy, r = 0.82 * S, 0.86 * S, 0.75 * S
    for y in range(0, S, SS):
        for x in range(0, S, SS):
            t = min(1.0, ((x - cx) ** 2 + (y - cy) ** 2) ** 0.5 / r)
            col = tuple(round(GLOW[i] + (BASE[i] - GLOW[i]) * t) for i in range(3)) + (255,)
            for yy in range(y, min(S, y + SS)):
                for xx in range(x, min(S, x + SS)):
                    gp[xx, yy] = col
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle((8 * k, 8 * k, 504 * k, 504 * k), radius=112 * k, fill=255)
    img.paste(glow, (0, 0), mask)
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((8 * k, 8 * k, 504 * k, 504 * k), radius=112 * k, outline=EDGE, width=max(1, round(6 * k)))

    def line(p, q, w, col):
        d.line((p[0] * k, p[1] * k, q[0] * k, q[1] * k), fill=col, width=round(w * k))
        for x, y in (p, q):
            d.ellipse(((x - w / 2) * k, (y - w / 2) * k, (x + w / 2) * k, (y + w / 2) * k), fill=col)

    for x, h in g["bars"]:
        line((x, 256 - h / 2), (x, 256 + h / 2), g["bar_w"], GOLD)
    x0, y0, x1, y1 = FRAME
    d.rounded_rectangle((x0 * k, y0 * k, x1 * k, y1 * k), radius=22 * k, outline=EMBER, width=round(g["stroke"] * k))
    if g["play"]:
        pcx, pcy = (x0 + x1) / 2 + 4, (y0 + y1) / 2
        d.polygon([((pcx - 20) * k, (pcy - 26) * k), ((pcx + 26) * k, pcy * k), ((pcx - 20) * k, (pcy + 26) * k)],
                  fill=CREAM)
    for (a, b), col in ((TOP_ARROW, GOLD), (BOT_ARROW, EMBER)):
        dirn = 1 if b[0] > a[0] else -1
        h = g["head"]
        line(a, (b[0] - dirn * h * 0.5, b[1]), g["arrow_w"], col)
        tri = [((b[0] - dirn * h) * k, (b[1] - h * 0.8) * k), ((b[0] + dirn * 6) * k, b[1] * k),
               ((b[0] - dirn * h) * k, (b[1] + h * 0.8) * k)]
        d.polygon(tri, fill=col)
    return img.resize((size, size), Image.LANCZOS)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    (ASSETS / "icon.svg").write_text(svg(), encoding="utf-8")
    (OUT / "icon-small.svg").write_text(svg(small=True), encoding="utf-8")
    imgs = {}
    for s in SIZES:
        imgs[s] = draw(s)
        imgs[s].save(OUT / f"icon-{s}.png")
    imgs[256].save(ASSETS / "icon.png")
    imgs[256].save(ASSETS / "icon.ico", sizes=[(s, s) for s in (16, 20, 24, 32, 40, 48, 64, 128, 256)],
                   append_images=[imgs[s] for s in (16, 20, 24, 32, 40, 48, 64, 128)])
    pad = 16
    w = sum(SIZES) + pad * (len(SIZES) + 1)
    sheet = Image.new("RGBA", (w, 512 + 2 * pad), (40, 36, 34, 255))
    x = pad
    for s in SIZES:
        sheet.alpha_composite(imgs[s], (x, pad + (512 - s) // 2))
        x += s + pad
    sheet.save(OUT / "contact-sheet.png")
    print("icon written:", ", ".join(str(s) for s in SIZES))


if __name__ == "__main__":
    main()
