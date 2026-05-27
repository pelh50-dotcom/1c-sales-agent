import logging
from collections.abc import Callable
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from urllib.parse import quote

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from app.config import get_settings, normalize_database_url
from app.database import SessionLocal, init_db
from app.routers import auth, company, compliance, health, leads, mail, messages, scenarios
from app.services.auth_service import AuthService
from app.ui import templates


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    logging.basicConfig(
        level=settings.log_level.upper(),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    validate_runtime_settings(settings)
    init_db()
    yield


settings = get_settings()
openapi_tags = [
    {"name": "здоровье", "description": "Проверка доступности сервиса и базы данных."},
    {"name": "безопасность", "description": "Вход в систему, 2FA и аудит авторизации."},
    {"name": "лиды", "description": "Создание и просмотр лидов 1С."},
    {"name": "агент", "description": "Генерация first-touch, reply, квалификация, scoring и next-step."},
    {"name": "комплаенс", "description": "Проверка рисков и безопасная перепись сообщений."},
    {"name": "справочники", "description": "Сценарии, продукты и сервисы 1С."},
    {"name": "компания", "description": "Профиль вашей организации для генерации ответов."},
    {"name": "почта", "description": "Подключение почтовых API, синхронизация писем, анализ и действия."},
]

app = FastAPI(
    title=settings.app_name,
    version="1.0.0",
    description=(
        "Русскоязычный AI-агент для онбординга и продаж в 1С: генерация безопасных "
        "сообщений, анализ входящих писем из Gmail и Microsoft 365, квалификация лидов "
        "и браузерный рабочий кабинет с обязательной 2FA-аутентификацией."
    ),
    lifespan=lifespan,
    openapi_tags=openapi_tags,
)

app.add_middleware(GZipMiddleware, minimum_size=1000)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "X-CSRF-Token"],
)

app.include_router(auth.router)
app.include_router(health.router)
app.include_router(leads.router)
app.include_router(messages.router)
app.include_router(compliance.router)
app.include_router(scenarios.router)
app.include_router(company.router)
app.include_router(mail.router)


def validate_runtime_settings(active_settings=None) -> None:
    runtime_settings = active_settings or get_settings()
    issues: list[str] = []
    app_env = runtime_settings.app_env.lower()
    insecure_secret_values = {None, "", "change-me-to-a-long-random-secret"}

    if app_env == "cloud":
        if runtime_settings.auth_session_secret in insecure_secret_values:
            issues.append("В cloud-режиме нужно задать AUTH_SESSION_SECRET через переменные окружения.")
        if not runtime_settings.auth_secure_cookie:
            issues.append("В cloud-режиме AUTH_SECURE_COOKIE должен быть включен.")
        if not runtime_settings.auth_enable_hsts:
            logging.warning("Cloud-режим запущен без HSTS. Рекомендуется включить AUTH_ENABLE_HSTS=true.")
        if normalize_database_url(runtime_settings.database_url).startswith("sqlite"):
            logging.warning(
                "Cloud-режим использует SQLite. Для бесплатного боевого размещения лучше подключить PostgreSQL через DATABASE_URL."
            )

    if issues:
        raise RuntimeError(" ".join(issues))


def _is_public_path(path: str, setup_complete: bool) -> bool:
    base_public = {
        "/health",
        "/favicon.ico",
        "/auth/csrf",
        "/auth/login",
        "/auth/logout",
        "/mail/oauth/yandex/callback",
    }
    if path in base_public:
        return True
    if path.startswith("/auth/"):
        return path.startswith("/auth/setup") if not setup_complete else path in {"/auth/login", "/auth/logout"}
    return False


def _wants_html(request: Request) -> bool:
    accept = request.headers.get("accept", "")
    return "text/html" in accept or request.url.path in {"/", "/docs", "/redoc"}


def _security_headers(response: Response) -> None:
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
    response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; "
        "script-src 'self' 'unsafe-inline' https://cdn.tailwindcss.com https://cdn.jsdelivr.net; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com https://cdn.jsdelivr.net; "
        "font-src 'self' https://fonts.gstatic.com; "
        "img-src 'self' data: https://fastapi.tiangolo.com https://cdn.jsdelivr.net; "
        "connect-src 'self'; "
        "frame-ancestors 'none'; "
        "form-action 'self'; "
        "base-uri 'self'"
    )
    if settings.auth_enable_hsts:
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"


@app.middleware("http")
async def auth_gate(request: Request, call_next: Callable) -> Response:
    auth_service = AuthService()
    request.state.auth_user = None
    request.state.csrf_token = auth_service.ensure_csrf_token(request)
    with SessionLocal() as db:
        setup_complete = auth_service.has_users(db)
        request.state.setup_complete = setup_complete
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            auth_service.validate_csrf(request)
        if setup_complete:
            request.state.auth_user = auth_service.get_authenticated_user_from_request(request, db)
        if not _is_public_path(request.url.path, setup_complete):
            if not setup_complete:
                target = "/auth/setup"
                response: Response
                if _wants_html(request):
                    response = RedirectResponse(url=target, status_code=303)
                else:
                    response = JSONResponse(
                        status_code=403,
                        content={"detail": "Сначала завершите первичную настройку 2FA.", "redirect_to": target},
                    )
                _security_headers(response)
                return response
            if request.state.auth_user is None:
                target = f"/auth/login?next={quote(request.url.path + (f'?{request.url.query}' if request.url.query else ''), safe='/?=&')}"
                response = RedirectResponse(url=target, status_code=303) if _wants_html(request) else JSONResponse(
                    status_code=401,
                    content={"detail": "Требуется авторизация.", "redirect_to": target},
                )
                _security_headers(response)
                return response

    response = await call_next(request)
    if request.cookies.get(auth_service.settings.auth_csrf_cookie_name) != request.state.csrf_token:
        response.set_cookie(value=request.state.csrf_token, **auth_service.csrf_cookie_params())
    _security_headers(response)
    return response


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def index(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(
        request=request,
        name="dashboard.html",
        context={
            "app_title": settings.app_ui_title,
            "api_title": settings.app_name,
            "default_limit": settings.mail_sync_default_limit,
            "yandex_oauth_enabled": settings.is_yandex_oauth_enabled,
            "yandex_oauth_start_url": "/mail/oauth/yandex/start",
            "current_username": getattr(getattr(request.state, "auth_user", None), "username", None),
            "csrf_token": getattr(request.state, "csrf_token", ""),
        },
    )
