"""POI 的 HTTP 层：定义 URL、参数、状态码，然后调 crud。"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.crud import poi as poi_crud
from app.schemas.poi import POIFeature, POIFeatureCollection

router = APIRouter(prefix="/pois", tags=["pois"])


@router.get(
    "",
    response_model=POIFeatureCollection,
    summary="查询景点，返回标准 GeoJSON FeatureCollection",
)
def list_pois(
    db: Annotated[Session, Depends(get_db)],
    category: Annotated[
        str | None, Query(description="分类，如 museum / history / park")
    ] = None,
    district: Annotated[str | None, Query(description="区县，如 雁塔区")] = None,
    keyword: Annotated[
        str | None, Query(min_length=1, max_length=20, description="景点名模糊搜索")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=1000, description="最多返回多少条")] = 500,
    offset: Annotated[int, Query(ge=0, description="跳过多少条")] = 0,
) -> POIFeatureCollection:
    total = poi_crud.count_pois(
        db, category=category, district=district, keyword=keyword
    )
    rows = poi_crud.list_pois(
        db,
        category=category,
        district=district,
        keyword=keyword,
        limit=limit,
        offset=offset,
    )
    return POIFeatureCollection(
        features=[POIFeature.from_row(r) for r in rows],
        total=total,
    )

@router.get(
    "/source/{source_id}",
    response_model=POIFeature,
    summary="按高德 source_id 查详情",
)
def get_poi_by_source(
    source_id: str,
    db: Annotated[Session, Depends(get_db)],
) -> POIFeature:
    row = poi_crud.get_poi_by_source_id(db, source_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"没有 source_id={source_id} 的景点")
    return POIFeature.from_row(row)


@router.get(
    "/{poi_id}",
    response_model=POIFeature,
    summary="按数据库主键查单个景点详情",
)
def get_poi(poi_id: int, db: Annotated[Session, Depends(get_db)]) -> POIFeature:
    row = poi_crud.get_poi(db, poi_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"没有 id={poi_id} 的景点")
    return POIFeature.from_row(row)