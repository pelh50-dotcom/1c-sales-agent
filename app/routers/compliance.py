from fastapi import APIRouter

from app.schemas import RiskAnalyzeRequest, RiskAnalyzeResponse
from app.services.risk_analyzer import RiskAnalyzer

router = APIRouter(tags=["комплаенс"])


@router.post("/analyze-risk", response_model=RiskAnalyzeResponse)
def analyze_risk(payload: RiskAnalyzeRequest) -> RiskAnalyzeResponse:
    analyzer = RiskAnalyzer()
    risk_flags = analyzer.analyze(
        payload.body,
        message_type=payload.message_type,
        require_opt_out=payload.require_opt_out,
    )
    safe_body = analyzer.rewrite_safe(
        payload.body,
        message_type=payload.message_type,
        require_opt_out=payload.require_opt_out,
    )
    return RiskAnalyzeResponse(
        original_body=payload.body,
        safe_body=safe_body,
        risk_flags=risk_flags,
    )
