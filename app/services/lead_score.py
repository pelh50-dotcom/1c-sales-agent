from app.models import ConsentStatus
from app.schemas import LeadCreate, OneCProfileBase, ScoreLeadResponse
from app.services.lead_classifier import LeadClassifier, normalize_text


class LeadScoreService:
    def __init__(self, classifier: LeadClassifier | None = None) -> None:
        self.classifier = classifier or LeadClassifier()

    def score(
        self,
        lead: LeadCreate,
        profile: OneCProfileBase | None = None,
        latest_client_message: str | None = None,
        has_next_step: bool = True,
    ) -> ScoreLeadResponse:
        score = 0
        reasons: list[str] = []
        product = self.classifier.detect_product(lead, latest_client_message)
        text = normalize_text(latest_client_message)

        if lead.inn:
            score += 15
            reasons.append("+15 есть ИНН")
        if lead.contact_name:
            score += 10
            reasons.append("+10 есть имя контакта")
        if product != "неизвестно":
            score += 10
            reasons.append("+10 известен продукт 1С")
        if any([lead.phone, lead.email, lead.messenger]):
            score += 10
            reasons.append("+10 известен канал связи")
        if latest_client_message:
            score += 10
            reasons.append("+10 клиент ответил")
        if self._has_specific_question(text):
            score += 10
            reasons.append("+10 клиент задал конкретный вопрос")
        if self._has_fresh_or_access_question(text, product):
            score += 10
            reasons.append("+10 вопрос по 1С:Фреш, доступам или сервисам")
        if self._has_support_question(text):
            score += 10
            reasons.append("+10 вопрос по ИТС/КП или сопровождению")
        if self._has_pain(text, profile):
            score += 10
            reasons.append("+10 есть боль или недовольство")
        if self._is_decision_maker(lead.contact_position):
            score += 10
            reasons.append("+10 есть ЛПР или руководитель")

        if lead.consent_status == ConsentStatus.unknown and not self._has_normal_source(lead):
            score -= 20
            reasons.append("-20 нет нормального источника при unknown consent")
        if lead.consent_status == ConsentStatus.refused:
            score -= 30
            reasons.append("-30 клиент отказался")
        if lead.consent_status == ConsentStatus.do_not_contact:
            score -= 100
            reasons.append("-100 do_not_contact")
        if not any([lead.phone, lead.email, lead.messenger]):
            score -= 15
            reasons.append("-15 нет контакта")
        if product == "неизвестно":
            score -= 10
            reasons.append("-10 непонятен продукт")
        if not has_next_step:
            score -= 10
            reasons.append("-10 нет следующего шага")

        return ScoreLeadResponse(lead_score=max(0, min(100, score)), reasons=reasons)

    @staticmethod
    def _has_specific_question(text: str) -> bool:
        return "?" in text or any(
            marker in text
            for marker in ["ошибка", "не могу", "не работает", "как подключить", "сколько стоит", "как войти"]
        )

    @staticmethod
    def _has_fresh_or_access_question(text: str, product: str) -> bool:
        if not text:
            return False
        return any(
            marker in text
            for marker in ["фреш", "fresh", "вход", "логин", "пароль", "доступ", "пользователь", "сервис"]
        )

    @staticmethod
    def _has_support_question(text: str) -> bool:
        return any(
            marker in text
            for marker in ["итс", "1с:кп", "кп", "сопровождение", "обновление", "отчетность", "эдо"]
        )

    @staticmethod
    def _has_pain(text: str, profile: OneCProfileBase | None) -> bool:
        if profile and profile.pain_points:
            return True
        return any(
            marker in text
            for marker in ["не работает", "не отвечает", "зависает", "ошибка", "недоволь", "не устраивает"]
        )

    @staticmethod
    def _is_decision_maker(position: str | None) -> bool:
        text = normalize_text(position)
        return any(marker in text for marker in ["директор", "руковод", "собствен", "лпр", "главный бухгалтер"])

    @staticmethod
    def _has_normal_source(lead: LeadCreate) -> bool:
        source = normalize_text(lead.source)
        source_comment = normalize_text(lead.source_comment)
        return any(
            marker in source
            for marker in ["new_1c_registration", "website", "inbound", "form", "client_request", "legitimate"]
        ) or "approved" in source_comment or "соглас" in source_comment
