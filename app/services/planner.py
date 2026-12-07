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

    recall_kwargs = {
        "include_keywords": req.include_keywords or None,
        "exclude_keywords": req.exclude_keywords or None,
    }

    candidates = poi_crud.recall_for_planner(
        db, categories=req.preferences or None, limit=limit, **recall_kwargs
    )
    if not candidates and req.preferences:
        warnings.append("偏好分类没有匹配景点，已按热度推荐")
        # 只放宽「分类」这一个条件；关键词过滤必须保留，
        # 否则用户明确排除的景点（比如「不要清真寺」）会被重新放回来。
        candidates = poi_crud.recall_for_planner(db, limit=limit, **recall_kwargs)
    if not candidates:
        warnings.append("数据库里没有可用景点")
        if req.include_keywords or req.exclude_keywords:
            warnings.append("关键词过滤后没有匹配景点，建议放宽关键词")
        return ItineraryResponse(
            source="fallback", days=req.days, preferences=req.preferences,
            itinerary=[], warnings=warnings,
        )

    if settings.llm_enabled and not settings.force_fallback:
        try:
            raw = _call_llm(req, candidates)
            plan = _parse_plan(raw)
            merged = _merge_plan(
                db, plan, warnings, allowed_ids={r.id for r in candidates}
            )
            if merged:
                merged = _enforce_must_visit(db, merged, req.must_visit, warnings)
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

    result = _fallback(db, req, candidates, warnings, per_day)
    # 兜底路径也要守「必去」这条硬约束：AI 一挂，必去景点不能跟着丢。
    # 注意这里传的是 result.warnings 而不是局部 warnings —— Pydantic 构造响应时
    # 会把列表复制一份，往原列表 append 是写不进响应的。
    result.itinerary = _enforce_must_visit(
        db, result.itinerary, req.must_visit, result.warnings
    )
    return result


# ---------------- 内部实现 ----------------

def _call_llm(req: ItineraryRequest, candidates) -> str:
    from app.services import llm  # 延迟导入，便于测试打桩

    lines = [
        f"{r.id} | {r.name} | {r.category} | {r.district or '未知'} | "
        f"{r.type_label or '-'} | 评分{r.rating or '-'} | 热度{r.heat or '-'}"
        for r in candidates
    ]

    # 把「精准偏好 / 排除 / 必去」翻译成模型的硬性要求，放在候选清单前面
    extra: list[str] = []
    if req.include_keywords:
        extra.append(f"名字必须包含：{'、'.join(req.include_keywords)}")
    if req.exclude_keywords:
        extra.append(f"名字不得包含：{'、'.join(req.exclude_keywords)}")
    if req.must_visit:
        extra.append(f"必须安排：{'、'.join(req.must_visit)}（少一个都算不合格）")
    extra_block = ("\n".join(extra) + "\n") if extra else ""

    user = (
        f"游玩天数：{req.days} 天\n"
        f"节奏：{req.pace}（{'每天3个' if req.pace == 'relaxed' else '每天4个' if req.pace == 'normal' else '每天5个'}）\n"
        f"偏好：{'、'.join(req.preferences) if req.preferences else '不限'}\n"
        f"必去：{'、'.join(req.must_visit) if req.must_visit else '无'}\n"
        + extra_block
        + "\n候选景点（格式：id | 名称 | 分类 | 区县 | 细分标签 | 评分 | 热度）：\n"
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


def _merge_plan(
    db: Session,
    plan: LLMPlan,
    warnings: list[str],
    allowed_ids: set[int] | None = None,
) -> list[ItineraryDay]:
    """把模型给的 id 换成数据库里的真实景点。

    allowed_ids 是这次召回出来的候选集合。只校验 id「存在」是不够的：
    模型完全可能挑一个库里真实、但被分类/关键词过滤掉的景点
    （比如用户说「只看寺」，它塞一个兵马俑进来）。候选集外的 id 一律丢弃。
    """
    wanted = {s.poi_id for d in plan.days for s in d.stops}

    outside: set[int] = set()
    if allowed_ids is not None:
        outside = wanted - allowed_ids
        if outside:
            warnings.append(
                f"模型选了候选清单外的景点 id={sorted(outside)}，已丢弃"
            )
        wanted -= outside

    rows = {r.id: r for r in poi_crud.get_pois_by_ids(db, list(wanted))}

    seen: set[int] = set()
    out: list[ItineraryDay] = []
    for day in plan.days:
        items: list[ItineraryItem] = []
        for stop in day.stops:
            if stop.poi_id in outside:      # 上面已经统一提示过，这里静静跳过
                continue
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


def _enforce_must_visit(
    db: Session,
    days: list[ItineraryDay],
    must_visit: list[str],
    warnings: list[str],
) -> list[ItineraryDay]:
    """「必去」是硬约束：模型没排的，这里补进第一天。

    匹配分两步：
    1. 先看已经排进去的景点名，做包含匹配（"大雁塔" 能命中 "大雁塔·大慈恩寺"）；
    2. 没排上的回库找，每个名字只补一个最像的（精确 > 前缀 > 包含，同级比热度），
       而不是把库里所有名字含该词的点位全塞进去。
    """
    if not must_visit or not days:
        return days

    planned_names = [item.poi.name for day in days for item in day.items]
    missing = [
        name
        for name in must_visit
        if not any(name in planned_name for planned_name in planned_names)
    ]
    if not missing:
        return days

    rows = poi_crud.find_by_names(db, missing)
    if not rows:
        warnings.append(f"必去景点没在库里找到：{'、'.join(missing)}")
        return days

    existing_ids = {item.poi.id for day in days for item in day.items}
    first = days[0]

    for name in missing:
        best = _best_match(rows, name)
        if best is None:
            warnings.append(f"必去景点「{name}」在库里没有匹配，已跳过")
            continue
        if best.id in existing_ids:
            warnings.append(f"必去景点「{name}」已按其它名字排在行程里，不重复添加")
            continue

        first.items.append(
            ItineraryItem(
                order=len(first.items) + 1,
                start_time=None,
                duration_min=120,
                reason="你指定的必去景点",
                poi=_brief(best),
            )
        )
        existing_ids.add(best.id)
        warnings.append(f"「{best.name}」模型没排，已强制加入第一天")

    return days


def _best_match(rows, name: str):
    """在候选行里挑一个最像的：精确 > 前缀 > 包含，同级别比热度。"""
    matched = [r for r in rows if name in (r.name or "")]
    if not matched:
        return None

    def rank(row) -> tuple[int, int]:
        if row.name == name:
            level = 0
        elif row.name.startswith(name):
            level = 1
        else:
            level = 2
        return (level, -(row.heat or 0))

    return min(matched, key=rank)