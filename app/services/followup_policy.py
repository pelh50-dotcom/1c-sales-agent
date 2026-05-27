from dataclasses import dataclass

from app.models import ConsentStatus, LeadStatus
from app.schemas import LeadCreate


@dataclass(frozen=True)
class FollowUpDecision:
    allowed: bool
    next_status: str
    reason: str


class FollowUpPolicy:
    def decide(self, lead: LeadCreate, unanswered_outbound_count: int = 0) -> FollowUpDecision:
        if lead.consent_status == ConsentStatus.do_not_contact:
            return FollowUpDecision(False, "do_not_contact", "Клиент запретил дальнейшую коммуникацию.")
        if lead.consent_status == ConsentStatus.refused:
            return FollowUpDecision(False, "refused", "Клиент отказался от коммуникации.")
        if lead.lead_status == LeadStatus.replied:
            return FollowUpDecision(True, "diagnostic", "Клиент ответил, можно перейти к диагностике.")
        if unanswered_outbound_count <= 0:
            return FollowUpDecision(True, "first_touch", "Можно отправить первое короткое касание.")
        if unanswered_outbound_count == 1:
            return FollowUpDecision(True, "follow_up", "Разрешен один follow-up через 2-3 рабочих дня.")
        return FollowUpDecision(False, "no_response_stop", "После follow-up ответа нет, больше не пишем.")

