import os
from functools import lru_cache
from pathlib import Path
from typing import List

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent

PRODUCT_NAME = "Vistara"
PRODUCT_TAGLINE = "Intelligence in Every Move."

_DEFAULT_DB = (
    "sqlite:////tmp/vistara.db"
    if os.environ.get("VERCEL")
    else f"sqlite:///{(BASE_DIR / 'data' / 'vistara.db').as_posix()}"
)
_DEFAULT_WORKBOOK = str(BASE_DIR / "data" / "original" / "Attendee Dataset.xlsx")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    database_url: str = _DEFAULT_DB
    original_workbook_path: str = _DEFAULT_WORKBOOK
    cors_origins: str = ""
    app_host: str = "0.0.0.0"
    app_port: int = 8000
    default_snapshot_date: str = "2025-03-15"
    city: str = "New Delhi"
    candidate_name: str = "Ritvika Kulshreshtha"

    # Blank values in .env should fall back to safe defaults instead of breaking the app.
    @field_validator("database_url", mode="before")
    @classmethod
    def _db_default(cls, v):
        return v.strip() if isinstance(v, str) and v.strip() else _DEFAULT_DB

    @field_validator("original_workbook_path", mode="before")
    @classmethod
    def _wb_default(cls, v):
        return v.strip() if isinstance(v, str) and v.strip() else _DEFAULT_WORKBOOK

    @field_validator("gemini_model", mode="before")
    @classmethod
    def _model_default(cls, v):
        return v.strip() if isinstance(v, str) and v.strip() else "gemini-2.5-flash"

    @field_validator("gemini_api_key", mode="before")
    @classmethod
    def _strip_key(cls, v):
        return v.strip() if isinstance(v, str) else ""

    @property
    def ai_configured(self) -> bool:
        return bool(self.gemini_api_key)

    @property
    def cors_origin_list(self) -> List[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
