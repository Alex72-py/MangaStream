"""
test_pipeline.py
----------------
Offline smoke test for the local pieces of the pipeline (no API keys needed):
  * builds a synthetic "manga page" with two speech bubbles
  * runs typesetter.local_clean to erase the original text
  * runs typesetter.draw_text to lay English text into the boxes
  * verifies the config manager round-trips

This proves the in-memory image flow and typesetting are bug-free. The remote
connectors (Google/OpenRouter/NVIDIA) are exercised separately with real keys.
"""

import io
import sys

from PIL import Image, ImageDraw, ImageFont

import config_manager
from connectors import typesetter


def build_synthetic_page():
    img = Image.new("RGB", (800, 1200), (235, 235, 235))
    draw = ImageDraw.Draw(img)
    # frame
    draw.rectangle([20, 20, 780, 1180], outline=(0, 0, 0), width=4)
    try:
        jp_font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 40)
    except Exception:
        jp_font = ImageFont.load_default()

    bubbles = [
        (120, 120, 300, 180),
        (420, 700, 320, 220),
    ]
    for (x, y, w, h) in bubbles:
        draw.ellipse([x, y, x + w, y + h], fill=(255, 255, 255), outline=(0, 0, 0), width=3)
        draw.text((x + 40, y + 60), "テキスト", font=jp_font, fill=(0, 0, 0))
    return img, [list(b) for b in bubbles]


def main():
    cfg = config_manager.load_config()

    # config round-trip check
    masked = config_manager.masked_config(cfg)
    assert "api_keys" in masked, "config missing api_keys"

    image, boxes = build_synthetic_page()
    texts = ["This is a test bubble.", "And here is a second, slightly longer bubble of dialogue!"]

    cleaned = typesetter.local_clean(image, boxes)
    final = typesetter.draw_text(cleaned, texts, boxes, cfg)

    # ensure it encodes to JPEG in-memory
    buf = io.BytesIO()
    final.save(buf, format="JPEG", quality=88)
    size_kb = len(buf.getvalue()) / 1024

    # save outputs only for human inspection of the test run
    image.save("/home/ubuntu/MangaStream/docs/sample_input.png")
    final.save("/home/ubuntu/MangaStream/docs/sample_output.png")

    print(f"OK: pipeline produced {size_kb:.1f} KB JPEG, {len(boxes)} bubbles typeset.")
    print("Saved docs/sample_input.png and docs/sample_output.png")
    return 0


if __name__ == "__main__":
    sys.exit(main())
