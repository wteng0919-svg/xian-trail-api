"""行程接口的契约。分两组：用户请求 / 最终响应。

模型内部用的结构（挑点结果）放在 app/services/planner.py，
因为那是"实现细节"，不对外，也不该被别的模块引用。
"""

from typing import Literal

from pydantic import BaseModel, Field


# ---------- 1. 用户请求 ----------
class ItineraryRequest(BaseModel):
    days: int = Field(ge=1, le=7, description="游玩天数 1-7")
    preferences: list[str] = Field(default_factory=list, description="偏好分类，如 history/museum")
    pace: Literal["relaxed", "normal", "packed"] = Field("normal", description="节奏")
    must_visit: list[str] = Field(default_factory=list, description="必去的景点名（可模糊）")
    include_keywords: list[str] = Field(
        default_factory=list,
        description="景点名必须包含其一（OR），如 ['寺']",
    )
    exclude_keywords: list[str] = Field(
        default_factory=list,
        description="景点名命中任一即排除（AND NOT），如 ['清真','观','宫']",
    )


class ReplanRequest(BaseModel):
    """「就这几处，帮我排顺一点」：只给景点，不给偏好。"""

    poi_ids: list[int] = Field(
        min_length=1, max_length=50, description="要重排的景点 id（一般直接取当前行程里的）"
    )
    days: int = Field(ge=1, le=7, description="分成几天")
    pace: Literal["relaxed", "normal", "packed"] = Field(
        "normal", description="节奏，用来提示「每天塞了多少个」"
    )


# ---------- 2. 最终响应 ----------
class POIBrief(BaseModel):
    """给前端画图用的最小景点信息，坐标来自数据库，不是模型。"""

    id: int
    source_id: str | None = None
    name: str
    category: str
    district: str | None = None
    rating: float | None = None
    heat: int | None = None
    lng: float
    lat: float


class ItineraryItem(BaseModel):
    order: int
    start_time: str | None = None
    duration_min: int | None = None
    reason: str | None = None
    poi: POIBrief


class ItineraryDay(BaseModel):
    day: int
    title: str | None = None
    items: list[ItineraryItem]


class ItineraryResponse(BaseModel):
    source: Literal["llm", "fallback", "replan"] = Field(
        description="行程来源：模型挑点 / 规则兜底 / 纯几何重排"
    )
    days: int
    preferences: list[str]
    summary: str | None = None
    itinerary: list[ItineraryDay]
    warnings: list[str] = Field(default_factory=list)
