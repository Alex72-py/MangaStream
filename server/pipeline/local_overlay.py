"""
pipeline/local_overlay.py
--------------------------
Local (no-network) PIL-based text overlay renderer.

Used as the default render stage when no NIM model is configured,
or as a fallback when the NIM render stage fails.

Input:
  image_b64    : base64-encoded PNG
  translations : list of dicts with keys:
                   x, y, width, height, translated_text,
                   rotation (degrees), color (hex, optional)

Output:
  base64-encoded PNG with translated text overlaid on the original image.
"""

from __future__ import annotations

import base64
import io
import math
import os
import textwrap

from PIL import Image, ImageDraw, ImageFont

# Try to use the bundled comic font; fall back to PIL default
_FONT_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "backend", "fonts")
_COMIC_FONT = os.path.join(_FONT_DIR, "comic.ttf")


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    if os.path.isfile(_COMIC_FONT):
        try:
            return ImageFont.truetype(_COMIC_FONT, size)
        except Exception:
            pass
    try:
        return ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", size)
    except Exception:
        return ImageFont.load_default()


def _hex_to_rgb(value: str) -> tuple[int, int, int]:
    value = value.lstrip("#")
    if len(value) == 3:
        value = "".join(c * 2 for c in value)
    return tuple(int(value[i: i + 2], 16) for i in (0, 2, 4))


def _contrast_color(bg: tuple[int, int, int]) -> tuple[int, int, int]:
    luminance = 0.299 * bg[0] + 0.587 * bg[1] + 0.114 * bg[2]
    return (0, 0, 0) if luminance > 128 else (255, 255, 255)


def _fill_box(draw: ImageDraw.Draw, box: dict) -> None:
    """White-fill the bounding box to erase original text."""
    x, y, w, h = box["x"], box["y"], box["width"], box["height"]
    draw.rectangle([x, y, x + w, y + h], fill=(255, 255, 255))


def _auto_font_size(text: str, width: int, height: int, max_size: int = 24) -> int:
    """Binary-search for the largest font that fits in the box."""
    lo, hi = 6, max_size
    while lo < hi - 1:
        mid = (lo + hi) // 2
        font = _load_font(mid)
        wrapped = textwrap.fill(text, width=max(1, width // (mid // 2 + 1)))
        # Estimate height using line count
        lines = wrapped.count("\n") + 1
        if mid * lines <= height and font.getlength(text) * 0.6 <= width:
            lo = mid
        else:
            hi = mid
    return lo


def render_overlay(image_b64: str, translations: list[dict]) -> str:
    """
    Draw translated text boxes onto the original image.
    Returns base64-encoded PNG.
    """
    raw = base64.b64decode(image_b64)
    img = Image.open(io.BytesIO(raw)).convert("RGBA")
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    for box in translations:
        x = int(box.get("x", 0))
        y = int(box.get("y", 0))
        w = int(box.get("width", 80))
        h = int(box.get("height", 20))
        text = box.get("translated_text", box.get("text", ""))
        rotation = float(box.get("rotation", 0))
        color_hex = box.get("color", "#000000")

        if not text:
            continue

        # Erase original text with white fill
        draw.rectangle([x, y, x + w, y + h], fill=(255, 255, 255, 220))

        font_size = _auto_font_size(text, w, h)
        font = _load_font(font_size)
        wrapped = textwrap.fill(text, width=max(1, w // max(1, font_size // 2)))

        try:
            text_color = _hex_to_rgb(color_hex)
        except Exception:
            text_color = (0, 0, 0)

        if rotation != 0:
            # Render text to a temp image and rotate it
            tmp = Image.new("RGBA", (w, h), (255, 255, 255, 0))
            tmp_draw = ImageDraw.Draw(tmp)
            tmp_draw.text((0, 0), wrapped, font=font, fill=text_color + (255,))
            tmp = tmp.rotate(-rotation, expand=True)
            overlay.paste(tmp, (x, y), tmp)
        else:
            draw.text((x + 2, y + 2), wrapped, font=font, fill=text_color + (255,))

    combined = Image.alpha_composite(img, overlay).convert("RGB")
    buf = io.BytesIO()
    combined.save(buf, format="PNG", optimize=True)
    return base64.b64encode(buf.getvalue()).decode()
