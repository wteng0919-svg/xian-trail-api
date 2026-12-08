"""行程接口的 HTTP 层：只负责收请求、调 service、返回结果。

真正的逻辑在：
- app/services/planner.py    —— 生成（模型挑点 + 几何排序）
- app/services/replanner.py  —— 重排（纯几何，不调模型）
数据结构在 app/schemas/itinerary.py。
"""

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.schemas.itinerary import (
    ItineraryRequest,
    ItineraryResponse,
    ReplanRequest,
)
from app.services import replanner
from app.services.planner import build_itinerary

router = APIRouter(prefix="/itinerary", tags=["itinerary"])


@router.post(
    "",
    response_model=ItineraryResponse,
    summary="生成行程（模型挑点 + 几何排序，失败自动降级）",
)
def create_itinerary(
    req: ItineraryRequest,
    db: Annotated[Session, Depends(get_db)],
) -> ItineraryResponse:
    """点「生成行程」时前端调这个接口。

    - 模型可用：source = "llm"（挑点由模型，顺序和时刻由几何算法）
    - 没配 key / 网络失败 / 模型乱输出：source = "fallback"，warnings 里说明原因
    - 接口本身不因为 AI 挂了而报错，前端永远能拿到一份行程
    """
    return build_itinerary(db, req)


@router.post(
    "/replan",
    response_model=ItineraryResponse,
    summary="把已选景点按最短路线重排（纯几何，不调模型）",
)
def replan_itinerary(
    req: ReplanRequest,
    db: Annotated[Session, Depends(get_db)],
) -> ItineraryResponse:
    """「就这几处，帮我排顺一点」。

    不调用大模型：用户景点集合已经定了，只需要一个不折返的顺序，
    几何算法是确定性的，同样的输入永远得到同样的路线。
    """
    return replanner.replan(db, req.poi_ids, req.days, req.pace)
