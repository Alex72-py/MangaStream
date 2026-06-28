"""
providers/openrouter.py
------------------------
OpenRouter provider adapter.

OpenRouter exposes hundreds of models (Claude, Llama, Mistral, free tier, …)
through a single OpenAI-compatible endpoint.  After key validation we fetch the
full model list and tag each model with the appropriate ModelCategory flags.

Handles:
  Stage "ocr"         -> vision-capable models only
  Stage "translation" -> any chat/vision model
"""

from __future__ import annotations

import json
import re
import time

import aiohttp

from .base import ModelCategory, ModelInfo, Provider, ProviderResult

OR_BASE = "https://openrouter.ai/api/v1"
TIMEOUT = aiohttp.ClientTimeout(total=90)

SYSTEM_PROMPT = (
    "You are an expert manga and manhua translator. "
    "You will receive a JSON array of objects each with a \"text\" field "
    "(Japanese or Chinese source text). "
    "Return ONLY a JSON array with the same objects, adding \"translated_text\" "
    "(English). Same order. Valid JSON only, no markdown."
)

OCR_SYSTEM_PROMPT = (
    "You are an OCR engine for manga pages. "
    "Analyse the image and return ONLY a JSON array where each element has: "
    "x, y, width, height (pixel bounding box), text (original JA/ZH), "
    "font_size (int px), color (hex), rotation (degrees). "
    "Return valid JSON only."
)


def _categorise_or(model: dict) -> list[ModelCategory]:
    """Infer ModelCategory list from OpenRouter model metadata."""
    mid = (model.get("id") or "").lower()
    desc = (model.get("description") or "").lower()
    arch = (model.get("architecture") or {})
    modality = arch.get("modality", "")
    cats: list[ModelCategory] = [ModelCategory.CHAT]

    vision = "image" in modality or "vision" in mid or "vision" in desc
    if vision:
        cats.append(ModelCategory.VISION_GENERAL)
        cats.append(ModelCategory.OCR)

    # All chat models can do translation
    cats.append(ModelCategory.TRANSLATION)

    if "code" in mid or "coder" in mid:
        cats.append(ModelCategory.CODE)

    return cats


class OpenRouterProvider(Provider):
    name = "openrouter"

    # ------------------------------------------------------------------
    async def validate_key(self, api_key: str) -> tuple[bool, list[ModelInfo]]:
        url = f"{OR_BASE}/models"
        headers = {"Authorization": f"Bearer {api_key}"}
        try:
            async with aiohttp.ClientSession(timeout=TIMEOUT) as session:
                async with session.get(url, headers=headers) as resp:
                    if resp.status == 401:
                        return False, []
                    if resp.status != 200:
                        return False, []
                    body = await resp.json()
        except Exception:
            return False, []

        models: list[ModelInfo] = []
        for m in body.get("data", []):
            pricing = m.get("pricing", {})
            info = ModelInfo(
                id=m.get("id", ""),
                name=m.get("name", m.get("id", "")),
                categories=_categorise_or(m),
                context_length=m.get("context_length", 8192),
                supports_vision=ModelCategory.VISION_GENERAL
                in _categorise_or(m),
                pricing_input=float(pricing.get("prompt", 0) or 0) * 1e6,
                pricing_output=float(pricing.get("completion", 0) or 0) * 1e6,
            )
            models.append(info)
        return True, models

    # ------------------------------------------------------------------
    async def execute(
        self,
        stage: str,
        model: str,
        api_key: str,
        input_data: dict,
    ) -> ProviderResult:
        t0 = time.monotonic()
        if stage == "ocr":
            result = await self._ocr(model, api_key, input_data)
        elif stage == "translation":
            result = await self._translate(model, api_key, input_data)
        else:
            return ProviderResult(
                success=False, data={}, error=f"Unsupported stage: {stage}"
            )
        result.latency_ms = int((time.monotonic() - t0) * 1000)
        return result

    # ------------------------------------------------------------------
    async def _ocr(self, model: str, api_key: str, data: dict) -> ProviderResult:
        image_b64 = data.get("image", "")
        url = f"{OR_BASE}/chat/completions"
        headers = {
            "Authorization": f"Bearer {api_key}",
            "HTTP-Referer": "https://github.com/Alex72-py/MangaStream",
            "X-Title": "MangaStream",
        }
        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": OCR_SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:image/png;base64,{image_b64}"
                            },
                        }
                    ],
                },
            ],
            "max_tokens": 4096,
            "temperature": 0.0,
        }
        try:
            async with aiohttp.ClientSession(timeout=TIMEOUT) as session:
                async with session.post(url, json=payload, headers=headers) as resp:
                    body = await resp.json()
                    if resp.status != 200:
                        err = body.get("error", {}).get("message", "OCR failed")
                        return ProviderResult(success=False, data={}, error=err)
        except Exception as exc:
            return ProviderResult(success=False, data={}, error=str(exc))

        raw = body["choices"][0]["message"]["content"]
        try:
            boxes = json.loads(re.sub(r"```(?:json)?|```", "", raw).strip())
        except Exception:
            boxes = []
        return ProviderResult(success=True, data={"boxes": boxes})

    # ------------------------------------------------------------------
    async def _translate(
        self, model: str, api_key: str, data: dict
    ) -> ProviderResult:
        boxes = data.get("boxes", [])
        if not boxes:
            return ProviderResult(success=True, data={"translations": []})

        url = f"{OR_BASE}/chat/completions"
        headers = {
            "Authorization": f"Bearer {api_key}",
            "HTTP-Referer": "https://github.com/Alex72-py/MangaStream",
            "X-Title": "MangaStream",
        }
        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": json.dumps(boxes, ensure_ascii=False),
                },
            ],
            "max_tokens": 4096,
            "temperature": 0.3,
        }
        try:
            async with aiohttp.ClientSession(timeout=TIMEOUT) as session:
                async with session.post(url, json=payload, headers=headers) as resp:
                    body = await resp.json()
                    if resp.status != 200:
                        err = body.get("error", {}).get("message", "Translation failed")
                        return ProviderResult(success=False, data={}, error=err)
        except Exception as exc:
            return ProviderResult(success=False, data={}, error=str(exc))

        raw = body["choices"][0]["message"]["content"]
        try:
            translations = json.loads(
                re.sub(r"```(?:json)?|```", "", raw).strip()
            )
        except Exception:
            translations = boxes
        return ProviderResult(success=True, data={"translations": translations})
