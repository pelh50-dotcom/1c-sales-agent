from datetime import datetime
from enum import Enum

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, JSON, String, Text, UniqueConstraint, func
from sqlalchemy import Enum as SAEnum
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class ConsentStatus(str, Enum):
    unknown = "unknown"
    legitimate_contact = "legitimate_contact"
    consent_received = "consent_received"
    refused = "refused"
    do_not_contact = "do_not_contact"


class LeadStatus(str, Enum):
    new = "new"
    first_message_prepared = "first_message_prepared"
    contacted = "contacted"
    replied = "replied"
    qualified = "qualified"
    interested = "interested"
    meeting_scheduled = "meeting_scheduled"
    offer_sent = "offer_sent"
    fixed = "fixed"
    refused = "refused"
    lost = "lost"
    no_response_stop = "no_response_stop"


class InteractionChannel(str, Enum):
    email = "email"
    telegram = "telegram"
    whatsapp = "whatsapp"
    phone = "phone"
    sms = "sms"
    website = "website"
    messenger = "messenger"
    unknown = "unknown"


class InteractionStage(str, Enum):
    first_touch = "first_touch"
    onboarding_help = "onboarding_help"
    diagnostic = "diagnostic"
    qualification = "qualification"
    service_positioning = "service_positioning"
    commercial_transition = "commercial_transition"
    meeting_offer = "meeting_offer"
    follow_up = "follow_up"
    closed = "closed"


class MailProvider(str, Enum):
    gmail = "gmail"
    microsoft = "microsoft"
    yandex = "yandex"


class AuthAuditEvent(str, Enum):
    setup_completed = "setup_completed"
    login_success = "login_success"
    login_failed = "login_failed"
    logout = "logout"


class MailTriageBucket(str, Enum):
    registration = "registration"
    transition = "transition"
    manual_review = "manual_review"
    noise = "noise"


class MailProcessingStatus(str, Enum):
    processed = "processed"
    skipped_noise = "skipped_noise"
    draft_prepared = "draft_prepared"
    sent = "sent"
    failed = "failed"


class OutboundMessageStatus(str, Enum):
    draft = "draft"
    queued = "queued"
    sent = "sent"
    failed = "failed"
    skipped = "skipped"


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class AuthUser(Base, TimestampMixin):
    __tablename__ = "auth_users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    username: Mapped[str] = mapped_column(String(128), nullable=False, unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(512), nullable=False)
    totp_secret: Mapped[str] = mapped_column(String(128), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    failed_login_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_failed_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)

    audit_logs: Mapped[list["AuthAuditLog"]] = relationship(back_populates="user")


class AuthAuditLog(Base):
    __tablename__ = "auth_audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("auth_users.id", ondelete="SET NULL"), index=True)
    event: Mapped[AuthAuditEvent] = mapped_column(
        SAEnum(AuthAuditEvent, native_enum=False),
        nullable=False,
        index=True,
    )
    username: Mapped[str | None] = mapped_column(String(128), index=True)
    ip_address: Mapped[str | None] = mapped_column(String(128), index=True)
    user_agent: Mapped[str | None] = mapped_column(String(512))
    ok: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    detail: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
        index=True,
    )

    user: Mapped[AuthUser | None] = relationship(back_populates="audit_logs")


class Lead(Base, TimestampMixin):
    __tablename__ = "leads"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    company_name: Mapped[str | None] = mapped_column(String(255), index=True)
    inn: Mapped[str | None] = mapped_column(String(32), index=True)
    kpp: Mapped[str | None] = mapped_column(String(32), index=True)
    contact_name: Mapped[str | None] = mapped_column(String(255))
    contact_position: Mapped[str | None] = mapped_column(String(255))
    phone: Mapped[str | None] = mapped_column(String(64), index=True)
    email: Mapped[str | None] = mapped_column(String(255), index=True)
    messenger: Mapped[str | None] = mapped_column(String(128))
    city: Mapped[str | None] = mapped_column(String(128))
    source: Mapped[str | None] = mapped_column(String(128))
    source_comment: Mapped[str | None] = mapped_column(Text)
    registration_context: Mapped[str | None] = mapped_column(Text)
    detected_product: Mapped[str | None] = mapped_column(String(128))
    detected_service: Mapped[str | None] = mapped_column(String(128))
    current_partner_name: Mapped[str | None] = mapped_column(String(255))
    consent_status: Mapped[ConsentStatus] = mapped_column(
        SAEnum(ConsentStatus, native_enum=False),
        default=ConsentStatus.unknown,
        nullable=False,
        index=True,
    )
    lead_status: Mapped[LeadStatus] = mapped_column(
        SAEnum(LeadStatus, native_enum=False),
        default=LeadStatus.new,
        nullable=False,
        index=True,
    )

    one_c_profile: Mapped["OneCProfile | None"] = relationship(
        back_populates="lead",
        cascade="all, delete-orphan",
        uselist=False,
    )
    interactions: Mapped[list["Interaction"]] = relationship(
        back_populates="lead",
        cascade="all, delete-orphan",
    )
    generated_messages: Mapped[list["GeneratedMessage"]] = relationship(
        back_populates="lead",
        cascade="all, delete-orphan",
    )
    outbound_messages: Mapped[list["OutboundMessage"]] = relationship(
        back_populates="lead",
        cascade="all, delete-orphan",
    )


