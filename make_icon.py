"""Draws the app icon and saves it as .icns: a bubbly white cloud with a Lilita One "9" on a night-sky tile,
in the On Cloud 9 colours (Deep Sky fading to Midnight Navy, Cloud White, Day Sky).

Usage: python make_icon.py build/icon.icns
"""
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

FONT = Path(__file__).resolve().parent / "static" / "fonts" / "LilitaOne-Regular.ttf"
NAVY, DEEP_SKY, SKY, DAY_SKY, WHITE = (14, 42, 71), (36, 104, 176), (78, 155, 221), (140, 200, 242), (255, 255, 255)


def cloud_mask(size: int, dy: float = 0) -> Image.Image:
    """The cloud: three round puffs on a rounded base (drawn at 1024 units, scaled to size)."""
    s = size / 1024
    m = Image.new("L", (size, size), 0)
    d = ImageDraw.Draw(m)
    d.rounded_rectangle([300 * s, (522 + dy) * s, 724 * s, (722 + dy) * s], radius=100 * s, fill=255)
    for cx, cy, r in ((372, 590, 132), (522, 462, 180), (664, 600, 122)):   # each puff sits on the base line
        d.ellipse([(cx - r) * s, (cy + dy - r) * s, (cx + r) * s, (cy + dy + r) * s], fill=255)
    # round off the dips between the puffs a little
    return m.filter(ImageFilter.GaussianBlur(9 * s)).point(lambda v: 255 if v > 118 else 0)


def draw(size: int = 1024) -> Image.Image:
    big = size * 4                                       # drawn 4x and scaled down, for smooth edges
    s = big / 1024
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    # macOS-style rounded square: Deep Sky at the top fading to Midnight Navy
    pad, radius = 100 * s, 185 * s
    grad = Image.new("RGBA", (big, big))
    gd = ImageDraw.Draw(grad)
    for y in range(big):
        t = min(1.0, max(0.0, (y - pad) / (big - 2 * pad)))
        gd.line([(0, y), (big, y)], fill=tuple(int(a + (b - a) * t) for a, b in zip(DEEP_SKY, NAVY)) + (255,))
    # a soft Day Sky glow behind the cloud
    glow = Image.new("L", (big, big), 0)
    ImageDraw.Draw(glow).ellipse([200 * s, 230 * s, 824 * s, 760 * s], fill=70)
    glow = glow.filter(ImageFilter.GaussianBlur(110 * s))
    grad.paste(Image.new("RGBA", (big, big), DAY_SKY + (255,)), (0, 0), glow)
    tile = Image.new("L", (big, big), 0)
    ImageDraw.Draw(tile).rounded_rectangle([pad, pad, big - pad, big - pad], radius=radius, fill=255)
    img.paste(grad, (0, 0), tile)

    # the cloud floats: a soft navy shadow under it, then the cloud in Cloud White
    shadow = cloud_mask(big, dy=34).filter(ImageFilter.GaussianBlur(26 * s))
    shadow = Image.composite(shadow, Image.new("L", (big, big), 0), tile).point(lambda v: v * 0.45)
    img.paste(Image.new("RGBA", (big, big), NAVY + (255,)), (0, 0), shadow)
    img.paste(Image.new("RGBA", (big, big), WHITE + (255,)), (0, 0), cloud_mask(big))

    # the "9" in Lilita One, Midnight Navy, sitting in the body of the cloud
    d = ImageDraw.Draw(img)
    font = ImageFont.truetype(str(FONT), int(300 * s))
    l, t, r, b = d.textbbox((0, 0), "9", font=font)
    cx, cy = 516 * s, 590 * s
    d.text((cx - (l + r) / 2, cy - (t + b) / 2), "9", font=font, fill=NAVY + (255,))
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
