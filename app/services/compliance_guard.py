from app.models import ConsentStatus
from app.schemas import GeneratedMessageResponse, LeadCreate, OurCompanyCreate
from app.services.risk_analyzer import RiskAnalyzer


class ComplianceGuard:
    def __init__(self, risk_analyzer: RiskAnalyzer | None = None) -> None:
        self.risk_analyzer = risk_analyzer or RiskAnalyzer()

    def blocked_response(self) -> GeneratedMessageResponse:
        return GeneratedMessageResponse(
            subject=None,
            body="",
            call_to_action="",
            next_step="Do not contact this lead",
            missing_data=[],
            risk_flags=["do_not_contact"],
            compliance_flags=["blocked_by_consent_status"],
            lead_score=0,
            scenario="blocked",
        )

    def apply(
        self,
        response: GeneratedMessageResponse,
        lead: LeadCreate,
        our_company: OurCompanyCreate,
        message_type: str = "first_touch",
    ) -> GeneratedMessageResponse:
        if lead.consent_status == ConsentStatus.do_not_contact:
            return self.blocked_response()

        body = response.body
        if message_type == "first_touch" and not self.risk_analyzer.has_opt_out(body):
            body = body.rstrip() + " Если вопрос неактуален, напишите - больше не буду отвлекать."

        body = self.risk_analyzer.rewrite_safe(
            body,
            message_type=message_type,
            require_opt_out=message_type == "first_touch",
        )
        risk_flags = self.risk_analyzer.analyze(
            body,
            message_type=message_type,
            require_opt_out=message_type == "first_touch",
        )
        compliance_flags = response.compliance_flags + self.validate(
            body=body,
            lead=lead,
            our_company=our_company,
            message_type=message_type,
            risk_flags=risk_flags,
        )

        return response.model_copy(
            update={
                "body": body,
                "risk_flags": list(dict.fromkeys(response.risk_flags + risk_flags)),
                "compliance_flags": list(dict.fromkeys(compliance_flags)),
            }
        )

    def validate(
        self,
        body: str,
        lead: LeadCreate,
        our_company: OurCompanyCreate,
        message_type: str,
        risk_flags: list[str] | None = None,
    ) -> list[str]:
        risk_flags = risk_flags or []
        flags: list[str] = []
        normalized_body = body.casefold().replace("ё", "е")

        if our_company.company_name.casefold().replace("ё", "е") not in normalized_body:
            flags.append("missing_our_company_name")
        if our_company.manager_name.casefold().replace("ё", "е") not in normalized_body:
            flags.append("missing_responsible_person")
        if not any(marker in normalized_body for marker in ["помогаем", "вопрос", "сервисн", "старт"]):
            flags.append("missing_clear_contact_reason")
        if "claims_to_be_1c" in risk_flags:
            flags.append("false_representation_risk")
        if message_type == "first_touch" and self.risk_analyzer.has_opt_out(body):
            flags.append("include_opt_out")
        if message_type == "first_touch" and not self.risk_analyzer.has_opt_out(body):
            flags.append("missing_opt_out")
        if lead.consent_status == ConsentStatus.unknown:
            flags.append("needs_source_review")
        if "source_disclosure_risk" in risk_flags:
            flags.append("unsafe_source_disclosure")
        if "aggressive_sales" in risk_flags:
            flags.append("pressure_risk")

        return list(dict.fromkeys(flags))

