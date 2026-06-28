from .base import ModelCategory, ModelInfo, Provider, ProviderResult
from .google_ai_studio import GoogleAIStudioProvider
from .openrouter import OpenRouterProvider
from .nvidia_nim import NvidiaNIMProvider

REGISTRY: dict[str, Provider] = {
    "google": GoogleAIStudioProvider(),
    "openrouter": OpenRouterProvider(),
    "nvidia": NvidiaNIMProvider(),
}

__all__ = [
    "ModelCategory",
    "ModelInfo",
    "Provider",
    "ProviderResult",
    "GoogleAIStudioProvider",
    "OpenRouterProvider",
    "NvidiaNIMProvider",
    "REGISTRY",
]
