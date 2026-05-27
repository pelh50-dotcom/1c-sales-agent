from datetime import UTC, datetime
from secrets import token_urlsafe
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session, joinedload

from app.config import get_settings
from app.database import get_db
from app.models import EmailMessage, Lead, MailProcessingResult, MailProvider, MailboxProfile, OutboundMailbox, OutboundMessage
from app.schemas import (
    EmailMessageRead,
    LeadRead,
    MailActionRequest,
    MailActionResponse,
    MailBatchProcessRequest,
    MailBatchProcessResponse,
    MailConnectRequest,
    MailMessageAnalysisRequest,
    MailMessageAnalysisResponse,
    MailProcessingResultRead,
    MailSyncRequest,
    MailSyncResponse,
    MailboxProfileRead,
    OutboundMailboxCreate,
    OutboundMailboxRead,
    OutboundMessageRead,
    SendOutboundMessageRequest,
    SendOutboundMessageResponse,
)
from app.services.mail_batch_processor import MailBatchProcessor
from app.services.mail_analysis_service import MailAnalysisService
from app.services.mail_providers import BaseMailProvider, MailProviderError, RemoteMailMessage, get_mail_provider
from app.services.outbound_mailer import OutboundMailError

router = APIRouter(prefix="/mail", tags=["почта"])


@router.post("/connect/test", response_model=MailboxProfileRead)
async def test_mail_connection(payload: MailConnectRequest) -> MailboxProfileRead:
    provider = get_mail_provider(payload.provider)
    try:
        profile = await provider.fetch_profile(
            access_token=payload.access_token,
            login=payload.login,
            password=payload.password,
        )
    except MailProviderError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    return MailboxProfileRead(
        provider=profile.provider,
        email=profile.email,
        display_name=profile.display_name,
        remote_account_id=profile.remote_account_id,
        profile_data=profile.profile_data,
    )


@router.post("/messages/sync", response_model=MailSyncResponse)
async def sync_mail_messages(payload: MailSyncRequest, db: Session = Depends(get_db)) -> MailSyncResponse:
    provider = get_mail_provider(payload.provider)
    try:
        remote_profile, remote_messages = await provider.list_messages(
            access_token=payload.access_token,
            login=payload.login,
            password=payload.password,
            limit=payload.limit,
            query=payload.query,
            unread_only=payload.unread_only,
        )
    except MailProviderError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    mailbox = (
        db.query(MailboxProfile)
        .filter(
            MailboxProfile.provider == remote_profile.provider,
            MailboxProfile.email == remote_profile.email,
        )
        .first()
    )
    now = datetime.now(tz=UTC)
    if not mailbox:
        mailbox = MailboxProfile(
            provider=remote_profile.provider,
            email=remote_profile.email,
            display_name=remote_profile.display_name,
            remote_account_id=remote_profile.remote_account_id,
            profile_data=remote_profile.profile_data,
            last_sync_at=now,
        )
        db.add(mailbox)
        db.flush()
    else:
        mailbox.display_name = remote_profile.display_name
        mailbox.remote_account_id = remote_profile.remote_account_id
        mailbox.profile_data = remote_profile.profile_data
        mailbox.last_sync_at = now
        db.add(mailbox)

    synced_messages = [_upsert_message(db, mailbox.id, message) for message in remote_messages]
    db.commit()

    refreshed_mailbox = db.get(MailboxProfile, mailbox.id)
    refreshed_messages = (
        db.query(EmailMessage)
        .filter(EmailMessage.mailbox_id == mailbox.id, EmailMessage.id.in_([item.id for item in synced_messages] or [0]))
        .order_by(EmailMessage.received_at.desc().nullslast(), EmailMessage.updated_at.desc())
        .all()
    )
    return MailSyncResponse(
        mailbox=MailboxProfileRead.model_validate(refreshed_mailbox),
        messages=[EmailMessageRead.model_validate(item) for item in refreshed_messages],
    )


@router.get("/mailboxes", response_model=list[MailboxProfileRead])
def list_mailboxes(db: Session = Depends(get_db)) -> list[MailboxProfileRead]:
    mailboxes = (
        db.query(MailboxProfile)
        .order_by(MailboxProfile.last_sync_at.desc().nullslast(), MailboxProfile.updated_at.desc())
        .all()
    )
    return [MailboxProfileRead.model_validate(item) for item in mailboxes]


