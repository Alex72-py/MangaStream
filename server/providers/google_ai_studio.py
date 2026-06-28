"""
providers/google_ai_studio.py
------------------------------
Google AI Studio (Gemini) provider adapter.

Handles:
  Stage "ocr"         -> Gemini vision -> [{x, y, width, height, text, ...}]
  Stage "translation" -> Gemini text   -> [{..., translated_text}]

Uses the REST endpoint directly (no SDK) to avoid version drift.
All images are passed as base64; nothing touches disk.
"""

from __future__ import annotations

import base64
import io
import json
import re
import time
from typing import Any

import aiohttp

from .base import ModelCategory, ModelInfo, Provider, ProviderResult

GENAI_BASE = "https://generativelanguage.googleapis.com/v1beta"
MODELS_URL = f"{GENAI_BASE}/models"
TIMEOUT = aiohttp.ClientTimeout(total=90)

OCR_PROMPT = """You are an OCR engine for manga and manhua pages.
Analyse the image and return ONLY a JSON array.  Each element must have:
  x, y, width, height  (integers, pixel coordinates of the bounding box)
  text                 (the original Japanese or Chinese text as-is)
  font_size            (estimated px, integer)
  color                (dominant text colour, hex string e.g. "#000000")
  rotation             (degrees clockwise, 0 for normal horizontal text)
Order the boxes in natural reading order (right-to-left for Japanese).
Return only valid JSON — no markdown fences, no prose.
"""

TRANSLATE_PROMPT = """You are an expert manga/manhua translator (JA/ZH → EN).
You receive a JSON array of objects that each have a "text" field.
Return ONLY a JSON array with the same objects, adding a "translated_text" field
to each one.  Keep the same order.  Return only valid JSON, no markdown.
"""

# Gemini models known to support vision
_VISION_PATTERN = re.compile(r"gemini", re.IGNORECASE)


def _categorise(model_id: str, description: str) -> list[ModelCategory]:
    cats: list[ModelCategory] = [ModelCategory.CHAT]
    low = (model_id + " " + description).lower()
    if "vision" in low or "gemini" in low:
        cats.append(ModelCategory.VISION_GENERAL)
        cats.append(ModelCategory.OCR)
        cats.append(ModelCategory.TRANSLATION)
    elif "text" in low or "pro" in low or "flash" in low:
        cats.append(ModelCategory.TRANSLATION)
    return cats


class GoogleAIStudioProvider(Provider):
    name = "google"

    # ------------------------------------------------------------------
    async def validate_key(self, api_key: str) -> tuple[bool, list[ModelInfo]]:
        url = f"{MODELS_URL}?key={api_key}&pageSize=100"
        try:
            async with aiohttp.ClientSession(timeout=TIMEOUT) as session:
                async with session.get(url) as resp:
                    if resp.status == 401:
                        return False, []
                    if resp.status != 200:
                        return False, []
                    body = await resp.json()
        except Exception:
            return False, []

        models: list[ModelInfo] = []
        for m in body.get("models", []):
            mid = m.get("name", "").replace("models/", "")
            desc = m.get("description", "")
            ctx = m.get("inputTokenLimit", 8192) or 8192
            info = ModelInfo(
                id=mid,
                name=m.get("displayName", mid),
                categories=_categorise(mid, desc),
                context_length=ctx,
                supports_vision=ModelCategory.VISION_GENERAL
                in _categorise(mid, desc),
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
        url = f"{GENAI_BASE}/models/{model}:generateContent?key={api_key}"
        payload = {
            "contents": [
                {
                    "parts": [
                        {"text": OCR_PROMPT},
                        {
                            "inline_data": {
                                "mime_type": "image/png",
                                "data": image_b64,
                            }
                        },
                    ]
                }
            ],
            "generationConfig": {"temperature": 0.0, "maxOutputTokens": 4096},
        }
        try:
            async with aiohttp.ClientSession(timeout=TIMEOUT) as session:
                async with session.post(url, json=payload) as resp:
                    body = await resp.json()
                    if resp.status != 200:
                        return ProviderResult(
                            success=False,
                            data={},
                            error=body.get("error", {}).get("message", "OCR failed"),
                        )
        except Exception as exc:
            return ProviderResult(success=False, data={}, error=str(exc))

        raw = (
            body.get("candidates", [{}])[0]
            .get("content", {})
            .get("parts", [{}])[0]
            .get("text", "[]")
        )
        try:
            boxes = json.loads(re.sub(r"```(?:json)?|```", "", raw).strip())
        except json.JSONDecodeError:
            boxes = []
        return ProviderResult(success=True, data={"boxes": boxes})

    # ------------------------------------------------------------------
    async def _translate(
        self, model: str, api_key: str, data: dict
    ) -> ProviderResult:
        boxes = data.get("boxes", [])
        if not boxes:
            return ProviderResult(success=True, data={"translations": []})

        url = f"{GENAI_BASE}/models/{model}:generateContent?key={api_key}"
        payload = {
            "contents": [
                {
                    "parts": [
                        {"text": TRANSLATE_PROMPT},
                        {"text": json.dumps(boxes, ensure_ascii=False)},
                    ]
                }
            ],
            "generationConfig": {"temperature": 0.3, "maxOutputTokens": 4096},
        }
        try:
            async with aiohttp.ClientSession(timeout=TIMEOUT) as session:
                async with session.post(url, json=payload) as resp:
                    body = await resp.json()
                    if resp.status != 200:
                        return ProviderResult(
                            success=False,
                            data={},
                            error=body.get("error", {}).get("message", "Translation failed"),
                        )
        except Exception as exc:
            return ProviderResult(success=False, data={}, error=str(exc))

        raw = (
            body.get("candidates", [{}])[0]
            .get("content", {})
            .get("parts", [{}])[0]
            .get("text", "[]")
        )
        try:
            translations = json.loads(
                re.sub(r"```(?:json)?|```", "", raw).strip()
            )
        except json.JSONDecodeError:
            translations = boxes  # fallback: return originals
        return ProviderResult(success=True, data={"translations": translations})
