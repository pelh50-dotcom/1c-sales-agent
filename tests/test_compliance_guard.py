from app.models import ConsentStatus
from app.schemas import GeneratedMessageResponse, LeadCreate
from app.services.compliance_guard import ComplianceGuard
from tests.test_message_generation import sample_company


def test_compliance_guard_blocks_do_not_contact() -> None:
    guard = ComplianceGuard()
    response = GeneratedMessageResponse(
        subject=None,
        body="Здравствуйте. Напишите нам.",
        call_to_action="Напишите",
        next_step="Contact",
        missing_data=[],
        risk_flags=[],
        compliance_flags=[],
        lead_score=10,
        scenario="test",
    )
    lead = LeadCreate(consent_status=ConsentStatus.do_not_contact)

    blocked = guard.apply(response, lead, sample_company(), message_type="first_touch")

    assert blocked.body == ""
    assert blocked.next_step == "Do not contact this lead"
    assert blocked.risk_flags == ["do_not_contact"]
    assert blocked.compliance_flags == ["blocked_by_consent_status"]


def test_compliance_guard_adds_opt_out_to_first_touch() -> None:
    guard = ComplianceGuard()
    response = GeneratedMessageResponse(
        subject=None,
        body=(
            "Здравствуйте. Меня зовут Виктор, руководитель отдела продаж в Название компании. "
            "Помогаем пользователям 1С со стартом. Подскажите, с каким продуктом работаете?"
        ),
        call_to_action="Уточните продукт",
        next_step="Получить продукт",
        missing_data=[],
        risk_flags=[],
        compliance_flags=[],
        lead_score=10,
        scenario="test",
    )

    guarded = guard.apply(response, LeadCreate(), sample_company(), message_type="first_touch")

    assert "больше не буду отвлекать" in guarded.body
    assert "include_opt_out" in guarded.compliance_flags
    assert "needs_source_review" in guarded.compliance_flags

