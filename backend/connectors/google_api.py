"""
google_api.py
-------------
Google AI Studio (Gemini) connector.

Handles two pipeline roles:
  * get_text_and_boxes(image, key, model) -> OCR + bounding boxes
  * translate(texts, key, model)          -> JA/ZH -> EN translation

Gemini is used via the REST endpoint so we avoid SDK version drift. The image is
sent inline as base64; nothing touches disk.
"""

import base64
import io
import json
import re

import requests

GENAI_BASE = "https://generativelanguage.googleapis.com/v1beta/models"
TIMEOUT = 90

VISION_PROMPT = """You are an OCR engine for manga and manhua pages.
Analyze this comic image and detect every speech bubble, caption box, and visible
dialogue text. The source language is Japanese or Chinese.

Return ONLY a JSON object with this exact schema (no markdown, no commentary):
{
  "items": [
    {
      "text": "<original text exactly as written>",
      "box": [x, y, width, height]
    }
  ]
}

Rules:
- Coordinates are in PIXELS relative to the top-left corner of the image.
- "box" is [x, y, width, height] tightly around the text region.
- Read vertical Japanese text correctly (top-to-bottom, right-to-left columns).
- Ignore sound-effect art and untranslatable background scribbles.
- If no text is found, return {"items": []}.
"""

TRANSLATE_PROMPT = """You are an expert manga and manhua translator.
You will receive a JSON array of dialogue strings (Japanese or Chinese) in reading
order. Translate each into natural, conversational English.

Rules:
- Keep the casual, character-appropriate tone of comics.
- Keep each line concise so it fits inside a speech bubble.
- Auto-detect whether the source is Japanese or Chinese.
- Return ONLY a JSON object: {"translations": ["...", "..."]}
- The translations array MUST be the same length and order as the input array.
"""


def _pil_to_base64(image) -> str:
    buf = io.BytesIO()
    image.save(buf, format="JPEG", quality=90)
    return base64.b64encode(buf.getvalue()).decode("utf-8")


def _extract_json(text: str) -> dict:
    """Pull a JSON object out of a model response that may contain code fences."""
    text = text.strip()
    # Strip markdown code fences if present.
    text = re.sub(r"^```(?:json)?", "", text).strip()
    text = re.sub(r"```$", "", text).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        # Greedy match the outermost {...}
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if match:
            return json.loads(match.group(0))
        raise


def _call_gemini(model: str, api_key: str, parts: list) -> str:
    if not api_key:
        raise ValueError("Google AI Studio API key is missing.")
    url = f"{GENAI_BASE}/{model}:generateContent?key={api_key}"
    payload = {
        "contents": [{"parts": parts}],
        "generationConfig": {
            "temperature": 0.2,
            "response_mime_type": "application/json",
        },
    }
    resp = requests.post(url, json=payload, timeout=TIMEOUT)
    if resp.status_code != 200:
        raise RuntimeError(f"Gemini error {resp.status_code}: {resp.text[:300]}")
    data = resp.json()
    try:
        return data["candidates"][0]["content"]["parts"][0]["text"]
    except (KeyError, IndexError):
        raise RuntimeError(f"Unexpected Gemini response: {json.dumps(data)[:300]}")


def get_text_and_boxes(image, api_key: str, model: str = "gemini-2.0-flash") -> dict:
    """Run OCR + bounding box detection. Returns {'texts': [...], 'boxes': [...]}."""
    parts = [
        {"text": VISION_PROMPT},
        {"inline_data": {"mime_type": "image/jpeg", "data": _pil_to_base64(image)}},
    ]
    raw = _call_gemini(model, api_key, parts)
    parsed = _extract_json(raw)
    items = parsed.get("items", [])

    texts, boxes = [], []
    for item in items:
        text = (item.get("text") or "").strip()
        box = item.get("box")
        if not text or not box or len(box) != 4:
            continue
        # Clamp to non-negative ints.
        x, y, w, h = [max(0, int(round(v))) for v in box]
        if w <= 0 or h <= 0:
            continue
        texts.append(text)
        boxes.append([x, y, w, h])
    return {"texts": texts, "boxes": boxes}


def translate(texts, api_key: str, model: str = "gemini-2.0-flash") -> list:
    """Translate a list of JA/ZH strings to EN, preserving order/length."""
    if not texts:
        return []
    parts = [
        {"text": TRANSLATE_PROMPT},
        {"text": "Input array:\n" + json.dumps(texts, ensure_ascii=False)},
    ]
    raw = _call_gemini(model, api_key, parts)
    parsed = _extract_json(raw)
    translations = parsed.get("translations", [])
    # Guarantee alignment with input length.
    if len(translations) < len(texts):
        translations += [""] * (len(texts) - len(translations))
    return translations[: len(texts)]
