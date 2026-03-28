from pydantic_settings import BaseSettings, SettingsConfigDict
from functools import lru_cache


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Security — must match frontend NEXTAUTH_SECRET
    NEXTAUTH_SECRET: str

    # MongoDB
    MONGODB_URI: str
    MONGODB_DB_NAME: str = "fintrack"

    # CORS
    APP_ORIGINS: str = "http://localhost:3000"

    # App
    DEBUG: bool = False

    @property
    def allowed_origins(self) -> list[str]:
        return [o.strip() for o in self.APP_ORIGINS.split(",")]


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]


settings = get_settings()
