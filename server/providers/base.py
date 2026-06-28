"""
providers/base.py
-----------------
Abstract base class and shared types for all MangaStream provider adapters.
Every provider (Google AI Studio, OpenRouter, NVIDIA NIM) must implement this
interface so the PipelineEngine can call them interchangeably.
"""

from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class ModelCategory(Enum):
    OCR = "ocr"
    TRANSLATION = "translation"
    IMAGE_GENERATION = "image_gen"
    VISION_GENERAL = "vision"
    CHAT = "chat"
    CODE = "code"


@dataclass
class ModelInfo:
    id: str
    name: str
    categories: list[ModelCategory]
    context_length: int = 8192
    supports_vision: bool = False
    pricing_input: float = 0.0   # per 1M tokens
    pricing_output: float = 0.0  # per 1M tokens
    extra: dict = field(default_factory=dict)

    def supports(self, category: ModelCategory) -> bool:
        return category in self.categories


@dataclass
class ProviderResult:
    success: bool
    data: dict
    error: str | None = None
    latency_ms: int = 0


class Provider(ABC):
    """Abstract provider adapter.  Subclasses MUST set `name`."""

    name: str = "unknown"

    @abstractmethod
    async def validate_key(self, api_key: str) -> tuple[bool, list[ModelInfo]]:
        """Validate the API key and return (is_valid, available_models)."""

    @abstractmethod
    async def execute(
        self,
        stage: str,
        model: str,
        api_key: str,
        input_data: dict,
    ) -> ProviderResult:
        """
        Execute one pipeline stage.

        stage     : "ocr" | "translation" | "render"
        model     : model id string
        api_key   : caller-supplied key (never cached on disk)
        input_data: stage-specific payload

        Returns ProviderResult with standardised output.
        """

    # ------------------------------------------------------------------
    # Utility helpers available to all subclasses
    # ------------------------------------------------------------------

    @staticmethod
    def _filter_by_category(
        models: list[ModelInfo], category: ModelCategory
    ) -> list[ModelInfo]:
        return [m for m in models if m.supports(category)]
