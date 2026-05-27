from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import struct
import time
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from secrets import token_bytes
from types import SimpleNamespace

from fastapi import HTTPException, Request, status
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import AuthAuditEvent, AuthAuditLog, AuthUser


class AuthError(ValueError):
    pass


class AuthRateLimitError(AuthError):
    def __init__(self, retry_after_seconds: int) -> None:
        super().__init__("Слишком много неудачных попыток входа. Повторите позже.")
        self.retry_after_seconds = retry_after_seconds


_FAILED_ATTEMPTS: dict[str, list[float]] = defaultdict(list)
_LOCKED_UNTIL: dict[str, float] = {}


class AuthService:
    password_iterations = 390_000
    totp_period_seconds = 30
    totp_digits = 6

    def __init__(self, settings=None) -> None:
        base_settings = settings or get_settings()
        self.settings = SimpleNamespace(
            auth_session_secret=getattr(base_settings, "auth_session_secret", None),
            auth_session_ttl_hours=getattr(base_settings, "auth_session_ttl_hours", 12),
            auth_session_cookie_name=getattr(base_settings, "auth_session_cookie_name", "one_c_agent_session"),
            auth_session_same_site=getattr(base_settings, "auth_session_same_site", "strict"),
            auth_secure_cookie=getattr(base_settings, "auth_secure_cookie", False),
            auth_csrf_cookie_name=getattr(base_settings, "auth_csrf_cookie_name", "one_c_agent_csrf"),
            auth_totp_issuer=getattr(base_settings, "auth_totp_issuer", "1C Onboarding Agent"),
            auth_rate_limit_attempts=getattr(base_settings, "auth_rate_limit_attempts", 5),
            auth_rate_limit_window_seconds=getattr(base_settings, "auth_rate_limit_window_seconds", 900),
            auth_lockout_seconds=getattr(base_settings, "auth_lockout_seconds", 1800),
        )

    @property
    def session_secret(self) -> str:
        return self.settings.auth_session_secret or "dev-insecure-auth-secret-change-me"

    @staticmethod
    def normalize_username(username: str) -> str:
        return username.strip().lower()

    def has_users(self, db: Session) -> bool:
        return db.query(AuthUser.id).first() is not None

    def get_user_by_username(self, db: Session, username: str) -> AuthUser | None:
        normalized = self.normalize_username(username)
        return db.query(AuthUser).filter(AuthUser.username == normalized).first()

    def validate_password_strength(self, password: str) -> None:
        if len(password) < 12:
            raise AuthError("Пароль администратора должен быть не короче 12 символов.")
        if not re.search(r"[A-Za-zА-Яа-яЁё]", password):
            raise AuthError("В пароле должна быть хотя бы одна буква.")
        if not re.search(r"\d", password):
            raise AuthError("В пароле должна быть хотя бы одна цифра.")

    def hash_password(self, password: str, salt: str | None = None) -> str:
        salt_bytes = token_bytes(16) if salt is None else base64.urlsafe_b64decode(self._pad_b64(salt))
        digest = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            salt_bytes,
            self.password_iterations,
        )
        salt_token = base64.urlsafe_b64encode(salt_bytes).decode("ascii").rstrip("=")
        digest_token = base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")
        return f"pbkdf2_sha256${self.password_iterations}${salt_token}${digest_token}"

    def verify_password(self, password: str, password_hash: str) -> bool:
        try:
            algorithm, iterations_raw, salt_token, digest_token = password_hash.split("$", 3)
        except ValueError:
            return False
        if algorithm != "pbkdf2_sha256":
            return False
        try:
            iterations = int(iterations_raw)
        except ValueError:
            return False
        salt_bytes = base64.urlsafe_b64decode(self._pad_b64(salt_token))
        expected = base64.urlsafe_b64decode(self._pad_b64(digest_token))
        actual = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            salt_bytes,
            iterations,
        )
        return hmac.compare_digest(actual, expected)

    def generate_totp_secret(self) -> str:
        return base64.b32encode(token_bytes(20)).decode("ascii").rstrip("=")

    def build_otpauth_uri(self, secret: str, username: str) -> str:
        account_name = quote(f"{self.settings.auth_totp_issuer}:{username or 'admin'}")
        issuer = quote(self.settings.auth_totp_issuer)
        return (
            f"otpauth://totp/{account_name}?secret={secret}"
            f"&issuer={issuer}&algorithm=SHA1&digits={self.totp_digits}&period={self.totp_period_seconds}"
        )

    def generate_totp_code(self, secret: str, for_time: int | None = None) -> str:
        timestamp = int(for_time if for_time is not None else time.time())
        counter = timestamp // self.totp_period_seconds
        key = base64.b32decode(self._pad_base32(secret), casefold=True)
        counter_bytes = struct.pack(">Q", counter)
        digest = hmac.new(key, counter_bytes, hashlib.sha1).digest()
        offset = digest[-1] & 0x0F
        binary = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
        otp = binary % (10**self.totp_digits)
        return f"{otp:0{self.totp_digits}d}"

    def verify_totp(self, secret: str, code: str, at_time: int | None = None, window: int = 1) -> bool:
        normalized = re.sub(r"\s+", "", code or "")
        if not normalized.isdigit() or len(normalized) != self.totp_digits:
            return False
        timestamp = int(at_time if at_time is not None else time.time())
        for offset in range(-window, window + 1):
            if self.generate_totp_code(secret, timestamp + offset * self.totp_period_seconds) == normalized:
                return True
        return False

    def create_session_token(self, user: AuthUser) -> str:
        expires_at = int(time.time() + self.settings.auth_session_ttl_hours * 3600)
        payload = {
            "uid": user.id,
            "usr": user.username,
            "exp": expires_at,
            "typ": "session",
        }
        return self._sign_payload(payload)

    def parse_session_token(self, token: str) -> dict | None:
        payload = self._unsign_payload(token)
        if not payload or payload.get("typ") != "session":
            return None
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
        return payload

    def create_setup_token(self, secret: str) -> str:
        payload = {
            "secret": secret,
            "exp": int(time.time() + 900),
            "typ": "setup",
        }
        return self._sign_payload(payload)

    def parse_setup_token(self, token: str) -> str | None:
        payload = self._unsign_payload(token)
        if not payload or payload.get("typ") != "setup":
            return None
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
        secret = payload.get("secret")
        if not isinstance(secret, str):
            return None
        return secret

    def get_authenticated_user(self, db: Session, token: str | None) -> AuthUser | None:
        if not token:
            return None
        payload = self.parse_session_token(token)
        if not payload:
            return None
        user_id = payload.get("uid")
        if not isinstance(user_id, int):
            return None
        user = db.get(AuthUser, user_id)
        if not user or not user.is_active:
            return None
        return user

    def get_authenticated_user_from_request(self, request: Request, db: Session) -> AuthUser | None:
        token = request.cookies.get(self.settings.auth_session_cookie_name)
        return self.get_authenticated_user(db, token)

    def session_cookie_params(self) -> dict[str, object]:
        return {
            "key": self.settings.auth_session_cookie_name,
            "httponly": True,
            "samesite": self.settings.auth_session_same_site,
            "secure": bool(self.settings.auth_secure_cookie),
            "max_age": int(self.settings.auth_session_ttl_hours * 3600),
            "path": "/",
        }

    def ensure_csrf_token(self, request: Request) -> str:
        existing = request.cookies.get(self.settings.auth_csrf_cookie_name)
        if existing:
            return existing
        return token_bytes(24).hex()

    def csrf_cookie_params(self) -> dict[str, object]:
        return {
            "key": self.settings.auth_csrf_cookie_name,
            "httponly": False,
            "samesite": "strict",
            "secure": bool(self.settings.auth_secure_cookie),
            "max_age": int(self.settings.auth_session_ttl_hours * 3600),
            "path": "/",
        }

    def validate_csrf(self, request: Request) -> None:
        cookie_token = request.cookies.get(self.settings.auth_csrf_cookie_name)
        header_token = request.headers.get("x-csrf-token")
        if not cookie_token or not header_token or not hmac.compare_digest(cookie_token, header_token):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="CSRF-проверка не пройдена.")

    def require_login_allowed(self, username: str, client_ip: str, now: float | None = None) -> None:
        moment = now if now is not None else time.time()
        key = self._attempt_key(username, client_ip)
        locked_until = _LOCKED_UNTIL.get(key)
        if locked_until and locked_until > moment:
            raise AuthRateLimitError(max(1, int(locked_until - moment)))
        self._prune_attempts(key, moment)

    def record_failed_login(self, username: str, client_ip: str, now: float | None = None) -> int:
        moment = now if now is not None else time.time()
        key = self._attempt_key(username, client_ip)
        self._prune_attempts(key, moment)
        attempts = _FAILED_ATTEMPTS[key]
        attempts.append(moment)
        if len(attempts) >= self.settings.auth_rate_limit_attempts:
            _LOCKED_UNTIL[key] = moment + self.settings.auth_lockout_seconds
        return len(attempts)

    def clear_failed_logins(self, username: str, client_ip: str) -> None:
        key = self._attempt_key(username, client_ip)
        _FAILED_ATTEMPTS.pop(key, None)
        _LOCKED_UNTIL.pop(key, None)

    def is_user_locked(self, user: AuthUser) -> int | None:
        if not user.locked_until:
            return None
        now = datetime.now(tz=UTC)
        if user.locked_until <= now:
            return None
        return max(1, int((user.locked_until - now).total_seconds()))

    def record_failed_user_login(self, db: Session, user: AuthUser) -> int:
        now = datetime.now(tz=UTC)
        if user.last_failed_login_at and (now - user.last_failed_login_at).total_seconds() > self.settings.auth_rate_limit_window_seconds:
            user.failed_login_count = 0
        user.failed_login_count = (user.failed_login_count or 0) + 1
        user.last_failed_login_at = now
        if user.failed_login_count >= self.settings.auth_rate_limit_attempts:
            user.locked_until = now + timedelta(seconds=self.settings.auth_lockout_seconds)
        db.add(user)
        db.commit()
        db.refresh(user)
        return user.failed_login_count

    def reset_user_login_failures(self, db: Session, user: AuthUser) -> None:
        user.failed_login_count = 0
        user.last_failed_login_at = None
        user.locked_until = None
        db.add(user)
        db.commit()
        db.refresh(user)

    def record_auth_event(
        self,
        db: Session,
        event: AuthAuditEvent,
        request: Request,
        ok: bool,
        username: str | None = None,
        user_id: int | None = None,
        detail: str | None = None,
    ) -> None:
        audit_log = AuthAuditLog(
            event=event,
            username=username,
            user_id=user_id,
            ip_address=self.extract_client_ip(request),
            user_agent=request.headers.get("user-agent"),
            ok=ok,
            detail=detail,
        )
        db.add(audit_log)
        db.commit()

    @staticmethod
    def extract_client_ip(request: Request) -> str:
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            return forwarded.split(",")[0].strip()
        if request.client and request.client.host:
            return request.client.host
        return "unknown"

    @staticmethod
    def safe_redirect_target(target: str | None) -> str:
        if not target:
            return "/"
        if not target.startswith("/") or target.startswith("//"):
            return "/"
        return target

    def _sign_payload(self, payload: dict) -> str:
        raw = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        body = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
        signature = hmac.new(
            self.session_secret.encode("utf-8"),
            body.encode("ascii"),
            hashlib.sha256,
        ).digest()
        token = base64.urlsafe_b64encode(signature).decode("ascii").rstrip("=")
        return f"{body}.{token}"

    def _unsign_payload(self, token: str) -> dict | None:
        try:
            body, signature = token.split(".", 1)
        except ValueError:
            return None
        expected = hmac.new(
            self.session_secret.encode("utf-8"),
            body.encode("ascii"),
            hashlib.sha256,
        ).digest()
        actual = base64.urlsafe_b64decode(self._pad_b64(signature))
        if not hmac.compare_digest(expected, actual):
            return None
        try:
            payload_bytes = base64.urlsafe_b64decode(self._pad_b64(body))
            return json.loads(payload_bytes.decode("utf-8"))
        except (ValueError, UnicodeDecodeError, json.JSONDecodeError):
            return None

    def _prune_attempts(self, key: str, moment: float) -> None:
        window_start = moment - self.settings.auth_rate_limit_window_seconds
        attempts = [item for item in _FAILED_ATTEMPTS.get(key, []) if item >= window_start]
        if attempts:
            _FAILED_ATTEMPTS[key] = attempts
        else:
            _FAILED_ATTEMPTS.pop(key, None)
        if _LOCKED_UNTIL.get(key, 0) <= moment:
            _LOCKED_UNTIL.pop(key, None)

    @staticmethod
    def _attempt_key(username: str, client_ip: str) -> str:
        normalized = username.strip().lower() or "unknown"
        return f"{normalized}|{client_ip}"

    @staticmethod
    def _pad_b64(value: str) -> str:
        return value + "=" * (-len(value) % 4)

    @staticmethod
    def _pad_base32(value: str) -> str:
        return value + "=" * (-len(value) % 8)


def require_authenticated_user(request: Request) -> AuthUser:
    user = getattr(request.state, "auth_user", None)
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Требуется авторизация.")
    return user
