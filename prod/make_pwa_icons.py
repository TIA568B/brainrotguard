#!/usr/bin/env python3
"""Build the Watch logo, favicons, home-screen icons and the offline picture (Pillow + numpy).

Source: docs/brand/watch-logo-source.webp (the logo tile on a black square).
Run from the repo root: python3 prod/make_pwa_icons.py
Writes, in web/static: watch-logo.png, favicon-32.png, favicon.png, icon-192.png, icon-512.png,
icon-maskable-512.png, apple-touch-icon.png, offline.png, bg-doodle.png (recoloured in place);
and docs/brand/watch-logo.png for the README.
"""
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "web" / "static"
SRC = ROOT / "docs" / "brand" / "watch-logo-source.webp"

BG = (14, 13, 20)          # the tile's own near-black, also the PWA background colour (#0e0d14)
MINT = (158, 245, 187)     # #9ef5bb
LILAC = (180, 138, 242)    # #b48af2
CORAL = (255, 154, 168)    # #ff9aa8

TILE_RADIUS = 248          # corner radius of the tile in the 1254px source


def _tile_box(im: Image.Image) -> tuple[int, int, int, int]:
    a = np.asarray(im.convert("RGB")).astype(int)
    ys, xs = np.where(a.max(axis=2) > 8)
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


def tile() -> Image.Image:
    """The rounded logo tile with transparent corners, cropped to its own square."""
    src = Image.open(SRC).convert("RGB")
    box = _tile_box(src)
    crop = src.crop(box)
    w, h = crop.size
    k = 4                                              # supersample the mask for smooth corners
    mask = Image.new("L", (w * k, h * k), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, w * k - 1, h * k - 1], radius=TILE_RADIUS * k, fill=255)
    mask = mask.resize((w, h), Image.LANCZOS)
    out = crop.convert("RGBA")
    out.putalpha(mask)
    side = max(w, h)
    sq = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    sq.paste(out, ((side - w) // 2, (side - h) // 2), out)
    return sq


def full_bleed(size: int, scale: float = 1.0) -> Image.Image:
    """The tile's artwork on an opaque square of the tile colour; `scale` < 1 leaves a margin (maskable)."""
    t = tile()
    bg = Image.new("RGBA", t.size, BG + (255,))
    flat = Image.alpha_composite(bg, t)                # corners filled with the tile colour
    canvas = Image.new("RGB", (size, size), BG)
    inner = int(size * scale)
    canvas.paste(flat.convert("RGB").resize((inner, inner), Image.LANCZOS), ((size - inner) // 2,) * 2)
    return canvas


def offline(size: int = 512) -> Image.Image:
    """A pale cloud with a big coral cross: 'no internet' with no words."""
    s = size * 2
    im = Image.new("RGB", (s, s), BG)
    d = ImageDraw.Draw(im)
    cloud = (214, 236, 222)
    cx, cy = s // 2, int(s * 0.52)
    for (dx, dy, rr) in ((-0.20, 0.04, 0.17), (0.0, -0.08, 0.22), (0.21, 0.03, 0.16)):
        x, y, r = cx + dx * s, cy + dy * s, rr * s
        d.ellipse([x - r, y - r, x + r, y + r], fill=cloud)
    d.rounded_rectangle([cx - 0.36 * s, cy - 0.02 * s, cx + 0.37 * s, cy + 0.19 * s], radius=int(0.09 * s), fill=cloud)
    w = int(0.07 * s)
    a, b = int(0.26 * s), int(0.74 * s)
    d.line([a, a, b, b], fill=CORAL, width=w)
    d.line([a, b, b, a], fill=CORAL, width=w)
    return im.resize((size, size), Image.LANCZOS)


def tint_doodles(path: Path) -> None:
    """Recolour the background doodle tile to mint, keeping its (very low) alpha."""
    im = Image.open(path).convert("RGBA")
    alpha = im.getchannel("A")
    out = Image.new("RGBA", im.size, MINT + (0,))
    out.putalpha(alpha)
    out.save(path, optimize=True)


def main() -> None:
    t = tile()
    t.resize((512, 512), Image.LANCZOS).save(OUT / "watch-logo.png", optimize=True)
    t.resize((600, 600), Image.LANCZOS).save(ROOT / "docs" / "brand" / "watch-logo.png", optimize=True)
    t.resize((32, 32), Image.LANCZOS).save(OUT / "favicon-32.png", optimize=True)
    t.resize((180, 180), Image.LANCZOS).save(OUT / "favicon.png", optimize=True)
    full_bleed(192).save(OUT / "icon-192.png", optimize=True)
    full_bleed(512).save(OUT / "icon-512.png", optimize=True)
    full_bleed(512, 0.78).save(OUT / "icon-maskable-512.png", optimize=True)   # inside the 80% safe circle
    full_bleed(180).save(OUT / "apple-touch-icon.png", optimize=True)          # opaque, iOS rounds it
    offline().save(OUT / "offline.png", optimize=True)
    tint_doodles(OUT / "bg-doodle.png")


if __name__ == "__main__":
    main()
