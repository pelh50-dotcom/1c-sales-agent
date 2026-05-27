from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from app.models import AuthUser
from app.services.auth_service import AuthRateLimitError, AuthService


def _settings():
    return SimpleNamespace(
        auth_session_secret="test-secret-for-auth",
        auth_session_ttl_hours=12,
        auth_session_cookie_name="test_session",
        auth_session_same_site="strict",
        auth_secure_cookie=False,
        auth_csrf_cookie_name="test_csrf",
        auth_totp_issuer="1C Test Agent",
        auth_rate_limit_attempts=3,
        auth_rate_limit_window_seconds=60,
        auth_lockout_seconds=120,
    )


def test_password_hash_roundtrip() -> None:
    service = AuthService(_settings())
    password_hash = service.hash_password("StrongPassword2026")

    assert service.verify_password("StrongPassword2026", password_hash) is True
    assert service.verify_password("WrongPassword2026", password_hash) is False


def test_totp_code_roundtrip() -> None:
    service = AuthService(_settings())
    secret = "JBSWY3DPEHPK3PXP"
    code = service.generate_totp_code(secret, for_time=1_715_000_000)

    assert service.verify_totp(secret, code, at_time=1_715_000_000) is True
    assert service.verify_totp(secret, "000000", at_time=1_715_000_000) is False


def test_session_token_roundtrip() -> None:
    service = AuthService(_settings())
    user = AuthUser(id=7, username="admin", password_hash="hash", totp_secret="SECRET", is_active=True)

    token = service.create_session_token(user)
    payload = service.parse_session_token(token)

    assert payload is not None
    assert payload["uid"] == 7
    assert payload["usr"] == "admin"


def test_setup_token_roundtrip() -> None:
    service = AuthService(_settings())
    token = service.create_setup_token("ABCDEF123456")

    assert service.parse_setup_token(token) == "ABCDEF123456"


def test_csrf_cookie_and_session_cookie_params_are_hardened() -> None:
    service = AuthService(_settings())

    session_params = service.session_cookie_params()
    csrf_params = service.csrf_cookie_params()

    assert session_params["samesite"] == "strict"
    assert session_params["httponly"] is True
    assert csrf_params["samesite"] == "strict"
    assert csrf_params["httponly"] is False


def test_is_user_locked_returns_retry_seconds() -> None:
    service = AuthService(_settings())
    user = AuthUser(
        id=1,
        username="admin",
        password_hash="hash",
        totp_secret="SECRET",
        is_active=True,
        locked_until=datetime.now(tz=UTC) + timedelta(seconds=45),
    )

    retry_after = service.is_user_locked(user)

    assert retry_after is not None
    assert 1 <= retry_after <= 45


def test_login_rate_limit_blocks_after_threshold() -> None:
    service = AuthService(_settings())
    username = "admin"
    client_ip = "127.0.0.1"
    moment = 1000.0

    service.record_failed_login(username, client_ip, now=moment)
    service.record_failed_login(username, client_ip, now=moment + 1)
    service.record_failed_login(username, client_ip, now=moment + 2)

    try:
        service.require_login_allowed(username, client_ip, now=moment + 3)
    except AuthRateLimitError as exc:
        assert exc.retry_after_seconds > 0
    else:
        raise AssertionError("Expected AuthRateLimitError after too many failed attempts")


def test_safe_redirect_target_rejects_external_urls() -> None:
    assert AuthService.safe_redirect_target("https://evil.example.com") == "/"
    assert AuthService.safe_redirect_target("//evil.example.com") == "/"
    assert AuthService.safe_redirect_target("/mail/messages") == "/mail/messages"
