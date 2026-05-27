from app.services.risk_analyzer import RiskAnalyzer


def test_risk_analyzer_detects_forbidden_sales_language() -> None:
    analyzer = RiskAnalyzer()
    text = (
        "Здравствуйте. Мы от 1С, ваш партнер не справится. "
        "Лучше переходите к нам, мы все сделаем бесплатно!"
    )

    flags = analyzer.analyze(text, message_type="first_touch", require_opt_out=True)

    assert "claims_to_be_1c" in flags
    assert "criticizes_current_partner" in flags
    assert "aggressive_sales" in flags
    assert "promises_free_support" in flags
    assert "no_opt_out" in flags


def test_risk_rewrite_adds_opt_out_and_removes_core_banned_claims() -> None:
    analyzer = RiskAnalyzer()
    unsafe = "Здравствуйте. Мы от 1С, ваш партнер не справится. Лучше переходите к нам."

    safe = analyzer.rewrite_safe(unsafe, message_type="first_touch", require_opt_out=True)
    flags = analyzer.analyze(safe, message_type="first_touch", require_opt_out=True)

    assert "мы от 1с" not in safe.casefold()
    assert "не справится" not in safe.casefold()
    assert "лучше переходите к нам" not in safe.casefold()
    assert "больше не буду отвлекать" in safe
    assert "claims_to_be_1c" not in flags
    assert "criticizes_current_partner" not in flags
    assert "aggressive_sales" not in flags
    assert "no_opt_out" not in flags

