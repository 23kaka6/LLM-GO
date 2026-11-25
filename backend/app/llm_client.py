import time
from dataclasses import dataclass

import httpx


@dataclass
class LLMResult:
    content: str
    reasoning: str | None
    finish_reason: str | None
    prompt_tokens: int | None
    completion_tokens: int | None
    latency_ms: int


class LLMError(Exception):
    pass


def _chat_url(base_url: str) -> str:
    return base_url.rstrip("/") + "/chat/completions"


async def chat(
    client: httpx.AsyncClient,
    *,
    base_url: str,
    api_key: str,
    model: str,
    messages: list[dict],
    temperature: float,
    max_tokens: int,
    timeout_sec: int,
    extra_params: dict,
) -> LLMResult:
    url = _chat_url(base_url)
    body = dict(extra_params)
    body.update(
        {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
    )
    headers: dict[str, str] = {}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    started = time.perf_counter()
    try:
        response = await client.post(
            url, json=body, headers=headers, timeout=timeout_sec
        )
    except httpx.TimeoutException as exc:
        raise LLMError(str(exc)) from exc

    latency_ms = int((time.perf_counter() - started) * 1000)

    if response.status_code >= 400:
        raise LLMError(f"HTTP {response.status_code}: {response.text}")

    data = response.json()
    choice = data["choices"][0]
    message = choice.get("message") or {}
    raw_content = message.get("content")
    content = "" if raw_content is None else raw_content
    reasoning = message.get("reasoning_content")
    finish_reason = choice.get("finish_reason")
    usage = data.get("usage") or {}
    prompt_tokens = usage.get("prompt_tokens")
    completion_tokens = usage.get("completion_tokens")

    return LLMResult(
        content=content,
        reasoning=reasoning,
        finish_reason=finish_reason,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        latency_ms=latency_ms,
    )