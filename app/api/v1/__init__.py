"""v1 路由汇总：以后加模块，只改这一个文件。

注意：这里 include 的必须是 app/api/v1/ 下的 HTTP 模块，
不是 app/schemas/ 下的数据契约。schemas 里没有 router。
"""

from fastapi import APIRouter

from app.api.v1 import itinerary, meta, pois, trips

api_router = APIRouter()
api_router.include_router(pois.router)
api_router.include_router(meta.router)
api_router.include_router(itinerary.router)
api_router.include_router(trips.router)
