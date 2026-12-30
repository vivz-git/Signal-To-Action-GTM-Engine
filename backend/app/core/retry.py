"""Bounded exponential-backoff retry utility for transient external failures."""

from __future__ import annotations

import math
import random
import time
from collections.abc import Callable

from app.core.logging import get_logger

logger = get_logger(__name__)


class RetryableError(Exception):
    """Explicit marker exception for transient errors eligible for retry."""


def _validate_retry_params(
    *,
    base_delay_seconds: float,
    max_delay_seconds: float,
    jitter_ratio: float,
) -> None:
    """Ensure retry delay and jitter parameters are finite and within valid bounds."""
    for name, value in (
        ("base_delay_seconds", base_delay_seconds),
        ("max_delay_seconds", max_delay_seconds),
        ("jitter_ratio", jitter_ratio),
    ):
        if isinstance(value, bool) or not math.isfinite(value):
            raise ValueError(f"{name} must be a finite number")

    if base_delay_seconds < 0.0 or max_delay_seconds < 0.0:
        raise ValueError("delay bounds must be non-negative")
    if not (0.0 <= jitter_ratio <= 1.0):
        raise ValueError("jitter_ratio must be between 0.0 and 1.0")


def _safe_error_metadata(exc: Exception) -> dict[str, object]:
    """Extract non-sensitive metadata from an exception (never raw messages or URLs)."""
    meta: dict[str, object] = {"error_type": type(exc).__name__}
    status_code = getattr(exc, "status_code", None)
    if status_code is None:
        response = getattr(exc, "response", None)
        status_code = getattr(response, "status_code", None)
    if isinstance(status_code, int) and not isinstance(status_code, bool):
        meta["status_code"] = status_code
    return meta


def compute_backoff_delay(
    attempt: int,
    *,
    base_delay_seconds: float = 0.5,
    max_delay_seconds: float = 10.0,
    jitter_ratio: float = 0.2,
    rng: Callable[[], float] = random.random,
) -> float:
    """Compute bounded exponential backoff delay with optional jitter for retry attempt >= 0."""
    if attempt < 0:
        raise ValueError("attempt must be >= 0")
    _validate_retry_params(
        base_delay_seconds=base_delay_seconds,
        max_delay_seconds=max_delay_seconds,
        jitter_ratio=jitter_ratio,
    )

    raw_delay = min(max_delay_seconds, base_delay_seconds * (2**attempt))
    if jitter_ratio == 0.0 or raw_delay == 0.0:
        return raw_delay

    rand_val = rng()
    if (
        isinstance(rand_val, bool)
        or not isinstance(rand_val, (int, float))
        or not math.isfinite(rand_val)
        or not (0.0 <= rand_val <= 1.0)
    ):
        raise ValueError("rng() must return a finite float in [0.0, 1.0]")

    jitter = raw_delay * jitter_ratio * float(rand_val)
    return min(max_delay_seconds, raw_delay + jitter)


def execute_with_retry[T](
    fn: Callable[[], T],
    *,
    max_retries: int = 3,
    base_delay_seconds: float = 0.5,
    max_delay_seconds: float = 10.0,
    jitter_ratio: float = 0.2,
    retryable_exceptions: tuple[type[Exception], ...] = (RetryableError, TimeoutError),
    should_retry: Callable[[Exception], bool] | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
    rng: Callable[[], float] = random.random,
    operation_name: str = "external_call",
) -> T:
    """Execute ``fn`` with bounded retries on transient errors only.

    Non-retryable exceptions fail immediately without waiting or retrying.
    Logs only safe exception metadata (never raw exception strings).
    """
    if max_retries < 0:
        raise ValueError("max_retries must be >= 0")
    _validate_retry_params(
        base_delay_seconds=base_delay_seconds,
        max_delay_seconds=max_delay_seconds,
        jitter_ratio=jitter_ratio,
    )

    attempt = 0
    while True:
        try:
            return fn()
        except retryable_exceptions as exc:
            is_transient = should_retry(exc) if should_retry is not None else True
            if not is_transient or attempt >= max_retries:
                raise

            delay = compute_backoff_delay(
                attempt,
                base_delay_seconds=base_delay_seconds,
                max_delay_seconds=max_delay_seconds,
                jitter_ratio=jitter_ratio,
                rng=rng,
            )
            logger.warning(
                "transient_operation_retry",
                operation=operation_name,
                attempt=attempt + 1,
                max_retries=max_retries,
                delay_seconds=round(delay, 3),
                **_safe_error_metadata(exc),
            )
            if delay > 0:
                sleep_fn(delay)
            attempt += 1
