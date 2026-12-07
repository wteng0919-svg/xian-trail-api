"""配置中心：全项目唯一读 .env 的地方。"""

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

# 本文件在 app/core/config.py，往上数三级就是项目根目录
BASE_DIR = Path(__file__).resolve().parents[2]
load_dotenv(BASE_DIR / ".env")


@dataclass(frozen=True)
class Settings:
    """frozen=True：配置一旦加载就不许改，免得运行中被偷偷覆盖。"""

    database_url: str
    db_echo: bool = False
    app_name: str = "寻迹长安 API"

    # ---------- 大模型 ----------
    deepseek_api_key: str = ""
    deepseek_base_url: str = "https://api.deepseek.com"
    deepseek_model: str = "deepseek-chat"
    llm_timeout: float = 60.0        # 读超时，模型慢，给足
    llm_max_retries: int = 2         # 网络抖动重试次数
    force_fallback: bool = False     # 强制走兜底，用来测降级路径

    @property
    def llm_enabled(self) -> bool:
        """没配 key 就是没开 AI，接口自动降级，不是报错。"""
        return bool(self.deepseek_api_key)


def _load() -> Settings:
    url = os.getenv("DATABASE_URL")
    if not url:
        raise RuntimeError(
            "没读到 DATABASE_URL。请确认项目根目录有 .env，内容形如：\n"
            "DATABASE_URL=postgresql+psycopg2://gis:你的密码@127.0.0.1:5432/gisdb"
        )
    return Settings(
        database_url=url,
        db_echo=os.getenv("DB_ECHO", "false").lower() == "true",
        deepseek_api_key=os.getenv("DEEPSEEK_API_KEY", ""),
        deepseek_base_url=os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
        deepseek_model=os.getenv("DEEPSEEK_MODEL", "deepseek-chat"),
        llm_timeout=float(os.getenv("LLM_TIMEOUT", "60")),
        llm_max_retries=int(os.getenv("LLM_MAX_RETRIES", "2")),
        force_fallback=os.getenv("FORCE_FALLBACK", "false").lower() == "true",
    )


settings = _load()