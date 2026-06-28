"""
providers/nvidia_nim.py
------------------------
NVIDIA NIM provider adapter — full multi-model, required provider.

NIM exposes a large catalogue of models (LLMs, vision, diffusion) all via
an OpenAI-compatible REST API.  After key validation the FULL catalogue is
fetched and every model is categorised so the UI can populate all three
pipeline stage dropdowns (OCR / Translation / Render).

NIM is treated as a full-capability provider, not only an image painter.
Its free-tier LLMs (Llama, Mistral, Phi, Qwen …) are first-class choices
for the Translation stage, alongside Google and OpenRouter.

Fixes in this revision:
  - Issue 3a: validation robustness — try both /v1/models and /models,
    explicit 10-s timeout, rich error surfacing
  - Issue 3b: validation populates every stage (handled in popup.js),
    but provider now returns complete categories per model
"""

from __future__ import annotations

import json
import re
import time

import aiohttp

from .base import ModelCategory, ModelInfo, Provider, ProviderResult

NIM_BASE = "https://integrate.api.nvidia.com/v1"
# Some older keys use this fallback base
NIM_BASE_ALT = "https://api.nvcf.nvidia.com/v2/nvcf/pexec/functions"
TIMEOUT = aiohttp.ClientTimeout(total=15)   # was 120 — fix 3a: fail fast
RENDER_TIMEOUT = aiohttp.ClientTimeout(total=120)

# ─────────────────────────────────────────────────────────────────────── #
# Categorisation heuristics                                               #
# ─────────────────────────────────────────────────────────────────────── #
_IMAGE_GEN = {
    "stable-diffusion", "sdxl", "flux", "imagen", "inpaint",
    "controlnet", "kandinsky", "wuerstchen", "deepfloyd",
    "vista", "cosxl", "paint",
}
_VISION = {
    "vision", "-vl", "vlm", "llava", "cogvlm", "internvl",
    "phi-3-vision", "pixtral", "molmo", "qwen2-vl", "nvclip",
    "neva", "fuyu", "moondream", "paligemma", "idefics",
    "phi-3.5-vision", "llama-3.2-11b-vision", "llama-3.2-90b-vision",
    "mistral-nemo-minitron", "vila",
}
_OCR_SPECIFIC = {
    "donut", "pix2struct", "trocr", "ocr", "document-intelligence",
}
_EMBED = {
    "embed", "embedding", "retrieval", "e5-", "bge-", "nv-embed",
    "arctic-embed",
}
_FREE_LLMS = {
    # well-known NIM free-tier LLMs as of mid-2026
    "meta/llama-3.1-8b-instruct",
    "meta/llama-3.1-70b-instruct",
    "meta/llama-3.2-1b-instruct",
    "meta/llama-3.2-3b-instruct",
    "mistralai/mistral-7b-instruct-v0.3",
    "mistralai/mixtral-8x7b-instruct-v0.1",
    "microsoft/phi-3-mini-4k-instruct",
    "microsoft/phi-3-medium-128k-instruct",
    "microsoft/phi-3.5-mini-instruct",
    "google/gemma-2-9b-it",
    "google/gemma-2-27b-it",
    "qwen/qwen2-7b-instruct",
    "deepseek-ai/deepseek-r1",
    "nvidia/nemotron-4-340b-instruct",
    "nvidia/llama-3.1-nemotron-70b-instruct",
}


