"""行程编排：召回 → 提示词 → 调模型 → 解析 → 回查 → 兜底。"""

import json
import logging
import re

from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.crud import poi as poi_crud
from app.schemas.itinerary import (
    ItineraryDay,
    ItineraryItem,
    ItineraryRequest,
    ItineraryResponse,
    LLMPlan,
    POIBrief,
)

logger = logging.getLogger(__name__)

PER_DAY_STOPS = {"relaxed": 3, "normal": 4, "packed": 5}

SYSTEM_PROMPT = """你是西安本地的资深行程规划师，熟悉每个景点的位置、开放时间和游玩时长。

你必须遵守：
1. 只能从用户给出的候选清单里挑景点，严禁编造清单外的景点，也严禁编造 poi_id。
2. 每天安排 3-5 个景点，按地理邻近分组，同一天不要跨越太远的区县（例如临潼和鄠邑不要放同一天）。
3. 需要门票、闭馆早、路程远的景点安排在上午；夜景类（不夜城、城墙夜景）安排在傍晚。
4. 每个 stop 的 duration_min 必须在 30 到 480 之间。
5. 只输出 JSON，不要 markdown 代码块，不要任何解释文字。

输出 JSON 结构：
{
  "summary": "一句话总述这份行程的思路",
  "days": [
    {
      "day": 1,
      "title": "当天主题，如 城墙内老城",
      "stops": [
        {"poi_id": 26, "start_time": "09:00", "duration_min": 150, "reason": "理由，20 字内"}
      ]
    }
  ]
}"""


def build_itinerary(db: Session, req: ItineraryRequest) -> ItineraryResponse:
    warnings: list[str] = []
    per_day = PER_DAY_STOPS[req.pace]
    limit = min(req.days * per_day * 3, 40)

    candidates = poi_crud.recall_for_planner(
        db, categories=req.preferences or None, limit=limit
    )
    if not candidates and req.preferences:
        warnings.append("偏好分类没有匹配景点，已按热度推荐")
        candidates = poi_crud.recall_for_planner(db, limit=limit)
    if not candidates:
        return ItineraryResponse(
            source="fallback", days=req.days, preferences=req.preferences,
            itinerary=[], warnings=["数据库里没有可用景点"],
        )

    if settings.llm_enabled and not settings.force_fallback:
        try:
            raw = _call_llm(req, candidates)
            plan = _parse_plan(raw)
            merged = _merge_plan(db, plan, warnings)
            if merged:
                return ItineraryResponse(
                    source="llm", days=req.days, preferences=req.preferences,
                    summary=plan.summary, itinerary=merged, warnings=warnings,
                )
            warnings.append("模型返回的行程没有可用景点，已降级")
        except (ValidationError, ValueError, KeyError) as exc:
            warnings.append(f"模型输出解析失败，已降级（{type(exc).__name__}）")
            logger.warning("解析失败：%s", exc)
        except Exception as exc:  # 含 LLMError，网络/限流/鉴权
            warnings.append(f"AI 调用失败，已降级（{type(exc).__name__}）")
            logger.warning("AI 调用失败：%s", exc)

    return _fallback(db, req, candidates, warnings, per_day)


# ---------------- 内部实现 ----------------

def _call_llm(req: ItineraryRequest, candidates) -> str:
    from app.services import llm  # 延迟导入，便于测试打桩

    lines = [
        f"{r.id} | {r.name} | {r.category} | {r.district or '未知'} | "
        f"评分{r.rating or '-'} | 热度{r.heat or '-'}"
        for r in candidates
    ]
    user = (
        f"游玩天数：{req.days} 天\n"
        f"节奏：{req.pace}（{'每天3个' if req.pace == 'relaxed' else '每天4个' if req.pace == 'normal' else '每天5个'}）\n"
        f"偏好：{'、'.join(req.preferences) if req.preferences else '不限'}\n"
        f"必去：{'、'.join(req.must_visit) if req.must_visit else '无'}\n\n"
        f"候选景点（格式：id | 名称 | 分类 | 区县 | 评分 | 热度）：\n"
        + "\n".join(lines)
        + "\n\n请按系统提示的 JSON 结构输出。"
    )
    return llm.chat_json(SYSTEM_PROMPT, user, temperature=0.4, max_tokens=3000)


def _parse_plan(text: str) -> LLMPlan:
    """剥掉可能的 ```json 包裹、前后废话，再校验结构。"""
    cleaned = text.strip()
    cleaned = re.sub(r"^```[a-zA-Z]*\s*", "", cleaned)
    cleaned = re.sub(r"\s*```$", "", cleaned)

    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ValueError("响应里找不到 JSON 对象")
    payload = json.loads(cleaned[start : end + 1])
    return LLMPlan.model_validate(payload)


def _brief(row) -> POIBrief:
    return POIBrief(
        id=row.id, source_id=row.source_id, name=row.name, category=row.category,
        district=row.district, rating=row.rating, heat=row.heat,
        lng=float(row.lng), lat=float(row.lat),
    )


def _merge_plan(db: Session, plan: LLMPlan, warnings: list[str]) -> list[ItineraryDay]:
    """把模型给的 id 换成数据库里的真实景点。"""
    wanted = {s.poi_id for d in plan.days for s in d.stops}
    rows = {r.id: r for r in poi_crud.get_pois_by_ids(db, list(wanted))}

    seen: set[int] = set()
    out: list[ItineraryDay] = []
    for day in plan.days:
        items: list[ItineraryItem] = []
        for stop in day.stops:
            row = rows.get(stop.poi_id)
            if row is None:
                warnings.append(f"模型编造了不存在的景点 id={stop.poi_id}，已丢弃")
                continue
            if row.id in seen:
                warnings.append(f"景点「{row.name}」被重复安排，已去重")
                continue
            seen.add(row.id)
            items.append(
                ItineraryItem(
                    order=len(items) + 1, start_time=stop.start_time,
                    duration_min=stop.duration_min, reason=stop.reason,
                    poi=_brief(row),
                )
            )
        if items:
            out.append(ItineraryDay(day=len(out) + 1, title=day.title, items=items))
    return out


def _fallback(db, req, candidates, warnings, per_day) -> ItineraryResponse:
    """规则兜底：按热度挑，尽量把同区县的排在同一天。"""
    warnings.append("本行程由规则算法生成（未调用 AI）")
    pool = list(candidates)
    out: list[ItineraryDay] = []
    for d in range(req.days):
        if not pool:
            break
        pool.sort(key=lambda r: (r.heat or 0), reverse=True)
        anchor = pool[0]
        same = [r for r in pool if r.district == anchor.district]
        rest = [r for r in pool if r.district != anchor.district]
        picked = same[:per_day]
        if len(picked) < per_day:
            picked += rest[: per_day - len(picked)]
        for r in picked:
            pool.remove(r)
        out.append(
            ItineraryDay(
                day=d + 1,
                title=f"{anchor.district or '市区'}一带",
                items=[
                    ItineraryItem(
                        order=i + 1, start_time=None, duration_min=120,
                        reason="按热度与地理邻近推荐", poi=_brief(r),
                    )
                    for i, r in enumerate(picked)
                ],
            )
        )
    return ItineraryResponse(
        source="fallback", days=req.days, preferences=req.preferences,
        summary=None, itinerary=out, warnings=warnings,
    )