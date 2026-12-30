"""Application settings loaded from environment variables."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_ROOT_ENV = Path(__file__).resolve().parents[3] / ".env"


class Settings(BaseSettings):
    """Runtime configuration for SignalPilot API and worker."""

    model_config = SettingsConfigDict(
        env_file=(".env", str(_ROOT_ENV)),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "SignalPilot"
    app_env: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"

    database_url: str = Field(
        default="postgresql+psycopg://signalpilot:signalpilot_dev_password@localhost:5432/signalpilot",
    )
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    # AI Provider abstraction (runtime model independent of any IDE coding-agent model)
    ai_provider: Literal["mock", "gemini", "openai"] = "mock"
    gemini_model: str = "gemini-3.8-flash"
    gemini_api_key: str = ""
    openai_model: str = "gpt-4o-mini"
    openai_api_key: str = ""
    ai_timeout_seconds: int = Field(default=30, ge=1, le=120)
    ai_max_retries: int = Field(default=3, ge=0, le=10)

    # PostgreSQL-backed worker configuration
    worker_poll_interval_seconds: float = Field(default=2.0, ge=0.2, le=60.0)
    worker_stale_lease_seconds: int = Field(default=120, ge=10, le=3600)

    # Outbound webhook security posture (disabled by default)
    webhook_enabled: bool = False
    webhook_secret: str = ""

    @field_validator("log_level")
    @classmethod
    def normalize_log_level(cls, value: str) -> str:
        """Uppercase log level strings."""
        return value.strip().upper() or "INFO"

    @property
    def cors_origin_list(self) -> list[str]:
        """Return parsed list of allowed CORS origins."""
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()
