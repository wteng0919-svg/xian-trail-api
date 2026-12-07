"""大模型客户端：只负责协议层，不懂行程、不懂景点。"""

import logging
import time

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)


class LLMError(RuntimeError):
    """调用大模型失败。retryable=False 表示重试也没用（比如 key 错）。"""

    def __init__(self, message: str, retryable: bool = True) -> None:
        super().__init__(message)
        self.retryable = retryable


def chat_json(
    system: str,
    user: str,
    *,
    temperature: float = 0.4,
    max_tokens: int = 3000,
) -> str:
    """调 DeepSeek，返回模型输出的原始文本（可能是包着代码块的脏 JSON）。"""
    if not settings.llm_enabled:
        raise LLMError("未配置 DEEPSEEK_API_KEY", retryable=False)

    url = settings.deepseek_base_url.rstrip("/") + "/chat/completions"
    payload = {
        "model": settings.deepseek_model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "temperature": temperature,
        "max_tokens": max_tokens,
        "response_format": {"type": "json_object"},  # 要求返回 JSON 对象
        "stream": False,
    }
    headers = {
        "Authorization": f"Bearer {settings.deepseek_api_key}",
        "Content-Type": "application/json",
    }

    last_error: Exception | None = None
    for attempt in range(settings.llm_max_retries + 1):
        try:
            # 短连接：一次请求一个 client，用完即弃。
            # 高并发场景应该复用连接池（放进 lifespan），这里够用。
            with httpx.Client(timeout=settings.llm_timeout) as client:
                resp = client.post(url, json=payload, headers=headers)

            if resp.status_code == 429:
                raise LLMError("被限流 429")
            if resp.status_code >= 500:
                raise LLMError(f"上游错误 {resp.status_code}")
            if resp.status_code in (401, 402, 403):
                raise LLMError(f"鉴权/余额问题 {resp.status_code}，重试无用", retryable=False)
            if resp.status_code >= 400:
                raise LLMError(f"请求被拒 {resp.status_code}: {resp.text[:200]}", retryable=False)

            data = resp.json()
            content = data["choices"][0]["message"]["content"]
            if not content or not content.strip():
                raise LLMError("模型返回空内容")
            return content

        except (httpx.HTTPError, LLMError, KeyError, ValueError) as exc:
            last_error = exc
            if isinstance(exc, LLMError) and not exc.retryable:
                raise
            if attempt >= settings.llm_max_retries:
                break
            wait = 2 ** attempt          # 1s, 2s, 4s... 指数退避
            logger.warning("LLM 第 %s 次失败：%s，%ss 后重试", attempt + 1, exc, wait)
            time.sleep(wait)

    raise LLMError(f"大模型调用失败：{last_error}")