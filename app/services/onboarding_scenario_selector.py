from app.models import ConsentStatus
from app.schemas import LeadCreate
from app.services.lead_classifier import LeadClassifier, normalize_text


class OnboardingScenarioSelector:
    def __init__(self, classifier: LeadClassifier | None = None) -> None:
        self.classifier = classifier or LeadClassifier()

    def select_first_touch(self, lead: LeadCreate) -> str:
        if lead.consent_status == ConsentStatus.do_not_contact:
            return "blocked"

        product = self.classifier.detect_product(lead)
        if product == "1С:Фреш":
            return "fresh_user_first_touch"
        if product != "неизвестно":
            return "boxed_user_first_touch"
        return "new_registered_user_first_touch"

    def select_reply(self, lead: LeadCreate, client_message: str) -> str:
        if lead.consent_status == ConsentStatus.do_not_contact:
            return "blocked"

        text = normalize_text(client_message)
        if any(marker in text for marker in ["не нужно", "не надо", "не пишите", "отпиш", "стоп", "stop"]):
            return "opt_out_reply"
        if any(marker in text for marker in ["откуда", "где взяли", "почему пишете", "почему вы пишете"]):
            return "source_question_reply"
        if any(marker in text for marker in ["кто вы", "что за компания", "представьтесь"]):
            return "who_are_you_reply"
        if any(marker in text for marker in ["уже есть партнер", "уже есть партн", "есть партнер", "есть партн", "нас сопровождают"]):
            return "has_partner_reply"
        if any(marker in text for marker in ["не устраивает", "недоволь", "не отвечает", "плохо", "завис", "проблем"]):
            return "unhappy_partner_reply"
        if any(marker in text for marker in ["цена", "стоимость", "сколько стоит", "тариф", "прайс"]):
            return "price_question_reply"
        if any(marker in text for marker in ["срочно", "прямо сейчас", "не могу войти", "ошибка", "не работает", "не открывается"]):
            return "urgent_help_reply"
        if any(marker in text for marker in ["сопровождение", "аудит", "расчет", "рассчитать", "коммерческое"]):
            return "commercial_transition"
        return "qualification_reply"

