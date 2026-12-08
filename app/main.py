"""应用入口：只做装配，不写业务。"""

import logging
from typing import Annotated

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.v1 import api_router
from app.core.database import get_db

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

app = FastAPI(
    title="寻迹长安 API",
    version="0.4.0",
    description=(
        "西安景点后端。数据来自 PostGIS `clean.pois`，坐标系 EPSG:4326。"
        "支持 POI 查询、AI 挑点 + 几何排序的行程生成、空间重排与行程分享。"
    ),
)

# ---------- CORS：浏览器跨源访问的准入名单 ----------
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:5174",   # vite.config.js 里 strictPort: false，端口可能顺延
        "http://127.0.0.1:5174",
    ],
    allow_credentials=False,       # 没有 cookie/session，保持 false
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)

app.include_router(api_router, prefix="/api/v1")


@app.get("/", include_in_schema=False)
def root() -> RedirectResponse:
    """直接打开 http://127.0.0.1:8000/ 时，跳到自带的接口文档页。

    FastAPI 的根路径本身没有内容，不写这个的话浏览器会看到 {"detail":"Not Found"}，
    很容易被误判成「后端没起来」。
    """
    return RedirectResponse(url="/docs")


@app.get("/health", tags=["meta"], summary="健康检查（会真的探一次库）")
def health(db: Annotated[Session, Depends(get_db)]) -> dict[str, str]:
    db.execute(text("SELECT 1"))
    return {"status": "ok", "db": "up"}


if __name__ == "__main__":
    # 支持 python -m app.main 直接起服务，省得记 uvicorn 参数
    import uvicorn

    uvicorn.run("app.main:app", host="127.0.0.1", port=8000, reload=True)
