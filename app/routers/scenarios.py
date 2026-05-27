from fastapi import APIRouter

from app.data.one_c_products import ONE_C_PRODUCTS, ONE_C_SERVICES
from app.data.scenario_templates import SCENARIOS

router = APIRouter(tags=["справочники"])


@router.get("/scenarios")
def list_scenarios() -> dict[str, object]:
    return {"scenarios": SCENARIOS}


@router.get("/products-services")
def list_products_services() -> dict[str, list[str]]:
    return {
        "products": ONE_C_PRODUCTS,
        "services": ONE_C_SERVICES,
    }
