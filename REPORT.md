# 寻迹长安 API —— 启动失败排查与修复报告

日期：2026-12-07
项目路径：`/home/Ethan/xian-trail-api`（WSL Ubuntu）
结论：**两个独立的坑叠在一起**。一个是环境问题（命令找不到），一个是代码问题（一启动就崩）。两个都已修好，接口实测可用。

---

## 一、结论速览

| # | 问题 | 严重度 | 状态 |
|---|------|--------|------|
| A | `app/api/v1/__init__.py` 把 `app.schemas.itinerary` 当路由模块 include，而它没有 `router` → 启动直接 `AttributeError` | 致命（必然崩） | 已修 |
| B | 行程接口缺 HTTP 层文件 `app/api/v1/itinerary.py`，`/api/v1/itinerary` 根本不存在 | 致命 | 已补 |
| C | 当前 shell 里 `python` / `uvicorn` 都找不到，依赖只装在 conda `fastapi-env`，忘了激活就报 `uvicorn: command not found` | 高（常见） | 已加 `run.sh` |
| D | `requirements.txt` 漏了 `httpx`（`app/services/llm.py` 依赖它），换机器/重建环境必崩 | 中 | 已补 |
| E | 打开 `http://127.0.0.1:8000/` 是 404，容易被误判成"后端没起来" | 中（体验） | 已加根路由跳 `/docs` |
| F | 顺手清理：`pois.py` 重复 import | 低 | 已清 |

数据库本身没问题：PostgreSQL 5432 正常，PostGIS 3.5 正常，`clean.pois` 有 **306** 行、15 个字段，账号 `gisuser` 能连上。

---

## 二、排查过程（证据链）

### 1. 先看进程和端口

```
8000/8080/5173 没有监听
LISTEN 0 4096 0.0.0.0:5432   ← PostgreSQL 活着
```

没有服务在跑，说明不是"端口被占"或"启动中卡住"，而是**进程根本没起来 / 起来就退了**。

### 2. 试导入应用，拿到第一手报错

用系统 `python3`（3.14.4）：

```
ModuleNotFoundError: No module named 'fastapi'
```

系统 Python 3.14 什么依赖都没有。翻 `~/.bash_history` 发现你的启动套路一直是：

```bash
conda activate fastapi-env
uvicorn app.main:app --reload --port 8000
```

而当前 `PATH` 里既没有 conda 的 `bin`，也没有 `python` 命令（`command -v python` 空）：

```
PATH=...（只有系统路径 + Windows 挂载路径，没有 miniconda3）
没有 python 命令
没有 uvicorn 命令
```

→ **这就是"命令找不到"的直接原因**：新开的 WSL 终端没有激活 `fastapi-env`，`python` 落到系统 3.14，`uvicorn` 压根不存在。

### 3. 换成正确的环境，暴露出真正的代码问题

用 `~/miniconda3/envs/fastapi-env/bin/python`（Python 3.11.18，fastapi 0.165 / uvicorn 0.55 / sqlalchemy 2.1 / geoalchemy2 0.21 / httpx 0.29 全在）：

```
File "/home/Ethan/xian-trail-api/app/main.py", line 10, in <module>
    from app.api.v1 import api_router
File "/home/Ethan/xian-trail-api/app/api/v1/__init__.py", line 11, in <module>
    api_router.include_router(itinerary.router)
AttributeError: module 'app.schemas.itinerary' has no attribute 'router'
```

**这才是"后端网页打不开"的真凶**：即使环境对了，应用也会在 import 阶段就炸，uvicorn 直接退出，浏览器自然连不上。

### 4. 还查了两件事

- `app/api/v1/` 下**没有** `itinerary.py` —— 行程接口的 HTTP 层从来没被创建过，`__init__.py` 里那句 include 是提前写的。
- `requirements.txt` 里没有 `httpx`，但 `app/services/llm.py` 第 6 行 `import httpx`。历史命令里有一条 `python -m pip install httpx`，属于"手动补的"，没回写进依赖文件。

---

## 三、修了什么

### 1. 新增 `app/api/v1/itinerary.py`（核心修复）

```python
router = APIRouter(prefix="/itinerary", tags=["itinerary"])

@router.post("", response_model=ItineraryResponse, ...)
def create_itinerary(req: ItineraryRequest, db: Annotated[Session, Depends(get_db)]) -> ItineraryResponse:
    return build_itinerary(db, req)
```

约定：`POST /api/v1/itinerary`，请求体 `ItineraryRequest`，响应 `ItineraryResponse`。
AI 挂了不报错，自动降级成规则算法，`source` 字段告诉前端这次是 `llm` 还是 `fallback`。

### 2. 修正 `app/api/v1/__init__.py`

```diff
-from app.schemas import itinerary
+from app.api.v1 import itinerary, meta, pois
```

顺手补了一句注释：这里 include 的必须是 HTTP 模块，`app/schemas/` 只放数据契约，没有 `router`。

### 3. `requirements.txt` 补 `httpx>=0.27`

### 4. `app/main.py`

- 根路由 `GET /` → 307 跳 `/docs`，直接打开 8000 端口能看到 Swagger 页面；
- 加 `if __name__ == "__main__":`，支持 `python -m app.main` 启动。

### 5. 新增 `run.sh`（一键启动，自动找环境）

按 `.venv` → conda `fastapi-env` → 当前 `python3` 的顺序找一个「真的能 `import fastapi, uvicorn`」的解释器，找不到就打印修复步骤。以后不用记 `conda activate`。

```bash
./run.sh              # http://127.0.0.1:8000
PORT=8080 ./run.sh    # 换端口
```

