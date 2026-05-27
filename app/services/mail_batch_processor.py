from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy.orm import Session, joinedload

from app.models import (
    EmailMessage,
    Interaction,
    InteractionChannel,
    InteractionStage,
    Lead,
    LeadStatus,
    MailBatchRun,
    MailProcessingResult,
    MailProcessingStatus,
    MailTriageBucket,
    MailboxProfile,
    OutboundMailbox,
    OutboundMessage,
    OutboundMessageStatus,
    OurCompany,
)
from app.schemas import (
    EmailMessageRead,
    LeadRead,
    MailBatchItemRead,
    MailBatchProcessRequest,
    MailBatchProcessResponse,
    MailBatchRunRead,
    MailProcessingResultRead,
    MailboxProfileRead,
)
from app.services.lead_classifier import normalize_text
from app.services.mail_analysis_service import MailAnalysisService
from app.services.mail_providers import MailProviderError, RemoteMailMessage, get_mail_provider
from app.services.outbound_mailer import OutboundMailError, OutboundMailService


class MailBatchProcessor:
    def __init__(
        self,
        analysis_service: MailAnalysisService | None = None,
        outbound_mailer: OutboundMailService | None = None,
    ) -> None:
        self.analysis_service = analysis_service or MailAnalysisService()
        self.outbound_mailer = outbound_mailer or OutboundMailService()

    async def process_mailbox(
        self,
        db: Session,
        payload: MailBatchProcessRequest,
    ) -> MailBatchProcessResponse:
        provider = get_mail_provider(payload.provider)
        remote_profile, remote_messages = await provider.list_messages(
            access_token=payload.access_token,
            login=payload.login,
            password=payload.password,
            limit=payload.limit,
            query=payload.query,
            unread_only=payload.unread_only,
        )

        mailbox = self._upsert_mailbox(db, remote_profile)
        synced_messages = [self._upsert_message(db, mailbox.id, message) for message in remote_messages]
        db.flush()

        message_ids = [item.id for item in synced_messages]
        messages = (
            db.query(EmailMessage)
            .options(
                joinedload(EmailMessage.mailbox),
                joinedload(EmailMessage.processing_result).joinedload(MailProcessingResult.outbound_message),
                joinedload(EmailMessage.lead),
            )
            .filter(EmailMessage.id.in_(message_ids or [0]))
            .order_by(EmailMessage.received_at.desc().nullslast(), EmailMessage.updated_at.desc())
            .all()
        )

        outbound_mailbox = self._resolve_outbound_mailbox(db, payload.outbound_mailbox_id)
        batch_run = MailBatchRun(
            mailbox_id=mailbox.id,
            outbound_mailbox_id=outbound_mailbox.id if outbound_mailbox else None,
            filters={
                "query": payload.query,
                "limit": payload.limit,
                "unread_only": payload.unread_only,
                "create_leads": payload.create_leads,
                "auto_send": payload.auto_send,
                "force_reprocess": payload.force_reprocess,
            },
        )
        db.add(batch_run)
        db.flush()

        batch_items: list[MailBatchItemRead] = []
        stats = {
            "actionable_messages": 0,
            "registrations_count": 0,
            "transitions_count": 0,
            "manual_review_count": 0,
            "noise_count": 0,
            "leads_created": 0,
            "drafts_prepared": 0,
            "sent_count": 0,
            "failed_count": 0,
        }

        for message in messages:
            result, lead, lead_created = await self._process_message(
                db=db,
                message=message,
                batch_run=batch_run,
                our_company_id=payload.our_company_id,
                outbound_mailbox=outbound_mailbox,
                create_leads=payload.create_leads,
                auto_send=payload.auto_send,
                force_reprocess=payload.force_reprocess,
            )
            self._accumulate_stats(stats, result)
            if lead_created:
                stats["leads_created"] += 1
            if result.outbound_message and result.outbound_message.status in {OutboundMessageStatus.draft, OutboundMessageStatus.queued, OutboundMessageStatus.sent}:
                stats["drafts_prepared"] += 1
            if result.outbound_message and result.outbound_message.status == OutboundMessageStatus.sent:
                stats["sent_count"] += 1
            if result.processing_status == MailProcessingStatus.failed:
                stats["failed_count"] += 1

            batch_items.append(
                MailBatchItemRead(
                    message=EmailMessageRead.model_validate(message),
                    processing_result=MailProcessingResultRead.model_validate(result),
                    lead=LeadRead.model_validate(lead) if lead else None,
                )
            )

        batch_run.total_messages = len(messages)
        batch_run.actionable_messages = stats["actionable_messages"]
        batch_run.registrations_count = stats["registrations_count"]
        batch_run.transitions_count = stats["transitions_count"]
        batch_run.manual_review_count = stats["manual_review_count"]
        batch_run.noise_count = stats["noise_count"]
        batch_run.leads_created = stats["leads_created"]
        batch_run.drafts_prepared = stats["drafts_prepared"]
        batch_run.sent_count = stats["sent_count"]
        batch_run.failed_count = stats["failed_count"]
        batch_run.completed_at = datetime.now(tz=UTC)
        db.add(batch_run)
        db.commit()
        db.refresh(batch_run)

        return MailBatchProcessResponse(
            mailbox=MailboxProfileRead.model_validate(mailbox),
            batch_run=MailBatchRunRead.model_validate(batch_run),
            items=batch_items,
        )

    async def send_outbound_message(
        self,
        db: Session,
        outbound_message_id: int,
        outbound_mailbox_id: int | None = None,
    ) -> tuple[OutboundMessage, MailProcessingResult]:
        outbound_message = (
            db.query(OutboundMessage)
            .options(joinedload(OutboundMessage.processing_result))
            .filter(OutboundMessage.id == outbound_message_id)
            .first()
        )
        if not outbound_message:
            raise ValueError("Исходящее сообщение не найдено.")

        outbound_mailbox = self._resolve_outbound_mailbox(db, outbound_mailbox_id or outbound_message.outbound_mailbox_id)
        if not outbound_mailbox:
            raise ValueError("Не настроен отдельный ящик отправки.")

        try:
            await self._send_outbound(db, outbound_message, outbound_mailbox)
        except OutboundMailError as exc:
            outbound_message.status = OutboundMessageStatus.failed
            outbound_message.error_text = str(exc)
            outbound_message.processing_result.processing_status = MailProcessingStatus.failed
            outbound_message.processing_result.error_text = str(exc)
            db.add(outbound_message)
            db.add(outbound_message.processing_result)
            db.commit()
            raise
        db.commit()
        db.refresh(outbound_message)
        db.refresh(outbound_message.processing_result)
        return outbound_message, outbound_message.processing_result

    async def _process_message(
        self,
        db: Session,
        message: EmailMessage,
        batch_run: MailBatchRun,
        our_company_id: int | None,
        outbound_mailbox: OutboundMailbox | None,
        create_leads: bool,
        auto_send: bool,
        force_reprocess: bool,
    ) -> tuple[MailProcessingResult, Lead | None, bool]:
        if message.processing_result and not force_reprocess:
            return message.processing_result, message.lead, False

        analysis = await self.analysis_service.analyze_message(
            db=db,
            message=message,
            our_company_id=our_company_id,
            persist=False,
        )
        triage_bucket, triage_reason = self._triage_message(analysis, message)
        result = message.processing_result or MailProcessingResult(email_message=message)
        result.batch_run = batch_run
        result.triage_bucket = triage_bucket
        result.triage_reason = triage_reason
        result.analysis_summary = analysis.summary
        result.lead_score = analysis.lead_score
        result.suggested_subject = self._suggested_subject(analysis, message, triage_bucket)
        result.suggested_body = analysis.suggested_reply or None
        result.last_processed_at = datetime.now(tz=UTC)
        result.error_text = None
        db.add(result)

        lead = message.lead
        lead_created = False
        if triage_bucket != MailTriageBucket.noise and create_leads:
            lead = self._resolve_existing_lead(db, analysis.lead_draft.email, analysis.lead_draft.phone) or lead
            if lead and not message.lead_id:
                message.lead_id = lead.id
            if not message.lead_id:
                lead = self.analysis_service.create_lead_from_message(db=db, message=message, commit=False)
                lead_created = True
            elif lead:
                self._merge_lead_data(lead, analysis.lead_draft)
                db.add(lead)
            result.lead_id = message.lead_id
        elif message.lead_id:
            result.lead_id = message.lead_id

        if triage_bucket == MailTriageBucket.noise:
            result.processing_status = MailProcessingStatus.skipped_noise
            if result.outbound_message:
                result.outbound_message.status = OutboundMessageStatus.skipped
            db.add(result)
            db.add(message)
            db.flush()
            return result, lead, lead_created

        result.processing_status = MailProcessingStatus.processed
        if analysis.suggested_reply and (analysis.lead_draft.email or message.sender_email):
            outbound = result.outbound_message or OutboundMessage(processing_result=result)
            outbound.outbound_mailbox_id = outbound_mailbox.id if outbound_mailbox else None
            outbound.lead_id = message.lead_id
            outbound.to_email = analysis.lead_draft.email or message.sender_email or ""
            outbound.subject = result.suggested_subject
            outbound.body = analysis.suggested_reply
            outbound.status = OutboundMessageStatus.draft
            outbound.error_text = None
            db.add(outbound)
            result.processing_status = MailProcessingStatus.draft_prepared

            if lead and lead.lead_status == LeadStatus.new:
                lead.lead_status = LeadStatus.first_message_prepared
                db.add(lead)

            if auto_send:
                if not outbound_mailbox:
                    outbound.status = OutboundMessageStatus.failed
                    outbound.error_text = "Не настроен отдельный ящик отправки."
                    result.processing_status = MailProcessingStatus.failed
                    result.error_text = outbound.error_text
                else:
                    try:
                        await self._send_outbound(db, outbound, outbound_mailbox)
                        result.processing_status = MailProcessingStatus.sent
                    except OutboundMailError as exc:
                        outbound.status = OutboundMessageStatus.failed
                        outbound.error_text = str(exc)
                        result.processing_status = MailProcessingStatus.failed
                        result.error_text = str(exc)

        db.add(result)
        db.add(message)
        db.flush()
        return result, lead, lead_created

    async def _send_outbound(
        self,
        db: Session,
        outbound: OutboundMessage,
        outbound_mailbox: OutboundMailbox,
    ) -> None:
        await self.outbound_mailer.send_message(outbound_mailbox, outbound)
        outbound.outbound_mailbox_id = outbound_mailbox.id
        outbound.status = OutboundMessageStatus.sent
        outbound.sent_at = datetime.now(tz=UTC)
        outbound.error_text = None
        db.add(outbound)

        processing_result = outbound.processing_result
        processing_result.processing_status = MailProcessingStatus.sent
        processing_result.error_text = None
        db.add(processing_result)

        lead = processing_result.lead
        if lead and lead.lead_status in {LeadStatus.new, LeadStatus.first_message_prepared, LeadStatus.replied}:
            lead.lead_status = LeadStatus.contacted
            db.add(lead)
            db.add(
                Interaction(
                    lead_id=lead.id,
                    channel=InteractionChannel.email,
                    message_out=outbound.body,
                    scenario=processing_result.triage_bucket.value,
                    stage=InteractionStage.first_touch,
                )
            )

    @staticmethod
    def _triage_message(analysis, message: EmailMessage) -> tuple[MailTriageBucket, str]:  # noqa: ANN001
        if analysis.source_pattern == "fresh_registration_notice":
            return MailTriageBucket.registration, "Автоматическое письмо о новой регистрации в 1С:Фреш."
        if analysis.source_pattern == "service_transition_request":
            return MailTriageBucket.transition, "Автоматическое письмо о переходе к другой обслуживающей организации."

        sender = (message.sender_email or "").casefold()
        text = normalize_text("\n".join(part for part in [message.subject or "", message.preview or "", message.body_text or ""] if part))
        noise_domains = ("klerk.ru", "getcourse", "unisender", "mailchimp", "sendpulse")
        noise_markers = ("отписаться", "unsubscribe", "вебинар", "скидк", "курс", "конференц", "реклама")
        one_c_markers = ("1с", "1cfresh", "фреш", "итс", "кп", "эдо", "отчетност", "подпись")
        system_notice_markers = ("технические работы", "плановые обновления", "недоступность некоторых приложений", "отказаться от рассылки")

        if sender.endswith("@1cfresh.com") and analysis.lead_draft.email == message.sender_email:
            if any(marker in text for marker in system_notice_markers):
                return MailTriageBucket.noise, "Служебное уведомление 1С:Фреш без контакта конечного клиента."

        if any(domain in sender for domain in noise_domains) or (
            any(marker in text for marker in noise_markers) and not any(marker in text for marker in one_c_markers)
        ):
            return MailTriageBucket.noise, "Письмо похоже на шум или маркетинговую рассылку, не связанную с рабочим вопросом по 1С."

        if analysis.detected_product or analysis.detected_services or analysis.lead_score >= 20:
            return MailTriageBucket.manual_review, "Письмо выглядит релевантным по 1С, но не попадает в автоматический сценарий регистрации или перехода."

        return MailTriageBucket.noise, "Не найдено достаточно сигналов для сервисной коммуникации по 1С."

    @staticmethod
    def _suggested_subject(analysis, message: EmailMessage, triage_bucket: MailTriageBucket) -> str | None:  # noqa: ANN001
        if triage_bucket == MailTriageBucket.registration:
            return "Помощь со стартом работы в 1С:Фреш"
        if triage_bucket == MailTriageBucket.transition:
            return "Резервный контакт по вопросам 1С:Фреш"
        if message.subject:
            return message.subject if message.subject.lower().startswith("re:") else f"Re: {message.subject}"
        return "Ответ по вашему вопросу по 1С"

    @staticmethod
    def _resolve_existing_lead(db: Session, email: str | None, phone: str | None) -> Lead | None:
        if email:
            lead = db.query(Lead).filter(Lead.email == email).order_by(Lead.updated_at.desc(), Lead.id.desc()).first()
            if lead:
                return lead
        if phone:
            return db.query(Lead).filter(Lead.phone == phone).order_by(Lead.updated_at.desc(), Lead.id.desc()).first()
        return None

    @staticmethod
    def _merge_lead_data(lead: Lead, draft) -> None:  # noqa: ANN001
        for field_name in [
            "company_name",
            "contact_name",
            "phone",
            "email",
            "source",
            "source_comment",
            "registration_context",
            "detected_product",
            "detected_service",
            "current_partner_name",
        ]:
            current = getattr(lead, field_name)
            incoming = getattr(draft, field_name, None)
            if not current and incoming:
                setattr(lead, field_name, incoming)

    @staticmethod
    def _resolve_outbound_mailbox(db: Session, outbound_mailbox_id: int | None) -> OutboundMailbox | None:
        if outbound_mailbox_id:
            return db.get(OutboundMailbox, outbound_mailbox_id)
        return db.query(OutboundMailbox).filter(OutboundMailbox.is_default.is_(True)).order_by(OutboundMailbox.updated_at.desc(), OutboundMailbox.id.desc()).first()

    @staticmethod
    def _upsert_mailbox(db: Session, remote_profile) -> MailboxProfile:  # noqa: ANN001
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
            return mailbox

        mailbox.display_name = remote_profile.display_name
        mailbox.remote_account_id = remote_profile.remote_account_id
        mailbox.profile_data = remote_profile.profile_data
        mailbox.last_sync_at = now
        db.add(mailbox)
        db.flush()
        return mailbox

    @staticmethod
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

    @staticmethod
    def _accumulate_stats(stats: dict[str, int], result: MailProcessingResult) -> None:
        if result.triage_bucket == MailTriageBucket.registration:
            stats["registrations_count"] += 1
            stats["actionable_messages"] += 1
        elif result.triage_bucket == MailTriageBucket.transition:
            stats["transitions_count"] += 1
            stats["actionable_messages"] += 1
        elif result.triage_bucket == MailTriageBucket.manual_review:
            stats["manual_review_count"] += 1
            stats["actionable_messages"] += 1
        else:
            stats["noise_count"] += 1
