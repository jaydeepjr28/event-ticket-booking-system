from dataclasses import dataclass
import os
from pathlib import Path
import secrets

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_DIR.parent

# Load .env files without overriding explicit process environment variables.
load_dotenv(BACKEND_DIR / ".env", override=False)
load_dotenv(REPO_ROOT / ".env", override=False)

# Ephemeral per-process secret used only when non-production runs without JWT_SECRET_KEY.
_EPHEMERAL_DEV_SECRET = secrets.token_urlsafe(32)


@dataclass(frozen=True, slots=True)
class Settings:
    """Application configuration loaded from environment variables."""

    app_env: str
    database_path: Path
    jwt_secret_key: str
    jwt_algorithm: str
    jwt_access_token_expire_minutes: int


def get_settings() -> Settings:
    """Build and validate runtime settings from environment variables."""
    app_env = os.getenv("APP_ENV", "development").strip().lower() or "development"
    raw_db_path = os.getenv("DATABASE_PATH", "").strip()
    database_path = Path(raw_db_path) if raw_db_path else BACKEND_DIR / "data" / "app.db"

    jwt_secret_key = os.getenv("JWT_SECRET_KEY", "").strip()
    if not jwt_secret_key:
        if app_env == "production":
            raise RuntimeError("JWT_SECRET_KEY must be configured when APP_ENV=production")
        jwt_secret_key = _EPHEMERAL_DEV_SECRET

    jwt_algorithm = os.getenv("JWT_ALGORITHM", "HS256").strip() or "HS256"

    raw_expire_minutes = os.getenv("JWT_ACCESS_TOKEN_EXPIRE_MINUTES", "60").strip()
    try:
        expire_minutes = int(raw_expire_minutes)
    except ValueError as exc:
        raise RuntimeError("JWT_ACCESS_TOKEN_EXPIRE_MINUTES must be an integer") from exc

    if expire_minutes <= 0:
        raise RuntimeError("JWT_ACCESS_TOKEN_EXPIRE_MINUTES must be greater than zero")

    return Settings(
        app_env=app_env,
        database_path=database_path,
        jwt_secret_key=jwt_secret_key,
        jwt_algorithm=jwt_algorithm,
        jwt_access_token_expire_minutes=expire_minutes,
    )
