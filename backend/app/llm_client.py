import json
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


# qwen3.8-max 默认把思维链放到模型允许的最大长度，和 max_tokens 无关。
# 1024 约覆盖已经下成功的短思考；想满后接口会立刻输出最终着法。
_THINKING_BUDGET = 1024


def _cap_reasoning(model: str, body: dict) -> None:
    if "thinking_budget" in body or "reasoning_effort" in body:
        return
    if body.get("enable_thinking") is False:
        return
    name = model.strip().lower()
    if name.startswith("qwen3") or name.startswith("qwen4"):
        body["thinking_budget"] = _THINKING_BUDGET


def _chat_url(base_url: str) -> str:
    trimmed = base_url.rstrip("/")
    if trimmed.endswith("/chat/completions"):
        return trimmed
    return trimmed + "/chat/completions"


def _spent(seconds: float) -> str:
    if seconds < 10:
        return f"{seconds:.1f} 秒"
    whole = int(round(seconds))
    minutes, rest = divmod(whole, 60)
    if minutes == 0:
        return f"{whole} 秒"
    return f"{minutes} 分 {rest} 秒"


def _http_failure(exc: httpx.HTTPError, elapsed: float, timeout_sec: int) -> str:
    """Report the time actually spent. The configured limit is not the elapsed time."""
    spent = _spent(elapsed)
    kind = type(exc).__name__
    detail = str(exc).strip()
    if isinstance(exc, httpx.TimeoutException):
        return f"{kind}，实际用时 {spent}，已到超时上限 {timeout_sec} 秒"
    if detail:
        return f"{detail}，实际用时 {spent}"
    return f"{kind}，连接中断，实际用时 {spent}"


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
    _cap_reasoning(model, body)
    if "stream" not in body:
        body["stream"] = True
    headers: dict[str, str] = {}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    if body.get("stream"):
        headers["Accept"] = "text/event-stream"

    started = time.perf_counter()
    req_timeout = httpx.Timeout(float(timeout_sec), connect=min(30.0, float(timeout_sec)))
    try:
        if not body.get("stream"):
            response = await client.post(url, json=body, headers=headers, timeout=req_timeout)
            latency_ms = int((time.perf_counter() - started) * 1000)
            if response.status_code >= 400:
                raise LLMError(f"HTTP {response.status_code}: {response.text}")
            return _result_from_bytes(response.content, latency_ms)
        async with client.stream("POST", url, json=body, headers=headers, timeout=req_timeout) as response:
            if response.status_code >= 400:
                raw = (await response.aread()).decode("utf-8", "replace")
                raise LLMError(f"HTTP {response.status_code}: {raw}")
            ctype = response.headers.get("content-type", "")
            if "text/event-stream" in ctype:
                result = await _result_from_sse(response)
            else:
                result = _result_from_bytes(await response.aread(), 0)
            result.latency_ms = int((time.perf_counter() - started) * 1000)
            return result
    except httpx.HTTPError as exc:
        raise LLMError(_http_failure(exc, time.perf_counter() - started, timeout_sec)) from exc


def _result_from_bytes(raw: bytes, latency_ms: int) -> LLMResult:
    text = raw.decode("utf-8", "replace").strip()
    if text.startswith("data:"):
        result = _result_from_sse_text(text)
        result.latency_ms = latency_ms
        return result
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise LLMError("模型返回格式异常：JSON") from exc
    return _result_from_json(data, latency_ms)


def _result_from_json(data: dict, latency_ms: int) -> LLMResult:
    try:
        choice = data["choices"][0]
    except (KeyError, IndexError, TypeError) as exc:
        raise LLMError(f"模型返回格式异常：{type(exc).__name__}") from exc
    message = choice.get("message") or choice.get("delta") or {}
    raw_content = message.get("content")
    usage = data.get("usage") or {}
    return LLMResult(
        content="" if raw_content is None else raw_content,
        reasoning=message.get("reasoning_content") or message.get("reasoning"),
        finish_reason=choice.get("finish_reason"),
        prompt_tokens=usage.get("prompt_tokens"),
        completion_tokens=usage.get("completion_tokens"),
        latency_ms=latency_ms,
    )


