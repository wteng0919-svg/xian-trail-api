"""冒烟测试：覆盖这次踩过的坑。跑一次不到 1 秒，不烧 token。

前提：项目根目录有可用的 .env，且 PostgreSQL 里已经有 clean.pois
（这是集成测试，不是纯单元测试，库连不上就会失败）。

跑法：
    pytest                 # 推荐（pyproject.toml 里配了 pythonpath）
    python -m pytest       # 等价

注意：FORCE_FALLBACK 必须在 import app 之前设置。
app.core.config.settings 是模块级单例，import 那一刻就把 .env 读完了，
之后再改 os.environ 不会生效。
"""

import os

os.environ["FORCE_FALLBACK"] = "true"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import delete, text  # noqa: E402

from app.core.database import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402
from app.models.trip import Trip  # noqa: E402

client = TestClient(app)


@pytest.fixture(scope="session")
def db_total() -> int:
    """数据库真实行数。作为断言基准，不把 306 写死在测试里。"""
    with SessionLocal() as db:
        return db.execute(text("SELECT count(*) FROM clean.pois")).scalar_one()


def test_app_imports() -> None:
    """能 import 就说明没有循环导入、没有把 schema 当 router include。"""
    assert app is not None


def test_root_redirects_to_docs() -> None:
    r = client.get("/", follow_redirects=False)
    assert r.status_code == 307
    assert r.headers["location"].endswith("/docs")


def test_health() -> None:
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["db"] == "up"


def test_pois_list_shape(db_total: int) -> None:
    r = client.get("/api/v1/pois", params={"limit": 3})
    assert r.status_code == 200
    body = r.json()
    assert body["type"] == "FeatureCollection"
    assert body["total"] == db_total          # 和数据库对得上，不是写死数字
    assert len(body["features"]) == 3

    f = body["features"][0]
    assert f["type"] == "Feature"
    assert f["geometry"]["type"] == "Point"
    assert len(f["geometry"]["coordinates"]) == 2
    assert "address" in f["properties"]


def test_pois_category_filter() -> None:
    r = client.get("/api/v1/pois", params={"category": "museum", "limit": 5})
    assert r.status_code == 200
    body = r.json()
    assert body["total"] > 0
    assert all(f["properties"]["category"] == "museum" for f in body["features"])


def test_pois_keyword_filter() -> None:
    r = client.get("/api/v1/pois", params={"keyword": "塔", "limit": 5})
    assert r.status_code == 200
    assert all("塔" in f["properties"]["name"] for f in r.json()["features"])


def test_pois_limit_validation() -> None:
    """limit 超出 1..1000 应该是 422，而不是 500。"""
    assert client.get("/api/v1/pois", params={"limit": 0}).status_code == 422
    assert client.get("/api/v1/pois", params={"limit": 9999}).status_code == 422


def test_poi_detail_404() -> None:
    assert client.get("/api/v1/pois/999999").status_code == 404


def test_poi_detail_by_source_id() -> None:
    """列表里拿一个真实 source_id，再按它查详情，两边必须是同一个景点。"""
    first = client.get("/api/v1/pois", params={"limit": 1}).json()["features"][0]
    source_id = first["id"]

    r = client.get(f"/api/v1/pois/source/{source_id}")
    assert r.status_code == 200
    assert r.json()["properties"]["id"] == first["properties"]["id"]


def test_meta_sums_to_total(db_total: int) -> None:
    r = client.get("/api/v1/meta/categories")
    assert r.status_code == 200
    assert sum(x["count"] for x in r.json()) == db_total


def test_meta_districts() -> None:
    r = client.get("/api/v1/meta/districts")
    assert r.status_code == 200
    assert len(r.json()) > 0
    assert all(x["name"] and x["count"] > 0 for x in r.json())


