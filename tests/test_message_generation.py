import asyncio

from app.schemas import GenerateFirstTouchRequest, GenerateReplyRequest, LeadCreate, OurCompanyCreate
from app.services.message_generator import MessageGenerator


class LocalSettings:
    is_openai_enabled = False


def sample_company() -> OurCompanyCreate:
    return OurCompanyCreate(
        company_name="Название компании",
        legal_name="ООО Название компании",
        inn="0000000000",
        website="https://example.ru",
        manager_name="Виктор",
        manager_position="Руководитель отдела продаж",
        manager_phone="+7 999 000-00-00",
        manager_email="mail@example.ru",
        manager_messenger="Telegram @vip1c_sales",
        short_description="сопровождение 1С, 1С:Фреш, сервисы 1С, консультации, аудит и подбор решений",
        service_scope=["1С:Фреш", "1С:ИТС/1С:КП", "1С-ЭДО"],
    )


def test_generate_first_touch_for_fresh_is_safe_json_shape() -> None:
    lead = LeadCreate(
        company_name="ООО Ромашка",
        inn="7700000000",
        contact_name="Иван",
        contact_position="Бухгалтер",
        email="client@example.ru",
        messenger="Telegram",
        source="new_1c_registration",
        registration_context="новый зарегистрированный пользователь 1С",
        detected_product="1С:Фреш",
    )
    request = GenerateFirstTouchRequest(lead=lead, our_company=sample_company(), channel="messenger")

    response = asyncio.run(MessageGenerator(settings=LocalSettings()).generate_first_touch(request))

    assert response.subject is None
    assert response.scenario == "fresh_user_first_touch"
    assert "Название компании" in response.body
    assert "Виктор" in response.body
    assert "1С:Фреш" in response.body
    assert "больше не буду отвлекать" in response.body
    assert "перехват" not in response.body.casefold()
    assert response.risk_flags == []
    assert "include_opt_out" in response.compliance_flags
    assert response.lead_score == 45


def test_generate_reply_has_partner_does_not_attack_partner() -> None:
    request = GenerateReplyRequest(
        lead=LeadCreate(contact_name="Иван", messenger="Telegram", detected_product="1С:Бухгалтерия"),
        our_company=sample_company(),
        client_message="У нас уже есть партнер",
    )

    response = asyncio.run(MessageGenerator(settings=LocalSettings()).generate_reply(request))

    assert response.scenario == "has_partner_reply"
    assert "не вмешиваюсь" in response.body
    assert "не справ" not in response.body.casefold()
    assert "переходите к нам" not in response.body.casefold()

