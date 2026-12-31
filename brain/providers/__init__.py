from __future__ import annotations

from typing import TYPE_CHECKING

from .base import Completion, GenerationParams, Message, ModelProvider, ModelProviderError
from .llamacpp import LlamaCppProvider
from .ollama import OllamaProvider

if TYPE_CHECKING:
    from core.config import Settings


def local_provider(s: "Settings") -> ModelProvider:
    """The model on this machine, from whichever server the settings name."""
    if s.model_backend == "groq":
        from brain.providers.llamacpp import GroqModelProvider
        key = s.groq_api_key.get_secret_value() if s.groq_api_key else ""
        return GroqModelProvider(key, s.model_name, s.model_timeout_s)
    if s.model_backend == "ollama":
        return OllamaProvider(s.model_base_url, s.model_name, s.model_timeout_s, s.model_context)
    return LlamaCppProvider(s.model_base_url, s.model_name, s.model_timeout_s)


__all__ = ["Completion", "GenerationParams", "LlamaCppProvider", "Message", "ModelProvider", "ModelProviderError",
           "OllamaProvider", "local_provider"]