def _absorb(data: dict, parts: dict) -> None:
    if not isinstance(data, dict):
        raise LLMError("模型返回格式异常：JSON")
    error = data.get("error")
    if error:
        message = error.get("message") if isinstance(error, dict) else str(error)
        raise LLMError(message or "模型流式返回错误")
    usage = data.get("usage") or {}
    if usage.get("prompt_tokens") is not None:
        parts["prompt"] = usage.get("prompt_tokens")
    if usage.get("completion_tokens") is not None:
        parts["completion"] = usage.get("completion_tokens")
    choices = data.get("choices") or []
    if not choices:
        return
    choice = choices[0]
    delta = choice.get("delta") or choice.get("message") or {}
    content = delta.get("content")
    if isinstance(content, str):
        parts["content"] += content
    reasoning = delta.get("reasoning_content")
    if reasoning is None:
        reasoning = delta.get("reasoning")
    if isinstance(reasoning, str):
        parts["reasoning"] += reasoning
    if choice.get("finish_reason"):
        parts["finish"] = choice["finish_reason"]


def _parts_to_result(parts: dict, latency_ms: int) -> LLMResult:
    return LLMResult(
        content=parts["content"],
        reasoning=parts["reasoning"] or None,
        finish_reason=parts["finish"],
        prompt_tokens=parts["prompt"],
        completion_tokens=parts["completion"],
        latency_ms=latency_ms,
    )


def _result_from_sse_text(text: str) -> LLMResult:
    parts = {"content": "", "reasoning": "", "finish": None, "prompt": None, "completion": None}
    for line in text.splitlines():
        payload = _sse_payload(line)
        if payload is None:
            continue
        if payload == "[DONE]":
            break
        try:
            data = json.loads(payload)
        except ValueError as exc:
            raise LLMError("模型返回格式异常：JSON") from exc
        _absorb(data, parts)
    return _parts_to_result(parts, 0)


def _sse_payload(line: str) -> str | None:
    stripped = line.strip()
    if not stripped or stripped.startswith(":"):
        return None
    if not stripped.startswith("data:"):
        return None
    return stripped[5:].strip()


# Hosts whose system proxy dropped the connection. Later calls go direct.
_direct_hosts: set[str] = set()


def _request_host(base_url: str) -> str:
    return httpx.URL(base_url).host or ""


def _should_bypass_proxy(exc: LLMError) -> bool:
    """A local proxy can reset TLS before the request reaches the model."""
    cause: BaseException | None = exc
    while cause is not None:
        if isinstance(cause, (httpx.ConnectError, httpx.ProxyError, httpx.RemoteProtocolError, httpx.ConnectTimeout)):
            return True
        cause = cause.__cause__
    text = str(exc).lower()
    return "connecterror" in text or "连接中断" in str(exc) or "disconnected" in text


async def chat_allowing_direct(open_proxied, open_direct, **kwargs) -> LLMResult:
    """Use the system proxy, and retry once directly when the proxy itself fails."""
    host = _request_host(str(kwargs.get("base_url", "")))
    if host in _direct_hosts:
        async with open_direct() as client:
            return await chat(client, **kwargs)
    try:
        async with open_proxied() as client:
            return await chat(client, **kwargs)
    except LLMError as exc:
        if not _should_bypass_proxy(exc):
            raise
        async with open_direct() as client:
            result = await chat(client, **kwargs)
        if host:
            _direct_hosts.add(host)
        return result


async def _result_from_sse(response: httpx.Response) -> LLMResult:
    parts = {"content": "", "reasoning": "", "finish": None, "prompt": None, "completion": None}
    async for line in response.aiter_lines():
        payload = _sse_payload(line)
        if payload is None:
            continue
        if payload == "[DONE]":
            break
        try:
            data = json.loads(payload)
        except ValueError as exc:
            raise LLMError("模型返回格式异常：JSON") from exc
        _absorb(data, parts)
    return _parts_to_result(parts, 0)