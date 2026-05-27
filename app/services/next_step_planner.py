from app.models import ConsentStatus, InteractionStage, LeadStatus
from app.schemas import LeadCreate, OneCProfileBase, PlanNextStepResponse
from app.services.followup_policy import FollowUpPolicy
from app.services.lead_classifier import LeadClassifier, normalize_text
from app.services.lead_score import LeadScoreService
from app.services.onboarding_scenario_selector import OnboardingScenarioSelector


class NextStepPlanner:
    def __init__(
        self,
        classifier: LeadClassifier | None = None,
        scorer: LeadScoreService | None = None,
        followup_policy: FollowUpPolicy | None = None,
        selector: OnboardingScenarioSelector | None = None,
    ) -> None:
        self.classifier = classifier or LeadClassifier()
        self.scorer = scorer or LeadScoreService(self.classifier)
        self.followup_policy = followup_policy or FollowUpPolicy()
        self.selector = selector or OnboardingScenarioSelector(self.classifier)

    def plan(
        self,
        lead: LeadCreate,
        profile: OneCProfileBase | None = None,
        latest_client_message: str | None = None,
        lead_score: int | None = None,
    ) -> PlanNextStepResponse:
        if lead.consent_status == ConsentStatus.do_not_contact:
            return PlanNextStepResponse(
                next_step="Do not contact this lead",
                stage=InteractionStage.closed,
                suggested_action="Не писать клиенту и зафиксировать запрет коммуникации.",
                followup_allowed=False,
                notes=["blocked_by_consent_status"],
            )

        text = normalize_text(latest_client_message)
        if any(marker in text for marker in ["не нужно", "не пишите", "стоп", "stop"]):
            return PlanNextStepResponse(
                next_step="Set consent_status=do_not_contact",
                stage=InteractionStage.closed,
                suggested_action="Поблагодарить за ответ и больше не писать.",
                followup_allowed=False,
                notes=["client_refused_communication"],
            )

        score = lead_score
        if score is None:
            score = self.scorer.score(lead, profile, latest_client_message).lead_score

        product = self.classifier.detect_product(lead, latest_client_message)
        missing = self.classifier.qualify(lead, profile, latest_client_message).missing_data

        if latest_client_message:
            scenario = self.selector.select_reply(lead, latest_client_message)
            if scenario == "commercial_transition" or score >= 65:
                return PlanNextStepResponse(
                    next_step="Предложить звонок на 10-15 минут, аудит или расчет сопровождения.",
                    stage=InteractionStage.commercial_transition,
                    suggested_action="Назначить короткий звонок и подготовить список вопросов по базе и сервисам.",
                    followup_allowed=True,
                    notes=[f"lead_score={score}", "commercial_signal_detected"],
                )
            if "продукт 1С" in missing:
                return PlanNextStepResponse(
                    next_step="Уточнить продукт 1С.",
                    stage=InteractionStage.qualification,
                    suggested_action="Задать один вопрос о продукте 1С и текущей задаче.",
                    followup_allowed=True,
                    notes=[f"lead_score={score}", "product_missing"],
                )
            if product == "1С:Фреш":
                return PlanNextStepResponse(
                    next_step="Разобрать вопрос по 1С:Фреш: вход, приложение, пользователь или ошибка.",
                    stage=InteractionStage.onboarding_help,
                    suggested_action="Попросить ИНН и коротко описать, что именно не получается.",
                    followup_allowed=True,
                    notes=[f"lead_score={score}", "fresh_onboarding"],
                )
            return PlanNextStepResponse(
                next_step="Перейти к диагностике текущего состояния 1С.",
                stage=InteractionStage.diagnostic,
                suggested_action="Уточнить формат базы, ИТС/1С:КП и кто отвечает за обновления.",
                followup_allowed=True,
                notes=[f"lead_score={score}", "diagnostic_needed"],
            )

        if lead.lead_status == LeadStatus.contacted:
            policy = self.followup_policy.decide(lead, unanswered_outbound_count=1)
            return PlanNextStepResponse(
                next_step="Один короткий follow-up через 2-3 рабочих дня.",
                stage=InteractionStage.follow_up,
                suggested_action="Отправить короткое полезное касание с opt-out.",
                followup_allowed=policy.allowed,
                notes=[policy.reason],
            )

        return PlanNextStepResponse(
            next_step="Подготовить первое сервисное сообщение.",
            stage=InteractionStage.first_touch,
            suggested_action="Сгенерировать first-touch без давления, с одним вопросом и opt-out.",
            followup_allowed=True,
            notes=[f"lead_score={score}", "first_touch_allowed"],
        )

