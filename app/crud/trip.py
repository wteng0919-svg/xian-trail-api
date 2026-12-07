"""行程分享的数据访问层。"""

import secrets

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.trip import Trip

# 去掉了容易混淆的 0/o/1/l
ALPHABET = "abcdefghijkmnpqrstuvwxyz23456789"


def _generate_code(length: int = 8) -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(length))


def create_trip(db: Session, payload: dict) -> Trip:
    """随机码理论上会撞，撞了就重新生成，最多 5 次。"""
    for _ in range(5):
        trip = Trip(code=_generate_code(), payload=payload)
        db.add(trip)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            continue
        db.refresh(trip)
        return trip

    raise RuntimeError("短码连续冲突，稍后再试")


def get_trip(db: Session, code: str) -> Trip | None:
    stmt = select(Trip).where(Trip.code == code)
    return db.execute(stmt).scalar_one_or_none()
