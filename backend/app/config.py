from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_DIR = BACKEND_DIR.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(REPO_DIR / ".env", BACKEND_DIR / ".env"),
                                      env_prefix="IMS_", extra="ignore")

    database_url: str = f"sqlite:///{(BACKEND_DIR / 'ims.db').as_posix()}"
    secret_key: str = "dev-only-secret-change-me-in-production-0123456789"
    access_token_minutes: int = 60 * 12
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"
    artifacts_dir: Path = REPO_DIR / "ml" / "artifacts"
    dataset_path: Path = REPO_DIR / "data" / "raw" / "train.csv"
    synthetic_dir: Path = REPO_DIR / "data" / "synthetic"
    log_level: str = "INFO"
    # Background work (forecast regeneration after retraining) can be disabled in tests.
    run_background_jobs: bool = True
    # Production promotion policy (forecasting.engines.policy): a challenger replaces the production
    # model only if its validation WAPE is at least this many points lower and, if required, lower in
    # every validation window. Test metrics are never used.
    promotion_margin_wape: float = 0.25
    promotion_require_every_window: bool = True

    @property
    def cors_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
