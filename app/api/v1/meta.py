"""字典接口：给前端筛选下拉框提供"有哪些分类/区县、各多少个"。"""

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models.poi import POI
from app.schemas.meta import CategoryCount, DistrictCount

router = APIRouter(prefix="/meta", tags=["meta"])


@router.get(
    "/categories",
    response_model=list[CategoryCount],
    summary="分类及数量（按数量倒序）",
)
def list_category_counts(
    db: Annotated[Session, Depends(get_db)],
) -> list[CategoryCount]:
    stmt = (
        select(POI.category.label("id"), func.count(POI.id).label("count"))
        .group_by(POI.category)
        .order_by(func.count(POI.id).desc())
    )
    return [CategoryCount(id=r.id, count=r.count) for r in db.execute(stmt).all()]


@router.get(
    "/districts",
    response_model=list[DistrictCount],
    summary="区县及数量（按数量倒序）",
)
def list_district_counts(
    db: Annotated[Session, Depends(get_db)],
) -> list[DistrictCount]:
    stmt = (
        select(POI.district.label("name"), func.count(POI.id).label("count"))
        .where(POI.district.is_not(None))
        .group_by(POI.district)
        .order_by(func.count(POI.id).desc())
    )
    return [
        DistrictCount(name=r.name, count=r.count)
        for r in db.execute(stmt).all()
    ]