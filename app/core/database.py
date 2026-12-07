"""数据库连接层：engine 和 Session 的唯一产地。"""

from collections.abc import Generator

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import settings

# 全项目只有一个 engine —— 它内部维护的就是连接池
engine = create_engine(
    settings.database_url,
    pool_pre_ping=True,     # 借出连接前先探活，Docker 重启后不会拿到死连接
    pool_size=5,            # 常驻连接数
    max_overflow=10,        # 峰值可临时多开 10 条
    pool_recycle=1800,      # 30 分钟回收，防止被 PG 的 idle 超时掐断
    echo=settings.db_echo,  # true 时把每条 SQL 打到控制台
)

SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,        # 别自动 flush，提交时机由你控制
    expire_on_commit=False, # commit 后对象仍可读，方便直接序列化返回
)


class Base(DeclarativeBase):
    """所有 ORM 模型的基类。继承它 = 注册到 metadata。"""


def get_db() -> Generator[Session, None, None]:
    """FastAPI 依赖：每个请求发一个 Session，请求结束必定归还。"""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()