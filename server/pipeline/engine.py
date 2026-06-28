"""
pipeline/engine.py
------------------
PipelineEngine: orchestrates the OCR → Translation → Render stages.

Each stage is independently configurable:
  * provider  : "google" | "openrouter" | "nvidia"
  * model     : any model id returned by that provider's validate_key()
  * enabled   : bool

Memory guard: sessions are capped at MAX_IN_FLIGHT=3 concurrent images;
              the caller (main.py / WebSocket handler) enforces this via
              SessionManager.acquire_slot() / release_slot().

Fallback strategy:
  * OCR fails  -> skip to translation with empty boxes (vision-direct mode)
  * Translation fails -> return original image with error
  * Render fails -> fall back to local PIL overlay (always available)
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from dataclasses import dataclass

from ..providers import REGISTRY, ProviderResult
from .local_overlay import render_overlay

logger = logging.getLogger("mangastream.pipeline")


@dataclass
class StageConfig:
    enabled: bool = True
    provider: str = "google"
    model: str = ""


@dataclass
class PipelineConfig:
    ocr: StageConfig
    translation: StageConfig
    render: StageConfig


@dataclass
class PipelineResult:
    image_id: str
    translations: list[dict]
    rendered_image: str | None   # base64 PNG, or None if render disabled
    latency_ms: dict             # {"ocr": int, "translation": int, "render": int}
    error: str | None = None


class PipelineEngine:
    def __init__(self, api_keys: dict[str, str]) -> None:
        """
        api_keys: {"google": "...", "openrouter": "...", "nvidia": "..."}
        """
        self.api_keys = api_keys

    # ------------------------------------------------------------------
    async def run(
        self,
        image_b64: str,
        config: dict,
        image_id: str | None = None,
    ) -> PipelineResult:
        if not image_id:
            image_id = str(uuid.uuid4())

        t_total = time.monotonic()
        latency: dict[str, int] = {"ocr": 0, "translation": 0, "render": 0}

        cfg = self._parse_config(config)

        # ---- Stage 1: OCR ------------------------------------------ #
        boxes: list[dict] = []
        if cfg.ocr.enabled:
            t0 = time.monotonic()
            ocr_result = await self._run_stage(
                "ocr", cfg.ocr, {"image": image_b64}
            )
            latency["ocr"] = int((time.monotonic() - t0) * 1000)
            if ocr_result.success:
                boxes = ocr_result.data.get("boxes", [])
                logger.info("[%s] OCR: %d boxes in %dms", image_id, len(boxes), latency["ocr"])
            else:
                logger.warning("[%s] OCR failed: %s — skipping to translation", image_id, ocr_result.error)

        # ---- Stage 2: Translation (REQUIRED) ------------------------ #
        translations: list[dict] = []
        if cfg.translation.enabled:
            t0 = time.monotonic()
            trans_input = {
                "boxes": boxes,
                "image": image_b64,  # available for vision-direct models
            }
            trans_result = await self._run_stage(
                "translation", cfg.translation, trans_input
            )
            latency["translation"] = int((time.monotonic() - t0) * 1000)
            if trans_result.success:
                translations = trans_result.data.get("translations", [])
                logger.info(
                    "[%s] Translation: %d boxes in %dms",
                    image_id,
                    len(translations),
                    latency["translation"],
                )
            else:
                logger.error("[%s] Translation failed: %s", image_id, trans_result.error)
                return PipelineResult(
                    image_id=image_id,
                    translations=[],
                    rendered_image=None,
                    latency_ms=latency,
                    error=trans_result.error,
                )

        # ---- Stage 3: Render --------------------------------------- #
        rendered: str | None = None
        if cfg.render.enabled:
            t0 = time.monotonic()
            if cfg.render.provider == "nvidia":
                render_result = await self._run_stage(
                    "render",
                    cfg.render,
                    {"image": image_b64, "translations": translations},
                )
                if render_result.success:
                    rendered = render_result.data.get("image")
                else:
                    logger.warning(
                        "[%s] NIM render failed (%s) — using local overlay",
                        image_id,
                        render_result.error,
                    )
            if not rendered:
                # Local PIL overlay fallback (always works)
                rendered = render_overlay(image_b64, translations)
            latency["render"] = int((time.monotonic() - t0) * 1000)
            logger.info("[%s] Render done in %dms", image_id, latency["render"])

        total_ms = int((time.monotonic() - t_total) * 1000)
        logger.info("[%s] Pipeline complete in %dms", image_id, total_ms)

        return PipelineResult(
            image_id=image_id,
            translations=translations,
            rendered_image=rendered,
            latency_ms=latency,
        )

    # ------------------------------------------------------------------
    async def _run_stage(
        self, stage: str, stage_cfg: StageConfig, input_data: dict
    ) -> ProviderResult:
        provider = REGISTRY.get(stage_cfg.provider)
        if not provider:
            from ..providers.base import ProviderResult as PR
            return PR(success=False, data={}, error=f"Unknown provider: {stage_cfg.provider}")
        api_key = self.api_keys.get(stage_cfg.provider, "")
        return await provider.execute(stage, stage_cfg.model, api_key, input_data)

    # ------------------------------------------------------------------
    @staticmethod
    def _parse_config(raw: dict) -> PipelineConfig:
        def _stage(key: str, default_provider: str, default_model: str) -> StageConfig:
            s = raw.get(key, {})
            return StageConfig(
                enabled=s.get("enabled", True),
                provider=s.get("provider", default_provider),
                model=s.get("model", default_model),
            )

        return PipelineConfig(
            ocr=_stage("ocr", "google", "gemini-2.0-flash"),
            translation=_stage("translation", "openrouter", "google/gemini-2.0-flash-exp:free"),
            render=_stage("render", "nvidia", ""),
        )
