"""Factory selecting configured AIProvider from runtime environment settings."""

from __future__ import annotations

import httpx

from app.core.config import Settings, get_settings
from app.services.ai.base import AIProvider, AIProviderConfigurationError
from app.services.ai.groq_provider import GroqAIProvider
from app.services.ai.mock_provider import MockAIProvider


def get_ai_provider(
    settings: Settings | None = None,
    *,
    http_client: httpx.Client | None = None,
) -> AIProvider:
    """Instantiate configured free-tier AI provider (mock by default)."""
    cfg = settings or get_settings()
    if cfg.ai_provider == "mock":
        return MockAIProvider()
    if cfg.ai_provider == "groq":
        return GroqAIProvider(
            api_key=cfg.groq_api_key,
            model_name=cfg.groq_model,
            timeout_seconds=cfg.ai_timeout_seconds,
            max_retries=cfg.ai_max_retries,
            http_client=http_client,
        )
    raise AIProviderConfigurationError(f"Unsupported AI_PROVIDER: {cfg.ai_provider!r}")
