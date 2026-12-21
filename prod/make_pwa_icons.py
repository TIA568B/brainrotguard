#!/usr/bin/env python3
"""Draw the KidSafe home-screen icons and the offline picture (Pillow, no external assets).

Run from the repo root: python3 prod/make_pwa_icons.py
Writes web/static/icon-192.png, icon-512.png, icon-maskable-512.png, apple-touch-icon.png, offline.png.
"""
from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parent.parent / "web" / "static"
BG = (0, 0, 0)            # same black as the toddler view
YELLOW = (255, 208, 40)
INK = (30, 20, 60)
BLUE = (70, 160, 255)


def face(size: int, scale: float) -> Image.Image:
    """A smiling yellow face on a full-bleed black square. `scale` is the face share of the width."""
    s = size * 4                                   # draw big, shrink for smooth edges
    im = Image.new("RGB", (s, s), BG)
    d = ImageDraw.Draw(im)
    r = int(s * scale / 2)
    c = s // 2
    d.ellipse([c - r, c - r, c + r, c + r], fill=YELLOW)
    eye = int(r * 0.13)
    for dx in (-0.36, 0.36):
        ex, ey = c + int(r * dx), c - int(r * 0.22)
        d.ellipse([ex - eye, ey - int(eye * 1.4), ex + eye, ey + int(eye * 1.4)], fill=INK)
    m = int(r * 0.58)
    d.arc([c - m, c - int(m * 0.7), c + m, c + int(m * 1.0)], 20, 160, fill=INK, width=max(4, int(r * 0.11)))
    return im.resize((size, size), Image.LANCZOS)


def offline(size: int = 512) -> Image.Image:
    """A grey cloud with a big red cross: 'no internet' with no words."""
    s = size * 2
    im = Image.new("RGB", (s, s), BG)
    d = ImageDraw.Draw(im)
    grey = (225, 230, 240)
    cx, cy = s // 2, int(s * 0.52)
    for (dx, dy, rr) in ((-0.20, 0.04, 0.17), (0.0, -0.08, 0.22), (0.21, 0.03, 0.16)):
        x, y, r = cx + dx * s, cy + dy * s, rr * s
        d.ellipse([x - r, y - r, x + r, y + r], fill=grey)
    d.rounded_rectangle([cx - 0.36 * s, cy - 0.02 * s, cx + 0.37 * s, cy + 0.19 * s], radius=int(0.09 * s), fill=grey)
    w = int(0.07 * s)
    a, b = int(0.26 * s), int(0.74 * s)
    d.line([a, a, b, b], fill=(255, 70, 70), width=w)
    d.line([a, b, b, a], fill=(255, 70, 70), width=w)
    return im.resize((size, size), Image.LANCZOS)


def main() -> None:
    face(192, 0.84).save(OUT / "icon-192.png", optimize=True)
    face(512, 0.84).save(OUT / "icon-512.png", optimize=True)
    face(512, 0.60).save(OUT / "icon-maskable-512.png", optimize=True)   # inside the 80% safe circle
    face(180, 0.84).save(OUT / "apple-touch-icon.png", optimize=True)    # opaque, iOS rounds it
    offline().save(OUT / "offline.png", optimize=True)


if __name__ == "__main__":
    main()
