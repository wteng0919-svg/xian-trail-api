"""行程生成：**模型只挑点，顺序交给几何算法**。

这是和旧版最大的区别。旧版让模型直接输出「第几天、几点、什么顺序」，
模型没有距离概念，只能按语义拼故事，结果就是大范围折返跑。

新版分工：

    ┌─ 模型：从候选里挑出「适合一起玩」的 N 个点 + 一句话理由（不管顺序）
    ├─ K-Means / TSP：按真实坐标分天、排序，保证每天是一条走廊
    └─ 时间线：按距离估算车程，从 09:00 顺排，算完再回填每站的到达时间

几何部分全在 geo_optimizer 里，是纯函数，可以单独测。
"""

import logging

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.config import settings
from app.crud import poi as poi_crud
from app.schemas.itinerary import (
    ItineraryDay,
    ItineraryItem,
    ItineraryRequest,
    ItineraryResponse,
    POIBrief,
)
from app.services import geo_optimizer as geo
from app.services import llm

logger = logging.getLogger(__name__)

PER_DAY_STOPS = {"relaxed": 3, "normal": 4, "packed": 5}

DURATION_BY_CATEGORY = {
    "history": 120,
    "museum": 120,
    "religion": 90,
    "nature": 150,
    "park": 90,
    "mall": 90,
    "street": 90,
    "culture": 90,
    "fun": 120,
    "transport": 30,
}

# 一天车程超过这个数就提示
MAX_DAY_KM = 80.0
# 相邻两站超过这个数就提示
MAX_SEGMENT_KM = 30.0
# 收工时间晚于此就提示
LATE_HOUR = 20

SELECT_PROMPT = """你是西安本地的行程策划。

任务：从用户给的候选景点里，挑出适合这次旅行的一批点。

规则：
1. 你只负责「挑哪些点」，**不要排序、不要分配天数、不要写时间**。
2. 只能选候选清单里的景点，严禁编造不在清单里的 poi_id。
3. 优先选地里彼此不太远的点，避免把城市两端混在一起。
4. 为每个点写一句不超过 25 字的推荐理由。
5. 只输出 JSON，不要代码块，不要解释：
{"summary": "一句话说明这次挑选的思路", "picked": [{"poi_id": 26, "reason": "理由"}]}"""


class PickedPOI(BaseModel):
    poi_id: int
    reason: str | None = Field(default=None, max_length=80)


class Selection(BaseModel):
    summary: str | None = None
    picked: list[PickedPOI] = Field(default_factory=list)


# ------------------------------------------------------------------ 主流程


def build_itinerary(db: Session, req: ItineraryRequest) -> ItineraryResponse:
    per_day = PER_DAY_STOPS.get(req.pace, 4)
    target = max(1, req.days * per_day)
    warnings: list[str] = []

    recall_kwargs = {
        "include_keywords": getattr(req, "include_keywords", None) or None,
        "exclude_keywords": getattr(req, "exclude_keywords", None) or None,
    }

    candidates = poi_crud.recall_for_planner(
        db,
        categories=req.preferences or None,
        limit=min(target * 5, 60),
        **recall_kwargs,
    )

    if not candidates and req.preferences:
        warnings.append("偏好分类没有匹配景点，已按热度推荐")
        # 只放宽「分类」这一个条件；关键词过滤必须保留，
        # 否则用户明确排除的景点（比如「不要清真寺」）会被重新放回来。
        candidates = poi_crud.recall_for_planner(
            db, limit=min(target * 5, 60), **recall_kwargs
        )

    if not candidates:
        warnings.append("数据库里没有可用景点")
        if recall_kwargs["include_keywords"] or recall_kwargs["exclude_keywords"]:
            warnings.append("关键词过滤后没有匹配景点，建议放宽关键词")
        return ItineraryResponse(
            source="fallback",
            days=req.days,
            preferences=req.preferences,
            itinerary=[],
            warnings=warnings,
        )

    # ---------- 1. 模型挑点（不排序） ----------
    chosen, reasons, summary, used_llm = _pick(
        db, req, candidates, target, warnings
    )

    # ---------- 2. 必去补位 ----------
    chosen = _apply_must_visit(db, chosen, req.must_visit, target, warnings)

    if not chosen:
        warnings.append("没有可用的景点")
        return ItineraryResponse(
            source="fallback",
            days=req.days,
            preferences=req.preferences,
            itinerary=[],
            warnings=warnings,
        )

    # ---------- 3. 空间分天 + TSP 排序 ----------
    coords = [(float(row.lng), float(row.lat)) for row in chosen]
    groups = geo.plan_days(coords, req.days)

    days: list[ItineraryDay] = []
    total_km = 0.0

    for index, group in enumerate(groups):
        day, day_km = _build_day(
            chosen, coords, group, index + 1, reasons, warnings
        )
        days.append(day)
        total_km += day_km

    if len(days) < req.days:
        warnings.append(f"景点数量不够，实际只排了 {len(days)} 天")

    if summary is None:
        summary = (
            f"按真实坐标把 {len(chosen)} 个景点分成 {len(days)} 天，"
            f"每天顺路走完，全程约 {total_km:.0f} km。"
        )

    return ItineraryResponse(
        source="llm" if used_llm else "fallback",
        days=len(days),
        preferences=req.preferences,
        summary=summary,
        itinerary=days,
        warnings=warnings,
    )


