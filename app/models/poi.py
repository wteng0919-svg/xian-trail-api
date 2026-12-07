"""POI 模型：一张表 = 一个类。"""

from datetime import datetime

from geoalchemy2 import Geometry
from geoalchemy2.elements import WKBElement
from sqlalchemy import Boolean, DateTime, Float, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class POI(Base):
    __tablename__ = "pois"
    # 建到你已经分好层的 clean schema 里，而不是糊在 public
    __table_args__ = {
        "schema": "clean",
        "comment": "西安景点 POI（EPSG:4326），寻迹长安后端主表",
    }

    # ---------- 你点名的 5 个 ----------
    id: Mapped[int] = mapped_column(Integer, primary_key=True)          # 自增主键
    name: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    rating: Mapped[float | None] = mapped_column(Float)
    geom: Mapped[WKBElement] = mapped_column(
        Geometry(geometry_type="POINT", srid=4326, spatial_index=True),
        nullable=False,
    )

    # ---------- 我建议顺手加的 4 个（删掉也能跑通）----------
    source_id: Mapped[str | None] = mapped_column(String(32), unique=True, index=True)
    district: Mapped[str | None] = mapped_column(String(32), index=True)
    heat: Mapped[int | None] = mapped_column(Integer)
    featured: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    address: Mapped[str | None] = mapped_column(Text)
    open_time: Mapped[str | None] = mapped_column(Text)
    tel: Mapped[str | None] = mapped_column(Text)
    type_label: Mapped[str | None] = mapped_column(Text)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    def __repr__(self) -> str:  # 调试时 print(poi) 才有可读输出
        return f"<POI id={self.id} name={self.name!r} category={self.category!r}>"