"""分享出去的行程快照。

为什么存整份 JSON 而不是拆成 trip + trip_item 两张表：
行程是「一次生成、只读回放」的产物，拆表只在需要按景点统计时才划算。
先用 JSONB 换开发速度，真要做「热门路线排行」时再拆。
"""

from datetime import datetime

from sqlalchemy import DateTime, Integer, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class Trip(Base):
    __tablename__ = "trips"
    __table_args__ = {
        "schema": "clean",
        "comment": "分享的行程快照：一条 code 对应一份前端生成的 JSON",
    }

    id: Mapped[int] = mapped_column(Integer, primary_key=True)

    # 短码而不是自增 id：链接更好看，也不会暴露「总共分享了多少次」
    code: Mapped[str] = mapped_column(
        String(16), unique=True, index=True, nullable=False
    )

    payload: Mapped[dict] = mapped_column(JSONB, nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    def __repr__(self) -> str:
        return f"<Trip code={self.code}>"
