import asyncio
import base64
from datetime import UTC, datetime

from app.models import EmailMessage, MailProvider, MailboxProfile, OurCompany
from app.services.mail_analysis_service import MailAnalysisService
from app.services.mail_providers import (
    GmailMailProvider,
    MailProviderError,
    RemoteMailboxProfile,
    YandexImapMailProvider,
)


class _EmptyQuery:
    def order_by(self, *args, **kwargs):  # noqa: ANN002, ANN003
        return self

    def first(self):
        return None


class _FakeSession:
    def query(self, model):  # noqa: ANN001
        return _EmptyQuery()

    def add(self, instance):  # noqa: ANN001
        return None

    def commit(self):
        return None

    def refresh(self, instance):  # noqa: ANN001
        return None

    def get(self, model, identity):  # noqa: ANN001
        return None


class _FakeSessionWithCompany(_FakeSession):
    def get(self, model, identity):  # noqa: ANN001
        if model is OurCompany and identity == 1:
            return OurCompany(
                id=1,
                company_name="Название компании",
                legal_name="ООО Название компании",
                inn="0000000000",
                website="https://example.ru",
                manager_name="Виктор",
                manager_position="Руководитель отдела продаж",
                manager_phone="+7 999 000-00-00",
                manager_email="mail@example.ru",
                manager_messenger="Telegram @vip1c_sales",
                short_description="сопровождение 1С",
                service_scope=["1С:Фреш"],
            )
        return None


def test_mail_analysis_detects_fresh_access_problem() -> None:
    mailbox = MailboxProfile(
        id=1,
        provider=MailProvider.gmail,
        email="inbox@example.ru",
        display_name="Inbox",
    )
    message = EmailMessage(
        id=10,
        mailbox_id=1,
        external_id="gmail-1",
        thread_id="thread-1",
        subject="Не могу войти в 1С:Фреш",
        sender_name="Иван",
        sender_email="ivan@romashka.ru",
        to_recipients=["sales@example.ru"],
        cc_recipients=[],
        preview="Ошибка при входе в 1С:Фреш",
        body_text="Здравствуйте. Не могу войти в 1С:Фреш, нужна помощь по доступу и логину.",
        is_read=False,
        received_at=datetime.now(tz=UTC),
        raw_payload={},
        created_at=datetime.now(tz=UTC),
        updated_at=datetime.now(tz=UTC),
    )
    message.mailbox = mailbox

    response = asyncio.run(MailAnalysisService().analyze_message(_FakeSession(), message))

    assert response.detected_product == "1С:Фреш"
    assert response.intent == "нужна оперативная помощь"
    assert response.urgency in {"средняя", "высокая"}
    assert response.lead_draft.email == "ivan@romashka.ru"
    assert any("доступ" in signal for signal in response.extracted_signals)
    assert response.lead_score >= 20


def test_mail_analysis_parses_fresh_registration_notice() -> None:
    mailbox = MailboxProfile(
        id=2,
        provider=MailProvider.yandex,
        email="box@yandex.ru",
        display_name="Yandex box",
    )
    body = """Здравствуйте!

Успешная регистрация в сервисе 1С:Предприятие через Интернет.

Дата регистрации: 26 мая 2026 г.
Имя: Соколова Алена Михайловна
Код абонента: 1 354 771
Адрес электронной почты: Belochka-1666@yandex.ru
Номер телефона: +7 (985) 620-95-22

Адрес сайта регистрации: https://1cfresh.com
Версия сайта регистрации: 1С_ФР_Сайт: 1cfresh (000000001)
Часовой пояс: Europe/Moscow
"""
    message = EmailMessage(
        id=11,
        mailbox_id=2,
        external_id="yandex-1",
        subject="Успешная регистрация в сервисе 1С:Предприятие через Интернет",
        sender_email="noreply@1cfresh.com",
        to_recipients=["sales@example.ru"],
        cc_recipients=[],
        preview="Успешная регистрация",
        body_text=body,
        is_read=False,
        received_at=datetime.now(tz=UTC),
        raw_payload={},
        created_at=datetime.now(tz=UTC),
        updated_at=datetime.now(tz=UTC),
    )
    message.mailbox = mailbox

    response = asyncio.run(MailAnalysisService().analyze_message(_FakeSession(), message))

    assert response.source_pattern == "fresh_registration_notice"
    assert response.intent == "новая регистрация в 1С:Фреш"
    assert response.lead_temperature == "теплый"
    assert response.detected_product == "1С:Фреш"
    assert response.lead_draft.company_name is None
    assert response.lead_draft.contact_name == "Соколова Алена Михайловна"
    assert response.lead_draft.email == "Belochka-1666@yandex.ru"
    assert response.lead_draft.phone == "+7 (985) 620-95-22"
    assert "автоматическая регистрация" in " ".join(response.extracted_signals)


