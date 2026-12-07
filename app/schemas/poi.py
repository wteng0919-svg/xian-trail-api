"""POI 的接口契约。

这层描述「接口长什么样」，不是「表长什么样」——
表的定义在 app/models/poi.py，两者故意分开。
"""

import json
from typing import Any, Literal

from pydantic import BaseModel, Field


class POIProperties(BaseModel):
    """GeoJSON Feature 的 properties：前端能拿到的全部属性。"""

    id: int = Field(description="数据库自增主键，详情接口 /pois/{id} 用它")
    source_id: str | None = Field(default=None, description="高德原始 ID")
    name: str
    category: str
    district: str | None = None
    rating: float | None = None
    heat: int | None = None
    featured: bool = False
    description: str | None = None
    address: str | None = None
    open_time: str | None = None
    tel: str | None = None
    type_label: str | None = None


class PointGeometry(BaseModel):
    type: Literal["Point"] = "Point"
    coordinates: tuple[float, float] = Field(
        description="[经度, 纬度]。GeoJSON 是经度在前，跟「纬度, 经度」的直觉相反"
    )


class POIFeature(BaseModel):
    type: Literal["Feature"] = "Feature"
    id: str = Field(description="Feature 的 id，用 source_id 以兼容前端已有数据")
    geometry: PointGeometry
    properties: POIProperties

    @classmethod
    def from_row(cls, row: Any) -> "POIFeature":
        """把 crud 返回的一行（含 geojson 字符串）转成 Feature。"""
        return cls(
            id=row.source_id or str(row.id),
            geometry=PointGeometry(**json.loads(row.geojson)),
            properties=POIProperties(
                id=row.id,
                source_id=row.source_id,
                name=row.name,
                category=row.category,
                district=row.district,
                rating=row.rating,
                heat=row.heat,
                featured=row.featured,
                description=row.description,
                address=row.address,
                open_time=row.open_time,
                tel=row.tel,
                type_label=row.type_label,
            ),
        )


class POIFeatureCollection(BaseModel):
    type: Literal["FeatureCollection"] = "FeatureCollection"
    features: list[POIFeature]
    total: int = Field(description="符合筛选条件的总条数，不受 limit 影响")