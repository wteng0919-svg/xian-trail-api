"""分享接口的契约。"""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class TripCreate(BaseModel):
    payload: dict[str, Any] = Field(description="前端生成的整份行程 JSON")


class TripCreated(BaseModel):
    code: str
    url_path: str = Field(description="相对路径，前端拼上 origin 即可分享")


class TripDetail(BaseModel):
    code: str
    payload: dict[str, Any]
    created_at: datetime
