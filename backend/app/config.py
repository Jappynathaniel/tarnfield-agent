"""All settings come from environment variables (see .env.example). Versions are pinned here."""
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=("../.env", ".env"), extra="ignore")

    model_provider: Literal["ollama", "anthropic"] = "ollama"

    anthropic_api_key: str = ""
    anthropic_model: str = "claude-haiku-5-5"  # pinned; never "latest"

    ollama_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:3b"

    max_cost_per_run: float = 0.08
    max_steps: int = 12
    daily_cost_cap: float = 2.00

    database_url: str = "postgresql://postgres:postgres@localhost:5432/tarnfield"
    stubs_url: str = "http://localhost:8100"
    retention_years: int = 7

    rules_dir: str = ""  # defaults to <repo>/rules
    auth_secret: str = "dev-only-change-me"
    demo_password: str = "demo"
    run_worker: bool = True
    cors_origins: str = "http://localhost:3000"
    timezone: str = "Asia/Kolkata"

    @property
    def model_id(self) -> str:
        return self.anthropic_model if self.model_provider == "anthropic" else self.ollama_model


settings = Settings()