def test_itinerary_fallback() -> None:
    r = client.post(
        "/api/v1/itinerary",
        json={"days": 2, "preferences": ["history"], "pace": "relaxed"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["source"] == "fallback"       # 强制走了兜底
    assert len(body["itinerary"]) == 2

    first = body["itinerary"][0]["items"][0]["poi"]
    assert first["lng"] > 100                 # 坐标是真实数据库来的
    assert first["lat"] < 40


def test_itinerary_validation() -> None:
    """days 超出 1..7 应该是 422。"""
    r = client.post("/api/v1/itinerary", json={"days": 99})
    assert r.status_code == 422


# ---------------- 行程分享（/trips） ----------------

@pytest.fixture()
def trip_code():
    """建一条分享，测试结束删掉，不给开发库留垃圾。"""
    r = client.post(
        "/api/v1/trips",
        json={"payload": {"days": 1, "itinerary": [], "summary": "测试"}},
    )
    assert r.status_code == 201
    code = r.json()["code"]
    yield code
    with SessionLocal() as db:
        db.execute(delete(Trip).where(Trip.code == code))
        db.commit()


def test_trip_create_and_get(trip_code: str) -> None:
    r = client.get(f"/api/v1/trips/{trip_code}")
    assert r.status_code == 200
    body = r.json()
    assert body["code"] == trip_code
    assert body["payload"]["summary"] == "测试"
    assert body["created_at"]


def test_trip_create_returns_url_path() -> None:
    r = client.post("/api/v1/trips", json={"payload": {"days": 1}})
    assert r.status_code == 201
    body = r.json()
    assert body["url_path"] == f"/?trip_id={body['code']}"
    with SessionLocal() as db:
        db.execute(delete(Trip).where(Trip.code == body["code"]))
        db.commit()


def test_trip_not_found() -> None:
    assert client.get("/api/v1/trips/zzzzzzzz").status_code == 404


def test_trip_payload_too_large() -> None:
    """超过 200 KB 应该是 413，而不是把库撑爆。"""
    huge = {"blob": "x" * 300_000}
    r = client.post("/api/v1/trips", json={"payload": huge})
    assert r.status_code == 413


# ---------------- 精准偏好：include / exclude ----------------

def test_itinerary_include_exclude_keywords() -> None:
    r = client.post(
        "/api/v1/itinerary",
        json={
            "days": 2,
            "preferences": ["religion"],
            "include_keywords": ["寺"],
            "exclude_keywords": ["清真", "观", "宫", "教堂"],
        },
    )
    assert r.status_code == 200
    names = [i["poi"]["name"] for d in r.json()["itinerary"] for i in d["items"]]
    assert names, "应该至少召回一个寺庙"
    assert all("寺" in n for n in names)
    assert all(not any(k in n for k in ["清真", "观", "宫", "教堂"]) for n in names)


def test_itinerary_keywords_keep_working_when_category_misses() -> None:
    """偏好分类召不到时只放宽分类，关键词过滤不能跟着一起丢掉。"""
    r = client.post(
        "/api/v1/itinerary",
        json={"days": 1, "preferences": ["mall"], "include_keywords": ["寺"]},
    )
    assert r.status_code == 200
    names = [i["poi"]["name"] for d in r.json()["itinerary"] for i in d["items"]]
    assert names
    assert all("寺" in n for n in names)


def test_itinerary_keywords_empty_result() -> None:
    r = client.post(
        "/api/v1/itinerary",
        json={"days": 1, "include_keywords": ["不可能存在的关键词ZZZ"]},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["itinerary"] == []
    assert any("关键词" in w for w in body["warnings"])


def test_itinerary_must_visit_enforced() -> None:
    """兜底路径也要把「必去」补进去，并且不存在的名字要给出提示。"""
    r = client.post(
        "/api/v1/itinerary",
        json={"days": 1, "pace": "relaxed", "must_visit": ["大雁塔", "不存在的地方XYZ"]},
    )
    assert r.status_code == 200
    body = r.json()
    names = [i["poi"]["name"] for d in body["itinerary"] for i in d["items"]]
    assert any("大雁塔" in n for n in names)
    assert any("不存在的地方XYZ" in w for w in body["warnings"])


# ---------------- 空间重排（/itinerary/replan） ----------------

def _first_poi_ids(n: int) -> list[int]:
    features = client.get("/api/v1/pois", params={"limit": n}).json()["features"]
    return [f["properties"]["id"] for f in features]


def test_replan_keeps_every_poi() -> None:
    ids = _first_poi_ids(6)
    r = client.post("/api/v1/itinerary/replan", json={"poi_ids": ids, "days": 2})
    assert r.status_code == 200

    body = r.json()
    assert body["source"] == "replan"
    assert body["days"] == 2

    planned = [i["poi"]["id"] for d in body["itinerary"] for i in d["items"]]
    assert sorted(planned) == sorted(ids)          # 一个不多、一个不少


def test_replan_sets_increasing_times() -> None:
    ids = _first_poi_ids(5)
    body = client.post(
        "/api/v1/itinerary/replan", json={"poi_ids": ids, "days": 1}
    ).json()

    items = body["itinerary"][0]["items"]
    assert len(items) == 5
    times = [i["start_time"] for i in items]
    assert times == sorted(times)                  # 同一天时间必须递增
    assert all(i["duration_min"] >= 30 for i in items)


def test_replan_is_deterministic() -> None:
    """同样的输入必须永远得到同样的路线——否则分享出去的行程会变。"""
    ids = _first_poi_ids(7)
    payload = {"poi_ids": ids, "days": 2}

    a = client.post("/api/v1/itinerary/replan", json=payload).json()
    b = client.post("/api/v1/itinerary/replan", json=payload).json()
    assert a["itinerary"] == b["itinerary"]


def test_replan_unknown_ids() -> None:
    r = client.post("/api/v1/itinerary/replan", json={"poi_ids": [999999], "days": 1})
    assert r.status_code == 200
    body = r.json()
    assert body["itinerary"] == []
    assert body["warnings"]


def test_replan_validation() -> None:
    assert client.post(
        "/api/v1/itinerary/replan", json={"poi_ids": [], "days": 1}
    ).status_code == 422
    assert client.post(
        "/api/v1/itinerary/replan", json={"poi_ids": [1], "days": 99}
    ).status_code == 422
