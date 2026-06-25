"""Generate simple gradient MangaStream icons (16/48/128) for the extension."""
from PIL import Image, ImageDraw, ImageFont
import os

OUT = os.path.join(os.path.dirname(__file__), "extension", "icons")
os.makedirs(OUT, exist_ok=True)


def lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def make(size):
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    c1, c2 = (255, 95, 109), (255, 195, 113)  # ff5f6d -> ffc371
    for y in range(size):
        draw.line([(0, y), (size, y)], fill=lerp(c1, c2, y / max(1, size - 1)))
    # rounded mask
    mask = Image.new("L", (size, size), 0)
    md = ImageDraw.Draw(mask)
    r = int(size * 0.22)
    md.rounded_rectangle([0, 0, size - 1, size - 1], radius=r, fill=255)
    img.putalpha(mask)
    # "M" glyph
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", int(size * 0.62))
    except Exception:
        font = ImageFont.load_default()
    bbox = draw.textbbox((0, 0), "M", font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    draw.text(((size - tw) / 2 - bbox[0], (size - th) / 2 - bbox[1]), "M", font=font, fill=(255, 255, 255, 235))
    return img


for s in (16, 48, 128):
    make(s).save(os.path.join(OUT, f"icon{s}.png"))
    print("wrote", f"icon{s}.png")
