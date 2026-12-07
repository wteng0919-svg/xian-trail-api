"""建表并体检。反复执行安全：create_all 只建缺的表，不动已有数据。"""

import sys
from pathlib import Path

# 让 `python scripts/init_db.py` 也能 import 到 app 包
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import inspect, text  # noqa: E402

from app.core.database import Base, engine  # noqa: E402
from app.models import poi as _poi  # noqa: E402,F401  必须导入，否则 Base 里没有这两张表
from app.models import trip as _trip  # noqa: E402,F401


def main() -> None:
    with engine.connect() as conn:
        print("PostGIS :", conn.execute(text("SELECT postgis_version()")).scalar())
        print("当前库  :", conn.execute(text("SELECT current_database()")).scalar())
        print("当前用户:", conn.execute(text("SELECT current_user")).scalar())

    Base.metadata.create_all(bind=engine)

    insp = inspect(engine)
    if not insp.has_table("pois", schema="clean"):
        raise SystemExit("建表失败：clean.pois 不存在，检查上面的报错")
    cols = insp.get_columns("pois", schema="clean")
    print(f"\nclean.pois 字段（{len(cols)} 个）：")
    for c in cols:
        null = "" if c["nullable"] else " NOT NULL"
        print(f"  {c['name']:<12} {str(c['type']):<24}{null}")

    with engine.connect() as conn:
        n = conn.execute(text("SELECT count(*) FROM clean.pois")).scalar()
    print(f"\n建表完成，clean.pois 当前 {n} 行。")

    # 分享表也是靠 create_all 建的，一起体检，免得前端调 /trips 才发现没表
    if not insp.has_table("trips", schema="clean"):
        raise SystemExit("建表失败：clean.trips 不存在，检查上面的报错")
    with engine.connect() as conn:
        n_trips = conn.execute(text("SELECT count(*) FROM clean.trips")).scalar()
    print(f"clean.trips 就绪，当前 {n_trips} 条分享记录。")


if __name__ == "__main__":
    main()