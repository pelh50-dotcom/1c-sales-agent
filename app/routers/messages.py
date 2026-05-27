from fastapi import APIRouter

from app.schemas import (
    GenerateFirstTouchRequest,
    GeneratedMessageResponse,
    GenerateReplyRequest,
    PlanNextStepRequest,
    PlanNextStepResponse,
    QualifyLeadRequest,
    QualifyLeadResponse,
    ScoreLeadRequest,
    ScoreLeadResponse,
)
from app.services.lead_classifier import LeadClassifier
from app.services.lead_score import LeadScoreService
from app.services.message_generator import MessageGenerator
from app.services.next_step_planner import NextStepPlanner

router = APIRouter(tags=["агент"])


@router.post("/generate-first-touch", response_model=GeneratedMessageResponse)
async def generate_first_touch(payload: GenerateFirstTouchRequest) -> GeneratedMessageResponse:
    return await MessageGenerator().generate_first_touch(payload)


@router.post("/generate-reply", response_model=GeneratedMessageResponse)
async def generate_reply(payload: GenerateReplyRequest) -> GeneratedMessageResponse:
    return await MessageGenerator().generate_reply(payload)


@router.post("/qualify-lead", response_model=QualifyLeadResponse)
def qualify_lead(payload: QualifyLeadRequest) -> QualifyLeadResponse:
    return LeadClassifier().qualify(
        lead=payload.lead,
        profile=payload.profile,
        latest_client_message=payload.latest_client_message,
    )


@router.post("/score-lead", response_model=ScoreLeadResponse)
def score_lead(payload: ScoreLeadRequest) -> ScoreLeadResponse:
    return LeadScoreService().score(
        lead=payload.lead,
        profile=payload.profile,
        latest_client_message=payload.latest_client_message,
        has_next_step=payload.has_next_step,
    )


@router.post("/plan-next-step", response_model=PlanNextStepResponse)
def plan_next_step(payload: PlanNextStepRequest) -> PlanNextStepResponse:
    return NextStepPlanner().plan(
        lead=payload.lead,
        profile=payload.profile,
        latest_client_message=payload.latest_client_message,
        lead_score=payload.lead_score,
    )
