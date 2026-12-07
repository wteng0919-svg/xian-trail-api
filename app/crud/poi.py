"""POI 数据访问层：只和数据库打交道，不碰 HTTP、不碰 FastAPI。"""

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.poi import POI

# 每一列都必须在这里出现，否则 POIFeature.from_row 会 AttributeError
_COLUMNS = (
    POI.id,
    POI.source_id,
    POI.name,
    POI.category,
    POI.district,
    POI.rating,
    POI.heat,
    POI.featured,
    POI.description,
    POI.address,
    POI.open_time,
    POI.tel,
    POI.type_label,
    func.ST_AsGeoJSON(POI.geom, 6).label("geojson"),
)

_PLANNER_COLUMNS = (
    POI.id,
    POI.source_id,
    POI.name,
    POI.category,
    POI.district,
    POI.rating,
    POI.heat,
    func.ST_X(POI.geom).label("lng"),
    func.ST_Y(POI.geom).label("lat"),
)


def _filters(
    category: str | None, district: str | None, keyword: str | None
) -> list[Any]:
    """筛选条件只写一遍，列表查询和计数共用，避免两边慢慢漂移。"""
    conds: list[Any] = []
    if category:
        conds.append(POI.category == category)
    if district:
        conds.append(POI.district == district)
    if keyword:
        conds.append(POI.name.ilike(f"%{keyword}%"))
    return conds


def count_pois(
    db: Session,
    *,
    category: str | None = None,
    district: str | None = None,
    keyword: str | None = None,
) -> int:
    stmt = select(func.count(POI.id)).where(*_filters(category, district, keyword))
    return db.execute(stmt).scalar_one()


def list_pois(
    db: Session,
    *,
    category: str | None = None,
    district: str | None = None,
    keyword: str | None = None,
    limit: int = 500,
    offset: int = 0,
):
    stmt = (
        select(*_COLUMNS)
        .where(*_filters(category, district, keyword))
        .order_by(POI.heat.desc().nulls_last(), POI.id)
        .limit(limit)
        .offset(offset)
    )
    return db.execute(stmt).all()

def recall_for_planner(
    db: Session,
    *,
    categories: list[str] | None = None,
    limit: int = 40,
):
    """召回候选景点：按热度取前 N，可按分类过滤。"""
    stmt = select(*_PLANNER_COLUMNS)
    if categories:
        stmt = stmt.where(POI.category.in_(categories))
    stmt = stmt.order_by(POI.heat.desc().nulls_last(), POI.id).limit(limit)
    return db.execute(stmt).all()


def get_pois_by_ids(db: Session, ids: list[int]):
    """按 id 批量取。模型给的 id 在这里被验证真伪。"""
    if not ids:
        return []
    stmt = select(*_PLANNER_COLUMNS).where(POI.id.in_(ids))
    return db.execute(stmt).all()

def get_poi(db: Session, poi_id: int):
    """按主键取一行。返回 None 表示不存在——不存在不是异常，是正常结果。"""
    return db.execute(select(*_COLUMNS).where(POI.id == poi_id)).first()


def get_poi_by_source_id(db: Session, source_id: str):
    return db.execute(select(*_COLUMNS).where(POI.source_id == source_id)).first()