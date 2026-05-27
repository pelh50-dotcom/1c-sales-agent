from app.schemas import LeadCreate
from app.services.onboarding_scenario_selector import OnboardingScenarioSelector


def test_selects_fresh_first_touch() -> None:
    selector = OnboardingScenarioSelector()

    scenario = selector.select_first_touch(LeadCreate(detected_product="1С:Фреш"))

    assert scenario == "fresh_user_first_touch"


def test_selects_has_partner_reply() -> None:
    selector = OnboardingScenarioSelector()

    scenario = selector.select_reply(LeadCreate(), "У нас уже есть партнёр, спасибо")

    assert scenario == "has_partner_reply"

