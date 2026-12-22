"""
Framebloom — App-wide settings via pydantic-settings.

All values can be overridden via environment variables or a .env file.
"""
from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Server
    environment: str = "development"
    port: int = 8000
    secret_key: str = "change-me-in-production"
    log_level: str = "info"

    # Database
    database_url: str = "sqlite:///./app.db"

    # Redis / Celery
    redis_url: str = "redis://localhost:6379/0"

    # Node renderer
    node_renderer_url: str = "http://localhost:3000"

    # LLM — NVIDIA NIM (default)
    nvidia_api_key: str = ""
    nvidia_model: str = "qwen/qwen3.5-397b-a17b"
    nvidia_base_url: str = "https://integrate.api.nvidia.com/v1"

    # LLM — Groq (fallback)
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"

    @property
    def is_development(self) -> bool:
        return self.environment.lower() == "development"


# Module-level singleton — import this everywhere
settings = Settings()
