"""Single source of configuration. Nothing else in the project reads os.environ."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str = "postgresql+asyncpg://incident:incident@localhost:55432/incidentscribe"
    sync_database_url: str = "postgresql://incident:incident@localhost:55432/incidentscribe"

    llm_provider: str = "fake"
    anthropic_api_key: str = ""
    openai_api_key: str = ""
    gemini_api_key: str = ""

    agent_max_tool_calls: int = 6
    agent_max_redrafts: int = 2
    tool_timeout_seconds: float = 10.0
    llm_timeout_seconds: float = 60.0
    tool_output_char_limit: int = 2000

    grouping_window_minutes: int = 10
    # How much of the normalised message two alerts must share before the time
    # window is allowed to put them on the same incident. 0.0 disables the
    # check and restores the spec's original "same service, same window" rule.
    grouping_min_similarity: float = 0.5
    debounce_seconds: int = 30

    logs_root: Path = Path("sample_data/logs")
    repo_root: Path = Path("sample_data/repo")

    @property
    def logs_path(self) -> Path:
        p = self.logs_root
        return p if p.is_absolute() else PROJECT_ROOT / p

    @property
    def repo_path(self) -> Path:
        p = self.repo_root
        return p if p.is_absolute() else PROJECT_ROOT / p


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
