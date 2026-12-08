"""空间路线优化：把「一组景点」排成「几天 + 每天一个不顺路的顺序」。

设计约束：
- 只用标准库（math），不引入 scipy / numpy —— 省得为了一个 TSP 装 200MB
- 输入输出都是「下标」，不碰 ORM 对象，便于单独测试
- 全部确定性（无随机数），同样的输入永远得到同样的路线

坐标一律是 (lng, lat)，单位度，EPSG:4326。
"""

from __future__ import annotations

import math

# 西安市中心的粗略位置（钟楼），用作「当天从哪里出发」的参照
CITY_CENTER = (108.9450, 34.2610)

EARTH_RADIUS_KM = 6371.0088


def haversine_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    """球面距离。经纬度不能直接算欧氏距离——在西安这个纬度，1° 经度只有 0.83° 纬度那么长。"""
    lng1, lat1 = map(math.radians, a)
    lng2, lat2 = map(math.radians, b)

    dlng = lng2 - lng1
    dlat = lat2 - lat1

    h = (
        math.sin(dlat / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin(dlng / 2) ** 2
    )
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(h))


def _dist2(a: tuple[float, float], b: tuple[float, float]) -> float:
    """聚类用的平方欧氏距离：排序和比较只看相对大小，不必开方。"""
    return (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2


def _centroid(points: list[tuple[float, float]]) -> tuple[float, float]:
    n = len(points)
    return (
        sum(p[0] for p in points) / n,
        sum(p[1] for p in points) / n,
    )


# ---------------------------------------------------------------- 聚类


def _rebalance(
    groups: list[list[int]],
    coords: list[tuple[float, float]],
    capacity: int,
) -> list[list[int]]:
    """K-Means 只管「离得近」，不管「每天装得下」。

    不均衡的典型后果是第 1 天 8 个点、第 3 天 2 个点。
    这里把超大组里最不合群的点，挪到最近的、还有空位的组。
    """
    groups = [list(g) for g in groups]
    if capacity <= 0:
        return groups

    for _ in range(200):
        sizes = [len(g) for g in groups]
        if not sizes or max(sizes) <= capacity:
            break

        biggest = max(range(len(groups)), key=lambda i: len(groups[i]))
        if len(groups[biggest]) <= capacity:
            break

        centroid_big = _centroid([coords[i] for i in groups[biggest]])
        mover = max(
            groups[biggest],
            key=lambda i: _dist2(coords[i], centroid_big),
        )
        groups[biggest].remove(mover)

        targets = [
            j
            for j in range(len(groups))
            if j != biggest and len(groups[j]) < capacity
        ]

        if not targets:
            groups[biggest].append(mover)
            break

        nearest = min(
            targets,
            key=lambda j: _dist2(
                coords[mover],
                _centroid([coords[i] for i in groups[j]]),
            ),
        )
        groups[nearest].append(mover)

    return [g for g in groups if g]


def cluster_days(
    coords: list[tuple[float, float]],
    days: int,
    max_iter: int = 60,
) -> list[list[int]]:
    """K-Means 把景点按空间分成 days 组，返回每组的下标列表。

    用「最远优先」初始化而不是随机初始化：结果确定，测试可复现。

    注意：当前主流程走的是 plan_days（TSP 切段），这个函数保留作对照 /
    将来做「市区 + 远郊」分区时用。
    """
    n = len(coords)
    if n == 0:
        return []

    k = max(1, min(days, n))
    if k == 1:
        return [list(range(n))]

    # --- 初始化：先取最西边的点，之后每次取「离已有质心最远」的点 ---
    seed_indices = [min(range(n), key=lambda i: coords[i][0])]
    while len(seed_indices) < k:
        farthest = max(
            (i for i in range(n) if i not in seed_indices),
            key=lambda i: min(_dist2(coords[i], coords[s]) for s in seed_indices),
        )
        seed_indices.append(farthest)

    centroids = [coords[i] for i in seed_indices]
    assignments = [-1] * n

    for _ in range(max_iter):
        changed = False

        # --- 分配 ---
        for i, point in enumerate(coords):
            best = min(range(k), key=lambda j: _dist2(point, centroids[j]))
            if assignments[i] != best:
                assignments[i] = best
                changed = True

        if not changed:
            break

        # --- 更新质心（空簇就把最“离群”的点抢过来） ---
        for j in range(k):
            members = [coords[i] for i in range(n) if assignments[i] == j]

            if not members:
                loner = max(
                    range(n),
                    key=lambda i: _dist2(
                        coords[i], centroids[assignments[i] if assignments[i] >= 0 else 0]
                    ),
                )
                assignments[loner] = j
                members = [coords[loner]]

            centroids[j] = _centroid(members)

    groups = [[i for i in range(n) if assignments[i] == j] for j in range(k)]
    groups = [g for g in groups if g]

    # 每天平均装几个：向上取整，避免 9 个点分 2 天变成 8+1
    capacity = math.ceil(n / k)
    groups = _rebalance(groups, coords, capacity)

    # 顺序按「离市中心由近到远」，让第 1 天在市区，符合直觉
    groups.sort(
        key=lambda g: haversine_km(_centroid([coords[i] for i in g]), CITY_CENTER)
    )
    return groups


# ---------------------------------------------------------------- TSP


def _nearest_neighbor(
    coords: list[tuple[float, float]],
    indices: list[int],
    start: int,
) -> list[int]:
    route = [start]
    remaining = set(indices)
    remaining.discard(start)

    while remaining:
        current = coords[route[-1]]
        nxt = min(remaining, key=lambda i: haversine_km(current, coords[i]))
        route.append(nxt)
        remaining.discard(nxt)

    return route


def _two_opt(
    route: list[int],
    coords: list[tuple[float, float]],
) -> list[int]:
    """2-opt：反复翻转子路径，直到没有交叉。

    最近邻会留下「绕远但没交叉」和「交叉」两种情况，2-opt 专门消交叉 ——
    这正是你在截图上看到的折返跑。
    """
    n = len(route)
    if n < 4:
        return route

    improved = True
    guard = 0

    while improved and guard < 50:
        improved = False
        guard += 1

        for i in range(n - 2):
            for j in range(i + 2, n):
                a, b = route[i], route[i + 1]
                c = route[j]
                d = route[j + 1] if j + 1 < n else None

                before = haversine_km(coords[a], coords[b])
                after = haversine_km(coords[a], coords[c])

                if d is not None:
                    before += haversine_km(coords[c], coords[d])
                    after += haversine_km(coords[b], coords[d])
                else:
                    # 端点情况：把尾巴整段翻过来，少了 b->d 这一段
                    pass

                if after + 1e-9 < before:
                    route[i + 1 : j + 1] = reversed(route[i + 1 : j + 1])
                    improved = True

    return route


def order_route(
    coords: list[tuple[float, float]],
    indices: list[int],
    *,
    start: int | None = None,
) -> list[int]:
    """给一组下标排一个尽量短的顺序。

    起点默认取「离市中心最近」的那个点 —— 游客通常从市区出发。
    """
    if len(indices) <= 2:
        return list(indices)

    if start is None or start not in indices:
        start = min(indices, key=lambda i: haversine_km(coords[i], CITY_CENTER))

    route = _nearest_neighbor(coords, indices, start)
    return _two_opt(route, coords)


def route_km(coords: list[tuple[float, float]], route: list[int]) -> float:
    return sum(
        haversine_km(coords[route[i]], coords[route[i + 1]])
        for i in range(len(route) - 1)
    )


def plan_days(
    coords: list[tuple[float, float]],
    days: int,
    max_per_day: int | None = None,
) -> list[list[int]]:
    """把一组点切成 days 天，每天一条顺路的走廊。

    做法：先对所有点求一条全局 TSP 环游，再把环游切成连续几段。

    切点不是「按容量均分」，而是用动态规划找总里程最短的那组切点。
    固定容量会切在最不巧的位置：比如 5 个市区点 + 3 个临潼点，均分 4/4
    就会把大雁塔划进临潼那天，白拉 30 多公里。DP 允许每天差一两个点，
    但保证切在两个地理簇之间。

    为什么不用「先聚类再排序」：西安的景点常常沿河谷/公路呈线状分布，
    K-Means 会把一条线切成锯齿状，再靠容量均衡硬挪点，很容易把
    市区点塞进西线，反而拉长总里程。切 TSP 环游能保证每天都是
    一条连续走廊，不会来回穿插。
    """
    n = len(coords)
    if n == 0:
        return []

    k = max(1, min(days, n))
    if k == 1:
        return [order_route(coords, list(range(n)))]

    tour = order_route(coords, list(range(n)))

    # 连续切段时，每段内部按 tour 顺序走。一天走完回酒店，第二天的第一段
    # 是重新出发 —— 所以切点处那条边**不计入**任何一天，这正是要优化的地方。
    # cum[i] = 从 tour[0] 走到 tour[i] 的累计里程。
    cum = [0.0] * n
    for i in range(1, n):
        cum[i] = cum[i - 1] + haversine_km(coords[tour[i - 1]], coords[tour[i]])

    def seg_cost(i: int, j: int) -> float:
        """tour[i:j] 这一段按顺序走完的里程（i < j）。"""
        return cum[j - 1] - cum[i]

    # 每天最多装几个：均分再放宽 1 个，既防止切出 7+1 这种极端，又留出调整空间
    cap = max_per_day or (math.ceil(n / k) + 1)

    inf = float("inf")
    dp = [[inf] * (n + 1) for _ in range(k + 1)]
    cut = [[0] * (n + 1) for _ in range(k + 1)]
    dp[0][0] = 0.0

    for m in range(1, k + 1):
        for j in range(m, n + 1):
            for i in range(max(m - 1, j - cap), j):
                if dp[m - 1][i] == inf:
                    continue
                cost = dp[m - 1][i] + seg_cost(i, j)
                if cost < dp[m][j]:
                    dp[m][j] = cost
                    cut[m][j] = i

    if dp[k][n] == inf:  # 理论上不会发生，兜底回均分
        size = math.ceil(n / k)
        return [chunk for chunk in (tour[i : i + size] for i in range(0, n, size)) if chunk]

    groups: list[list[int]] = []
    j = n
    for m in range(k, 0, -1):
        i = cut[m][j]
        groups.append(tour[i:j])
        j = i

    groups.reverse()
    return [g for g in groups if g]


# ---------------------------------------------------------------- 时间


def travel_minutes(km: float) -> int:
    """把距离换成车程：市区平均 25 km/h，取 5 分钟整数倍，最短 10、最长 60。"""
    if km <= 0:
        return 0

    minutes = km / 25.0 * 60
    minutes = max(10, min(60, minutes))
    return int(round(minutes / 5.0) * 5)


def minutes_to_clock(total_minutes: int) -> str:
    hour = (total_minutes // 60) % 24
    minute = total_minutes % 60
    return f"{hour:02d}:{minute:02d}"
