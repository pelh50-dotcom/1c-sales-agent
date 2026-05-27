import asyncio
from datetime import UTC, datetime

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.database import Base
from app.models import (
    Interaction,
    Lead,
    LeadStatus,
    MailProvider,
    MailTriageBucket,
    OutboundMailbox,
    OutboundMessageStatus,
    OurCompany,
)
from app.schemas import MailBatchProcessRequest
from app.services.mail_batch_processor import MailBatchProcessor
from app.services.mail_providers import RemoteMailMessage, RemoteMailboxProfile


class _FakeProvider:
    def __init__(self, messages: list[RemoteMailMessage]) -> None:
        self.messages = messages

    async def list_messages(self, **kwargs):  # noqa: ANN003
        return (
            RemoteMailboxProfile(
                provider=MailProvider.yandex,
                email="support1@1cfresh.info",
                display_name="Support 1C Fresh",
                remote_account_id="mailbox-1",
                profile_data={"auth_type": "app_password"},
            ),
            self.messages,
        )


class _FakeOutboundMailer:
    def __init__(self) -> None:
        self.sent_ids: list[int] = []

    async def send_message(self, mailbox, outbound_message):  # noqa: ANN001
        self.sent_ids.append(outbound_message.id or -1)


def _build_session() -> Session:
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, class_=Session, autocommit=False, autoflush=False)
    return SessionLocal()


def _company() -> OurCompany:
    return OurCompany(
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
        service_scope=["1С:Фреш", "1С:КП"],
    )


def test_batch_processor_creates_leads_and_drafts(monkeypatch) -> None:
    db = _build_session()
    company = _company()
    db.add(company)
    db.commit()
    db.refresh(company)

    registration_message = RemoteMailMessage(
        external_id="fresh-1",
        thread_id="thread-1",
        subject="Успешная регистрация",
        sender_name="1С:Предприятие",
        sender_email="service@1cfresh.com",
        to_recipients=["support1@1cfresh.info"],
        cc_recipients=[],
        preview="Успешная регистрация в сервисе 1С:Предприятие через Интернет",
        body_text=(
            "Здравствуйте!\n"
            "Успешная регистрация в сервисе 1С:Предприятие через Интернет.\n"
            "Дата регистрации: 27 мая 2026 г.\n"
            "Имя: Соколова Алена Михайловна\n"
            "Код абонента: 1 354 771\n"
            "Адрес электронной почты: Belochka-1666@yandex.ru\n"
            "Номер телефона: +7 (985) 620-95-22\n"
            "Адрес сайта регистрации: https://1cfresh.com\n"
            "Часовой пояс: Europe/Moscow\n"
        ),
        is_read=False,
        received_at=datetime.now(tz=UTC),
        web_link=None,
        raw_payload={},
    )
    noise_message = RemoteMailMessage(
        external_id="noise-1",
        thread_id="thread-2",
        subject="Может, пора стать главным?",
        sender_name="Клерк",
        sender_email="info@klerk.ru",
        to_recipients=["support1@1cfresh.info"],
        cc_recipients=[],
        preview="Маркетинговая рассылка",
        body_text="Стоимость курса снижена. Отписаться от рассылки.",
        is_read=False,
        received_at=datetime.now(tz=UTC),
        web_link=None,
        raw_payload={},
    )

    monkeypatch.setattr(
        "app.services.mail_batch_processor.get_mail_provider",
        lambda provider: _FakeProvider([registration_message, noise_message]),
    )

    response = asyncio.run(
        MailBatchProcessor().process_mailbox(
            db=db,
            payload=MailBatchProcessRequest(
                provider=MailProvider.yandex,
                login="support1@1cfresh.info",
                password="secret123",
                limit=10,
                our_company_id=company.id,
                create_leads=True,
                auto_send=False,
            ),
        )
    )

    assert response.batch_run.total_messages == 2
    assert response.batch_run.registrations_count == 1
    assert response.batch_run.noise_count == 1
    assert response.batch_run.leads_created == 1
    assert response.batch_run.drafts_prepared == 1

    lead = db.query(Lead).filter(Lead.email == "Belochka-1666@yandex.ru").first()
    assert lead is not None
    assert lead.lead_status == LeadStatus.first_message_prepared

    registration_item = next(item for item in response.items if item.processing_result.triage_bucket == MailTriageBucket.registration)
    assert registration_item.processing_result.outbound_message is not None
    assert registration_item.processing_result.outbound_message.status == OutboundMessageStatus.draft
    noise_item = next(item for item in response.items if item.processing_result.triage_bucket == MailTriageBucket.noise)
    assert noise_item.processing_result.outbound_message is None