# ------------------------------------------------------------------ 挑点


def _pick(db, req, candidates, target, warnings):
    by_id = {row.id: row for row in candidates}

    if settings.llm_enabled and not settings.force_fallback:
        try:
            selection = _select_with_llm(req, candidates, target)
            picked = [
                p for p in selection.picked if p.poi_id in by_id
            ][:target]

            if picked:
                chosen = [by_id[p.poi_id] for p in picked]
                reasons = {p.poi_id: p.reason for p in picked if p.reason}
                return chosen, reasons, selection.summary, True

            warnings.append("模型没选出有效景点，已按热度推荐")
        except Exception as exc:  # 网络 / 限流 / JSON 不合规
            logger.warning("筛选失败：%s", exc)
            warnings.append(f"AI 筛选失败（{type(exc).__name__}），已按热度推荐")

    return _top_by_heat(candidates, target), {}, None, False


def _select_with_llm(req, candidates, target) -> Selection:
    lines = [
        f"{row.id} | {row.name} | {row.category} | {row.district or '未知'} | "
        f"{row.type_label or '-'} | 热度{row.heat or '-'}"
        for row in candidates
    ]

    hint = []
    if getattr(req, "include_keywords", None):
        hint.append(f"名字必须包含：{'、'.join(req.include_keywords)}")
    if getattr(req, "exclude_keywords", None):
        hint.append(f"名字不得包含：{'、'.join(req.exclude_keywords)}")
    if req.must_visit:
        hint.append(f"必须选中：{'、'.join(req.must_visit)}")

    user = (
        f"天数：{req.days}\n"
        f"每天大约：{target // max(req.days, 1)} 个点\n"
        f"偏好：{'、'.join(req.preferences) or '不限'}\n"
        + ("\n".join(hint) + "\n" if hint else "")
        + f"\n请挑出正好 {target} 个景点。\n\n候选（id | 名称 | 分类 | 区县 | 细分标签 | 热度）：\n"
        + "\n".join(lines)
    )

    raw = llm.chat_json(SELECT_PROMPT, user, temperature=0.3, max_tokens=1500)
    return Selection.model_validate(_loads_lenient(raw))


def _top_by_heat(candidates, target):
    ordered = sorted(candidates, key=lambda row: (row.heat or 0), reverse=True)
    return ordered[:target]


def _loads_lenient(text: str) -> dict:
    """模型偶尔会包一层 ```json，或者前后带废话。"""
    import json
    import re

    cleaned = (text or "").strip()
    cleaned = re.sub(r"^```[a-zA-Z]*\s*", "", cleaned)
    cleaned = re.sub(r"\s*```$", "", cleaned)

    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("响应里找不到 JSON 对象")

    return json.loads(cleaned[start : end + 1])


