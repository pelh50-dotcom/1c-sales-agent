from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models import (
    ConsentStatus,
    InteractionChannel,
    InteractionStage,
    LeadStatus,
    MailProcessingStatus,
    MailProvider,
    MailTriageBucket,
    OutboundMessageStatus,
)


class AppSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True, str_strip_whitespace=True)


class LeadBase(AppSchema):
    company_name: str | None = Field(default=None, max_length=255)
    inn: str | None = Field(default=None, max_length=32)
    kpp: str | None = Field(default=None, max_length=32)
    contact_name: str | None = Field(default=None, max_length=255)
    contact_position: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=64)
    email: str | None = Field(default=None, max_length=255)
    messenger: str | None = Field(default=None, max_length=128)
    city: str | None = Field(default=None, max_length=128)
    source: str | None = Field(default=None, max_length=128)
    source_comment: str | None = None
    registration_context: str | None = None
    detected_product: str | None = Field(default=None, max_length=128)
    detected_service: str | None = Field(default=None, max_length=128)
    current_partner_name: str | None = Field(default=None, max_length=255)
    consent_status: ConsentStatus = ConsentStatus.unknown
    lead_status: LeadStatus = LeadStatus.new


class LeadCreate(LeadBase):
    pass


class LeadRead(LeadBase):
    id: int
    created_at: datetime
    updated_at: datetime


class OneCProfileBase(AppSchema):
    products: list[str] = Field(default_factory=list)
    services: list[str] = Field(default_factory=list)
    works_in_fresh: bool | None = None
    works_locally: bool | None = None
    has_its_or_kp: bool | None = None
    has_edo: bool | None = None
    has_reporting: bool | None = None
    has_signature: bool | None = None
    users_count: int | None = Field(default=None, ge=0)
    pain_points: list[str] | None = None


class OneCProfileCreate(OneCProfileBase):
    lead_id: int | None = None


class OneCProfileRead(OneCProfileBase):
    id: int
    lead_id: int
    created_at: datetime
    updated_at: datetime


class InteractionCreate(AppSchema):
    lead_id: int
    channel: InteractionChannel = InteractionChannel.unknown
    message_in: str | None = None
    message_out: str | None = None
    scenario: str | None = None
    stage: InteractionStage = InteractionStage.first_touch


class InteractionRead(InteractionCreate):
    id: int
    created_at: datetime


class OurCompanyBase(AppSchema):
    company_name: str = Field(..., min_length=1, max_length=255)
    legal_name: str | None = Field(default=None, max_length=255)
    inn: str | None = Field(default=None, max_length=32)
    website: str | None = Field(default=None, max_length=255)
    manager_name: str = Field(..., min_length=1, max_length=255)
    manager_position: str = Field(..., min_length=1, max_length=255)
    manager_phone: str = Field(..., min_length=1, max_length=64)
    manager_email: str = Field(..., min_length=1, max_length=255)
    manager_messenger: str | None = Field(default=None, max_length=128)
    short_description: str = Field(..., min_length=1)
    service_scope: list[str] = Field(default_factory=list)


class OurCompanyCreate(OurCompanyBase):
    pass


class OurCompanyRead(OurCompanyBase):
    id: int
    created_at: datetime
    updated_at: datetime


class GeneratedMessageResponse(AppSchema):
    subject: str | None
    body: str
    call_to_action: str
    next_step: str
    missing_data: list[str]
    risk_flags: list[str]
    compliance_flags: list[str]
    lead_score: int = Field(..., ge=0, le=100)
    scenario: str

    @field_validator("risk_flags", "compliance_flags", "missing_data")
    @classmethod
    def deduplicate_flags(cls, value: list[str]) -> list[str]:
        return list(dict.fromkeys(value))


class GeneratedMessageCreate(GeneratedMessageResponse):
    lead_id: int
    message_type: str


class GeneratedMessageRead(GeneratedMessageCreate):
    id: int
    created_at: datetime


class GenerateFirstTouchRequest(AppSchema):
    lead: LeadCreate
    our_company: OurCompanyCreate
    channel: InteractionChannel | Literal["messenger"] = InteractionChannel.messenger
    message_type: str = "first_touch"
    tone: str = "calm_business"
    goal: str = "помочь новому пользователю 1С и аккуратно закрепить прямую коммуникацию"


