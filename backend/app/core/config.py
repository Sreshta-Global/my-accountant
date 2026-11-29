from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="MA_", extra="ignore")

    app_name: str = "My Accountant"
    # App role: must NOT be a superuser, or Postgres row-level security is bypassed.
    database_url: str = "postgresql+psycopg://myacc_app:myacc_app@localhost:5432/my_accountant"
    # Owner role, used only by migrations and the seed script.
    database_admin_url: str = "postgresql+psycopg://myacc_owner:myacc_owner@localhost:5432/my_accountant"

    jwt_secret: str = "dev-only-change-me-in-every-real-environment"
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 60 * 10

    storage_dir: Path = Path(__file__).resolve().parents[2] / "var" / "uploads"
    max_upload_mb: int = 25

    # OCR for scanned and photographed bills (Tesseract). Found on PATH when not set.
    tesseract_cmd: str | None = None
    ocr_lang: str = "eng"

    # Background jobs. Locally they run inline unless a Redis broker is configured.
    redis_url: str | None = None
    jobs_eager: bool = True

    # Encrypts stored secrets (Zoho tokens). Falls back to a key derived from jwt_secret; set it in every real environment.
    encryption_key: str | None = None
    # Where this API and the web app are reachable (Zoho redirects the browser back here after sign-in).
    public_api_url: str = "http://localhost:8000"
    frontend_url: str = "http://localhost:5173"

    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]


@lru_cache
def get_settings() -> Settings:
    return Settings()
