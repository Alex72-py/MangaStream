"""
openai_compatible.py
--------------------
A universal connector for ANY OpenAI-compatible chat-completions endpoint.

This single module covers OpenAI, OpenRouter, NVIDIA NIM, Groq, local Ollama, and
most other providers, because they all speak the same JSON dialect. It is the
"Bring Your Own Model" escape hatch: point it at any base URL + model + key.

Roles:
  * get_text_and_boxes(image, base_url, key, model) -> OCR + boxes (vision model)
  * translate(texts, base_url, key, model)          -> JA/ZH -> EN
"""

import base64
import io
import json
import re

import requests

TIMEOUT = 120

VISION_PROMPT = (
    "You are an OCR engine for manga/manhua pages. Detect every speech bubble and "
    "caption (Japanese or Chinese). Return ONLY JSON: "
    '{"items":[{"text":"...","box":[x,y,width,height]}]} with PIXEL coordinates '
    "relative to the top-left. If none, return {\"items\":[]}."
)

TRANSLATE_SYSTEM = (
    "You are an expert manga/manhua translator. Translate each item of the input "
    "JSON array (Japanese or Chinese) into concise, natural, character-appropriate "
    'English. Return ONLY JSON: {"translations":["..."]} with identical length/order.'
)


def _pil_to_data_url(image) -> str:
    buf = io.BytesIO()
    image.save(buf, format="JPEG", quality=90)
    b64 = base64.b64encode(buf.getvalue()).decode("utf-8")
    return f"data:image/jpeg;base64,{b64}"


def _extract_json(text: str) -> dict:
    text = text.strip()
    text = re.sub(r"^```(?:json)?", "", text).strip()
    text = re.sub(r"```$", "", text).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.DOTALL)
        if m:
            return json.loads(m.group(0))
        raise


def _chat(base_url, api_key, payload):
    if not api_key:
        raise ValueError("API key is missing.")
    url = base_url.rstrip("/") + "/chat/completions"
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    resp = requests.post(url, headers=headers, json=payload, timeout=TIMEOUT)
    if resp.status_code != 200:
        raise RuntimeError(f"Provider error {resp.status_code}: {resp.text[:300]}")
    return resp.json()["choices"][0]["message"]["content"]


def get_text_and_boxes(image, base_url, api_key, model):
    payload = {
        "model": model,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": VISION_PROMPT},
                    {"type": "image_url", "image_url": {"url": _pil_to_data_url(image)}},
                ],
            }
        ],
        "temperature": 0.1,
    }
    content = _chat(base_url, api_key, payload)
    parsed = _extract_json(content)
    texts, boxes = [], []
    for item in parsed.get("items", []):
        t = (item.get("text") or "").strip()
        b = item.get("box")
        if not t or not b or len(b) != 4:
            continue
        x, y, w, h = [max(0, int(round(v))) for v in b]
        if w > 0 and h > 0:
            texts.append(t)
            boxes.append([x, y, w, h])
    return {"texts": texts, "boxes": boxes}


def translate(texts, base_url, api_key, model):
    if not texts:
        return []
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": TRANSLATE_SYSTEM},
            {"role": "user", "content": json.dumps(texts, ensure_ascii=False)},
        ],
        "temperature": 0.2,
    }
    content = _chat(base_url, api_key, payload)
    parsed = _extract_json(content)
    out = parsed.get("translations", [])
    if len(out) < len(texts):
        out += [""] * (len(texts) - len(out))
    return out[: len(texts)]