@router.get("/outbound-mailboxes", response_model=list[OutboundMailboxRead])
def list_outbound_mailboxes(db: Session = Depends(get_db)) -> list[OutboundMailboxRead]:
    items = db.query(OutboundMailbox).order_by(OutboundMailbox.is_default.desc(), OutboundMailbox.updated_at.desc(), OutboundMailbox.id.desc()).all()
    return [OutboundMailboxRead.model_validate(item) for item in items]


@router.post("/outbound-mailboxes", response_model=OutboundMailboxRead, status_code=status.HTTP_201_CREATED)
def save_outbound_mailbox(payload: OutboundMailboxCreate, db: Session = Depends(get_db)) -> OutboundMailboxRead:
    if payload.is_default:
        db.query(OutboundMailbox).filter(OutboundMailbox.is_default.is_(True)).update({"is_default": False})
    mailbox = OutboundMailbox(**payload.model_dump())
    db.add(mailbox)
    db.commit()
    db.refresh(mailbox)
    return OutboundMailboxRead.model_validate(mailbox)


@router.get("/oauth/yandex/start", include_in_schema=False)
async def start_yandex_oauth(request: Request) -> RedirectResponse:
    settings = get_settings()
    if not settings.is_yandex_oauth_enabled or not settings.yandex_oauth_client_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Yandex OAuth не настроен.")

    state = token_urlsafe(24)
    params = urlencode(
        {
            "response_type": "code",
            "client_id": settings.yandex_oauth_client_id,
            "redirect_uri": settings.yandex_oauth_redirect_uri,
            "state": state,
            "force_confirm": "yes",
        }
    )
    response = RedirectResponse(url=f"https://oauth.yandex.ru/authorize?{params}", status_code=status.HTTP_307_TEMPORARY_REDIRECT)
    response.set_cookie(
        "yandex_oauth_state",
        state,
        max_age=600,
        httponly=True,
        samesite="lax",
        secure=settings.auth_secure_cookie,
    )
    return response


@router.get("/oauth/yandex/callback", include_in_schema=False, response_class=HTMLResponse)
async def finish_yandex_oauth(
    request: Request,
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
    error_description: str | None = Query(default=None),
) -> HTMLResponse:
    settings = get_settings()
    expected_state = request.cookies.get("yandex_oauth_state")
    if error:
        return _oauth_result_page(
            provider="yandex",
            ok=False,
            message=error_description or error,
        )
    if not code:
        return _oauth_result_page(provider="yandex", ok=False, message="Яндекс не вернул authorization code.")
    if not state or state != expected_state:
        return _oauth_result_page(provider="yandex", ok=False, message="Не прошла проверка OAuth state.")
    if not settings.yandex_oauth_client_id or not settings.yandex_oauth_client_secret:
        return _oauth_result_page(provider="yandex", ok=False, message="Yandex OAuth не настроен на сервере.")

    try:
        token_response = await _exchange_yandex_oauth_code(
            code=code,
            client_id=settings.yandex_oauth_client_id,
            client_secret=settings.yandex_oauth_client_secret,
            redirect_uri=settings.yandex_oauth_redirect_uri,
        )
        profile = await get_mail_provider(MailProvider.yandex).fetch_profile(access_token=token_response["access_token"])
    except HTTPException as exc:
        return _oauth_result_page(provider="yandex", ok=False, message=str(exc.detail))
    except MailProviderError as exc:
        return _oauth_result_page(provider="yandex", ok=False, message=str(exc))

    response = _oauth_result_page(
        provider="yandex",
        ok=True,
        message=f"Подключение к Яндекс.Почте подтверждено для {profile.email}.",
        access_token=token_response["access_token"],
        login=profile.email,
    )
    response.delete_cookie("yandex_oauth_state", path="/")
    return response


@router.post("/batch-process", response_model=MailBatchProcessResponse)
async def batch_process_mailbox(
    payload: MailBatchProcessRequest,
    db: Session = Depends(get_db),
) -> MailBatchProcessResponse:
    try:
        return await MailBatchProcessor().process_mailbox(db=db, payload=payload)
    except MailProviderError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/messages", response_model=list[EmailMessageRead])
