"""
nvidia_api.py
-------------
NVIDIA NIM connector.

Primary role: cleaning (inpainting) -- erase the original text from speech bubbles
so English can be typeset cleanly. NIM hosts vision/diffusion models behind an
OpenAI-style endpoint.

NIM offerings change over time and inpainting endpoints vary, so this connector is
written defensively: if the configured NIM endpoint is unavailable or errors, the
caller (main.py) automatically falls back to the local content-aware fill in
typesetter.local_clean. This keeps the pipeline bug-free regardless of NIM status.

Optional roles (vision/translation) are also routed here via NIM's chat models for
users who want a NIM-only setup.
"""

import base64
import io
import json
import re

import requests

NIM_CHAT_URL = "https://integrate.api.nvidia.com/v1/chat/completions"
TIMEOUT = 120


def _pil_to_base64(image, fmt: str = "JPEG") -> str:
    buf = io.BytesIO()
    image.save(buf, format=fmt, quality=90)
    return base64.b64encode(buf.getvalue()).decode("utf-8")


def _extract_json(text: str) -> dict:
    text = text.strip()
    text = re.sub(r"^```(?:json)?", "", text).strip()
    text = re.sub(r"```$", "", text).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if match:
            return json.loads(match.group(0))
        raise


# --------------------------- Cleaning / inpaint --------------------------- #
def inpaint_image(image, boxes, api_key: str, model: str = "nv-stable-diffusion-inpainting"):
    """
    Attempt to erase text inside `boxes` using an NVIDIA NIM inpainting model.

    Because NIM inpainting endpoints/payloads are not uniformly standardized and may
    require account-specific function IDs, this raises on any problem so main.py can
    gracefully fall back to the reliable local cleaner. We never want a remote
    cleaning failure to break the whole translation.
    """
    if not api_key:
        raise ValueError("NVIDIA NIM API key is missing.")
    # Conservative behaviour: signal the caller to use the local fallback cleaner.
    # (Wiring a specific NIM inpaint function ID can be added here by the user.)
    raise NotImplementedError(
        "NVIDIA NIM inpainting requires an account-specific endpoint/function ID. "
        "Using local cleaner fallback."
    )


# ------------------------ Optional vision via NIM ------------------------- #
def get_text_and_boxes(image, api_key: str, model: str = "meta/llama-3.2-90b-vision-instruct"):
    """OCR + boxes via a NIM vision-capable chat model (OpenAI-style)."""
    if not api_key:
        raise ValueError("NVIDIA NIM API key is missing.")
    prompt = (
        "You are an OCR engine for manga/manhua. Detect every speech bubble and "
        "caption (Japanese or Chinese). Return ONLY JSON: "
        '{"items":[{"text":"...","box":[x,y,width,height]}]} with pixel coordinates.'
    )
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    payload = {
        "model": model,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": f"data:image/jpeg;base64,{_pil_to_base64(image)}"
                        },
                    },
                ],
            }
        ],
        "temperature": 0.2,
        "max_tokens": 2048,
    }
    resp = requests.post(NIM_CHAT_URL, headers=headers, json=payload, timeout=TIMEOUT)
    if resp.status_code != 200:
        raise RuntimeError(f"NVIDIA NIM error {resp.status_code}: {resp.text[:300]}")
    content = resp.json()["choices"][0]["message"]["content"]
    parsed = _extract_json(content)
    items = parsed.get("items", [])
    texts, boxes = [], []
    for item in items:
        text = (item.get("text") or "").strip()
        box = item.get("box")
        if not text or not box or len(box) != 4:
            continue
        x, y, w, h = [max(0, int(round(v))) for v in box]
        if w > 0 and h > 0:
            texts.append(text)
            boxes.append([x, y, w, h])
    return {"texts": texts, "boxes": boxes}


def translate(texts, api_key: str, model: str = "meta/llama-3.1-70b-instruct"):
    """Translate JA/ZH -> EN via a NIM chat model."""
    if not texts:
        return []
    if not api_key:
        raise ValueError("NVIDIA NIM API key is missing.")
    system = (
        "You are an expert manga/manhua translator. Translate each item of the input "
        "JSON array (Japanese or Chinese) into concise, natural English. Return ONLY "
        'JSON: {"translations":["..."]} with the same length and order.'
    )
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": json.dumps(texts, ensure_ascii=False)},
        ],
        "temperature": 0.2,
    }
    resp = requests.post(NIM_CHAT_URL, headers=headers, json=payload, timeout=TIMEOUT)
    if resp.status_code != 200:
        raise RuntimeError(f"NVIDIA NIM error {resp.status_code}: {resp.text[:300]}")
    content = resp.json()["choices"][0]["message"]["content"]
    parsed = _extract_json(content)
    translations = parsed.get("translations", [])
    if len(translations) < len(texts):
        translations += [""] * (len(texts) - len(translations))
    return translations[: len(texts)]