class OneCProfile(Base, TimestampMixin):
    __tablename__ = "one_c_profiles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id", ondelete="CASCADE"), unique=True)
    products: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    services: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    works_in_fresh: Mapped[bool | None] = mapped_column(Boolean)
    works_locally: Mapped[bool | None] = mapped_column(Boolean)
    has_its_or_kp: Mapped[bool | None] = mapped_column(Boolean)
    has_edo: Mapped[bool | None] = mapped_column(Boolean)
    has_reporting: Mapped[bool | None] = mapped_column(Boolean)
    has_signature: Mapped[bool | None] = mapped_column(Boolean)
    users_count: Mapped[int | None] = mapped_column(Integer)
    pain_points: Mapped[list[str] | None] = mapped_column(JSON)

    lead: Mapped[Lead] = relationship(back_populates="one_c_profile")


class Interaction(Base):
    __tablename__ = "interactions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id", ondelete="CASCADE"), index=True)
    channel: Mapped[InteractionChannel] = mapped_column(
        SAEnum(InteractionChannel, native_enum=False),
        default=InteractionChannel.unknown,
        nullable=False,
        index=True,
    )
    message_in: Mapped[str | None] = mapped_column(Text)
    message_out: Mapped[str | None] = mapped_column(Text)
    scenario: Mapped[str | None] = mapped_column(String(128), index=True)
    stage: Mapped[InteractionStage] = mapped_column(
        SAEnum(InteractionStage, native_enum=False),
        default=InteractionStage.first_touch,
        nullable=False,
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    lead: Mapped[Lead] = relationship(back_populates="interactions")


class GeneratedMessage(Base):
    __tablename__ = "generated_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id", ondelete="CASCADE"), index=True)
    message_type: Mapped[str] = mapped_column(String(64), index=True)
    subject: Mapped[str | None] = mapped_column(String(255))
    body: Mapped[str] = mapped_column(Text, nullable=False)
    call_to_action: Mapped[str] = mapped_column(Text, nullable=False)
    next_step: Mapped[str] = mapped_column(Text, nullable=False)
    missing_data: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    risk_flags: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    compliance_flags: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    lead_score: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    lead: Mapped[Lead] = relationship(back_populates="generated_messages")


class OurCompany(Base, TimestampMixin):
    __tablename__ = "our_companies"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    company_name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    legal_name: Mapped[str | None] = mapped_column(String(255))
    inn: Mapped[str | None] = mapped_column(String(32), index=True)
    website: Mapped[str | None] = mapped_column(String(255))
    manager_name: Mapped[str] = mapped_column(String(255), nullable=False)
    manager_position: Mapped[str] = mapped_column(String(255), nullable=False)
    manager_phone: Mapped[str] = mapped_column(String(64), nullable=False)
    manager_email: Mapped[str] = mapped_column(String(255), nullable=False)
    manager_messenger: Mapped[str | None] = mapped_column(String(128))
    short_description: Mapped[str] = mapped_column(Text, nullable=False)
    service_scope: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)


class MailboxProfile(Base, TimestampMixin):
    __tablename__ = "mailbox_profiles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    provider: Mapped[MailProvider] = mapped_column(
        SAEnum(MailProvider, native_enum=False),
        nullable=False,
        index=True,
    )
    email: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    display_name: Mapped[str | None] = mapped_column(String(255))
    remote_account_id: Mapped[str | None] = mapped_column(String(255), index=True)
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    profile_data: Mapped[dict | None] = mapped_column(JSON)

    messages: Mapped[list["EmailMessage"]] = relationship(
        back_populates="mailbox",
        cascade="all, delete-orphan",
    )
    batch_runs: Mapped[list["MailBatchRun"]] = relationship(
        back_populates="mailbox",
        cascade="all, delete-orphan",
    )


