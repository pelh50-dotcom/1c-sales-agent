import re
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from app.models import ConsentStatus, EmailMessage, InteractionStage, Lead, LeadStatus, OurCompany
from app.schemas import (
    EmailMessageRead,
    GenerateFirstTouchRequest,
    GenerateReplyRequest,
    LeadCreate,
    MailAnalysisLeadDraft,
    MailMessageAnalysisResponse,
    OurCompanyCreate,
    PlanNextStepResponse,
)
from app.services.lead_classifier import LeadClassifier, normalize_text
from app.services.lead_score import LeadScoreService
from app.services.message_generator import MessageGenerator
from app.services.next_step_planner import NextStepPlanner


class MailAnalysisService:
    def __init__(
        self,
        classifier: LeadClassifier | None = None,
        scorer: LeadScoreService | None = None,
        planner: NextStepPlanner | None = None,
        generator: MessageGenerator | None = None,
    ) -> None:
        self.classifier = classifier or LeadClassifier()
        self.scorer = scorer or LeadScoreService(self.classifier)
        self.planner = planner or NextStepPlanner(self.classifier, self.scorer)
        self.generator = generator or MessageGenerator()

    async def analyze_message(
        self,
        db: Session,
        message: EmailMessage,
        our_company_id: int | None = None,
        persist: bool = True,
    ) -> MailMessageAnalysisResponse:
        source_pattern = self._detect_source_pattern(message)
        lead = self._lead_from_message(message, source_pattern)
        latest_text = self._message_text(message)
        planner_text = self._planner_text(message, source_pattern)
        detected_product = self.classifier.detect_product(lead, latest_text)
        detected_services = self.classifier.detect_services(lead, latest_text)
        summary = self._build_summary(message, detected_product, detected_services, source_pattern)
        intent = self._detect_intent(latest_text, source_pattern)
        urgency = self._detect_urgency(latest_text)
        lead_temperature = self._detect_lead_temperature(source_pattern, latest_text)
        missing_data = self.classifier.qualify(lead, latest_client_message=latest_text).missing_data
        score_result = self.scorer.score(
            lead=lead,
            latest_client_message=planner_text,
            has_next_step=True,
        )
        next_step = self._plan_next_step(
            lead=lead,
            latest_text=planner_text,
            source_pattern=source_pattern,
            lead_score=score_result.lead_score,
        )

        company = self._resolve_company(db, our_company_id)
        suggested_reply = ""
        if company:
            suggested_reply = await self._build_suggested_reply(
                lead=lead,
                our_company=company,
                latest_text=latest_text,
                source_pattern=source_pattern,
            )

        lead_draft = MailAnalysisLeadDraft(
            company_name=lead.company_name,
            contact_name=lead.contact_name,
            phone=lead.phone,
            email=lead.email,
            source=lead.source,
            source_comment=lead.source_comment,
            registration_context=lead.registration_context,
            detected_product=None if detected_product == "неизвестно" else detected_product,
            detected_service=None if detected_services == ["неизвестно"] else detected_services[0],
            current_partner_name=lead.current_partner_name,
            consent_status=lead.consent_status,
            lead_status=lead.lead_status,
        )
        extracted_signals = self._extract_signals(latest_text, message)

        response = MailMessageAnalysisResponse(
            message=self._message_read_without_analysis(message),
            summary=summary,
            detected_product=lead_draft.detected_product,
            detected_services=[] if detected_services == ["неизвестно"] else detected_services,
            intent=intent,
            urgency=urgency,
            lead_temperature=lead_temperature,
            client_question=self._extract_client_question(message),
            extracted_signals=extracted_signals,
            missing_data=missing_data,
            lead_score=score_result.lead_score,
            recommended_next_step=next_step.next_step,
            suggested_action=next_step.suggested_action,
            suggested_reply=suggested_reply,
            source_pattern=source_pattern,
            lead_draft=lead_draft,
        )
        message.analysis_payload = response.model_dump(mode="json")
        message.last_analyzed_at = datetime.now(tz=UTC)
        db.add(message)
        if persist:
            db.commit()
            db.refresh(message)
        else:
            db.flush()
        return response.model_copy(update={"message": self._message_read_without_analysis(message)})

    def create_lead_from_message(
        self,
        db: Session,
        message: EmailMessage,
        commit: bool = True,
    ) -> Lead:
        analysis = message.analysis_payload or {}
        lead_data = analysis.get("lead_draft") or {}
        lead = Lead(
            company_name=lead_data.get("company_name"),
            contact_name=lead_data.get("contact_name"),
            phone=lead_data.get("phone"),
            email=lead_data.get("email"),
            source=lead_data.get("source"),
            source_comment=lead_data.get("source_comment"),
            registration_context=lead_data.get("registration_context"),
            detected_product=lead_data.get("detected_product"),
            detected_service=lead_data.get("detected_service"),
            current_partner_name=lead_data.get("current_partner_name"),
            consent_status=ConsentStatus(lead_data.get("consent_status", ConsentStatus.unknown.value)),
            lead_status=LeadStatus(lead_data.get("lead_status", LeadStatus.replied.value)),
        )
        db.add(lead)
        db.flush()
        message.lead_id = lead.id
        db.add(message)
        if commit:
            db.commit()
            db.refresh(lead)
            db.refresh(message)
        else:
            db.flush()
        return lead

    @staticmethod
    def _lead_from_message(message: EmailMessage, source_pattern: str) -> LeadCreate:
        structured_text = message.body_text or MailAnalysisService._message_text(message)
        registration = MailAnalysisService._parse_fresh_registration(structured_text)
        transition = MailAnalysisService._parse_service_transition(structured_text)

        company_name = MailAnalysisService._guess_company_name(message)
        contact_name = message.sender_name
        email = message.sender_email
        phone = None
        source_comment = f"Входящее письмо {message.mailbox.provider.value}"
        registration_context = "входящее письмо из почтового API"
        detected_product = None
        current_partner_name = None
        lead_status: LeadStatus = LeadStatus.replied

        if source_pattern == "fresh_registration_notice":
            company_name = None
            contact_name = registration.get("contact_name") or contact_name
            email = registration.get("email") or email
            phone = registration.get("phone")
            source_comment = f"Регистрация в 1С:Фреш. Код абонента: {registration.get('subscriber_code') or 'не указан'}"
            registration_context = "автоматическое уведомление о регистрации нового пользователя 1С:Фреш"
            detected_product = "1С:Фреш"
            lead_status = LeadStatus.new
        elif source_pattern == "service_transition_request":
            company_name = None
            contact_name = None
            email = transition.get("email") or email
            current_partner_name = transition.get("new_partner_name")
            source_comment = (
                "Автоматическое письмо о прекращении обслуживания"
                + (f". Запрос: {transition.get('request_number')}" if transition.get("request_number") else "")
                + (f". Причина: {transition.get('reason')}" if transition.get("reason") else "")
            )
            registration_context = "уведомление о прекращении обслуживания и выборе другой обслуживающей организации"
            detected_product = "1С:Фреш"
            lead_status = LeadStatus.new

        return LeadCreate(
            company_name=company_name,
            contact_name=contact_name,
            phone=phone,
            email=email,
            source=f"mail_api_{message.mailbox.provider.value}",
            source_comment=source_comment,
            registration_context=registration_context,
            detected_product=detected_product,
            detected_service=None,
            current_partner_name=current_partner_name,
            lead_status=lead_status,
        )

    @staticmethod
    def _guess_company_name(message: EmailMessage) -> str | None:
        domain = (message.sender_email or "").split("@")
        if len(domain) != 2:
            return None
        host = domain[1].split(".")[0].replace("-", " ").replace("_", " ").strip()
        return host.capitalize() if host else None

    @staticmethod
    def _message_text(message: EmailMessage) -> str:
        return "\n".join(part for part in [message.subject, message.preview, message.body_text] if part)

    @staticmethod
    def _build_summary(
        message: EmailMessage,
        detected_product: str,
        detected_services: list[str],
        source_pattern: str,
    ) -> str:
        sender = message.sender_name or message.sender_email or "неизвестный отправитель"
        product_text = "продукт пока не определен" if detected_product == "неизвестно" else f"вероятный продукт: {detected_product}"
        services_text = ""
        if detected_services and detected_services != ["неизвестно"]:
            services_text = f"; возможные сервисы: {', '.join(detected_services)}"
        if source_pattern == "fresh_registration_notice":
            return f"Автоматическое письмо о регистрации нового пользователя 1С:Фреш. Контакт: {sender}; {product_text}{services_text}."
        if source_pattern == "service_transition_request":
            return f"Автоматическое письмо о прекращении обслуживания и переходе к другой обслуживающей организации. Контакт: {sender}; {product_text}{services_text}."
        return f"Письмо от {sender}: {product_text}{services_text}."

    @staticmethod
    def _detect_intent(text: str, source_pattern: str) -> str:
        if source_pattern == "fresh_registration_notice":
            return "новая регистрация в 1С:Фреш"
        if source_pattern == "service_transition_request":
            return "холодный лид после запроса на смену обслуживающей организации"
        normalized = normalize_text(text)
        if any(marker in normalized for marker in ["не нужно", "не пишите", "отпиш"]):
            return "отказ от коммуникации"
        if any(marker in normalized for marker in ["цена", "стоимость", "коммерческое", "тариф"]):
            return "запрос стоимости"
        if any(marker in normalized for marker in ["не могу войти", "ошибка", "не работает", "срочно", "доступ"]):
            return "нужна оперативная помощь"
        if any(marker in normalized for marker in ["партнер", "партнёр", "сопровожд"]):
            return "обсуждение сопровождения"
        return "уточнение или первичный интерес"

    @staticmethod
    def _detect_urgency(text: str) -> str:
        normalized = normalize_text(text)
        if any(marker in normalized for marker in ["срочно", "сегодня", "не работает", "ошибка", "горит"]):
            return "высокая"
        if any(marker in normalized for marker in ["в течение дня", "нужно помочь", "не могу войти"]):
            return "средняя"
        return "обычная"

    @staticmethod
    def _detect_lead_temperature(source_pattern: str, text: str) -> str:
        if source_pattern == "fresh_registration_notice":
            return "теплый"
        if source_pattern == "service_transition_request":
            return "холодный"
        normalized = normalize_text(text)
        if any(marker in normalized for marker in ["срочно", "ошибка", "не работает", "не могу войти"]):
            return "горячий"
        if any(marker in normalized for marker in ["цена", "сопровождение", "кп", "итс"]):
            return "теплый"
        return "нейтральный"

    @staticmethod
    def _extract_client_question(message: EmailMessage) -> str:
        candidates = [message.preview or "", message.body_text or "", message.subject or ""]
        for candidate in candidates:
            if "?" in candidate:
                return candidate.strip()
        return (message.preview or message.subject or "Клиенту нужен разбор письма.").strip()

    @staticmethod
    def _extract_signals(text: str, message: EmailMessage) -> list[str]:
        normalized = normalize_text(text)
        signals: list[str] = []
        if message.sender_email:
            signals.append(f"канал=email:{message.sender_email}")
        if any(marker in normalized for marker in ["фреш", "fresh"]):
            signals.append("упоминается 1С:Фреш")
        if any(marker in normalized for marker in ["эдо", "отчетность", "отчётность", "подпись"]):
            signals.append("интерес к сервисам 1С")
        if any(marker in normalized for marker in ["доступ", "войти", "логин", "пароль"]):
            signals.append("вопрос по доступу")
        if any(marker in normalized for marker in ["цена", "стоимость", "коммерческое"]):
            signals.append("есть коммерческий сигнал")
        if "успешная регистрация" in normalized and "1с:предприятие через интернет" in normalized:
            signals.append("автоматическая регистрация в 1С:Фреш")
        if "запрос" in normalized and "прекращение обслуживания" in normalized:
            signals.append("уведомление о возможной потере абонента")
        return signals

    @staticmethod
    def _resolve_company(db: Session, our_company_id: int | None) -> OurCompany | None:
        if our_company_id:
            return db.get(OurCompany, our_company_id)
        return db.query(OurCompany).order_by(OurCompany.updated_at.desc(), OurCompany.id.desc()).first()

    @staticmethod
    def _message_read_without_analysis(message: EmailMessage) -> EmailMessageRead:
        payload = EmailMessageRead.model_validate(message).model_dump(mode="json")
        payload["analysis_payload"] = None
        return EmailMessageRead.model_validate(payload)

    @staticmethod
    def _detect_source_pattern(message: EmailMessage) -> str:
        text = normalize_text(MailAnalysisService._message_text(message))
        if "успешная регистрация" in text and "1с:предприятие через интернет" in text:
            return "fresh_registration_notice"
        if "прекращение обслуживания" in text and "обслуживающ" in text:
            return "service_transition_request"
        return "generic_email"

    @staticmethod
    def _planner_text(message: EmailMessage, source_pattern: str) -> str:
        if source_pattern != "service_transition_request":
            return MailAnalysisService._message_text(message)

        transition = MailAnalysisService._parse_service_transition(message.body_text or MailAnalysisService._message_text(message))
        parts = [
            "Пользователь 1С:Фреш сменил обслуживающую организацию.",
            "Нужно одно мягкое сервисное касание без давления.",
        ]
        if transition.get("reason"):
            parts.append(f"Причина: {transition['reason']}.")
        if transition.get("new_partner_name"):
            parts.append(f"Выбран новый партнер: {transition['new_partner_name']}.")
        return " ".join(parts)

    def _plan_next_step(
        self,
        lead: LeadCreate,
        latest_text: str,
        source_pattern: str,
        lead_score: int,
    ) -> PlanNextStepResponse:
        if source_pattern == "service_transition_request":
            return PlanNextStepResponse(
                next_step="Подготовить одно мягкое сервисное касание и предложить себя как резервный контакт по 1С:Фреш.",
                stage=InteractionStage.first_touch,
                suggested_action=(
                    "Отправить короткое письмо без спора о текущем партнере: предложить помощь по доступам, "
                    "пользователям, приложениям и сервисам 1С."
                ),
                followup_allowed=True,
                notes=[f"lead_score={lead_score}", "service_transition_request", "soft_outreach_only"],
            )
        return self.planner.plan(
            lead=lead,
            latest_client_message=latest_text,
            lead_score=lead_score,
        )

    async def _build_suggested_reply(
        self,
        lead: LeadCreate,
        our_company: OurCompany,
        latest_text: str,
        source_pattern: str,
    ) -> str:
        company_payload = OurCompanyCreate.model_validate(our_company)
        if source_pattern == "service_transition_request":
            return self._build_transition_suggested_reply(lead, company_payload)
        if source_pattern == "fresh_registration_notice":
            first_touch_request = GenerateFirstTouchRequest(
                lead=lead,
                our_company=company_payload,
                channel="email",
            )
            response = await self.generator.generate_first_touch(first_touch_request)
            return response.body

        reply_request = GenerateReplyRequest(
            lead=lead,
            our_company=company_payload,
            client_message=latest_text or "Входящее письмо клиента",
            channel="email",
        )
        reply_response = await self.generator.generate_reply(reply_request)
        return reply_response.body

    @staticmethod
    def _build_transition_suggested_reply(lead: LeadCreate, company: OurCompanyCreate) -> str:
        greeting = f"Здравствуйте, {lead.contact_name}." if lead.contact_name else "Здравствуйте."
        contacts = [company.manager_phone, company.manager_email]
        if company.manager_messenger:
            contacts.append(company.manager_messenger)
        contact_lines = "\n".join(part for part in contacts if part)
        return (
            f"{greeting}\n\n"
            f"Меня зовут {company.manager_name}, я {MailAnalysisService._lower_first(company.manager_position)} "
            f"в {company.company_name}.\n\n"
            "Помогаем пользователям 1С:Фреш по рабочим вопросам: доступы, пользователи, приложения, "
            "сервисы, ЭДО и сопровождение. Не вмешиваемся в текущее сопровождение, но можем быть "
            "удобным резервным контактом по разовым вопросам.\n\n"
            "Если по 1С:Фреш или сервисам 1С останется вопрос, можете ответить на это письмо - "
            "подскажу, куда лучше двигаться дальше.\n\n"
            f"Контакты:\n{contact_lines}\n\n"
            "Если неактуально, просто сообщите - больше не буду отвлекать."
        )

    @staticmethod
    def _lower_first(value: str) -> str:
        if not value:
            return value
        return value[0].lower() + value[1:]

    @staticmethod
    def _parse_fresh_registration(text: str) -> dict[str, str]:
        result: dict[str, str] = {}
        patterns = {
            "contact_name": r"Имя:\s*(.+?)(?:Код абонента:|Адрес электронной почты:|Номер телефона:|$)",
            "subscriber_code": r"Код абонента:\s*(.+?)(?:Адрес электронной почты:|Номер телефона:|Адрес сайта регистрации:|$)",
            "email": r"Адрес электронной почты:\s*(.+?)(?:Номер телефона:|Адрес сайта регистрации:|Версия сайта регистрации:|Часовой пояс:|$)",
            "phone": r"Номер телефона:\s*(.+?)(?:Адрес сайта регистрации:|Версия сайта регистрации:|Часовой пояс:|$)",
            "site": r"Адрес сайта регистрации:\s*(.+?)(?:Версия сайта регистрации:|Часовой пояс:|$)",
            "timezone": r"Часовой пояс:\s*(.+?)(?:С уважением|$)",
        }
        for key, pattern in patterns.items():
            match = re.search(pattern, text, flags=re.IGNORECASE | re.DOTALL)
            if match:
                result[key] = " ".join(match.group(1).split()).strip()
        site = result.get("site", "")
        if site:
            result["site_host"] = site.replace("https://", "").replace("http://", "").split("/")[0]
        return result

    @staticmethod
    def _parse_service_transition(text: str) -> dict[str, str]:
        result: dict[str, str] = {}
        patterns = {
            "request_number": r"запрос \(номер\s*([0-9]+)\)",
            "email": r"абонента \"([^\"]+@[^\"\s]+)\"",
            "new_partner_name": r"Обслуживающая компания:\s*\"([^\"]+)\"",
            "reason": r"Причина прекращения обслуживания\s*-\s*\"([^\"]+)\"",
            "decision_deadline": r"до\s*\"?([0-9\.\:\s]+)\"?",
        }
        for key, pattern in patterns.items():
            match = re.search(pattern, text, flags=re.IGNORECASE)
            if match:
                result[key] = match.group(1).strip()
        return result
