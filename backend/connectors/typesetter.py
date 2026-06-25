"""
typesetter.py
-------------
Local image operations (no AI, no network):
  * local_clean(image, boxes)            -> erase original text by filling boxes
  * draw_text(image, translations, boxes, config) -> word-wrap + auto-fit EN text

Everything operates on PIL images held in RAM.
"""

import os

from PIL import Image, ImageDraw, ImageFont


# ------------------------------- Helpers ---------------------------------- #
def _hex_to_rgb(value: str):
    value = value.lstrip("#")
    if len(value) == 3:
        value = "".join(c * 2 for c in value)
    return tuple(int(value[i : i + 2], 16) for i in (0, 2, 4))


def _sample_bubble_color(image: Image.Image, box):
    """Sample the dominant (likely background) color just inside a box's corners."""
    x, y, w, h = box
    width, height = image.size
    pts = [
        (min(max(x + 2, 0), width - 1), min(max(y + 2, 0), height - 1)),
        (min(max(x + w - 3, 0), width - 1), min(max(y + 2, 0), height - 1)),
        (min(max(x + 2, 0), width - 1), min(max(y + h - 3, 0), height - 1)),
        (min(max(x + w - 3, 0), width - 1), min(max(y + h - 3, 0), height - 1)),
    ]
    samples = [image.getpixel(p) for p in pts]
    # Pick the brightest corner sample -> usually the bubble fill (white).
    return max(samples, key=lambda c: sum(c[:3]))


def _load_font(font_path: str, size: int) -> ImageFont.FreeTypeFont:
    try:
        if font_path and os.path.exists(font_path):
            return ImageFont.truetype(font_path, size)
    except Exception:  # noqa: BLE001
        pass
    # Fall back to a bundled DejaVu (ships with Pillow) so text always renders.
    try:
        return ImageFont.truetype("DejaVuSans-Bold.ttf", size)
    except Exception:  # noqa: BLE001
        return ImageFont.load_default()


def _text_size(draw, text, font):
    bbox = draw.textbbox((0, 0), text, font=font)
    return bbox[2] - bbox[0], bbox[3] - bbox[1]


def _wrap_text(draw, text, font, max_width):
    """Greedy word-wrap that also splits over-long single words."""
    words = text.split()
    if not words:
        return [""]
    lines, current = [], ""
    for word in words:
        trial = word if not current else current + " " + word
        w, _ = _text_size(draw, trial, font)
        if w <= max_width or not current:
            current = trial
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


# ------------------------------- Cleaning --------------------------------- #
def local_clean(image: Image.Image, boxes) -> Image.Image:
    """Erase text by filling each box with its sampled bubble background color."""
    img = image.copy()
    draw = ImageDraw.Draw(img)
    for box in boxes:
        x, y, w, h = box
        fill = _sample_bubble_color(img, box)
        # Slightly inflate to fully cover anti-aliased glyph edges.
        pad = 2
        draw.rectangle([x - pad, y - pad, x + w + pad, y + h + pad], fill=fill)
    return img


# ------------------------------ Typesetting ------------------------------- #
def draw_text(image: Image.Image, translations, boxes, config) -> Image.Image:
    """Auto-fit and center each translated string inside its box."""
    ts = config.get("typesetting", {})
    font_path = ts.get("font_file", "")
    if font_path and not os.path.isabs(font_path):
        base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        font_path = os.path.join(base, font_path)
    max_font = int(ts.get("max_font_size", 32))
    min_font = int(ts.get("min_font_size", 10))
    line_spacing = float(ts.get("line_spacing", 1.1))
    text_color = _hex_to_rgb(ts.get("text_color", "#000000"))

    img = image.copy()
    draw = ImageDraw.Draw(img)

    for text, box in zip(translations, boxes):
        if not text:
            continue
        x, y, w, h = box
        inner_w = max(8, int(w * 0.92))
        inner_h = max(8, int(h * 0.92))

        # Shrink font until the wrapped text fits the box height & width.
        chosen_font, chosen_lines, chosen_lh = None, None, 0
        for size in range(max_font, min_font - 1, -1):
            font = _load_font(font_path, size)
            lines = _wrap_text(draw, text, font, inner_w)
            _, line_h = _text_size(draw, "Ag", font)
            line_h = int(line_h * line_spacing) or size
            total_h = line_h * len(lines)
            widest = max((_text_size(draw, ln, font)[0] for ln in lines), default=0)
            if total_h <= inner_h and widest <= inner_w:
                chosen_font, chosen_lines, chosen_lh = font, lines, line_h
                break
        if chosen_font is None:
            # Use the smallest size even if it slightly overflows.
            chosen_font = _load_font(font_path, min_font)
            chosen_lines = _wrap_text(draw, text, chosen_font, inner_w)
            _, lh = _text_size(draw, "Ag", chosen_font)
            chosen_lh = int(lh * line_spacing) or min_font

        # Vertically center the block.
        block_h = chosen_lh * len(chosen_lines)
        start_y = y + max(0, (h - block_h) // 2)

        for i, line in enumerate(chosen_lines):
            lw, _ = _text_size(draw, line, chosen_font)
            line_x = x + max(0, (w - lw) // 2)
            line_y = start_y + i * chosen_lh
            # Thin white halo for readability over busy art.
            _draw_outlined(draw, (line_x, line_y), line, chosen_font, text_color)
    return img


def _draw_outlined(draw, pos, text, font, fill, halo=(255, 255, 255)):
    x, y = pos
    for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
        draw.text((x + dx, y + dy), text, font=font, fill=halo)
    draw.text((x, y), text, font=font, fill=fill)
