from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.models import AuthAuditEvent, AuthUser
from app.schemas import AuthCsrfResponse, AuthLoginRequest, AuthLoginResponse, AuthSessionRead, AuthSetupRequest, AuthSetupResponse
from app.services.auth_service import AuthError, AuthRateLimitError, AuthService
from app.ui import templates

router = APIRouter(prefix="/auth", tags=["безопасность"])


@router.get("/csrf", response_model=AuthCsrfResponse)
def csrf_token(request: Request) -> AuthCsrfResponse:
    return AuthCsrfResponse(csrf_token=getattr(request.state, "csrf_token", ""))


@router.get("/login", include_in_schema=False, response_class=HTMLResponse)
def login_page(request: Request, next: str | None = None, db: Session = Depends(get_db)) -> HTMLResponse:
    auth_service = AuthService()
    if not auth_service.has_users(db):
        return RedirectResponse(url="/auth/setup", status_code=status.HTTP_303_SEE_OTHER)
    if getattr(request.state, "auth_user", None):
        target = auth_service.safe_redirect_target(next)
        return RedirectResponse(url=target, status_code=status.HTTP_303_SEE_OTHER)
    return templates.TemplateResponse(
        request=request,
        name="login.html",
        context={
            "app_title": get_settings().app_ui_title,
            "next_url": auth_service.safe_redirect_target(next),
            "csrf_token": getattr(request.state, "csrf_token", ""),
        },
    )


@router.get("/setup", include_in_schema=False, response_class=HTMLResponse)
def setup_page(request: Request, db: Session = Depends(get_db)) -> HTMLResponse:
    auth_service = AuthService()
    if auth_service.has_users(db):
        target = "/" if getattr(request.state, "auth_user", None) else "/auth/login"
        return RedirectResponse(url=target, status_code=status.HTTP_303_SEE_OTHER)

    secret = auth_service.generate_totp_secret()
    setup_token = auth_service.create_setup_token(secret)
    return templates.TemplateResponse(
        request=request,
        name="auth_setup.html",
        context={
            "app_title": get_settings().app_ui_title,
            "totp_secret": secret,
            "setup_token": setup_token,
            "totp_issuer": get_settings().auth_totp_issuer,
            "totp_period_seconds": auth_service.totp_period_seconds,
            "totp_digits": auth_service.totp_digits,
            "csrf_token": getattr(request.state, "csrf_token", ""),
        },
    )


@router.post("/setup", response_model=AuthSetupResponse)
def create_initial_admin(
    payload: AuthSetupRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> AuthSetupResponse:
    auth_service = AuthService()
    if auth_service.has_users(db):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Первичная настройка уже завершена.")

    username = auth_service.normalize_username(payload.username)
    secret = auth_service.parse_setup_token(payload.setup_token)
    if not secret:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Токен настройки истек или недействителен.")
    if db.query(AuthUser.id).filter(AuthUser.username == username).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Пользователь с таким логином уже существует.")

    try:
        auth_service.validate_password_strength(payload.password)
    except AuthError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    if not auth_service.verify_totp(secret, payload.totp_code):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="TOTP-код не прошел проверку.")

    user = AuthUser(
        username=username,
        password_hash=auth_service.hash_password(payload.password),
        totp_secret=secret,
        is_active=True,
        last_login_at=datetime.now(tz=UTC),
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    auth_service.record_auth_event(
        db=db,
        event=AuthAuditEvent.setup_completed,
        request=request,
        ok=True,
        username=user.username,
        user_id=user.id,
        detail="Первичный администратор создан.",
    )
    response.set_cookie(value=auth_service.create_session_token(user), **auth_service.session_cookie_params())
    return AuthSetupResponse(status="ok", redirect_to="/", username=user.username)


@router.post("/login", response_model=AuthLoginResponse)
def login(
    payload: AuthLoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> AuthLoginResponse:
    auth_service = AuthService()
    if not auth_service.has_users(db):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Сначала выполните первичную настройку 2FA.")

    username = auth_service.normalize_username(payload.username)
    client_ip = auth_service.extract_client_ip(request)
    try:
        auth_service.require_login_allowed(username, client_ip)
    except AuthRateLimitError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"{exc} Попробуйте через {exc.retry_after_seconds} сек.",
        ) from exc

    user = auth_service.get_user_by_username(db, username)
    if user and user.is_active:
        retry_after = auth_service.is_user_locked(user)
        if retry_after is not None:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Учетная запись временно заблокирована после неудачных попыток входа. Повторите через {retry_after} сек.",
            )
    valid = bool(
        user
        and user.is_active
        and auth_service.verify_password(payload.password, user.password_hash)
        and auth_service.verify_totp(user.totp_secret, payload.totp_code)
    )
    if not valid:
        auth_service.record_failed_login(username, client_ip)
        if user and user.is_active:
            auth_service.record_failed_user_login(db, user)
        auth_service.record_auth_event(
            db=db,
            event=AuthAuditEvent.login_failed,
            request=request,
            ok=False,
            username=username,
            user_id=user.id if user else None,
            detail="Неверные учетные данные или TOTP-код.",
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Неверный логин, пароль или TOTP-код.",
        )

    auth_service.clear_failed_logins(username, client_ip)
    auth_service.reset_user_login_failures(db, user)
    user.last_login_at = datetime.now(tz=UTC)
    db.add(user)
    db.commit()
    db.refresh(user)
    auth_service.record_auth_event(
        db=db,
        event=AuthAuditEvent.login_success,
        request=request,
        ok=True,
        username=user.username,
        user_id=user.id,
        detail="Успешный вход в систему.",
    )
    response.set_cookie(value=auth_service.create_session_token(user), **auth_service.session_cookie_params())
    return AuthLoginResponse(
        status="ok",
        redirect_to=auth_service.safe_redirect_target(payload.next_url),
        username=user.username,
    )


@router.post("/logout", response_model=AuthLoginResponse)
def logout(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> AuthLoginResponse:
    user = getattr(request.state, "auth_user", None)
    if user is not None:
        AuthService().record_auth_event(
            db=db,
            event=AuthAuditEvent.logout,
            request=request,
            ok=True,
            username=user.username,
            user_id=user.id,
            detail="Пользователь вышел из системы.",
        )
    response.delete_cookie(AuthService().settings.auth_session_cookie_name, path="/")
    response.delete_cookie(AuthService().settings.auth_csrf_cookie_name, path="/")
    return AuthLoginResponse(status="ok", redirect_to="/auth/login", username=None)


@router.get("/session", response_model=AuthSessionRead)
def session_info(
    request: Request,
    db: Session = Depends(get_db),
) -> AuthSessionRead:
    auth_service = AuthService()
    user = getattr(request.state, "auth_user", None)
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Требуется авторизация.")
    return AuthSessionRead(
        setup_complete=auth_service.has_users(db),
        authenticated=user is not None,
        username=user.username if user else None,
    )
