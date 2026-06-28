"""
utils/image.py
--------------
Image encode/decode helpers.  Everything stays in RAM (io.BytesIO).
"""

from __future__ import annotations

import base64
import io
from PIL import Image


def b64_to_pil(data: str) -> Image.Image:
    """Decode base64 PNG/JPEG string to a PIL Image."""
    raw = base64.b64decode(data)
    return Image.open(io.BytesIO(raw)).convert("RGBA")


def pil_to_b64(img: Image.Image, fmt: str = "PNG") -> str:
    """Encode a PIL Image to base64 string."""
    buf = io.BytesIO()
    img.convert("RGB").save(buf, format=fmt, optimize=True)
    return base64.b64encode(buf.getvalue()).decode()


def ensure_png_b64(data: str) -> str:
    """Re-encode any base64 image as PNG (normalises JPEG input)."""
    img = b64_to_pil(data)
    return pil_to_b64(img, "PNG")


def validate_b64_image(data: str) -> bool:
    """Return True if data is a valid base64-encoded image."""
    try:
        b64_to_pil(data)
        return True
    except Exception:
        return False
