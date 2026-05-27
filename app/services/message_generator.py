import json
import logging
from typing import Any

from app.config import Settings, get_settings
from app.models import ConsentStatus
from app.prompts.onboarding_prompts import FIRST_TOUCH_USER_PROMPT, REPLY_USER_PROMPT
from app.prompts.system_prompts import ONBOARDING_SYSTEM_PROMPT
from app.schemas import (
    GenerateFirstTouchRequest,
    GeneratedMessageResponse,
    GenerateReplyRequest,
    LeadCreate,
    OurCompanyCreate,
)
from app.services.compliance_guard import ComplianceGuard
from app.services.lead_classifier import LeadClassifier, normalize_text
from app.services.lead_score import LeadScoreService
from app.services.onboarding_scenario_selector import OnboardingScenarioSelector

logger = logging.getLogger(__name__)


class MessageGenerator:
    def __init__(
        self,
        settings: Settings | None = None,
        classifier: LeadClassifier | None = None,
        selector: OnboardingScenarioSelector | None = None,
        scorer: LeadScoreService | None = None,
        guard: ComplianceGuard | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.classifier = classifier or LeadClassifier()
        self.selector = selector or OnboardingScenarioSelector(self.classifier)
        self.scorer = scorer or LeadScoreService(self.classifier)
        self.guard = guard or ComplianceGuard()

    async def generate_first_touch(self, request: GenerateFirstTouchRequest) -> GeneratedMessageResponse:
        if request.lead.consent_status == ConsentStatus.do_not_contact:
            return self.guard.blocked_response()

        if self.settings.is_openai_enabled:
            llm_response = await self._try_openai_generation(
                request_payload=request.model_dump(mode="json"),
                user_prompt=FIRST_TOUCH_USER_PROMPT,
                message_type=request.message_type,
            )
            if llm_response:
                return self.guard.apply(llm_response, request.lead, request.our_company, request.message_type)

        response = self._generate_first_touch_fallback(request)
        return self.guard.apply(response, request.lead, request.our_company, request.message_type)

    async def generate_reply(self, request: GenerateReplyRequest) -> GeneratedMessageResponse:
        if request.lead.consent_status == ConsentStatus.do_not_contact:
            return self.guard.blocked_response()

        if self.settings.is_openai_enabled:
            llm_response = await self._try_openai_generation(
                request_payload=request.model_dump(mode="json"),
                user_prompt=REPLY_USER_PROMPT,
                message_type=request.message_type,
            )
            if llm_response:
                return self.guard.apply(llm_response, request.lead, request.our_company, request.message_type)

        response = self._generate_reply_fallback(request)
        return self.guard.apply(response, request.lead, request.our_company, request.message_type)

    def _generate_first_touch_fallback(self, request: GenerateFirstTouchRequest) -> GeneratedMessageResponse:
        lead = request.lead
        company = request.our_company
        scenario = self.selector.select_first_touch(lead)
        channel = self._channel_value(request.channel)
        subject = "Помощь со стартом работы в 1С" if channel == "email" else None
        product = self.classifier.detect_product(lead)
        missing_data = self.classifier.qualify(lead).missing_data
        score = self.scorer.score(lead).lead_score

        if scenario == "fresh_user_first_touch":
            body = self._fresh_first_touch_body(lead, company, channel)
            call_to_action = "Уточните, пожалуйста, получилось ли войти в 1С:Фреш или есть вопрос."
            next_step = "Понять вопрос по 1С:Фреш и при необходимости собрать ИНН, логин и описание ошибки."
        elif scenario == "boxed_user_first_touch":
            body = self._boxed_first_touch_body(lead, company, channel, product)
            call_to_action = "Уточните, пожалуйста, есть ли действующее сопровождение или ИТС/1С:КП."
            next_step = "Проверить продукт, формат базы, ИТС/1С:КП и ответственного за обновления."
        else:
            body = self._unknown_product_first_touch_body(lead, company, channel)
            call_to_action = "Уточните, пожалуйста, с каким продуктом 1С вы сейчас работаете."
            next_step = "Получить продукт 1С и понять, есть ли текущий вопрос."

        return GeneratedMessageResponse(
            subject=subject,
            body=body,
            call_to_action=call_to_action,
            next_step=next_step,
            missing_data=missing_data,
            risk_flags=[],
            compliance_flags=[],
            lead_score=score,
            scenario=scenario,
        )

    def _generate_reply_fallback(self, request: GenerateReplyRequest) -> GeneratedMessageResponse:
        lead = request.lead
        company = request.our_company
        scenario = self.selector.select_reply(lead, request.client_message)
        score = self.scorer.score(lead, latest_client_message=request.client_message).lead_score
        missing_data = self.classifier.qualify(lead, latest_client_message=request.client_message).missing_data

        if scenario == "opt_out_reply":
            return GeneratedMessageResponse(
                subject=None,
                body="Понял, спасибо за ответ. Больше не буду отвлекать.",
                call_to_action="",
                next_step="Set consent_status=do_not_contact",
                missing_data=[],
                risk_flags=["do_not_contact"],
                compliance_flags=["set_consent_status_do_not_contact"],
                lead_score=0,
                scenario=scenario,
            )

        body_by_scenario = {
            "source_question_reply": self._source_question_reply(company, request.approved_source_text),
            "who_are_you_reply": (
                f"Меня зовут {company.manager_name}, я {self._lower_first(company.manager_position)} "
                f"в {company.company_name}. Мы занимаемся сопровождением 1С: консультации, 1С:Фреш, "
                "сервисы, доступы, ЭДО, отчетность, подпись, обновления и подбор решений.\n\n"
                "Пишу как сервисный контакт по вопросам 1С. Если сейчас ничего не требуется, "
                "напишите - я зафиксирую и больше не буду отвлекать."
            ),
            "has_partner_reply": (
                "Понял, это нормально.\n\n"
                "Тогда не вмешиваюсь в ваше текущее сопровождение. Если когда-нибудь понадобится "
                "резервный контакт по разовым вопросам 1С - доступы, Фреш, ЭДО, отчетность, "
                "подпись, консультации - можете писать напрямую.\n\n"
                "Если все закрыто текущим партнером, больше не отвлекаю."
            ),
            "unhappy_partner_reply": (
                "Понял. Давайте сначала отделим срочный вопрос от общего сопровождения. "
                "Текущую проблему разберем отдельно, а потом, если будет удобно, посмотрим, "
                "какой формат поддержки нужен, чтобы такие ситуации не зависали.\n\n"
                "Подскажите, пожалуйста, что сейчас мешает работе в 1С?"
            ),
            "price_question_reply": (
                "Стоимость зависит от продукта, количества пользователей, формата базы и набора сервисов. "
                "Чтобы не назвать цену мимо, уточните, пожалуйста: вы работаете в 1С:Фреш или в локальной базе? "
                "И какой продукт используете?"
            ),
            "urgent_help_reply": (
                "Понял, давайте разберем. Уточните, пожалуйста, ИНН организации и что именно не получается: "
                "вход, сервис, отчетность или работа базы?\n\n"
                f"Дальше можете писать напрямую мне: {self._direct_contact(company)}."
            ),
            "commercial_transition": (
                "Понял. По такому вопросу лучше быстро сверить исходные данные и не гадать по переписке. "
                "Можем провести короткий звонок на 10-15 минут: уточним продукт, формат базы, пользователей "
                "и сервисы, после этого предложим вариант сопровождения или аудит.\n\n"
                "Вам удобнее сегодня или завтра?"
            ),
            "qualification_reply": (
                "Спасибо, понял. Чтобы подсказать точнее, уточните, пожалуйста, с каким продуктом 1С "
                "вы сейчас работаете и что нужно решить в первую очередь?"
            ),
        }

        body = body_by_scenario.get(scenario, body_by_scenario["qualification_reply"])
        return GeneratedMessageResponse(
            subject=None,
            body=body,
            call_to_action=self._reply_call_to_action(scenario),
            next_step=self._reply_next_step(scenario),
            missing_data=missing_data,
            risk_flags=[],
            compliance_flags=[],
            lead_score=score,
            scenario=scenario,
        )

    async def _try_openai_generation(
        self,
        request_payload: dict[str, Any],
        user_prompt: str,
        message_type: str,
    ) -> GeneratedMessageResponse | None:
        try:
            from openai import AsyncOpenAI

            client = AsyncOpenAI(
                api_key=self.settings.openai_api_key,
                timeout=self.settings.openai_timeout_seconds,
            )
            completion = await client.chat.completions.create(
                model=self.settings.openai_model,
                temperature=0.2,
                response_format={"type": "json_object"},
                messages=[
                    {"role": "system", "content": ONBOARDING_SYSTEM_PROMPT},
                    {
                        "role": "user",
                        "content": f"{user_prompt}\n\nДанные:\n{json.dumps(request_payload, ensure_ascii=False)}",
                    },
                ],
            )
            content = completion.choices[0].message.content or "{}"
            data = json.loads(content)
            data.setdefault("risk_flags", [])
            data.setdefault("compliance_flags", [])
            data.setdefault("missing_data", [])
            return GeneratedMessageResponse.model_validate(data)
        except Exception as exc:  # pragma: no cover - fallback is the important runtime behavior.
            logger.warning("OpenAI generation failed, using fallback. message_type=%s error=%s", message_type, exc)
            return None

    def _unknown_product_first_touch_body(
        self,
        lead: LeadCreate,
        company: OurCompanyCreate,
        channel: str,
    ) -> str:
        if channel == "email":
            return (
                f"{self._greeting(lead)}\n\n"
                f"Меня зовут {company.manager_name}, я {self._lower_first(company.manager_position)} "
                f"в {company.company_name}.\n\n"
                "Помогаем пользователям 1С на старте работы: доступы, 1С:Фреш, сервисы, "
                "отчетность, ЭДО, электронная подпись, обновления и вопросы сопровождения.\n\n"
                "Подскажите, пожалуйста, с каким продуктом 1С вы сейчас работаете или планируете начать? "
                "Сориентирую, какие шаги лучше сделать в первую очередь и куда обращаться по рабочим вопросам.\n\n"
                f"Контакты:\n{self._contact_lines(company)}\n\n"
                "Если вопрос неактуален, просто сообщите - больше не буду отвлекать."
            )
        return (
            f"{self._greeting(lead)} Меня зовут {company.manager_name}, "
            f"{self._lower_first(company.manager_position)} в {company.company_name}. "
            "Помогаем пользователям 1С спокойно пройти старт: доступы, первые настройки, сервисы, "
            "отчетность, ЭДО и вопросы по сопровождению. Подскажите, пожалуйста, с какой программой "
            "1С вы сейчас начинаете работать? Сориентирую по дальнейшим шагам. "
            f"Если удобно, можете писать напрямую мне: {self._direct_contact(company)}. "
            "Если вопрос неактуален, напишите - больше не буду отвлекать."
        )

    def _fresh_first_touch_body(
        self,
        lead: LeadCreate,
        company: OurCompanyCreate,
        channel: str,
    ) -> str:
        if channel == "email":
            return (
                f"{self._greeting(lead)}\n\n"
                f"Меня зовут {company.manager_name}, я {self._lower_first(company.manager_position)} "
                f"в {company.company_name}.\n\n"
                "Помогаем пользователям 1С:Фреш со стартом: вход, доступы, пользователи, приложения, "
                "сервисы и вопросы сопровождения. Не заменяем официальную поддержку 1С:Фреш, но можем "
                "быть удобным единым контактом по рабочим вопросам.\n\n"
                "Подскажите, пожалуйста, у вас сейчас все получилось с входом в 1С:Фреш или есть вопрос, "
                "который нужно разобрать?\n\n"
                f"Контакты:\n{self._contact_lines(company)}\n\n"
                "Если неактуально, просто сообщите - больше не буду отвлекать."
            )
        return (
            f"{self._greeting(lead)} Меня зовут {company.manager_name}, "
            f"{self._lower_first(company.manager_position)} в {company.company_name}. "
            "Помогаем пользователям 1С:Фреш со стартом: вход, доступы, пользователи, приложения, "
            "сервисы и сопровождение. Подскажите, пожалуйста, у вас сейчас все получилось с входом "
            "в 1С:Фреш или есть вопрос, который нужно разобрать? "
            f"Если удобно, можете писать напрямую мне: {self._direct_contact(company)}. "
            "Если неактуально - напишите, больше не буду отвлекать."
        )

    def _boxed_first_touch_body(
        self,
        lead: LeadCreate,
        company: OurCompanyCreate,
        channel: str,
        product: str,
    ) -> str:
        product_text = "" if product == "неизвестно" else f" по {product}"
        if channel == "email":
            return (
                f"{self._greeting(lead)}\n\n"
                f"Меня зовут {company.manager_name}, я {self._lower_first(company.manager_position)} "
                f"в {company.company_name}.\n\n"
                f"Помогаем пользователям 1С{product_text} спокойно пройти старт: регистрация продукта, "
                "обновления, ИТС/1С:КП, сервисы, доступы и вопросы сопровождения.\n\n"
                "Подскажите, пожалуйста, есть ли у вас сейчас действующее сопровождение или ИТС/1С:КП? "
                "Сориентирую, какие шаги лучше проверить в первую очередь.\n\n"
                f"Контакты:\n{self._contact_lines(company)}\n\n"
                "Если вопрос неактуален, просто сообщите - больше не буду отвлекать."
            )
        return (
            f"{self._greeting(lead)} Меня зовут {company.manager_name}, "
            f"{self._lower_first(company.manager_position)} в {company.company_name}. "
            f"Помогаем пользователям 1С{product_text} со стартом: регистрация продукта, обновления, "
            "ИТС/1С:КП, сервисы и сопровождение. Подскажите, пожалуйста, есть ли у вас сейчас "
            "действующее сопровождение или ИТС/1С:КП? "
            f"Если удобно, можете писать напрямую мне: {self._direct_contact(company)}. "
            "Если неактуально - напишите, больше не буду отвлекать."
        )

    def _source_question_reply(self, company: OurCompanyCreate, approved_source_text: str | None) -> str:
        if approved_source_text:
            source_sentence = approved_source_text.strip().rstrip(".") + "."
        else:
            source_sentence = "Контакт используется для сервисной коммуникации по вопросам 1С."
        return (
            f"{source_sentence} Меня зовут {company.manager_name}, я "
            f"{self._lower_first(company.manager_position)} в {company.company_name}. "
            "Если вам неактуально, я зафиксирую отказ и больше не буду писать."
        )

    @staticmethod
    def _greeting(lead: LeadCreate) -> str:
        if lead.contact_name:
            return f"Здравствуйте, {lead.contact_name}."
        return "Здравствуйте."

    @staticmethod
    def _lower_first(value: str) -> str:
        if not value:
            return value
        return value[0].lower() + value[1:]

    @staticmethod
    def _channel_value(channel: Any) -> str:
        return getattr(channel, "value", channel)

    @staticmethod
    def _direct_contact(company: OurCompanyCreate) -> str:
        parts = [company.manager_phone, company.manager_email]
        if company.manager_messenger:
            parts.append(company.manager_messenger)
        return ", ".join(part for part in parts if part)

    def _contact_lines(self, company: OurCompanyCreate) -> str:
        lines = [company.manager_phone, company.manager_email]
        if company.manager_messenger:
            lines.append(company.manager_messenger)
        return "\n".join(lines)

    @staticmethod
    def _reply_call_to_action(scenario: str) -> str:
        mapping = {
            "source_question_reply": "Подтвердите, пожалуйста, актуальна ли коммуникация по вопросам 1С.",
            "who_are_you_reply": "Напишите, если сейчас есть вопрос по 1С или коммуникация неактуальна.",
            "has_partner_reply": "Если нужен резервный контакт по разовому вопросу 1С, можете написать напрямую.",
            "unhappy_partner_reply": "Опишите, пожалуйста, что сейчас мешает работе в 1С.",
            "price_question_reply": "Уточните формат базы и продукт 1С.",
            "urgent_help_reply": "Пришлите ИНН и краткое описание проблемы.",
            "commercial_transition": "Выберите удобное время для короткого звонка.",
        }
        return mapping.get(scenario, "Уточните продукт 1С и текущую задачу.")

    @staticmethod
    def _reply_next_step(scenario: str) -> str:
        mapping = {
            "source_question_reply": "Зафиксировать согласие или отказ от дальнейшей коммуникации.",
            "who_are_you_reply": "Дождаться подтверждения интереса или отказа.",
            "has_partner_reply": "Не вмешиваться в текущее сопровождение, оставить резервный контакт.",
            "unhappy_partner_reply": "Перейти к диагностике срочного вопроса.",
            "price_question_reply": "Собрать продукт, формат базы, пользователей и сервисы для расчета.",
            "urgent_help_reply": "Разобрать срочный вопрос и закрепить прямой контакт.",
            "commercial_transition": "Назначить звонок, аудит или расчет сопровождения.",
        }
        return mapping.get(scenario, "Квалифицировать продукт, задачу и формат базы.")

