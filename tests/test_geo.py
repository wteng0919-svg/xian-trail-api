"""geo_optimizer 的纯函数测试：不碰数据库，跑得飞快。

这些是路线质量的底线：点不能丢、不能重复、同样的输入必须得到同样的路线。
"""

import math

from app.services import geo_optimizer as geo

# 钟楼 -> 大雁塔
ZHONGLOU = (108.9450, 34.2610)
DAYANTA = (108.9642, 34.2186)


def test_haversine_known_distance() -> None:
    """钟楼到大雁塔直线约 4~5 km，不是 0 也不能大得离谱。"""
    d = geo.haversine_km(ZHONGLOU, DAYANTA)
    assert 4.0 < d < 6.0


def test_haversine_is_symmetric() -> None:
    assert math.isclose(
        geo.haversine_km((108.9, 34.2), (109.2, 34.4)),
        geo.haversine_km((109.2, 34.4), (108.9, 34.2)),
    )


def test_haversine_same_point_is_zero() -> None:
    assert geo.haversine_km(ZHONGLOU, ZHONGLOU) < 1e-9


def test_plan_days_covers_every_point_exactly_once() -> None:
    coords = [(108.90 + i * 0.01, 34.20 + (i % 4) * 0.005) for i in range(11)]
    groups = geo.plan_days(coords, 3)

    flat = sorted(i for group in groups for i in group)
    assert flat == list(range(len(coords)))
    assert len(groups) == 3


def test_plan_days_more_days_than_points() -> None:
    """天数比景点多时，最多一天一个，不能返回空组。"""
    coords = [(108.9, 34.2), (109.0, 34.3)]
    groups = geo.plan_days(coords, 5)

    assert len(groups) == 2
    assert sorted(i for g in groups for i in g) == [0, 1]
    assert all(group for group in groups)


def test_plan_days_empty_input() -> None:
    assert geo.plan_days([], 3) == []


def test_plan_days_keeps_city_and_suburb_apart() -> None:
    """5 个市区点 + 3 个临潼点分两天：切点不能落在两个地理簇中间。

    固定容量（4/4）会切出「市区 4 个 + 临潼 3 个 + 大雁塔」这种组合，
    白白多跑 30 公里；动态规划应该给出 5/3 的分法。
    """
    city = [(108.94 + i * 0.006, 34.25 + i * 0.001) for i in range(5)]
    lintong = [(109.21, 34.36), (109.25, 34.38), (109.28, 34.39)]
    coords = city + lintong

    groups = geo.plan_days(coords, 2)
    assert len(groups) == 2

    for group in groups:
        has_city = any(i < 5 for i in group)
        has_lintong = any(i >= 5 for i in group)
        assert not (has_city and has_lintong), f"两天分界切错了：{groups}"


def test_order_route_keeps_all_points() -> None:
    coords = [(108.90 + i * 0.02, 34.20) for i in range(6)]
    route = geo.order_route(coords, list(range(6)))

    assert sorted(route) == list(range(6))


def test_order_route_is_deterministic() -> None:
    coords = [(108.90 + i * 0.02, 34.20 + (i % 3) * 0.01) for i in range(7)]
    assert geo.order_route(coords, list(range(7))) == geo.order_route(
        coords, list(range(7))
    )


def test_order_route_not_worse_than_shuffled() -> None:
    """一条直线上的点被打乱顺序给进去，排完的总里程应该更短。"""
    coords = [(108.90 + i * 0.01, 34.20) for i in range(6)]
    shuffled = [0, 3, 1, 5, 2, 4]

    route = geo.order_route(coords, shuffled)
    assert geo.route_km(coords, route) <= geo.route_km(coords, shuffled) + 1e-9


def test_travel_minutes_clamps() -> None:
    assert geo.travel_minutes(0) == 0
    assert geo.travel_minutes(0.5) == 10        # 最短 10 分钟
    assert geo.travel_minutes(1000) == 60       # 最长 60 分钟
    assert geo.travel_minutes(5) == 10          # 5km / 25kmh = 12min -> 10


def test_minutes_to_clock_wraps_at_midnight() -> None:
    assert geo.minutes_to_clock(9 * 60) == "09:00"
    assert geo.minutes_to_clock(9 * 60 + 125) == "11:05"
    assert geo.minutes_to_clock(24 * 60 + 30) == "00:30"


def test_cluster_days_covers_every_point_exactly_once() -> None:
    """聚类版本当前没接进主流程，但它是公开函数，别悄悄坏掉。"""
    coords = [(108.90 + i * 0.01, 34.20 + (i % 5) * 0.005) for i in range(10)]
    groups = geo.cluster_days(coords, 3)

    flat = sorted(i for group in groups for i in group)
    assert flat == list(range(len(coords)))
