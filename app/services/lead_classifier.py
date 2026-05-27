import re

from app.data.one_c_products import (
    ONE_C_PRODUCTS,
    ONE_C_SERVICES,
    PRODUCT_KEYWORDS,
    SERVICE_KEYWORDS,
)
from app.schemas import LeadCreate, OneCProfileBase, QualifyLeadResponse


def normalize_text(value: str | None) -> str:
    return (value or "").casefold().replace("ё", "е")


class LeadClassifier:
    def detect_product(self, lead: LeadCreate, extra_text: str | None = None) -> str:
        explicit = (lead.detected_product or "").strip()
        if explicit and explicit in ONE_C_PRODUCTS and explicit != "неизвестно":
            return explicit

        text = " ".join(
            filter(
                None,
                [
                    lead.registration_context,
                    lead.detected_product,
                    lead.detected_service,
                    lead.source_comment,
                    extra_text,
                ],
            )
        )
        normalized = normalize_text(text)
        for product, keywords in PRODUCT_KEYWORDS.items():
            if any(self._contains_keyword(normalized, keyword) for keyword in keywords):
                return product
        return "неизвестно"

    def detect_services(self, lead: LeadCreate, extra_text: str | None = None) -> list[str]:
        explicit = (lead.detected_service or "").strip()
        services = [explicit] if explicit and explicit in ONE_C_SERVICES and explicit != "неизвестно" else []
        text = " ".join(
            filter(
                None,
                [
                    lead.registration_context,
                    lead.detected_product,
                    lead.detected_service,
                    lead.source_comment,
                    extra_text,
                ],
            )
        )
        normalized = normalize_text(text)
        for service, keywords in SERVICE_KEYWORDS.items():
            if service not in services and any(self._contains_keyword(normalized, keyword) for keyword in keywords):
                services.append(service)
        return services or ["неизвестно"]

    def is_fresh(self, lead: LeadCreate, extra_text: str | None = None) -> bool:
        return self.detect_product(lead, extra_text) == "1С:Фреш"

    def qualify(
        self,
        lead: LeadCreate,
        profile: OneCProfileBase | None = None,
        latest_client_message: str | None = None,
    ) -> QualifyLeadResponse:
        product = self.detect_product(lead, latest_client_message)
        services = self.detect_services(lead, latest_client_message)

        missing_data: list[str] = []
        if product == "неизвестно":
            missing_data.append("продукт 1С")
        if not latest_client_message:
            missing_data.append("текущая задача")
        if not profile or (profile.works_in_fresh is None and profile.works_locally is None):
            missing_data.append("формат базы")
        if not lead.inn:
            missing_data.append("ИНН")
        if not lead.current_partner_name and (not profile or profile.has_its_or_kp is None):
            missing_data.append("текущее сопровождение или ИТС/1С:КП")
        if not any([lead.phone, lead.email, lead.messenger]):
            missing_data.append("удобный канал связи")

        known_data = {
            "product": None if product == "неизвестно" else product,
            "services": [] if services == ["неизвестно"] else services,
            "company_name": lead.company_name,
            "inn": lead.inn,
            "contact_name": lead.contact_name,
            "channel": lead.messenger or lead.email or lead.phone,
        }

        next_question = self._build_next_question(missing_data, product)
        return QualifyLeadResponse(
            missing_data=missing_data,
            known_data=known_data,
            next_question=next_question,
        )

    @staticmethod
    def _build_next_question(missing_data: list[str], product: str) -> str:
        if "продукт 1С" in missing_data:
            return "Подскажите, пожалуйста, с каким продуктом 1С вы сейчас работаете?"
        if "формат базы" in missing_data:
            return "Вы работаете в 1С:Фреш или в локальной базе?"
        if "текущее сопровождение или ИТС/1С:КП" in missing_data:
            return "Есть ли у вас сейчас действующее сопровождение или ИТС/1С:КП?"
        if product == "1С:Фреш":
            return "Сейчас есть вопрос по входу, пользователям или приложению в 1С:Фреш?"
        return "Какой вопрос по 1С сейчас важно разобрать в первую очередь?"

    @staticmethod
    def _contains_keyword(text: str, keyword: str) -> bool:
        normalized_keyword = normalize_text(keyword)
        if len(normalized_keyword) <= 3:
            pattern = rf"(?<!\w){re.escape(normalized_keyword)}(?!\w)"
            return bool(re.search(pattern, text))
        return normalized_keyword in text
