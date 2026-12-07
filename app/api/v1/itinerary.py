"""行程接口的 HTTP 层：只负责收请求、调 planner、返回结果。

真正的编排逻辑在 app/services/planner.py，
数据结构（也就是契约）在 app/schemas/itinerary.py。
"""

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.schemas.itinerary import ItineraryRequest, ItineraryResponse
from app.services.planner import build_itinerary

router = APIRouter(prefix="/itinerary", tags=["itinerary"])


@router.post(
    "",
    response_model=ItineraryResponse,
    summary="生成行程（模型生成，失败自动降级为规则算法）",
)
def create_itinerary(
    req: ItineraryRequest,
    db: Annotated[Session, Depends(get_db)],
) -> ItineraryResponse:
    """点「生成行程」时前端调这个接口。

    - 模型可用：source = "llm"
    - 没配 key / 网络失败 / 模型乱输出：source = "fallback"，并在 warnings 里说明原因
    - 接口本身不因为 AI 挂了而报错，前端永远能拿到一份行程
    """
    return build_itinerary(db, req)