def test_mail_analysis_parses_service_transition_request() -> None:
    mailbox = MailboxProfile(
        id=3,
        provider=MailProvider.yandex,
        email="box@yandex.ru",
        display_name="Yandex box",
    )
    body = """Здравствуйте, Апи для закрывающих!

Вам пришел запрос (номер 000027411) на прекращение обслуживания от абонента "kartashov42@yandex.ru".
Абонент выбрал другую обслуживающую организацию - "Обслуживающая компания: "Ассистент"". Она согласовала данный переход.
Причина прекращения обслуживания - "Выбрали обслуживающую организацию из своего региона".

Вам нужно определиться с переводом данного абонента до "27.05.2026 23:59:59".
"""
    message = EmailMessage(
        id=12,
        mailbox_id=3,
        external_id="yandex-2",
        subject="Запрос на прекращение обслуживания",
        sender_email="robot@1cfresh.com",
        to_recipients=["sales@example.ru"],
        cc_recipients=[],
        preview="Запрос на прекращение обслуживания",
        body_text=body,
        is_read=False,
        received_at=datetime.now(tz=UTC),
        raw_payload={},
        created_at=datetime.now(tz=UTC),
        updated_at=datetime.now(tz=UTC),
    )
    message.mailbox = mailbox

    response = asyncio.run(MailAnalysisService().analyze_message(_FakeSessionWithCompany(), message, our_company_id=1))

    assert response.source_pattern == "service_transition_request"
    assert response.intent == "холодный лид после запроса на смену обслуживающей организации"
    assert response.lead_temperature == "холодный"
    assert response.detected_product == "1С:Фреш"
    assert response.lead_draft.company_name is None
    assert response.lead_draft.contact_name is None
    assert response.lead_draft.email == "kartashov42@yandex.ru"
    assert response.lead_draft.current_partner_name == "Ассистент"
    assert "резервным контактом" in response.suggested_reply.lower()
    assert "не буду отвлекать" in response.suggested_reply.lower()
    assert "do_not_contact" not in response.recommended_next_step.lower()
    assert "потере абонента" in " ".join(response.extracted_signals)


def test_gmail_body_parser_prefers_plain_text_part() -> None:
    plain = base64.urlsafe_b64encode("Нужна помощь по ЭДО".encode("utf-8")).decode("utf-8")
    html = base64.urlsafe_b64encode("<p>HTML версия</p>".encode("utf-8")).decode("utf-8")
    payload = {
        "mimeType": "multipart/alternative",
        "parts": [
            {"mimeType": "text/plain", "body": {"data": plain}},
            {"mimeType": "text/html", "body": {"data": html}},
        ],
    }

    body = GmailMailProvider()._extract_gmail_body(payload)

    assert body == "Нужна помощь по ЭДО"


def test_yandex_fetch_profile_validates_imap_login(monkeypatch) -> None:
    provider = YandexImapMailProvider()
    calls = {"opened": False, "closed": False}

    def fake_open(login, password=None, access_token=None):  # noqa: ANN001
        calls["opened"] = True
        return object()

    def fake_close(mailbox):  # noqa: ANN001
        calls["closed"] = True

    monkeypatch.setattr(provider, "_open_mailbox", fake_open)
    monkeypatch.setattr(provider, "_close_mailbox", fake_close)

    profile = asyncio.run(provider.fetch_profile(login="box@yandex.ru", password="secret123"))

    assert calls["opened"] is True
    assert calls["closed"] is True
    assert profile.email == "box@yandex.ru"


def test_yandex_fetch_profile_requires_credentials() -> None:
    provider = YandexImapMailProvider()

    try:
        asyncio.run(provider.fetch_profile(login="box@yandex.ru", password=None))
    except MailProviderError as exc:
        assert "OAuth-токен" in str(exc)
    else:
        raise AssertionError("Expected MailProviderError for missing password")


def test_yandex_fetch_profile_accepts_oauth_token(monkeypatch) -> None:
    provider = YandexImapMailProvider()
    calls = {"opened": False, "closed": False}

    async def fake_fetch_oauth_profile(access_token):  # noqa: ANN001
        assert access_token == "oauth-token-123"
        return RemoteMailboxProfile(
            provider=MailProvider.yandex,
            email="support1@1cfresh.info",
            display_name="support1@1cfresh.info",
            remote_account_id="42",
            profile_data={"auth_type": "oauth"},
        )

    def fake_open(login, password=None, access_token=None):  # noqa: ANN001
        assert login == "support1@1cfresh.info"
        assert password is None
        assert access_token == "oauth-token-123"
        calls["opened"] = True
        return object()

    def fake_close(mailbox):  # noqa: ANN001
        calls["closed"] = True

    monkeypatch.setattr(provider, "_fetch_oauth_profile", fake_fetch_oauth_profile)
    monkeypatch.setattr(provider, "_open_mailbox", fake_open)
    monkeypatch.setattr(provider, "_close_mailbox", fake_close)

    profile = asyncio.run(provider.fetch_profile(access_token="oauth-token-123"))

    assert calls["opened"] is True
    assert calls["closed"] is True
    assert profile.email == "support1@1cfresh.info"
    assert profile.profile_data["auth_type"] == "oauth"
