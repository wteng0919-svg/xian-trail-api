"""行程接口的契约。分三组：用户请求 / 模型原始输出 / 最终响应。"""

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


# ---------- 2. 模型原始输出（用来校验，不直接对外） ----------
class LLMStop(BaseModel):
    poi_id: int
    start_time: str | None = None
    duration_min: int | None = Field(default=None, ge=30, le=480)
    reason: str | None = None


class LLMDay(BaseModel):
    day: int
    title: str | None = None
    stops: list[LLMStop] = Field(default_factory=list)


class LLMPlan(BaseModel):
    summary: str | None = None
    days: list[LLMDay] = Field(default_factory=list)


# ---------- 3. 最终响应 ----------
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
    source: Literal["llm", "fallback"] = Field(description="行程来源：模型生成 / 规则兜底")
    days: int
    preferences: list[str]
    summary: str | None = None
    itinerary: list[ItineraryDay]
    warnings: list[str] = Field(default_factory=list)