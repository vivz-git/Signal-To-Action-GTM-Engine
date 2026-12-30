"""Shared HTTP execution and JSON-output validation helpers for AI providers."""

from __future__ import annotations

import json
from typing import Any

import httpx
from pydantic import ValidationError

from app.core.retry import execute_with_retry
from app.schemas.research import ProviderResearchOutput
from app.services.ai.base import AIProviderError, AIProviderOutputError


def post_json_with_retry(
    *,
    client: httpx.Client | None,
    url: str,
    headers: dict[str, str],
    payload: dict[str, Any],
    timeout_seconds: int,
    max_retries: int,
    operation_name: str,
) -> dict[str, Any]:
    """Execute a bounded-retry POST JSON request, retrying only transient errors."""

    def _call() -> dict[str, Any]:
        def _send(active_client: httpx.Client) -> httpx.Response:
            return active_client.post(
                url,
                headers=headers,
                json=payload,
                timeout=timeout_seconds,
            )

        try:
            if client is not None:
                resp = _send(client)
            else:
                with httpx.Client(follow_redirects=False, timeout=timeout_seconds) as owned_client:
                    resp = _send(owned_client)
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            raise AIProviderError(
                f"{operation_name} failed due to transient network or timeout error",
                is_transient=True,
            ) from exc

        status_code = resp.status_code
        if status_code == 429:
            raise AIProviderError(
                f"{operation_name} exceeded provider rate or free-tier quota limit (HTTP 429)",
                is_transient=True,
                status_code=429,
            )
        if status_code >= 500:
            raise AIProviderError(
                f"{operation_name} returned transient HTTP {status_code}",
                is_transient=True,
                status_code=status_code,
            )
        if status_code in {401, 403}:
            raise AIProviderError(
                f"{operation_name} authentication failed (HTTP {status_code})",
                is_transient=False,
                status_code=status_code,
            )
        if status_code >= 400:
            raise AIProviderError(
                f"{operation_name} rejected request (HTTP {status_code})",
                is_transient=False,
                status_code=status_code,
            )

        try:
            data = resp.json()
        except ValueError as exc:
            raise AIProviderOutputError(f"{operation_name} returned non-JSON HTTP body") from exc

        if not isinstance(data, dict):
            raise AIProviderOutputError(f"{operation_name} returned unexpected non-object JSON")
        return data

    return execute_with_retry(
        _call,
        max_retries=max_retries,
        retryable_exceptions=(AIProviderError,),
        should_retry=lambda exc: isinstance(exc, AIProviderError) and exc.is_transient,
        operation_name=operation_name,
    )


def parse_provider_research_json(raw_text: str, *, provider_name: str) -> ProviderResearchOutput:
    """Parse and strictly validate structured JSON emitted by an AI provider."""
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        # Strip optional markdown code fences if a provider includes them.
        lines = cleaned.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()

    try:
        parsed = json.loads(cleaned)
    except ValueError as exc:
        raise AIProviderOutputError(f"{provider_name} output is not valid JSON") from exc

    if not isinstance(parsed, dict):
        raise AIProviderOutputError(f"{provider_name} output JSON must be an object")

    try:
        return ProviderResearchOutput.model_validate(parsed)
    except ValidationError as exc:
        raise AIProviderOutputError(
            f"{provider_name} output failed structured schema validation"
        ) from exc
