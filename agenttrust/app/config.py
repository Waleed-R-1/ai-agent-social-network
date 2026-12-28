"""Runtime configuration. Secrets come from the environment, never from source."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATABASE_URL = "sqlite:///" + (PROJECT_ROOT / "agenttrust.db").as_posix()


class Settings(BaseSettings):
    """Settings loaded from the process environment and an optional .env file."""

    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"
    agenttrust_mode: str = "mock"
    database_url: str = DEFAULT_DATABASE_URL

    @property
    def mock_mode(self) -> bool:
        """Mock mode is explicit, or automatic when no Groq key is configured."""
        mode = self.agenttrust_mode.strip().lower()
        if mode == "live":
            return False
        if mode == "mock":
            return True
        return not self.groq_api_key.strip()


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
