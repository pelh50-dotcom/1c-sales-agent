from types import SimpleNamespace

import pytest

from app.main import validate_runtime_settings


def test_validate_runtime_settings_allows_local_defaults() -> None:
    settings = SimpleNamespace(
        app_env="local",
        auth_session_secret=None,
        auth_secure_cookie=False,
        auth_enable_hsts=False,
        database_url="sqlite:///./one_c_onboarding.db",
    )

    validate_runtime_settings(settings)


def test_validate_runtime_settings_blocks_insecure_cloud_secret() -> None:
    settings = SimpleNamespace(
        app_env="cloud",
        auth_session_secret="change-me-to-a-long-random-secret",
        auth_secure_cookie=True,
        auth_enable_hsts=True,
        database_url="postgresql+psycopg://user:pass@db.example.com:5432/app",
    )

    with pytest.raises(RuntimeError):
        validate_runtime_settings(settings)


def test_validate_runtime_settings_blocks_insecure_cloud_cookie() -> None:
    settings = SimpleNamespace(
        app_env="cloud",
        auth_session_secret="really-long-secret",
        auth_secure_cookie=False,
        auth_enable_hsts=True,
        database_url="postgresql+psycopg://user:pass@db.example.com:5432/app",
    )

    with pytest.raises(RuntimeError):
        validate_runtime_settings(settings)