def test_batch_processor_auto_sends_from_separate_mailbox(monkeypatch) -> None:
    db = _build_session()
    company = _company()
    outbound_mailbox = OutboundMailbox(
        mailbox_name="Sales Sender",
        sender_email="sales@example.ru",
        sender_name="Отдел сопровождения",
        smtp_host="smtp.example.ru",
        smtp_port=465,
        smtp_username="sales@example.ru",
        smtp_password="secret",
        use_ssl=True,
        use_starttls=False,
        is_default=True,
    )
    db.add(company)
    db.add(outbound_mailbox)
    db.commit()
    db.refresh(company)
    db.refresh(outbound_mailbox)

    transition_message = RemoteMailMessage(
        external_id="transition-1",
        thread_id="thread-3",
        subject="Запрос на прекращение обслуживания абонента",
        sender_name="1С:Предприятие",
        sender_email="service@1cfresh.com",
        to_recipients=["support1@1cfresh.info"],
        cc_recipients=[],
        preview="Запрос на прекращение обслуживания",
        body_text=(
            'Здравствуйте, Апи для закрывающих!\n'
            'Вам пришел запрос (номер 000027411) на прекращение обслуживания от абонента "kartashov42@yandex.ru".\n'
            'Абонент выбрал другую обслуживающую организацию - "Обслуживающая компания: "Ассистент"".\n'
            'Причина прекращения обслуживания - "Выбрали обслуживающую организацию из своего региона".\n'
        ),
        is_read=False,
        received_at=datetime.now(tz=UTC),
        web_link=None,
        raw_payload={},
    )

    monkeypatch.setattr(
        "app.services.mail_batch_processor.get_mail_provider",
        lambda provider: _FakeProvider([transition_message]),
    )

    outbound_mailer = _FakeOutboundMailer()
    response = asyncio.run(
        MailBatchProcessor(outbound_mailer=outbound_mailer).process_mailbox(
            db=db,
            payload=MailBatchProcessRequest(
                provider=MailProvider.yandex,
                login="support1@1cfresh.info",
                password="secret123",
                limit=10,
                our_company_id=company.id,
                outbound_mailbox_id=outbound_mailbox.id,
                create_leads=True,
                auto_send=True,
            ),
        )
    )

    assert response.batch_run.transitions_count == 1
    assert response.batch_run.sent_count == 1

    outbound_message = response.items[0].processing_result.outbound_message
    assert outbound_message is not None
    assert outbound_message.status == OutboundMessageStatus.sent
    lead = db.query(Lead).filter(Lead.email == "kartashov42@yandex.ru").first()
    assert lead is not None
    assert lead.lead_status == LeadStatus.contacted
    assert db.query(Interaction).count() == 1


def test_batch_processor_skips_technical_1cfresh_notices(monkeypatch) -> None:
    db = _build_session()
    company = _company()
    db.add(company)
    db.commit()
    db.refresh(company)

    system_notice = RemoteMailMessage(
        external_id="system-1",
        thread_id="thread-4",
        subject="1С:Фреш. Плановые обновления и технические работы",
        sender_name="1С:Предприятие",
        sender_email="service@1cfresh.com",
        to_recipients=["support1@1cfresh.info"],
        cc_recipients=[],
        preview="Плановые обновления и технические работы",
        body_text=(
            "Здравствуйте, Апи для закрывающих!\n"
            "Плановые обновления и технические работы.\n"
            "Недоступность некоторых приложений.\n"
            "Отказаться от рассылки."
        ),
        is_read=False,
        received_at=datetime.now(tz=UTC),
        web_link=None,
        raw_payload={},
    )

    monkeypatch.setattr(
        "app.services.mail_batch_processor.get_mail_provider",
        lambda provider: _FakeProvider([system_notice]),
    )

    response = asyncio.run(
        MailBatchProcessor().process_mailbox(
            db=db,
            payload=MailBatchProcessRequest(
                provider=MailProvider.yandex,
                login="support1@1cfresh.info",
                password="secret123",
                limit=10,
                our_company_id=company.id,
                create_leads=True,
                auto_send=False,
            ),
        )
    )

    assert response.batch_run.noise_count == 1
    assert response.batch_run.leads_created == 0
    assert response.items[0].processing_result.triage_bucket == MailTriageBucket.noise
    assert db.query(Lead).count() == 0