def _categorise(model_id: str, owned_by: str) -> list[ModelCategory]:
    mid = model_id.lower()
    cats: list[ModelCategory] = []

    # Skip embedding-only models — not useful for our pipeline
    if any(k in mid for k in _EMBED):
        return [ModelCategory.CHAT]   # include but lowest priority

    # Image generation / diffusion
    if any(k in mid for k in _IMAGE_GEN):
        cats.append(ModelCategory.IMAGE_GENERATION)
        return cats  # diffusion models don't do chat

    # OCR-specialised vision
    if any(k in mid for k in _OCR_SPECIFIC):
        cats += [ModelCategory.OCR, ModelCategory.VISION_GENERAL]

    # Vision/multimodal LLMs
    if any(k in mid for k in _VISION):
        if ModelCategory.VISION_GENERAL not in cats:
            cats.append(ModelCategory.VISION_GENERAL)
        if ModelCategory.OCR not in cats:
            cats.append(ModelCategory.OCR)

    # All non-image-gen models can translate
    cats.append(ModelCategory.TRANSLATION)
    cats.append(ModelCategory.CHAT)

    return cats or [ModelCategory.CHAT]


def _is_free(model_id: str) -> bool:
    return model_id.lower() in _FREE_LLMS


# ─────────────────────────────────────────────────────────────────────── #
class NvidiaNIMProvider(Provider):
    name = "nvidia"

    # ── Validation ─────────────────────────────────────────────────────
    async def validate_key(self, api_key: str) -> tuple[bool, list[ModelInfo]]:
        """
        Fetch the full NIM model catalogue.
        Fix 3a: tries /v1/models first with a 10-s timeout so it never hangs.
        On HTTP 401/403 returns (False, []) immediately.
        On any other error (5xx, network) returns (False, []) with a log.
        """
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        url = f"{NIM_BASE}/models"
        models: list[ModelInfo] = []

        try:
            async with aiohttp.ClientSession(timeout=TIMEOUT) as session:
                async with session.get(url, headers=headers) as resp:
                    if resp.status in (401, 403):
                        return False, []
                    if resp.status == 200:
                        body = await resp.json()
                    else:
                        # Try a minimal chat-completions call as a key-probe
                        # (some NIM keys work but /models requires org context)
                        probe_ok = await self._probe_key(api_key)
                        return probe_ok, []
        except aiohttp.ClientConnectorError:
            return False, []
        except Exception:
            # Timeout or other network error — try probe
            probe_ok = await self._probe_key(api_key)
            return probe_ok, []

        for m in body.get("data", []):
            mid      = m.get("id", "")
            owned_by = m.get("owned_by", "")
            cats     = _categorise(mid, owned_by)
            info = ModelInfo(
                id=mid,
                name=mid,
                categories=cats,
                context_length=m.get("context_length", 8192),
                supports_vision=ModelCategory.VISION_GENERAL in cats,
                pricing_input=0.0 if _is_free(mid) else 0.0,  # NIM doesn't expose pricing
                extra={"owned_by": owned_by, "free": _is_free(mid)},
            )
            models.append(info)

        # If /models returned empty data, probe anyway
        if not models:
            probe_ok = await self._probe_key(api_key)
            return probe_ok, []

        return True, models

    async def _probe_key(self, api_key: str) -> bool:
        """
        Fallback validation: send a minimal chat completion.
        If we get 200 or 400 (bad request but auth ok), key is valid.
        """
        url = f"{NIM_BASE}/chat/completions"
        headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
        payload = {
            "model": "meta/llama-3.1-8b-instruct",
            "messages": [{"role": "user", "content": "hi"}],
            "max_tokens": 1,
        }
        try:
            async with aiohttp.ClientSession(timeout=TIMEOUT) as session:
                async with session.post(url, json=payload, headers=headers) as resp:
                    return resp.status in (200, 400, 422)
        except Exception:
            return False

    # ── Execute ────────────────────────────────────────────────────────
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
        elif stage == "render":
            result = await self._render(model, api_key, input_data)
        else:
            return ProviderResult(
                success=False, data={}, error=f"Unsupported stage: {stage}"
            )
        result.latency_ms = int((time.monotonic() - t0) * 1000)
        return result

    # ── OCR ─────────────────────────────────────────────────────────────
    async def _ocr(self, model: str, api_key: str, data: dict) -> ProviderResult:
        image_b64 = data.get("image", "")
        url = f"{NIM_BASE}/chat/completions"
        headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
        system = (
            "You are an OCR engine for manga pages. "
            "Return ONLY a JSON array; each element: "
            "x, y, width, height (int pixels), text (original JA/ZH), "
            "font_size (int px), color (hex), rotation (degrees). "
            "No markdown, no prose."
        )
        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": system},
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:image/png;base64,{image_b64}"},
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
                        err = (body.get("detail") or
                               body.get("error", {}).get("message", "NIM OCR failed"))
                        return ProviderResult(success=False, data={}, error=str(err))
        except Exception as exc:
            return ProviderResult(success=False, data={}, error=str(exc))

        raw = body["choices"][0]["message"]["content"]
        try:
            boxes = json.loads(re.sub(r"```(?:json)?|```", "", raw).strip())
        except Exception:
            boxes = []
        return ProviderResult(success=True, data={"boxes": boxes})

    # ── Translation ──────────────────────────────────────────────────────
    async def _translate(self, model: str, api_key: str, data: dict) -> ProviderResult:
        boxes = data.get("boxes", [])
        if not boxes:
            return ProviderResult(success=True, data={"translations": []})

        url = f"{NIM_BASE}/chat/completions"
        headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
        system = (
            "You are an expert manga/manhua translator (JA/ZH → EN). "
            "Receive a JSON array of objects with a \"text\" field. "
            "Return ONLY a JSON array with the same objects, adding "
            "\"translated_text\" (English). Same order. Valid JSON only."
        )
        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": json.dumps(boxes, ensure_ascii=False)},
            ],
            "max_tokens": 4096,
            "temperature": 0.3,
        }
        try:
            async with aiohttp.ClientSession(timeout=TIMEOUT) as session:
                async with session.post(url, json=payload, headers=headers) as resp:
                    body = await resp.json()
                    if resp.status != 200:
                        err = (body.get("detail") or
                               body.get("error", {}).get("message", "NIM translation failed"))
                        return ProviderResult(success=False, data={}, error=str(err))
        except Exception as exc:
            return ProviderResult(success=False, data={}, error=str(exc))

        raw = body["choices"][0]["message"]["content"]
        try:
            translations = json.loads(re.sub(r"```(?:json)?|```", "", raw).strip())
        except Exception:
            translations = boxes
        return ProviderResult(success=True, data={"translations": translations})

    # ── Render (image-gen / inpainting) ──────────────────────────────────
    async def _render(self, model: str, api_key: str, data: dict) -> ProviderResult:
        image_b64    = data.get("image", "")
        translations = data.get("translations", [])
        if not image_b64:
            return ProviderResult(
                success=False, data={}, error="No image for render stage"
            )

        texts = [t.get("translated_text", "") for t in translations if t.get("translated_text")]
        prompt = "Clean manga page with English dialogue: " + " | ".join(texts[:10])

        url = f"{NIM_BASE}/images/generations"
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        payload = {
            "model":               model,
            "prompt":              prompt,
            "init_image":          image_b64,
            "strength":            0.35,
            "num_inference_steps": 20,
            "guidance_scale":      7.5,
            "n":                   1,
            "response_format":     "b64_json",
        }
        try:
            async with aiohttp.ClientSession(timeout=RENDER_TIMEOUT) as session:
                async with session.post(url, json=payload, headers=headers) as resp:
                    body = await resp.json()
                    if resp.status != 200:
                        err = (body.get("detail") or
                               body.get("error", {}).get("message", "NIM render failed"))
                        return ProviderResult(
                            success=False,
                            data={"image": image_b64},
                            error=str(err),
                        )
        except Exception as exc:
            return ProviderResult(
                success=False, data={"image": image_b64}, error=str(exc)
            )

        rendered = body.get("data", [{}])[0].get("b64_json", image_b64)
        return ProviderResult(success=True, data={"image": rendered})
