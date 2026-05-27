from app.schemas import LeadCreate
from app.services.lead_score import LeadScoreService


def test_scores_example_first_touch_lead_as_45() -> None:
    lead = LeadCreate(
        company_name="ООО Ромашка",
        inn="7700000000",
        contact_name="Иван",
        contact_position="Бухгалтер",
        email="client@example.ru",
        messenger="Telegram",
        source="new_1c_registration",
        detected_product="1С:Фреш",
    )

    response = LeadScoreService().score(lead)

    assert response.lead_score == 45
    assert "+15 есть ИНН" in response.reasons
    assert "+10 известен продукт 1С" in response.reasons

