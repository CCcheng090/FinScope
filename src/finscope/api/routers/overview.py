"""Cache-only candidate overview route."""

from fastapi import APIRouter, Depends

from finscope.api.deps import get_repository
from finscope.api.schemas.common import ApiEnvelope
from finscope.api.schemas.overview import OverviewDTO
from finscope.services.read_models import overview
from finscope.storage import SQLiteRepository

router = APIRouter(tags=["overview"])


@router.get("/overview", response_model=ApiEnvelope[OverviewDTO])
def get_overview(repository: SQLiteRepository = Depends(get_repository)) -> ApiEnvelope[OverviewDTO]:
    return ApiEnvelope[OverviewDTO](data=overview(repository))