class GenerateReplyRequest(AppSchema):
    lead: LeadCreate
    our_company: OurCompanyCreate
    client_message: str = Field(..., min_length=1)
    channel: InteractionChannel | Literal["messenger"] = InteractionChannel.messenger
    message_type: str = "reply"
    tone: str = "calm_business"
    goal: str = "помочь клиенту с вопросом по 1С и определить следующий шаг"
    approved_source_text: str | None = None


class RiskAnalyzeRequest(AppSchema):
    body: str = Field(..., min_length=1)
    message_type: str = "first_touch"
    require_opt_out: bool = True


class RiskAnalyzeResponse(AppSchema):
    original_body: str
    safe_body: str
    risk_flags: list[str]


class QualifyLeadRequest(AppSchema):
    lead: LeadCreate
    profile: OneCProfileBase | None = None
    latest_client_message: str | None = None


class QualifyLeadResponse(AppSchema):
    missing_data: list[str]
    known_data: dict[str, Any]
    next_question: str


class ScoreLeadRequest(AppSchema):
    lead: LeadCreate
    profile: OneCProfileBase | None = None
    latest_client_message: str | None = None
    has_next_step: bool = True


class ScoreLeadResponse(AppSchema):
    lead_score: int = Field(..., ge=0, le=100)
    reasons: list[str]


class PlanNextStepRequest(AppSchema):
    lead: LeadCreate
    profile: OneCProfileBase | None = None
    latest_client_message: str | None = None
    lead_score: int | None = Field(default=None, ge=0, le=100)


class PlanNextStepResponse(AppSchema):
    next_step: str
    stage: InteractionStage
    suggested_action: str
    followup_allowed: bool
    notes: list[str]


class CreateLeadRequest(AppSchema):
    lead: LeadCreate
    profile: OneCProfileCreate | None = None


class CreateLeadResponse(AppSchema):
    lead: LeadRead
    profile: OneCProfileRead | None = None


class CompanyProfileUpsertRequest(OurCompanyCreate):
    pass


class AuthSetupRequest(AppSchema):
    username: str = Field(..., min_length=3, max_length=128)
    password: str = Field(..., min_length=12, max_length=255)
    totp_code: str = Field(..., min_length=6, max_length=12)
    setup_token: str = Field(..., min_length=20)


class AuthSetupResponse(AppSchema):
    status: str
    redirect_to: str
    username: str


class AuthLoginRequest(AppSchema):
    username: str = Field(..., min_length=3, max_length=128)
    password: str = Field(..., min_length=1, max_length=255)
    totp_code: str = Field(..., min_length=6, max_length=12)
    next_url: str | None = "/"


class AuthLoginResponse(AppSchema):
    status: str
    redirect_to: str
    username: str | None = None


class AuthSessionRead(AppSchema):
    setup_complete: bool
    authenticated: bool
    username: str | None = None


class AuthCsrfResponse(AppSchema):
    csrf_token: str


class MailConnectRequest(AppSchema):
    provider: MailProvider
    access_token: str | None = Field(default=None, min_length=10)
    login: str | None = Field(default=None, min_length=3, max_length=255)
    password: str | None = Field(default=None, min_length=6, max_length=255)


class MailboxProfileRead(AppSchema):
    id: int | None = None
    provider: MailProvider
    email: str
    display_name: str | None = None
    remote_account_id: str | None = None
    last_sync_at: datetime | None = None
    profile_data: dict[str, Any] | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class MailSyncRequest(MailConnectRequest):
    limit: int = Field(default=20, ge=1, le=100)
    query: str | None = None
    unread_only: bool = False


class EmailMessageRead(AppSchema):
    id: int
    mailbox_id: int
    lead_id: int | None = None
    external_id: str
    thread_id: str | None = None
    subject: str | None = None
    sender_name: str | None = None
    sender_email: str | None = None
    to_recipients: list[str]
    cc_recipients: list[str]
    preview: str | None = None
    body_text: str | None = None
    is_read: bool
    received_at: datetime | None = None
    web_link: str | None = None
    analysis_payload: dict[str, Any] | None = None
    last_analyzed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class MailSyncResponse(AppSchema):
    mailbox: MailboxProfileRead
    messages: list[EmailMessageRead]


class MailMessageAnalysisRequest(AppSchema):
    our_company_id: int | None = None


class MailAnalysisLeadDraft(AppSchema):
    company_name: str | None = None
    contact_name: str | None = None
    phone: str | None = None
    email: str | None = None
    source: str | None = None
    source_comment: str | None = None
    registration_context: str | None = None
    detected_product: str | None = None
    detected_service: str | None = None
    current_partner_name: str | None = None
    consent_status: ConsentStatus = ConsentStatus.unknown
    lead_status: LeadStatus = LeadStatus.replied


