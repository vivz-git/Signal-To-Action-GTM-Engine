"""Groq OpenAI-compatible HTTPX provider (free-tier friendly, strict JSON Schema)."""

from __future__ import annotations

from typing import Any

import httpx

from app.schemas.research import ProviderResearchOutput
from app.services.ai.base import (
    RESEARCH_SYSTEM_INSTRUCTION,
    AIProviderConfigurationError,
    AIProviderOutputError,
    ResearchContext,
    build_research_user_payload,
)
from app.services.ai.http_utils import parse_provider_research_json, post_json_with_retry

_GROQ_CHAT_URL = "https://api.groq.com/openai/v1/chat/completions"

_STRICT_JSON_SCHEMA_MODELS: frozenset[str] = frozenset(
    {
        "openai/gpt-oss-20b",
        "openai/gpt-oss-120b",
        "qwen/qwen3.8-27b",
        "meta-models/muse-spark-open",
    }
)

# Self-contained strict JSON Schema (all properties required, additionalProperties=false)
# compatible with Groq constrained decoding on openai/gpt-oss-120b.
GROQ_RESEARCH_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "icp_relevance": {"type": "string"},
        "cited_signal_ids": {
            "type": "array",
            "items": {"type": "string"},
        },
        "key_evidence": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "signal_id": {"type": "string"},
                    "relevance_note": {"type": "string"},
                },
                "required": ["signal_id", "relevance_note"],
                "additionalProperties": False,
            },
        },
        "suggested_next_actions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "action_type": {
                        "type": "string",
                        "enum": [
                            "ae_discovery_prep",
                            "sdr_research_followup",
                            "nurture_monitor",
                            "human_evidence_review",
                        ],
                    },
                    "rationale": {"type": "string"},
                    "priority": {
                        "type": "string",
                        "enum": ["high", "medium", "low"],
                    },
                },
                "required": ["action_type", "rationale", "priority"],
                "additionalProperties": False,
            },
        },
        "insufficient_evidence": {"type": "boolean"},
        "evidence_gaps": {
            "type": "array",
            "items": {"type": "string"},
        },
    },
    "required": [
        "summary",
        "icp_relevance",
        "cited_signal_ids",
        "key_evidence",
        "suggested_next_actions",
        "insufficient_evidence",
        "evidence_gaps",
    ],
    "additionalProperties": False,
}


class GroqAIProvider:
    """Groq OpenAI-compatible Chat Completions provider using HTTPX."""

    provider_name = "groq"

    def __init__(
        self,
        *,
        api_key: str,
        model_name: str = "openai/gpt-oss-120b",
        timeout_seconds: int = 30,
        max_retries: int = 3,
        http_client: httpx.Client | None = None,
    ) -> None:
        self._api_key = api_key.strip()
        if not self._api_key:
            raise AIProviderConfigurationError(
                "GROQ_API_KEY is required when AI_PROVIDER=groq"
            )
        self.model_name = model_name.strip() or "openai/gpt-oss-120b"
        self._timeout_seconds = timeout_seconds
        self._max_retries = max_retries
        self._http_client = http_client

    @property
    def supports_strict_json_schema(self) -> bool:
        """Return True only for exact Groq models documented to support strict json_schema."""
        return self.model_name in _STRICT_JSON_SCHEMA_MODELS

    def _build_response_format(self) -> dict[str, Any]:
        if self.supports_strict_json_schema:
            return {
                "type": "json_schema",
                "json_schema": {
                    "name": "signalpilot_research_output",
                    "strict": True,
                    "schema": GROQ_RESEARCH_JSON_SCHEMA,
                },
            }
        return {"type": "json_object"}

    def generate_research(self, context: ResearchContext) -> ProviderResearchOutput:
        """Call Groq Chat Completions endpoint and validate structured JSON output."""
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self._api_key}",
        }
        payload = {
            "model": self.model_name,
            "temperature": 0.1,
            "response_format": self._build_response_format(),
            "messages": [
                {"role": "system", "content": RESEARCH_SYSTEM_INSTRUCTION},
                {"role": "user", "content": build_research_user_payload(context)},
            ],
        }

        data = post_json_with_retry(
            client=self._http_client,
            url=_GROQ_CHAT_URL,
            headers=headers,
            payload=payload,
            timeout_seconds=self._timeout_seconds,
            max_retries=self._max_retries,
            operation_name="groq_generate_research",
        )

        try:
            text = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise AIProviderOutputError("Groq response missing message content") from exc

        if not isinstance(text, str) or not text.strip():
            raise AIProviderOutputError("Groq returned empty research content")

        return parse_provider_research_json(text, provider_name=self.provider_name)
