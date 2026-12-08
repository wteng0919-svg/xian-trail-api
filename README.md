# 寻迹长安 · Xian Trail API

西安旅游 POI 与行程规划后端。数据放在 PostGIS 里，接口按 GeoJSON 标准输出，前端拿到就能直接往地图上画。

一句话概括：**给前端一个"选偏好 → 出几天行程 → 地图带点位"的完整后端**，AI 挂了自动降级成规则算法，接口不会因为模型抽风而报错。

```
FastAPI + SQLAlchemy 2.0 + GeoAlchemy2 + PostGIS 3.5 + DeepSeek
```

---

## 目录

- [功能](#功能)
- [技术栈](#技术栈)
- [数据说明](#数据说明)
- [快速开始](#快速开始)
- [配置项](#配置项)
- [API 文档](#api-文档)
- [运行测试](#运行测试)
- [项目结构](#项目结构)
- [设计说明](#设计说明)
- [常见问题](#常见问题)
- [已知限制与后续计划](#已知限制与后续计划)
- [更新日志](#更新日志)
- [排障记录](#排障记录)
- [许可证](#许可证)

---

## 功能

| 能力 | 说明 |
|------|------|
| POI 列表 | 支持分类 / 区县 / 关键词筛选，分页，返回标准 GeoJSON `FeatureCollection` |
| POI 详情 | 按数据库主键或高德 `source_id` 查单条 |
| 筛选项字典 | 一次拿到"有哪些分类/区县、各多少个"，前端下拉框不用写死 |
| 行程生成 | 按天数 / 偏好 / 节奏 / 必去景点生成行程，**模型只挑点，排序和时间交给几何算法** |
| 行程重排 | `POST /api/v1/itinerary/replan`：用户给定景点集合，纯几何重排成最短路线（不调模型） |
| 精准偏好 | `include_keywords` / `exclude_keywords`：只要"寺"、不要"清真/观/宫"，在 SQL 层过滤 |
| 行程分享 | `POST /api/v1/trips` 存一份快照拿短码，`GET /api/v1/trips/{code}` 原样取回 |
| 健康检查 | `/health` 会真的探一次库，可直接给容器探针用 |
| 自带文档 | `/docs`（Swagger UI）、`/redoc`，跟代码同步，不用手写 |

几个刻意加的保护：

- 模型只负责"挑哪些点"，**不负责顺序和时间** —— 它没有距离概念，让它排顺序一定会折返跑；
- 模型返回的 `poi_id` 一律回库校验，编造的 id 会被丢弃并写进 `warnings`；
- **候选集外**的 id 也会丢弃 —— 用户说"只看寺"，模型塞个兵马俑进来是不行的；
- 模型没选中「必去」景点时，服务端会强制补上（AI 挂了走兜底也一样补）；
- 每天的路线用 TSP + 2-opt 排，切分用动态规划挑切点，不会把市区的点并进郊县那天；
- 没配 `DEEPSEEK_API_KEY` 时不会报错，直接走规则兜底，接口照样 200。

---

## 技术栈

| 层 | 选型 | 说明 |
|----|------|------|
| Web | FastAPI 0.165 | 自动 OpenAPI、Pydantic v2 校验 |
| ORM | SQLAlchemy 2.1 | 2.0 风格 `select()`，不用 `Query` |
| 空间 | GeoAlchemy2 + PostGIS 3.5 | `ST_AsGeoJSON` / `ST_X` / `ST_Y` 直接在库里算 |
| DB | PostgreSQL 17 | schema 分层：贴源层 `xian_pois_data` → 服务层 `pois` |
| 模型 | DeepSeek Chat | 只用来挑点（JSON 模式），不负责排序 |
| 几何 | 纯标准库 | Haversine + 最近邻 + 2-opt + 动态规划切段，没有 numpy/scipy |
| 测试 | pytest | 39 条（含 12 条纯函数几何测试），不到 1 秒 |

---

## 数据说明

数据分两层，都在 `clean` schema 下：

| 表 | 角色 | 说明 |
|----|------|------|
| `clean.xian_pois_data` | 贴源层 | QGIS 从 CSV 导入的原样快照，**只增不改**，不直接对外服务 |
| `clean.pois` | 服务层 | 规范化后的主表，接口只读这张 |
| `clean.trips` | 分享快照 | 一行 = 一条分享链接：`code` 短码 + `payload` (JSONB)，只写不分析 |

`clean.pois` 关键字段：

```
id (PK)  source_id (高德ID，唯一)  name  category  district
rating  heat  featured  description  address  open_time  tel  type_label
geom (geometry(Point,4326))  created_at
```

当前样例数据：**306 个 POI**，覆盖 14 个区县、10 个分类（`nature` 52、`park` 47、`religion` 40、`museum` 36、`history` 31、`mall` 27、`street` 23、`culture` 18、`transport` 18、`fun` 14）。

---

## 快速开始

### 前置要求

- Python 3.11+
- PostgreSQL 15+ 且装了 PostGIS 扩展
- 一个可用的 `gisdb` 库（schema `clean`）

### 1. 装依赖

任选一种，**推荐 venv**（和项目绑定，不受全局环境影响）：

```bash
# 方式 A：venv（推荐）
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# 方式 B：conda
conda env create -f environment.yml
conda activate fastapi-env
```

### 2. 配置环境变量

```bash
cp .env.example .env
```

编辑 `.env`，至少填 `DATABASE_URL`：

```ini
DATABASE_URL=postgresql+psycopg2://gis:你的密码@127.0.0.1:5432/gisdb
DB_ECHO=false
DEEPSEEK_API_KEY=            # 可以留空，留空 = 行程走规则兜底
```

> `.env` 已在 `.gitignore` 里，不会被提交。**永远不要把 `DEEPSEEK_API_KEY` 写进代码或 README。**

### 3. 初始化数据库

按顺序执行（每一步都可重复执行，幂等）：

```bash
# 建表 + 体检：打印 PostGIS 版本、当前库、字段结构
python -m scripts.init_db

# 老表补 4 个前端字段（address / open_time / tel / type_label），已有则跳过
python -m scripts.extend_pois

# 贴源层 → 服务层，按 source_id upsert，并核对行数/坐标一致性
python -m scripts.migrate_pois
```

如果库里已经有数据，只想跑服务，跳过这一步即可。

### 4. 启动

```bash
./run.sh                 # 默认 http://127.0.0.1:8000
PORT=8080 ./run.sh       # 换端口
HOST=0.0.0.0 ./run.sh    # 允许局域网访问
```

`run.sh` 会自动按 `.venv` → conda `fastapi-env` → 当前 `python3` 的顺序，找一个**真的能 `import fastapi, uvicorn`** 的解释器，找不到就打印修复步骤。不用再记 `conda activate`。

等价的手动命令：

```bash
uvicorn app.main:app --reload --port 8000
# 或
python -m app.main
```

打开 <http://127.0.0.1:8000/> 会自动跳到 `/docs`。

---

## 配置项

全部从 `.env` 读取，唯一读取入口是 `app/core/config.py`：

| 变量 | 默认值 | 说明 |
|------|--------|------|
| `DATABASE_URL` | 无（必填） | 形如 `postgresql+psycopg2://user:pass@host:5432/db` |
| `DB_ECHO` | `false` | `true` 时把每条 SQL 打到控制台，排查 N+1 很有用 |
| `DEEPSEEK_API_KEY` | 空 | 留空 = `llm_enabled=False`，行程走规则兜底 |
| `DEEPSEEK_BASE_URL` | `https://api.deepseek.com` | 换成兼容 OpenAI 协议的其它服务也能跑 |
| `DEEPSEEK_MODEL` | `deepseek-chat` | 模型名 |
| `LLM_TIMEOUT` | `60` | 读超时（秒），模型慢，给足 |
| `LLM_MAX_RETRIES` | `2` | 网络抖动重试次数，指数退避 1s / 2s |
| `FORCE_FALLBACK` | `false` | `true` 时强制跳过模型，用来测降级路径 |

---

## API 文档

Base URL：`/api/v1`。完整交互式文档见 `/docs`。

### 接口一览

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/health` | 健康检查，会真的探库 |
| GET | `/api/v1/pois` | 景点列表，GeoJSON FeatureCollection |
| GET | `/api/v1/pois/{poi_id}` | 按主键查单个景点 |
| GET | `/api/v1/pois/source/{source_id}` | 按高德 `source_id` 查单个景点 |
| GET | `/api/v1/meta/categories` | 分类及数量 |
| GET | `/api/v1/meta/districts` | 区县及数量 |
| POST | `/api/v1/itinerary` | 生成行程（模型挑点 + 几何排序） |
| POST | `/api/v1/itinerary/replan` | 已选景点按最短路线重排（纯几何） |
| POST | `/api/v1/trips` | 保存行程快照，返回短码 |
| GET | `/api/v1/trips/{code}` | 按短码取回行程 |

### `GET /api/v1/pois`

| 参数 | 类型 | 默认 | 说明 |
|------|------|------|------|
| `category` | str | 无 | 分类，如 `museum` / `history` / `park` |
| `district` | str | 无 | 区县，如 `雁塔区` |
| `keyword` | str | 无 | 景点名模糊搜索（1–20 字） |
| `limit` | int | `500` | 1–1000 |
| `offset` | int | `0` | 分页偏移 |

```bash
curl -s "http://127.0.0.1:8000/api/v1/pois?category=history&limit=2" | python -m json.tool
```

```json
{
  "type": "FeatureCollection",
  "features": [
    {
      "type": "Feature",
      "id": "B0FFGXMLTU",
      "geometry": { "type": "Point", "coordinates": [109.27688, 34.387573] },
      "properties": {
        "id": 26,
        "source_id": "B0FFGXMLTU",
        "name": "秦始皇兵马俑博物馆",
        "category": "history",
        "district": "临潼区",
        "rating": 4.7,
        "heat": 100,
        "featured": true,
        "address": "秦陵北路",
        "open_time": "周一至周日 08:30-17:00",
        "tel": "029-81399127",
        "type_label": "博物馆"
      }
    }
  ],
  "total": 31
}
```

> `total` 是**符合筛选条件的总条数**，不受 `limit` 影响，前端分页直接用。
> 坐标是 `[经度, 纬度]`（GeoJSON 规定），和"纬度在前"的直觉相反。

### `GET /api/v1/meta/categories`

```json
[{"id": "nature", "count": 52}, {"id": "park", "count": 47}, {"id": "religion", "count": 40}]
```

### `POST /api/v1/itinerary`

请求体：

| 字段 | 类型 | 默认 | 说明 |
|------|------|------|------|
| `days` | int | 必填 | 1–7 |
| `preferences` | str[] | `[]` | 偏好分类，空 = 不限 |
| `pace` | enum | `normal` | `relaxed`(3个/天) / `normal`(4) / `packed`(5) |
| `must_visit` | str[] | `[]` | 必去景点名，可模糊；模型没排会由服务端补进第一天 |
| `include_keywords` | str[] | `[]` | 景点名必须包含其一（OR），如 `["寺"]` |
| `exclude_keywords` | str[] | `[]` | 景点名命中任一即排除（AND NOT），如 `["清真","观","宫"]` |

```bash
# 普通请求
curl -s -X POST "http://127.0.0.1:8000/api/v1/itinerary" \
  -H "Content-Type: application/json" \
  -d '{"days":1,"preferences":["history","museum"],"pace":"normal"}'

# 精准偏好：只要佛寺，不要清真寺 / 道观 / 宫殿
curl -s -X POST "http://127.0.0.1:8000/api/v1/itinerary" \
  -H "Content-Type: application/json" \
  -d '{"days":1,"preferences":["religion"],
       "include_keywords":["寺"],
       "exclude_keywords":["清真","观","宫","教堂"]}'
```

```json
{
  "source": "llm",
  "days": 2,
  "preferences": ["history", "museum"],
  "summary": "以历史与博物馆为主线，优先选取碑林、雁塔、临潼三片彼此较近的高热度景点。",
  "itinerary": [
    {
      "day": 1,
      "title": "碑林区一日",
      "items": [
        {
          "order": 1,
          "start_time": "09:00",
          "duration_min": 120,
          "reason": "西安的城市原点，先看钟楼定坐标",
          "poi": { "id": 2, "name": "西安钟楼", "lng": 108.945211, "lat": 34.257776 }
        },
        {
          "order": 2,
          "start_time": "11:10",
          "duration_min": 120,
          "reason": "碑林藏石，书法与历史的精华",
          "poi": { "id": 106, "name": "西安碑林博物馆", "lng": 108.952911, "lat": 34.255204 }
        }
      ]
    }
  ],
  "warnings": []
}
```

响应字段说明：

- `source`：`llm` = 模型挑点；`fallback` = 规则（按热度挑）；`replan` = 纯几何重排；
- `warnings`：降级原因、候选集外的 id、必去补位、单段车程过长、收工太晚，都写在这里，前端可以按需提示；
- `title`：当天主要区县 + "一日"，例如 `碑林区一日`；
- `start_time`：按 09:00 出发、每段车程 25 km/h 估算出来，同一自然天内递增；
- `poi` 里的坐标来自数据库，**不是模型给的**。

### `POST /api/v1/itinerary/replan`

「这几处我已经定了，帮我排顺一点」。用户把当前行程里的景点 id 丢回来，服务端只做空间优化，**不调用大模型**（确定性、秒回）。

```bash
curl -s -X POST "http://127.0.0.1:8000/api/v1/itinerary/replan" \
  -H "Content-Type: application/json" \
  -d '{"poi_ids": [2, 106, 1, 4, 26, 25, 27], "days": 2}'
```

| 字段 | 类型 | 默认 | 说明 |
|------|------|------|------|
| `poi_ids` | int[] | 必填 | 1–50 个景点 id，一般直接取当前行程里的 |
| `days` | int | 必填 | 1–7，分成几天 |
| `pace` | enum | `normal` | 主要用于提示"每天塞太多了"，不改变分天算法 |

响应结构与生成接口一致，`source = "replan"`。同样的 `poi_ids` + `days` 永远得到同样的路线（几何算法没有随机数），所以分享出去的行程不会因为重排而变样。

### `POST /api/v1/trips` / `GET /api/v1/trips/{code}`

分享行程：前端把整份行程 JSON 存成快照，拿一个短码拼链接，别人打开链接按码取回。

```bash
# 保存（请求体固定是 {"payload": {...}}）
curl -s -X POST "http://127.0.0.1:8000/api/v1/trips" \
  -H "Content-Type: application/json" \
  -d '{"payload":{"days":1,"itinerary":[]}}'
# → {"code":"g9d9dqg5","url_path":"/?trip_id=g9d9dqg5"}

# 取回
curl -s "http://127.0.0.1:8000/api/v1/trips/g9d9dqg5"
# → {"code":"g9d9dqg5","payload":{...},"created_at":"2026-12-07T14:33:26.501832Z"}
```

约定：

- 单份 payload 上限 **200 KB**，超出返回 `413`；
- 短码 8 位，字母表去掉了容易看错的 `0/o/1/l`，手抄不会错；
- 短码不存在返回 `404`（目前也没有过期时间，见后续计划）；
- `url_path` 是相对路径，前端拼上自己 origin 就能直接分享。

---

## 运行测试

```bash
pip install -r requirements-dev.txt   # 比运行依赖多一个 pytest
pytest                                # 或 python -m pytest
```

```
39 passed, 1 warning in 0.88s
```

测试分两拨：

- `tests/test_smoke.py`（27 条，要库）：应用能 import、`/` 跳转、健康检查、列表结构、分类/关键词筛选、`limit` 边界、详情 404、按 `source_id` 查详情、字典总数与库一致、行程兜底、行程参数校验、行程分享（建/取/404/超大 payload）、`include_keywords` + `exclude_keywords` 生效、分类召不到时关键词不丢、关键词为空、必去硬约束、重排（不丢点、时间递增、可复现、非法参数）。
- `tests/test_geo.py`（12 条，不需要库）：Haversine 精度与对称性、`plan_days` 点不丢不重、切点不跨地理簇、`order_route` 确定性且不劣于打乱顺序、车程与时钟格式化。

> `test_smoke.py` 是**集成测试**，需要可用的 `.env` 和 PostgreSQL，库连不上会直接失败。
> 测试里用 `FORCE_FALLBACK=true` 强制走规则路径，所以不会消耗 token。
> 分享相关的测试会写库，但每个用例结束都会把建的行删掉。
> `test_geo.py` 是纯函数，CI 里没数据库也能跑。

---

## 项目结构

```
xian-trail-api/
├── app/
│   ├── main.py                 # 入口：装配 app、CORS、根路由、健康检查
│   ├── api/v1/
│   │   ├── __init__.py         # 路由汇总，加模块只改这里
│   │   ├── pois.py             # 景点接口
│   │   ├── meta.py             # 分类/区县字典
│   │   ├── itinerary.py        # 行程接口
│   │   └── trips.py            # 行程分享接口
│   ├── core/
│   │   ├── config.py           # 全项目唯一读 .env 的地方
│   │   └── database.py         # engine / SessionLocal / Base / get_db
│   ├── models/                 # ORM 模型（表结构）
│   │   ├── poi.py
│   │   └── trip.py             # clean.trips：分享快照（payload 存 JSONB）
│   ├── schemas/                # 接口契约（不是表结构）
│   │   ├── poi.py  meta.py  itinerary.py  trip.py
│   ├── crud/                   # 数据访问层，只管 SQL
│   │   ├── poi.py
│   │   └── trip.py             # 短码生成（撞码重试）+ 按码取
│   └── services/
│       ├── llm.py              # 大模型协议层，不懂业务
│       ├── planner.py          # 生成：召回 → 模型挑点 → 必去补位 → 几何分天 → 时间线
│       ├── geo_optimizer.py    # 几何纯函数：Haversine / TSP(2-opt) / DP 切段 / 车程估算
│       └── replanner.py        # 重排：给定景点集合，只做空间优化，不调模型
├── scripts/
│   ├── init_db.py              # 建表 + 体检
│   ├── migrate_pois.py         # 贴源层 → 服务层
│   └── extend_pois.py          # 补字段 + 回填
├── tests/
│   ├── test_smoke.py           # 接口层集成测试（要库）
│   └── test_geo.py             # 几何纯函数测试（不需要库）
├── run.sh                      # 一键启动（自动找环境）
├── requirements.txt            # 运行依赖
├── requirements-dev.txt        # 开发/测试依赖
├── environment.yml             # conda 环境定义
├── pyproject.toml              # pytest / ruff 配置
└── .env.example                # 配置模板
```

分层规则（改代码前请先看一眼）：

| 层 | 只做 | 不做 |
|----|------|------|
| `api/` | 定 URL、参数、状态码 | 不写业务、不写 SQL |
| `crud/` | 和数据库打交道 | 不碰 FastAPI |
| `schemas/` | 描述接口长什么样 | **不放 router** |
| `services/` | 业务编排 | 不碰 HTTP 细节 |
| `core/` | 配置、连接、基类 | 不写业务 |

---

## 设计说明

**为什么让模型只挑点、不排顺序？**

旧版让模型直接输出「第几天、几点、什么顺序」。模型没有距离概念，只能按语义拼故事，结果就是同一天里市区、临潼来回折返。新版把职责切开：

```
召回候选（分类 + include/exclude 关键词，在 SQL 里过滤）
   → 模型只挑 N 个点 + 一句理由（不管顺序、不写时间）
   → 必去补位（模型没选中的，服务端补上）
   → 按真实坐标分天 + 每天 TSP 排序（geo_optimizer）
   → 按距离估算车程，从 09:00 顺排，回填每站到达时间
─────────────────────────────────────────────
任何一步失败 → 按热度挑点，其余流程完全一样
```

几何是确定性的，同样的输入永远得到同样的天数和顺序；模型只在"挑哪些点"上做判断，这是它真正擅长的事。实测同一条请求（2 天 / history+museum），总直线里程从 39.2 km 降到 12.6 km。

**分天为什么用动态规划切段，而不是均分？**

所有点先排成一条全局 TSP 走廊，再切成连续几段。切点的选择很关键：8 个点分 2 天，均分会切出 4/4，把大雁塔（市区）划进临潼那天，白跑 30 公里；DP 允许每天差一个点（5/3），切在两个地理簇之间。

**为什么不用 scipy / numpy？**

整条链路只需要距离、排序、切段，标准库足够。为了一个几十个点的 TSP 引入 200MB 的科学计算栈，部署和冷启动都不划算。当前实现：Haversine 距离（西安纬度上 1° 经度只有 0.83° 纬度长，不能直接用欧氏距离）+ 最近邻构造 + 2-opt 消交叉，全部纯函数，`tests/test_geo.py` 单独测。

**为什么重排接口不调模型？**

用户景点集合已经定了，他要的只是"别折返"。模型对距离没有概念，再让它排一次只会引入新的不确定性，还多花十几秒。几何算法是确定性的，同样的输入永远得到同样的路线 —— 这对分享链接很重要：别人打开你的行程，看到的顺序不能变。

**为什么行程接口很少 500？**

模型挂了、限流了、输出乱码了，用户拿到的仍然是一份能用的行程，只是 `source` 变成 `fallback`、`warnings` 里多一条原因。对前端来说，"有没有 AI"不是错误分支，只是数据字段。

**为什么坐标不交给模型？**

模型只输出 `poi_id`，坐标一律回库查。模型编 id 是常态，回库校验是唯一的防线；同时坐标精度也不会被模型"幻觉"污染。

**为什么列表用 `select(*_COLUMNS)` 而不是 ORM 对象？**

`POI.geom` 是 `WKBElement`，直接序列化又慢又丑；在库里用 `ST_AsGeoJSON(geom, 6)` 算好再传，前端拿到就是 GeoJSON，少一次转换。

**为什么分享表存 JSONB，不拆成 trip + trip_item？**

分享是"一次生成、只读回放"：存一份 JSON、按短码取回就够。拆表只有在要按景点做统计/排行时才划算，那时候已经有数据可以回填，再迁不迟。提前拆是典型的过度设计。

**「必去」和「关键词」为什么服务端还要自己兜一层？**

提示词只是建议，模型不一定听：实测让它"只看寺"，它照样塞了个兵马俑进来。所以三道保险都在服务端：

1. 召回阶段在 SQL 里过滤（`category` + `include` / `exclude` 关键词）；
2. `_pick` 只接受候选集内的 `poi_id`，集外的丢弃并写 `warnings`；
3. `_apply_must_visit` 补必去景点 —— 规则兜底路径同样生效。

前端拿到 `warnings` 就能解释"为什么少了几个点"，不用猜。

---

## 常见问题

**`uvicorn: command not found` / `No module named 'fastapi'`**

环境没激活，`python` 落到了系统解释器。直接 `./run.sh`，它会自己找对的环境。手动的话先 `conda activate fastapi-env` 或用 `.venv/bin/python`。

**`ModuleNotFoundError: No module named 'app'`（跑 pytest 时）**

用 `pytest` 命令而不是 `python -m pytest` 时，项目根目录不在 `sys.path` 里。仓库里的 `pyproject.toml` 已经配了 `pythonpath = ["."]`，如果你删了这段就会复现。

**`AttributeError: module 'app.schemas.itinerary' has no attribute 'router'`**

把数据契约层当成接口层 include 了。`app/schemas/` 只放 Pydantic 模型，路由一律从 `app/api/v1/` 引入。

**连不上数据库 / `DATABASE_URL` 报错**

先用 `psql` 或 `python -m scripts.init_db` 确认库能连、PostGIS 装了：

```bash
psql "postgresql://gis:密码@127.0.0.1:5432/gisdb" -c "select postgis_version();"
```

**前端跨域报 CORS**

`app/main.py` 里的白名单目前写死 `localhost:5173 / 5174`。前端端口变了要同步改，或者把白名单挪到 `.env` 里（见后续计划）。

**行程一直是 `fallback`**

看 `warnings`：`未配置 DEEPSEEK_API_KEY` → 没配 key；`鉴权/余额问题` → key 或余额；`被限流 429` → 稍后重试；`模型输出解析失败` → 模型没按要求吐 JSON（可以降低 `temperature` 或加强提示词）。

**`/api/v1/trips` 报 500，日志里是 `relation "clean.trips" does not exist`**

新加的分享表还没建。跑一次 `python -m scripts.init_db` 即可（`create_all` 只补缺失的表，不动已有数据）。

**生成的行程每天景点数不一样（比如 5 个 / 3 个）**

故意的。分天用动态规划切段，允许每天差一个点，换取切点落在两个地理簇之间——不然会把市区的点并进郊县那天，多跑几十公里。

---

## 已知限制与后续计划

- [ ] 车程按固定 25 km/h 估算，没有实时路况 / 公交地铁，也**没有算返程**
- [ ] 行程没有考虑景点开放时间、闭馆日、门票（比如小雁塔周二闭馆）
- [ ] `duration_min` 按分类拍脑袋（history 120 / transport 30），没有按单个景点区分
- [ ] 重排接口不会新增/删除景点，只换顺序；想加景点得重新生成
- [ ] 重排接口的名额上限 50 个点，再多的 TSP 也没意义（一天跑不完）
- [ ] CORS 白名单改为从 `.env` 读取，避免前端换端口就要改代码
- [ ] `/api/v1/pois` 默认 `limit=500` 偏大，且带完整 `description`，地图首屏偏慢；计划降到 200 并支持字段裁剪
- [ ] 分享链接没有过期时间 / 清理任务，`clean.trips` 会一直长
- [ ] 分享接口没有限流，理论上可以被刷出大量行（线上建议加 IP 级限流）
- [ ] 200 KB 的 payload 是在请求体解析完之后才校验的，超大请求体会先占用内存
- [ ] 「必去」与「排除关键词」冲突时，目前以必去为准，没有提示
- [ ] `cluster_days`（K-Means 版分天）保留着但没接进主流程，只在测试里验证过
- [ ] 依赖版本用 `>=`，建议补 `requirements.lock`
- [ ] 没有 CI（GitHub Actions 跑 `ruff` + `pytest` 很便宜）
- [ ] 数据更新还靠手动跑 `scripts/`，没有调度

---

## 更新日志

### v0.4.0 · 2026-12-08

- 行程生成改为「**模型只挑点 + 几何算法排序**」：同一天不再折返，实测 2 天行程直线里程从 39.2 km 降到 12.6 km
- 新增 `POST /api/v1/itinerary/replan`：纯几何重排，确定性输出，`source = "replan"`
- 新增 `app/services/geo_optimizer.py`：Haversine / 最近邻 + 2-opt / 动态规划切段 / 车程估算，全是标准库
- 分天从「按容量均分」改为「DP 选切点」：允许每天差一个点，换取切点不跨地理簇
- 时间线按车程自动回填 `start_time`；单段 > 30 km、当天 > 80 km、收工晚于 20:00 都会写 `warnings`
- 测试 21 → 39 条（新增 12 条几何纯函数测试、5 条重排接口测试）

### v0.3.0 · 2026-12-07

- 新增行程分享：`clean.trips`（payload 存 JSONB）+ `POST/GET /api/v1/trips`
- 新增 `include_keywords` / `exclude_keywords` 精准偏好，在 SQL 层过滤
- 必去景点由服务端强制补位；模型返回的 id 增加候选集校验
- 测试 13 → 21 条

### v0.2.0 · 2026-12-03

- POI 列表 / 详情 / 分类字典、行程生成（模型直排 + 规则兜底）
- 修复启动崩溃（把 schema 当 router include），补 `run.sh`、README 与冒烟测试

---

## 排障记录

2026-12-07 的一次"后端打不开"事故（环境解释器错配 + 路由层 include 错对象），完整排查过程和修复细节见 [REPORT.md](REPORT.md)。

---

## 许可证

暂未指定开源许可证（默认保留所有权利）。如果要开源，推荐 MIT：在仓库根目录加一个 `LICENSE` 文件即可。
