from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Lead, OneCProfile
from app.schemas import CreateLeadRequest, CreateLeadResponse, LeadRead, OneCProfileRead

router = APIRouter(tags=["лиды"])


@router.post("/leads", response_model=CreateLeadResponse, status_code=status.HTTP_201_CREATED)
def create_lead(payload: CreateLeadRequest, db: Session = Depends(get_db)) -> CreateLeadResponse:
    lead = Lead(**payload.lead.model_dump())
    db.add(lead)
    db.flush()

    profile = None
    if payload.profile:
        profile_data = payload.profile.model_dump(exclude={"lead_id"})
        profile = OneCProfile(lead_id=lead.id, **profile_data)
        db.add(profile)

    db.commit()
    db.refresh(lead)
    if profile:
        db.refresh(profile)

    return CreateLeadResponse(
        lead=LeadRead.model_validate(lead),
        profile=OneCProfileRead.model_validate(profile) if profile else None,
    )


@router.get("/leads/{lead_id}", response_model=LeadRead)
def get_lead(lead_id: int, db: Session = Depends(get_db)) -> LeadRead:
    lead = db.get(Lead, lead_id)
    if not lead:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lead not found")
    return LeadRead.model_validate(lead)
