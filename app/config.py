from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "1С New User Onboarding & Sales Agent"
    app_ui_title: str = "Агент онбординга и продаж 1С"
    app_env: str = Field(default="local", validation_alias="APP_ENV")
    log_level: str = Field(default="INFO", validation_alias="LOG_LEVEL")
    auth_session_secret: str | None = Field(default=None, validation_alias="AUTH_SESSION_SECRET")
    auth_session_cookie_name: str = Field(
        default="one_c_agent_session",
        validation_alias="AUTH_SESSION_COOKIE_NAME",
    )
    auth_session_same_site: str = Field(default="strict", validation_alias="AUTH_SESSION_SAME_SITE")
    auth_session_ttl_hours: int = Field(default=12, validation_alias="AUTH_SESSION_TTL_HOURS")
    auth_secure_cookie: bool = Field(default=False, validation_alias="AUTH_SECURE_COOKIE")
    auth_enable_hsts: bool = Field(default=False, validation_alias="AUTH_ENABLE_HSTS")
    auth_csrf_cookie_name: str = Field(default="one_c_agent_csrf", validation_alias="AUTH_CSRF_COOKIE_NAME")
    auth_totp_issuer: str = Field(default="1C Sales Agent", validation_alias="AUTH_TOTP_ISSUER")
    auth_rate_limit_attempts: int = Field(default=5, validation_alias="AUTH_RATE_LIMIT_ATTEMPTS")
    auth_rate_limit_window_seconds: int = Field(
        default=900,
        validation_alias="AUTH_RATE_LIMIT_WINDOW_SECONDS",
    )
    auth_lockout_seconds: int = Field(default=1800, validation_alias="AUTH_LOCKOUT_SECONDS")

    database_url: str = Field(
        default="sqlite:///./one_c_onboarding.db",
        validation_alias="DATABASE_URL",
    )

    openai_api_key: str | None = Field(default=None, validation_alias="OPENAI_API_KEY")
    openai_model: str = Field(default="gpt-4.1-mini", validation_alias="OPENAI_MODEL")
    use_openai_generation: bool = Field(
        default=False,
        validation_alias="USE_OPENAI_GENERATION",
    )
    openai_timeout_seconds: float = Field(
        default=20.0,
        validation_alias="OPENAI_TIMEOUT_SECONDS",
    )

    mail_sync_default_limit: int = Field(default=20, validation_alias="MAIL_SYNC_DEFAULT_LIMIT")
    yandex_oauth_client_id: str | None = Field(default=None, validation_alias="YANDEX_OAUTH_CLIENT_ID")
    yandex_oauth_client_secret: str | None = Field(default=None, validation_alias="YANDEX_OAUTH_CLIENT_SECRET")
    yandex_oauth_redirect_uri: str = Field(
        default="http://127.0.0.1:8000/mail/oauth/yandex/callback",
        validation_alias="YANDEX_OAUTH_REDIRECT_URI",
    )

    cors_origins: list[str] = Field(
        default_factory=lambda: [
            "http://127.0.0.1:8000",
            "http://localhost:8000",
        ]
    )

    @property
    def is_openai_enabled(self) -> bool:
        return bool(self.openai_api_key and self.use_openai_generation)

    @property
    def is_yandex_oauth_enabled(self) -> bool:
        return bool(self.yandex_oauth_client_id and self.yandex_oauth_client_secret)


def normalize_database_url(database_url: str) -> str:
    if database_url.startswith("postgres://"):
        return database_url.replace("postgres://", "postgresql+psycopg://", 1)
    if database_url.startswith("postgresql://"):
        return database_url.replace("postgresql://", "postgresql+psycopg://", 1)
    return database_url


@lru_cache
def get_settings() -> Settings:
    return Settings()
