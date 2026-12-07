"""表结构演进：补 4 个前端弹窗需要的字段，并从贴源表回填。

联调时前端提需求 → 后端加字段 → 回填历史数据，这是常态。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import text  # noqa: E402

from app.core.database import engine  # noqa: E402

ALTER_SQL = text(
    """
    ALTER TABLE clean.pois
        ADD COLUMN IF NOT EXISTS address    text,
        ADD COLUMN IF NOT EXISTS open_time  text,
        ADD COLUMN IF NOT EXISTS tel        text,
        ADD COLUMN IF NOT EXISTS type_label text
    """
)

BACKFILL_SQL = text(
    """
    UPDATE clean.pois AS p
    SET address    = s.address,
        open_time  = s.open_time,
        tel        = s.tel,
        type_label = s.type_label
    FROM clean.xian_pois_data AS s
    WHERE s.id = p.source_id
    """
)

VERIFY_SQL = text(
    """
    SELECT count(*) FILTER (WHERE address IS NOT NULL)    AS with_address,
           count(*) FILTER (WHERE open_time IS NOT NULL)  AS with_open_time,
           count(*) FILTER (WHERE tel IS NOT NULL)        AS with_tel,
           count(*) FILTER (WHERE type_label IS NOT NULL) AS with_type_label
    FROM clean.pois
    """
)


def main() -> None:
    with engine.begin() as conn:
        conn.execute(ALTER_SQL)
        result = conn.execute(BACKFILL_SQL)
        print(f"回填 {result.rowcount} 行")

    with engine.connect() as conn:
        print(dict(conn.execute(VERIFY_SQL).mappings().one()))


if __name__ == "__main__":
    main()