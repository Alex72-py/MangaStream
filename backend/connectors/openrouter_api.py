"""
openrouter_api.py
-----------------
OpenRouter connector (OpenAI-compatible chat completions).

Role in the pipeline: translation (JA/ZH -> EN). OpenRouter exposes dozens of
models (Claude, Llama, Mistral, free tiers, etc.) through one standard endpoint,
so the user just picks a model name in config.json.
"""

import json
import re

import requests

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
TIMEOUT = 90

SYSTEM_PROMPT = """You are an expert manga and manhua translator.
You will receive a JSON array of dialogue strings (Japanese or Chinese) in reading
order. Translate each into natural, conversational English.

Rules:
- Keep the casual, character-appropriate tone of comics.
- Keep each line concise so it fits inside a speech bubble.
- Auto-detect whether the source is Japanese or Chinese.
- Return ONLY a JSON object: {"translations": ["...", "..."]}
- The translations array MUST be the same length and order as the input array.
"""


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


def translate(texts, api_key: str, model: str = "anthropic/claude-3.5-sonnet") -> list:
    """Translate JA/ZH strings to EN via OpenRouter, preserving order/length."""
    if not texts:
        return []
    if not api_key:
        raise ValueError("OpenRouter API key is missing.")

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        # Optional attribution headers recommended by OpenRouter.
        "HTTP-Referer": "https://github.com/mangastream",
        "X-Title": "MangaStream",
    }
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": "Input array:\n" + json.dumps(texts, ensure_ascii=False),
            },
        ],
        "temperature": 0.2,
        "response_format": {"type": "json_object"},
    }

    resp = requests.post(OPENROUTER_URL, headers=headers, json=payload, timeout=TIMEOUT)
    if resp.status_code != 200:
        raise RuntimeError(f"OpenRouter error {resp.status_code}: {resp.text[:300]}")

    data = resp.json()
    try:
        content = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError):
        raise RuntimeError(f"Unexpected OpenRouter response: {json.dumps(data)[:300]}")

    parsed = _extract_json(content)
    translations = parsed.get("translations", [])
    if len(translations) < len(texts):
        translations += [""] * (len(texts) - len(translations))
    return translations[: len(texts)]