def _apply_must_visit(db, chosen, must_visit, target, warnings):
    """用户点名的景点必须出现，哪怕模型没挑。

    每个名字只补一个最像的景点（"大雁塔" 补 "大雁塔·大慈恩寺"），
    名额满了就挤掉热度最低的普通景点，而不是把库里所有同名点位都塞进来。
    """
    if not must_visit:
        return chosen

    planned_names = [row.name for row in chosen]
    missing = [
        name
        for name in must_visit
        if not any(name in planned_name for planned_name in planned_names)
    ]
    if not missing:
        return chosen

    rows = poi_crud.find_by_names(db, missing)
    existing_ids = {row.id for row in chosen}
    result = list(chosen)

    for name in missing:
        best = _best_match(rows, name)
        if best is None:
            warnings.append(f"必去景点「{name}」在库里没有匹配，已跳过")
            continue
        if best.id in existing_ids:
            warnings.append(f"必去景点「{name}」已经排在行程里")
            continue

        # 名额满了就挤掉热度最低、且本身不是必去的那个
        if len(result) >= target:
            droppable = [
                r for r in result
                if not any(mv in r.name for mv in must_visit)
            ]
            if not droppable:
                warnings.append(f"名额已满，必去景点「{best.name}」没能加入")
                continue
            victim = min(droppable, key=lambda r: (r.heat or 0))
            result.remove(victim)
            existing_ids.discard(victim.id)
            warnings.append(f"为了安排「{best.name}」，已移出「{victim.name}」")

        result.append(best)
        existing_ids.add(best.id)
        warnings.append(f"「{best.name}」是必去景点，已强制加入")

    return result


def _best_match(rows, name: str):
    """在候选行里挑一个最像的：精确 > 前缀 > 包含，同级比热度。"""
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


# ------------------------------------------------------------------ 组装一天


def _build_day(rows, coords, group, day_number, reasons, warnings):
    """组装一天，返回 (ItineraryDay, 当天车程 km)。"""
    # plan_days 出来的已经是 TSP 顺序；这里再跑一次是幂等的，也能兜住直接传簇的情况
    route = geo.order_route(coords, group) if len(group) > 2 else list(group)

    cursor = 9 * 60
    items: list[ItineraryItem] = []
    total_km = 0.0
    previous = None

    for order, index in enumerate(route, start=1):
        row = rows[index]

        if previous is not None:
            km = geo.haversine_km(coords[previous], coords[index])
            total_km += km
            cursor += geo.travel_minutes(km)

            if km > MAX_SEGMENT_KM:
                warnings.append(
                    f"第 {day_number} 天：「{rows[previous].name}」到「{row.name}」"
                    f"相距 {km:.0f} km，已经是最近的可选顺序"
                )

        duration = DURATION_BY_CATEGORY.get(row.category, 90)

        items.append(
            ItineraryItem(
                order=order,
                start_time=geo.minutes_to_clock(cursor),
                duration_min=duration,
                reason=reasons.get(row.id) or "按最短路线顺序安排",
                poi=_brief(row),
            )
        )

        cursor += duration
        previous = index

    if total_km > MAX_DAY_KM:
        warnings.append(
            f"第 {day_number} 天总车程约 {total_km:.0f} km，考虑拆成两天"
        )

    if cursor > LATE_HOUR * 60:
        warnings.append(
            f"第 {day_number} 天预计 {geo.minutes_to_clock(cursor)} 结束，行程偏满"
        )

    district = _dominant_district([rows[i] for i in route])

    return (
        ItineraryDay(
            day=day_number,
            title=f"{district}一日" if district else f"第 {day_number} 天",
            items=items,
        ),
        total_km,
    )


def _dominant_district(rows) -> str | None:
    counts: dict[str, int] = {}
    for row in rows:
        if row.district:
            counts[row.district] = counts.get(row.district, 0) + 1

    if not counts:
        return None

    return max(counts.items(), key=lambda pair: pair[1])[0]


def _brief(row) -> POIBrief:
    return POIBrief(
        id=row.id,
        source_id=row.source_id,
        name=row.name,
        category=row.category,
        district=row.district,
        rating=row.rating,
        heat=row.heat,
        lng=float(row.lng),
        lat=float(row.lat),
    )
