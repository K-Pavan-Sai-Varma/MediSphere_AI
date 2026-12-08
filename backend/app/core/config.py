"""Application settings loaded from environment variables or backend/.env."""

from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import parse_qsl, urlsplit

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


BACKEND_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Configuration shared by the API and its infrastructure modules."""

    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
    )

    app_name: str = "MediSphere AI API"
    app_environment: Literal[
        "development", "test", "staging", "production"
    ] = "development"
    database_url: str | None = Field(default=None, repr=False)
    frontend_origin: str | None = None
    jwt_secret: SecretStr | None = None
    jwt_algorithm: Literal["HS256", "HS384", "HS512"] = "HS256"
    access_token_expire_minutes: int = Field(default=30, gt=0)
    groq_api_key: SecretStr | None = None
    groq_model: str = Field(
        default="openai/gpt-oss-120b",
        min_length=1,
        max_length=200,
    )
    groq_timeout_seconds: float = Field(default=30, gt=0, le=120)
    groq_max_tokens: int = Field(default=4096, ge=1, le=65536)
    chat_history_limit: int = Field(default=20, ge=0, le=100)
    login_rate_limit_max: int = Field(default=10, ge=1, le=1000)
    login_rate_limit_window_seconds: int = Field(default=60, ge=1, le=86400)
    registration_rate_limit_max: int = Field(default=5, ge=1, le=1000)
    registration_rate_limit_window_seconds: int = Field(default=3600, ge=1, le=86400)
    ai_message_rate_limit_max: int = Field(default=10, ge=1, le=1000)
    ai_message_rate_limit_window_seconds: int = Field(default=60, ge=1, le=86400)

    @model_validator(mode="after")
    def validate_production_configuration(self) -> "Settings":
        """Reject local or weak configuration when running in production."""

        if self.app_environment.strip().lower() in {"development", "test"}:
            return self

        if not self.database_url:
            raise ValueError("DATABASE_URL is required in production.")
        try:
            database_url = urlsplit(self.database_url)
            _ = database_url.port
        except ValueError:
            raise ValueError("DATABASE_URL must be a valid PostgreSQL URL.") from None
        if database_url.scheme not in {"postgresql+psycopg", "postgresql", "postgres"}:
            raise ValueError("Production DATABASE_URL must use PostgreSQL with psycopg.")
        if (
            not database_url.hostname
            or not database_url.path.strip("/")
            or not database_url.username
            or not database_url.password
            or database_url.password.casefold()
            in {"replace-me", "changeme", "change-me", "password"}
        ):
            raise ValueError("Production DATABASE_URL must contain configured credentials.")
        ssl_modes = [
            value.lower()
            for key, value in parse_qsl(database_url.query)
            if key == "sslmode"
        ]
        if len(ssl_modes) != 1 or ssl_modes[0] not in {
            "require",
            "verify-ca",
            "verify-full",
        }:
            raise ValueError("Production DATABASE_URL must require PostgreSQL TLS.")

        if (
            self.jwt_secret is None
            or len(self.jwt_secret.get_secret_value().encode("utf-8")) < 32
            or self.jwt_secret.get_secret_value().casefold()
            in {"replace-with-a-generated-random-secret", "changeme", "change-me"}
        ):
            raise ValueError("JWT_SECRET must contain at least 32 bytes in production.")

        if self.frontend_origin is not None:
            try:
                frontend = urlsplit(self.frontend_origin)
            except ValueError:
                raise ValueError("FRONTEND_ORIGIN must be a valid origin.") from None
            invalid_origin = (
                not frontend.netloc
                or frontend.username
                or frontend.password
                or frontend.path
                or frontend.query
                or frontend.fragment
            )
            if invalid_origin or frontend.scheme != "https" or frontend.hostname in {
                "localhost", "127.0.0.1", "::1"
            }:
                raise ValueError(
                    "A configured production FRONTEND_ORIGIN must be a public HTTPS origin."
                )
        return self

    @property
    def cors_allowed_origins(self) -> list[str]:
        """Return explicitly configured origins for optional split-origin development."""

        origins = [self.frontend_origin] if self.frontend_origin else []
        if self.app_environment.lower() == "development":
            origins.extend(
                ["http://localhost:8000", "http://127.0.0.1:8000"]
            )
        return list(dict.fromkeys(origins))


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return one settings instance for this process."""

    return Settings()
