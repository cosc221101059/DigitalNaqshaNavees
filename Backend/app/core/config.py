from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parents[2]
ENV_FILE = BASE_DIR / ".env"

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ENV_FILE, env_file_encoding="utf-8")

    POSTGRES_USER: str = "postgres"
    POSTGRES_PASSWORD: str = "postgres"
    POSTGRES_SERVER: str = "localhost"
    POSTGRES_PORT: str = "5432"
    POSTGRES_DB: str = "naqsha_db"
    HF_TOKEN: str = ""
    GEMINI_API_KEY: str = ""
    # Defaults are free-tier-eligible and work on AI Studio without billing.
    #   Plan:  gemini-2.5-flash         (free)
    #   Image: gemini-2.5-flash-image  = "Nano Banana" (free)
    # Upgrade by setting these in .env when you have billing enabled:
    #   GEMINI_PLAN_MODEL=gemini-2.5-pro
    #   GEMINI_IMAGE_MODEL=gemini-3-pro-image-preview     # = "Nano Banana Pro"
    GEMINI_PLAN_MODEL: str = "gemini-2.5-flash"
    GEMINI_IMAGE_MODEL: str = "gemini-2.5-flash-image"

    @property
    def SQLALCHEMY_DATABASE_URI(self) -> str:
        return f"postgresql://{self.POSTGRES_USER}:{self.POSTGRES_PASSWORD}@{self.POSTGRES_SERVER}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"

settings = Settings()
