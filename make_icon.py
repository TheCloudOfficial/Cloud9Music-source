"""Draws the app icon and saves it as .icns: a bubbly white cloud with a black Lilita One "9" on a black tile.

Usage: python make_icon.py build/icon.icns
"""
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

FONT = Path(__file__).resolve().parent / "static" / "fonts" / "LilitaOne-Regular.ttf"
BLACK, GREY, WHITE = (10, 10, 10), (82, 82, 82), (255, 255, 255)


def cloud_mask(size: int) -> Image.Image:
    """The cloud: three round puffs on a rounded base (drawn at 1024 units, scaled to size)."""
    s = size / 1024
    m = Image.new("L", (size, size), 0)
    d = ImageDraw.Draw(m)
    d.rounded_rectangle([300 * s, 522 * s, 724 * s, 722 * s], radius=100 * s, fill=255)
    for cx, cy, r in ((372, 590, 132), (522, 462, 180), (664, 600, 122)):   # each puff sits on the base line
        d.ellipse([(cx - r) * s, (cy - r) * s, (cx + r) * s, (cy + r) * s], fill=255)
    # round off the dips between the puffs a little
    return m.filter(ImageFilter.GaussianBlur(9 * s)).point(lambda v: 255 if v > 118 else 0)


def draw(size: int = 1024) -> Image.Image:
    big = size * 4                                       # drawn 4x and scaled down, for smooth edges
    s = big / 1024
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    pad, radius = 100 * s, 185 * s                       # the macOS rounded square
    ImageDraw.Draw(img).rounded_rectangle([pad, pad, big - pad, big - pad], radius=radius, fill=BLACK + (255,),
                                          outline=GREY + (255,), width=int(6 * s))   # so it shows on a dark Dock
    img.paste(Image.new("RGBA", (big, big), WHITE + (255,)), (0, 0), cloud_mask(big))

    # the "9" in Lilita One, sitting in the body of the cloud
    d = ImageDraw.Draw(img)
    font = ImageFont.truetype(str(FONT), int(300 * s))
    l, t, r, b = d.textbbox((0, 0), "9", font=font)
    cx, cy = 516 * s, 590 * s
    d.text((cx - (l + r) / 2, cy - (t + b) / 2), "9", font=font, fill=BLACK + (255,))
    return img.resize((size, size), Image.LANCZOS)


def main(out: str) -> None:
    out_path = Path(out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    base = draw(1024)
    with tempfile.TemporaryDirectory() as tmp:
        iconset = Path(tmp) / "icon.iconset"
        iconset.mkdir()
        for px in (16, 32, 128, 256, 512):
            base.resize((px, px), Image.LANCZOS).save(iconset / f"icon_{px}x{px}.png")
            base.resize((px * 2, px * 2), Image.LANCZOS).save(iconset / f"icon_{px}x{px}@2x.png")
        subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(out_path)], check=True)
    base.save(out_path.with_suffix(".png"))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "build/icon.icns")
