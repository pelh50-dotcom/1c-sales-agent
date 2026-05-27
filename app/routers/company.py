from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import OurCompany
from app.schemas import CompanyProfileUpsertRequest, OurCompanyRead

router = APIRouter(tags=["компания"])


@router.get("/company-profile", response_model=OurCompanyRead)
def get_company_profile(db: Session = Depends(get_db)) -> OurCompanyRead:
    company = db.query(OurCompany).order_by(OurCompany.updated_at.desc(), OurCompany.id.desc()).first()
    if not company:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Профиль компании пока не сохранен")
    return OurCompanyRead.model_validate(company)


@router.post("/company-profile", response_model=OurCompanyRead, status_code=status.HTTP_201_CREATED)
def save_company_profile(payload: CompanyProfileUpsertRequest, db: Session = Depends(get_db)) -> OurCompanyRead:
    company = OurCompany(**payload.model_dump())
    db.add(company)
    db.commit()
    db.refresh(company)
    return OurCompanyRead.model_validate(company)

