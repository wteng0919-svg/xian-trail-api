"""行程分享的 HTTP 层。"""

import json
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.crud import trip as trip_crud
from app.schemas.trip import TripCreate, TripCreated, TripDetail

router = APIRouter(prefix="/trips", tags=["trips"])

# 一份 7 天行程序列化后大约 20~40 KB，200 KB 已经非常宽松
MAX_PAYLOAD_BYTES = 200_000


@router.post(
    "",
    response_model=TripCreated,
    status_code=201,
    summary="保存行程快照，返回短码",
)
def create_trip(
    body: TripCreate,
    db: Annotated[Session, Depends(get_db)],
) -> TripCreated:
    size = len(json.dumps(body.payload, ensure_ascii=False).encode("utf-8"))
    if size > MAX_PAYLOAD_BYTES:
        raise HTTPException(status_code=413, detail="行程过大，无法保存")

    trip = trip_crud.create_trip(db, body.payload)
    return TripCreated(code=trip.code, url_path=f"/?trip_id={trip.code}")


@router.get(
    "/{code}",
    response_model=TripDetail,
    summary="按短码取回行程",
)
def get_trip(
    code: str,
    db: Annotated[Session, Depends(get_db)],
) -> TripDetail:
    trip = trip_crud.get_trip(db, code)
    if trip is None:
        raise HTTPException(status_code=404, detail="没有这条行程，可能已过期")

    return TripDetail(
        code=trip.code, payload=trip.payload, created_at=trip.created_at
    )