class MailMessageAnalysisResponse(AppSchema):
    message: EmailMessageRead
    summary: str
    detected_product: str | None = None
    detected_services: list[str] = Field(default_factory=list)
    intent: str
    urgency: str
    lead_temperature: str
    client_question: str
    extracted_signals: list[str] = Field(default_factory=list)
    missing_data: list[str] = Field(default_factory=list)
    lead_score: int = Field(..., ge=0, le=100)
    recommended_next_step: str
    suggested_action: str
    suggested_reply: str
    source_pattern: str
    lead_draft: MailAnalysisLeadDraft


class MailActionRequest(AppSchema):
    provider: MailProvider
    access_token: str | None = Field(default=None, min_length=10)
    login: str | None = Field(default=None, min_length=3, max_length=255)
    password: str | None = Field(default=None, min_length=6, max_length=255)
    action: Literal["mark_read", "archive", "create_lead"]
    our_company_id: int | None = None


class MailActionResponse(AppSchema):
    status: str
    detail: str
    message: EmailMessageRead
    lead: LeadRead | None = None


class OutboundMailboxBase(AppSchema):
    mailbox_name: str = Field(..., min_length=1, max_length=255)
    sender_email: str = Field(..., min_length=3, max_length=255)
    sender_name: str | None = Field(default=None, max_length=255)
    smtp_host: str = Field(..., min_length=1, max_length=255)
    smtp_port: int = Field(default=465, ge=1, le=65535)
    smtp_username: str = Field(..., min_length=1, max_length=255)
    smtp_password: str = Field(..., min_length=1, max_length=255)
    use_ssl: bool = True
    use_starttls: bool = False
    is_default: bool = True


class OutboundMailboxCreate(OutboundMailboxBase):
    pass


class OutboundMailboxRead(AppSchema):
    id: int
    mailbox_name: str
    sender_email: str
    sender_name: str | None = None
    smtp_host: str
    smtp_port: int
    smtp_username: str
    use_ssl: bool
    use_starttls: bool
    is_default: bool
    created_at: datetime
    updated_at: datetime


class OutboundMessageRead(AppSchema):
    id: int
    processing_result_id: int
    outbound_mailbox_id: int | None = None
    lead_id: int | None = None
    to_email: str
    subject: str | None = None
    body: str
    status: OutboundMessageStatus
    sent_at: datetime | None = None
    error_text: str | None = None
    auto_generated: bool
    created_at: datetime
    updated_at: datetime


class MailProcessingResultRead(AppSchema):
    id: int
    email_message_id: int
    batch_run_id: int | None = None
    lead_id: int | None = None
    triage_bucket: MailTriageBucket
    triage_reason: str | None = None
    analysis_summary: str | None = None
    lead_score: int
    suggested_subject: str | None = None
    suggested_body: str | None = None
    processing_status: MailProcessingStatus
    error_text: str | None = None
    last_processed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    outbound_message: OutboundMessageRead | None = None


class MailBatchRunRead(AppSchema):
    id: int
    mailbox_id: int
    outbound_mailbox_id: int | None = None
    total_messages: int
    actionable_messages: int
    registrations_count: int
    transitions_count: int
    manual_review_count: int
    noise_count: int
    leads_created: int
    drafts_prepared: int
    sent_count: int
    failed_count: int
    filters: dict[str, Any]
    started_at: datetime
    completed_at: datetime | None = None


class MailBatchProcessRequest(MailSyncRequest):
    our_company_id: int | None = None
    outbound_mailbox_id: int | None = None
    create_leads: bool = True
    auto_send: bool = False
    force_reprocess: bool = False


class MailBatchItemRead(AppSchema):
    message: EmailMessageRead
    processing_result: MailProcessingResultRead
    lead: LeadRead | None = None


class MailBatchProcessResponse(AppSchema):
    mailbox: MailboxProfileRead
    batch_run: MailBatchRunRead
    items: list[MailBatchItemRead]


class SendOutboundMessageRequest(AppSchema):
    outbound_mailbox_id: int | None = None


class SendOutboundMessageResponse(AppSchema):
    status: str
    detail: str
    outbound_message: OutboundMessageRead
    processing_result: MailProcessingResultRead | None = None
