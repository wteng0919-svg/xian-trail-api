"""字典类接口的契约：只描述"有哪些值、各有多少个"。"""

from pydantic import BaseModel


class CategoryCount(BaseModel):
    id: str
    count: int


class DistrictCount(BaseModel):
    name: str
    count: int