class EmailMessage(Base, TimestampMixin):
    __tablename__ = "email_messages"
    __table_args__ = (UniqueConstraint("mailbox_id", "external_id", name="uq_mailbox_external_message"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    mailbox_id: Mapped[int] = mapped_column(ForeignKey("mailbox_profiles.id", ondelete="CASCADE"), index=True)
    lead_id: Mapped[int | None] = mapped_column(ForeignKey("leads.id", ondelete="SET NULL"), index=True)
    external_id: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    thread_id: Mapped[str | None] = mapped_column(String(255), index=True)
    subject: Mapped[str | None] = mapped_column(String(512))
    sender_name: Mapped[str | None] = mapped_column(String(255))
    sender_email: Mapped[str | None] = mapped_column(String(255), index=True)
    to_recipients: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    cc_recipients: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    preview: Mapped[str | None] = mapped_column(Text)
    body_text: Mapped[str | None] = mapped_column(Text)
    is_read: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    web_link: Mapped[str | None] = mapped_column(String(1024))
    raw_payload: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    analysis_payload: Mapped[dict | None] = mapped_column(JSON)
    last_analyzed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    mailbox: Mapped[MailboxProfile] = relationship(back_populates="messages")
    lead: Mapped[Lead | None] = relationship()
    processing_result: Mapped["MailProcessingResult | None"] = relationship(
        back_populates="email_message",
        cascade="all, delete-orphan",
        uselist=False,
    )


class OutboundMailbox(Base, TimestampMixin):
    __tablename__ = "outbound_mailboxes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    mailbox_name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    sender_email: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    sender_name: Mapped[str | None] = mapped_column(String(255))
    smtp_host: Mapped[str] = mapped_column(String(255), nullable=False)
    smtp_port: Mapped[int] = mapped_column(Integer, nullable=False, default=465)
    smtp_username: Mapped[str] = mapped_column(String(255), nullable=False)
    smtp_password: Mapped[str] = mapped_column(String(255), nullable=False)
    use_ssl: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    use_starttls: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)

    messages: Mapped[list["OutboundMessage"]] = relationship(
        back_populates="outbound_mailbox",
        cascade="all, delete-orphan",
    )
    batch_runs: Mapped[list["MailBatchRun"]] = relationship(back_populates="outbound_mailbox")


class MailBatchRun(Base):
    __tablename__ = "mail_batch_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    mailbox_id: Mapped[int] = mapped_column(ForeignKey("mailbox_profiles.id", ondelete="CASCADE"), index=True)
    outbound_mailbox_id: Mapped[int | None] = mapped_column(ForeignKey("outbound_mailboxes.id", ondelete="SET NULL"), index=True)
    total_messages: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    actionable_messages: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    registrations_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    transitions_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    manual_review_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    noise_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    leads_created: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    drafts_prepared: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sent_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    filters: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    mailbox: Mapped[MailboxProfile] = relationship(back_populates="batch_runs")
    outbound_mailbox: Mapped[OutboundMailbox | None] = relationship(back_populates="batch_runs")
    processing_results: Mapped[list["MailProcessingResult"]] = relationship(back_populates="batch_run")


class MailProcessingResult(Base, TimestampMixin):
    __tablename__ = "mail_processing_results"
    __table_args__ = (UniqueConstraint("email_message_id", name="uq_processing_email_message"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    email_message_id: Mapped[int] = mapped_column(ForeignKey("email_messages.id", ondelete="CASCADE"), nullable=False, index=True)
    batch_run_id: Mapped[int | None] = mapped_column(ForeignKey("mail_batch_runs.id", ondelete="SET NULL"), index=True)
    lead_id: Mapped[int | None] = mapped_column(ForeignKey("leads.id", ondelete="SET NULL"), index=True)
    triage_bucket: Mapped[MailTriageBucket] = mapped_column(
        SAEnum(MailTriageBucket, native_enum=False),
        nullable=False,
        default=MailTriageBucket.manual_review,
        index=True,
    )
    triage_reason: Mapped[str | None] = mapped_column(Text)
    analysis_summary: Mapped[str | None] = mapped_column(Text)
    lead_score: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    suggested_subject: Mapped[str | None] = mapped_column(String(255))
    suggested_body: Mapped[str | None] = mapped_column(Text)
    processing_status: Mapped[MailProcessingStatus] = mapped_column(
        SAEnum(MailProcessingStatus, native_enum=False),
        nullable=False,
        default=MailProcessingStatus.processed,
        index=True,
    )
    error_text: Mapped[str | None] = mapped_column(Text)
    last_processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)

    email_message: Mapped[EmailMessage] = relationship(back_populates="processing_result")
    batch_run: Mapped[MailBatchRun | None] = relationship(back_populates="processing_results")
    lead: Mapped[Lead | None] = relationship()
    outbound_message: Mapped["OutboundMessage | None"] = relationship(
        back_populates="processing_result",
        cascade="all, delete-orphan",
        uselist=False,
    )


class OutboundMessage(Base, TimestampMixin):
    __tablename__ = "outbound_messages"
    __table_args__ = (UniqueConstraint("processing_result_id", name="uq_outbound_processing_result"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    processing_result_id: Mapped[int] = mapped_column(ForeignKey("mail_processing_results.id", ondelete="CASCADE"), nullable=False, index=True)
    outbound_mailbox_id: Mapped[int | None] = mapped_column(ForeignKey("outbound_mailboxes.id", ondelete="SET NULL"), index=True)
    lead_id: Mapped[int | None] = mapped_column(ForeignKey("leads.id", ondelete="SET NULL"), index=True)
    to_email: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    subject: Mapped[str | None] = mapped_column(String(255))
    body: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[OutboundMessageStatus] = mapped_column(
        SAEnum(OutboundMessageStatus, native_enum=False),
        nullable=False,
        default=OutboundMessageStatus.draft,
        index=True,
    )
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    error_text: Mapped[str | None] = mapped_column(Text)
    auto_generated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    processing_result: Mapped[MailProcessingResult] = relationship(back_populates="outbound_message")
    outbound_mailbox: Mapped[OutboundMailbox | None] = relationship(back_populates="messages")
    lead: Mapped[Lead | None] = relationship(back_populates="outbound_messages")
