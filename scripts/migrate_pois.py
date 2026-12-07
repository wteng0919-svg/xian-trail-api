"""贴源层 → 服务层：规范化迁移。
幂等：重复执行不会产生重复行。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import text  # noqa: E402

from app.core.database import engine  # noqa: E402

# 给贴源表打上定位注释，防止后人再往里写
COMMENT_SQL = text(
    "COMMENT ON TABLE clean.xian_pois_data IS "
    "'贴源层：QGIS 导入的 POI 原样快照，只增不改，勿直接对外服务'"
)

MIGRATE_SQL = text(
    """
    INSERT INTO clean.pois
        (source_id, name, category, rating, district, heat, featured, description,
         address, open_time, tel, type_label, geom)
    SELECT
        s.id::varchar(32),
        btrim(s.name),
        s.category,
        s.rating,
        s.district,
        s.heat,
        COALESCE(s.featured, false),
        s.description,
        s.address,
        s.open_time,
        s.tel,
        s.type_label,
        -- 几何列必须放在最后，和 INSERT 的列顺序一一对应。
        -- 之前误放在第 9 位，会把 address 挤成 geometry、geom 收到 type_label，
        -- 执行时报 "parse error - invalid geometry"。
        ST_SetSRID(s.geometry, 4326)
    FROM clean.xian_pois_data AS s
    WHERE s.geometry IS NOT NULL
      AND NOT ST_IsEmpty(s.geometry)
      AND btrim(s.name) <> ''
    ON CONFLICT (source_id) DO UPDATE SET
        name        = EXCLUDED.name,
        category    = EXCLUDED.category,
        rating      = EXCLUDED.rating,
        district    = EXCLUDED.district,
        heat        = EXCLUDED.heat,
        featured    = EXCLUDED.featured,
        description = EXCLUDED.description,
        geom        = EXCLUDED.geom,
        address     = EXCLUDED.address,
        open_time   = EXCLUDED.open_time,
        tel         = EXCLUDED.tel,
        type_label  = EXCLUDED.type_label
    """
)

CHECK_SQL = text(
    """
    SELECT count(*) FILTER (WHERE p.id IS NULL)          AS only_in_source,
           count(*) FILTER (WHERE s.id IS NULL)          AS only_in_target,
           count(*) FILTER (WHERE NOT ST_Equals(p.geom, s.geometry)) AS geom_mismatch
    FROM clean.pois p
    FULL JOIN clean.xian_pois_data s ON s.id = p.source_id
    """
)


def main() -> None:
    # engine.begin() = 开事务，正常结束自动 commit，抛异常自动 rollback
    with engine.begin() as conn:
        conn.execute(COMMENT_SQL)

        src = conn.execute(text("SELECT count(*) FROM clean.xian_pois_data")).scalar()
        print(f"源表 clean.xian_pois_data : {src} 行")

        result = conn.execute(MIGRATE_SQL)
        print(f"本次写入/更新            : {result.rowcount} 行")

    # 换个连接再查，确认是真的落盘了（不是只在事务里）
    with engine.connect() as conn:
        dst = conn.execute(text("SELECT count(*) FROM clean.pois")).scalar()
        print(f"目标表 clean.pois         : {dst} 行")

        diff = conn.execute(CHECK_SQL).mappings().one()
        print(f"仅源表有 / 仅目标有 / 坐标不一致 : "
              f"{diff['only_in_source']} / {diff['only_in_target']} / {diff['geom_mismatch']}")

    if dst == 0:
        raise SystemExit("迁移后目标表仍是 0 行，检查上面的 SQL 报错")
    print("\n迁移完成。")


if __name__ == "__main__":
    main()