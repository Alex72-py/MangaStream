"""
server/config.py
----------------
Pydantic-based settings with environment variable support.
All sensitive values (API keys) are read from env vars so they
are never committed to disk in production.
"""

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    host: str = "0.0.0.0"
    port: int = 8765
    inactivity_timeout: int = 900

    # Optional env-var seed (user can also POST /config at runtime)
    google_api_key: str = ""
    openrouter_api_key: str = ""
    nvidia_api_key: str = ""

    class Config:
        env_prefix = "MANGASTREAM_"
        env_file = ".env"


settings = Settings()
