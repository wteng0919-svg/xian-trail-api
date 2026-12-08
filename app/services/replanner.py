"""行程重排：用户已经定了景点集合，只做空间优化。

这里**不调用大模型**。用户要的是「别折返」，模型对距离没有概念，
再让它排一次只会引入新的不确定性，还多花 10 秒。
几何算法是确定性的：同样的输入，永远得到同样的路线。
"""

from sqlalchemy.orm import Session

from app.crud import poi as poi_crud
from app.schemas.itinerary import ItineraryResponse
from app.services import geo_optimizer as geo
from app.services.planner import PER_DAY_STOPS, _build_day


def replan(
    db: Session,
    poi_ids: list[int],
    days: int,
    pace: str = "normal",
) -> ItineraryResponse:
    days = max(1, days)
    rows = poi_crud.get_pois_by_ids(db, poi_ids)
    warnings: list[str] = []

    if not rows:
        return ItineraryResponse(
            source="replan",
            days=days,
            preferences=[],
            itinerary=[],
            warnings=["这些景点在库里都找不到"],
        )

    per_day = PER_DAY_STOPS.get(pace, 4)
    if len(rows) > per_day * days:
        warnings.append(
            f"{len(rows)} 个景点分 {days} 天，平均每天超过 {per_day} 个，"
            f"建议多给一两天"
        )

    coords = [(float(row.lng), float(row.lat)) for row in rows]
    groups = geo.plan_days(coords, days)

    itinerary = []
    for index, group in enumerate(groups, start=1):
        day, _ = _build_day(rows, coords, group, index, {}, warnings)
        itinerary.append(day)

    return ItineraryResponse(
        source="replan",
        days=len(itinerary),
        preferences=[],
        summary=(
            f"在 {len(rows)} 个景点之间按最短路线重排，"
            f"分成 {len(itinerary)} 天，每天的相邻两站都是顺路的。"
        ),
        itinerary=itinerary,
        warnings=warnings,
    )