def list_mail_messages(
    mailbox_id: int | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> list[EmailMessageRead]:
    query = db.query(EmailMessage).order_by(EmailMessage.received_at.desc().nullslast(), EmailMessage.updated_at.desc())
    if mailbox_id is not None:
        query = query.filter(EmailMessage.mailbox_id == mailbox_id)
    return [EmailMessageRead.model_validate(item) for item in query.limit(limit).all()]


@router.get("/processing-results", response_model=list[MailProcessingResultRead])
def list_processing_results(
    mailbox_id: int | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> list[MailProcessingResultRead]:
    query = (
        db.query(MailProcessingResult)
        .options(joinedload(MailProcessingResult.outbound_message), joinedload(MailProcessingResult.email_message))
        .join(EmailMessage, MailProcessingResult.email_message_id == EmailMessage.id)
        .order_by(MailProcessingResult.last_processed_at.desc().nullslast(), MailProcessingResult.updated_at.desc())
    )
    if mailbox_id is not None:
        query = query.filter(EmailMessage.mailbox_id == mailbox_id)
    return [MailProcessingResultRead.model_validate(item) for item in query.limit(limit).all()]


@router.get("/outbound-messages", response_model=list[OutboundMessageRead])
def list_outbound_messages(
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> list[OutboundMessageRead]:
    items = db.query(OutboundMessage).order_by(OutboundMessage.created_at.desc(), OutboundMessage.id.desc()).limit(limit).all()
    return [OutboundMessageRead.model_validate(item) for item in items]


@router.get("/messages/{message_id}", response_model=EmailMessageRead)
def get_mail_message(message_id: int, db: Session = Depends(get_db)) -> EmailMessageRead:
    message = db.get(EmailMessage, message_id)
    if not message:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Письмо не найдено")
    return EmailMessageRead.model_validate(message)


@router.post("/messages/{message_id}/analyze", response_model=MailMessageAnalysisResponse)
async def analyze_mail_message(
    message_id: int,
    payload: MailMessageAnalysisRequest,
    db: Session = Depends(get_db),
) -> MailMessageAnalysisResponse:
    message = (
        db.query(EmailMessage)
        .options(joinedload(EmailMessage.mailbox))
        .filter(EmailMessage.id == message_id)
        .first()
    )
    if not message:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Письмо не найдено")

    return await MailAnalysisService().analyze_message(
        db=db,
        message=message,
        our_company_id=payload.our_company_id,
    )


@router.post("/messages/{message_id}/actions", response_model=MailActionResponse)
async def act_on_mail_message(
    message_id: int,
    payload: MailActionRequest,
    db: Session = Depends(get_db),
) -> MailActionResponse:
    message = (
        db.query(EmailMessage)
        .options(joinedload(EmailMessage.mailbox))
        .filter(EmailMessage.id == message_id)
        .first()
    )
    if not message:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Письмо не найдено")
    if message.mailbox.provider != payload.provider:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Провайдер письма не совпадает с запросом")

    detail = ""
    linked_lead: Lead | None = None
    if payload.action == "create_lead":
        if message.lead_id:
            linked_lead = db.get(Lead, message.lead_id)
            detail = "Лид уже был создан ранее."
        else:
            linked_lead = MailAnalysisService().create_lead_from_message(db, message)
            detail = "Лид создан из письма."
    else:
        if not payload.access_token:
            if payload.provider != message.mailbox.provider:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Провайдер письма не совпадает с запросом")
        provider = get_mail_provider(payload.provider)
        try:
            if payload.action == "mark_read":
                await provider.mark_read(
                    message.external_id,
                    access_token=payload.access_token,
                    login=payload.login,
                    password=payload.password,
                )
                message.is_read = True
                detail = "Письмо отмечено как прочитанное."
            elif payload.action == "archive":
                await provider.archive(
                    message.external_id,
                    access_token=payload.access_token,
                    login=payload.login,
                    password=payload.password,
                )
                raw_payload = message.raw_payload or {}
                raw_payload["archived_via_agent"] = True
                message.raw_payload = raw_payload
                detail = "Письмо отправлено в архив."
        except MailProviderError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        db.add(message)
        db.commit()
        db.refresh(message)

    return MailActionResponse(
        status="ok",
        detail=detail,
        message=EmailMessageRead.model_validate(message),
        lead=LeadRead.model_validate(linked_lead) if linked_lead else None,
    )


@router.post("/outbound-messages/{outbound_message_id}/send", response_model=SendOutboundMessageResponse)
async def send_outbound_message(
    outbound_message_id: int,
    payload: SendOutboundMessageRequest,
    db: Session = Depends(get_db),
) -> SendOutboundMessageResponse:
    try:
        outbound_message, processing_result = await MailBatchProcessor().send_outbound_message(
            db=db,
            outbound_message_id=outbound_message_id,
            outbound_mailbox_id=payload.outbound_mailbox_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except OutboundMailError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    return SendOutboundMessageResponse(
        status="ok",
        detail="Письмо отправлено с отдельного ящика.",
        outbound_message=OutboundMessageRead.model_validate(outbound_message),
        processing_result=MailProcessingResultRead.model_validate(processing_result),
    )


def _upsert_message(db: Session, mailbox_id: int, remote_message: RemoteMailMessage) -> EmailMessage:
    message = (
        db.query(EmailMessage)
        .filter(
            EmailMessage.mailbox_id == mailbox_id,
            EmailMessage.external_id == remote_message.external_id,
        )
        .first()
    )
    payload = {
        "thread_id": remote_message.thread_id,
        "subject": remote_message.subject,
        "sender_name": remote_message.sender_name,
        "sender_email": remote_message.sender_email,
        "to_recipients": remote_message.to_recipients,
        "cc_recipients": remote_message.cc_recipients,
        "preview": remote_message.preview,
        "body_text": remote_message.body_text,
        "is_read": remote_message.is_read,
        "received_at": remote_message.received_at,
        "web_link": remote_message.web_link,
        "raw_payload": remote_message.raw_payload,
    }
    if not message:
        message = EmailMessage(mailbox_id=mailbox_id, external_id=remote_message.external_id, **payload)
        db.add(message)
        db.flush()
        return message

    for key, value in payload.items():
        setattr(message, key, value)
    db.add(message)
    db.flush()
    return message


async def _exchange_yandex_oauth_code(
    code: str,
    client_id: str,
    client_secret: str,
    redirect_uri: str,
) -> dict:
    async with httpx.AsyncClient(timeout=20.0) as client:
        response = await client.post(
            "https://oauth.yandex.ru/token",
            data={
                "grant_type": "authorization_code",
                "code": code,
                "client_id": client_id,
                "client_secret": client_secret,
                "redirect_uri": redirect_uri,
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
    if response.status_code >= 400:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=BaseMailProvider._extract_error_text(response),
        )
    payload = response.json()
    access_token = payload.get("access_token")
    if not access_token:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Яндекс OAuth не вернул access token.")
    return payload


def _oauth_result_page(
    provider: str,
    ok: bool,
    message: str,
    access_token: str | None = None,
    login: str | None = None,
) -> HTMLResponse:
    token_value = (access_token or "").replace("\\", "\\\\").replace("'", "\\'")
    login_value = (login or "").replace("\\", "\\\\").replace("'", "\\'")
    message_value = message.replace("\\", "\\\\").replace("'", "\\'")
    status_text = "успешно" if ok else "с ошибкой"
    html = f"""<!doctype html>
<html lang="ru">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Яндекс OAuth</title>
  <script>
    (function() {{
      const ok = {str(ok).lower()};
      const message = '{message_value}';
      if (ok) {{
        sessionStorage.setItem('mail_oauth_provider', '{provider}');
        sessionStorage.setItem('mail_oauth_token', '{token_value}');
        sessionStorage.setItem('mail_oauth_login', '{login_value}');
      }}
      sessionStorage.setItem('mail_oauth_message', message);
      sessionStorage.setItem('mail_oauth_status', ok ? 'success' : 'error');
      window.location.replace('/?oauth_provider={provider}');
    }})();
  </script>
</head>
<body>
  <p>Подключение {status_text}. Возвращаемся в кабинет...</p>
</body>
</html>"""
    return HTMLResponse(content=html)