### 6. 新增 `environment.yml`

把你一直在用的 conda 环境写进文件，换机器 `conda env create -f environment.yml` 就能重建。

### 7. `.env.example` 补全大模型相关变量

原来只有 `DATABASE_URL` / `DB_ECHO`，`DEEPSEEK_*`、`LLM_TIMEOUT`、`FORCE_FALLBACK` 都没写，新人照抄会漏配。

### 8. 清理 `app/api/v1/pois.py` 重复的 `from fastapi import ...`

---

## 四、验证记录（全部实测通过）

```
GET  /                          → 307 → /docs
GET  /docs                      → 200
GET  /health                    → {"status":"ok","db":"up"}
GET  /api/v1/pois?limit=2       → 200，返回兵马俑等 GeoJSON Feature
GET  /api/v1/meta/categories    → 200，nature 52 / park 47 / religion 40 ...
GET  /api/v1/pois/9999          → 404（符合预期）
POST /api/v1/itinerary (兜底)   → 200，source="fallback"，按临潼区成组
POST /api/v1/itinerary (真实)   → 200，source="llm"，DeepSeek 返回 200 OK，
                                  一天行程：兵马俑 08:00 → 秦陵 11:30 → 城墙 14:30 → 碑林 17:00
./run.sh                        → 正常拉起，reload 生效
```

---

## 五、现在怎么跑

```bash
cd ~/xian-trail-api
./run.sh
# 浏览器打开 http://127.0.0.1:8000/  （会自动跳到 /docs）
```

如果坚持用老命令，必须先激活环境：

```bash
conda activate fastapi-env
uvicorn app.main:app --reload --port 8000
```

---

## 六、改进建议（按性价比排序）

**1. 上 Git（最紧急，收益最大）**

`git status` 直接报 `not a git repository`。整个项目没有版本控制，这次也正因为如此，回不到"上一版能跑"的状态。历史记录里还有一堆 `touch app/xxx.py` 的空文件操作，改动全靠手记。

```bash
cd ~/xian-trail-api
git init && git add -A && git commit -m "fix: 补全 itinerary 路由，恢复服务启动"
```

`.gitignore` 已经把 `.env` 排掉了，可以放心提交。

**2. 别再用"全局 conda 环境"跑项目，用 `.venv`**

现在的依赖装在 `fastapi-env` 里，任何项目都能共用、也随时可能被 `conda update` 冲掉（base 已经是 Python 3.14 了）。项目内 `.venv` + 锁定版本才是可复现的：

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

`run.sh` 已经优先认 `.venv`，建好就自动生效，不用改脚本。

**3. 依赖锁版本**

`requirements.txt` 全是 `>=`，fastapi 已经装到 0.165（比 0.115 高很多，路由内部结构都变了）。建议补一份 `requirements.lock`（`pip freeze > requirements.lock`），至少记录当前能跑的版本组合。

**4. 加一个冒烟测试**

现在验证全靠手敲 curl。最小的 pytest + `TestClient` 就能覆盖 health / pois 列表 / 详情 404 / itinerary 兜底四条，改坏了立刻知道。这次那个 `AttributeError` 一跑测试就暴露，不用等你打开浏览器才发现。

**5. 把"环境变量"和"代码"的边界收紧**

`Settings` 用 dataclass 手写解析没问题，但 `FORCE_FALLBACK`、`LLM_*` 这类调试开关散落在 `.env` 里，容易误提交上线。建议加 `APP_ENV=dev/prod`，prod 下强制忽略 `FORCE_FALLBACK`。

**6. API Key 安全**

`.env` 里 `DEEPSEEK_API_KEY` 是明文的。它没被提交（`.gitignore` 正确），但如果这台机器或截图、日志外泄过，建议去平台**重置一次 key**，以后只在本地 `.env` 里放新 key。另外日志里 `httpx` 会把请求 URL 打出来（本次验证日志可见 `POST https://api.deepseek.com/chat/completions`），key 在 header 里，暂时不泄露，但要注意别开 debug 打印 header。

**7. CORS 名单写死**

`allow_origins` 硬编码 5173/5174。前端一换端口（`strictPort: false` 时会顺延）就得改代码重启。建议改成从 `.env` 读 `CORS_ORIGINS`，逗号分隔。

**8. `/api/v1/pois` 默认 `limit=500`**

一次 500 条 Feature，`description` 字段整段下发，地图页首屏会明显偏慢。建议默认 200，列表里只回 `properties` 的精简字段，详情接口再取全文。

**9. 目录职责再对齐一次**

`app/schemas/itinerary.py` 现在纯粹是契约，很好。之前把 `include_router` 写进 schemas，本质是"契约层被当成了接口层"。可以在 `app/api/v1/__init__.py` 顶部注释里固化这条规则（已加），后面加模块照抄 `itinerary.py` 的三段式就好。

---

## 七、改动文件清单

| 文件 | 类型 | 说明 |
|------|------|------|
| `app/api/v1/itinerary.py` | 新增 | 行程接口 HTTP 层 |
| `app/api/v1/__init__.py` | 修改 | 修正 include 来源 |
| `app/api/v1/pois.py` | 修改 | 去重复 import |
| `app/main.py` | 修改 | 根路由跳 /docs、`__main__` 启动 |
| `requirements.txt` | 修改 | 补 httpx |
| `.env.example` | 修改 | 补大模型配置项 |
| `run.sh` | 新增 | 一键启动（自动找环境） |
| `environment.yml` | 新增 | conda 环境定义 |
| `REPORT.md` | 新增 | 本报告 |
