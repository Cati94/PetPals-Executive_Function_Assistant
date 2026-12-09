"""
Configuração global do PetPals.
"""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    APP_NAME: str = "PetPals"
    APP_VERSION: str = "0.2.0"

    DEBUG: bool = False

    DATABASE_URL: str = "sqlite:///data/database/petpals.db"

    OLLAMA_HOST: str = "http://localhost:11434"
    OLLAMA_MODEL: str = "qwen3:8b"

    LOG_LEVEL: str = "INFO"

    PETPALS_SECRET_KEY: str = ""
    PETPALS_ENCRYPTION_KEY: str = ""
    PETPALS_COOKIE_SECURE: bool = False

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
