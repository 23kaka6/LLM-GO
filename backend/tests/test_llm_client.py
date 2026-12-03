import json

import httpx
import pytest

from app.llm_client import LLMError, LLMResult, _direct_hosts, chat, chat_allowing_direct
from app.main import llm_http_client


def _success_payload():
    return {
        "choices": [
            {
                "message": {
                    "role": "assistant",
                    "content": "MOVE: Q16",
                    "reasoning_content": "Black should invade the corner.",
                },
                "finish_reason": "stop",
            }
        ],
        "usage": {"prompt_tokens": 42, "completion_tokens": 17},
    }


@pytest.mark.asyncio
async def test_success_reads_reasoning_finish_usage_and_merges_extra_params():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["headers"] = dict(request.headers)
        captured["json"] = json.loads(request.content)
        return httpx.Response(200, json=_success_payload())

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        result = await chat(
            client,
            base_url="http://host/v1/",
            api_key="sk-secret",
            model="deepseek-chat",
            messages=[{"role": "user", "content": "play"}],
            temperature=0.2,
            max_tokens=4096,
            timeout_sec=30,
            extra_params={"top_p": 0.9, "stream": False},
        )

    assert isinstance(result, LLMResult)
    assert result.content == "MOVE: Q16"
    assert result.reasoning == "Black should invade the corner."
    assert result.finish_reason == "stop"
    assert result.prompt_tokens == 42
    assert result.completion_tokens == 17
    assert result.latency_ms >= 0

    assert captured["url"] == "http://host/v1/chat/completions"
    assert captured["headers"]["authorization"] == "Bearer sk-secret"
    body = captured["json"]
    assert body["top_p"] == 0.9
    assert body["stream"] is False
    assert body["model"] == "deepseek-chat"
    assert body["messages"] == [{"role": "user", "content": "play"}]
    assert "thinking_budget" not in body


@pytest.mark.asyncio
async def test_extra_params_do_not_replace_explicit_model_or_messages():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["json"] = json.loads(request.content)
        captured["headers"] = dict(request.headers)
        return httpx.Response(200, json=_success_payload())

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        await chat(
            client,
            base_url="http://host/v1",
            api_key="",
            model="real-model",
            messages=[{"role": "user", "content": "go"}],
            temperature=0.1,
            max_tokens=100,
            timeout_sec=5,
            extra_params={
                "model": "shadow",
                "messages": [{"role": "user", "content": "wrong"}],
                "frequency_penalty": 0.5,
            },
        )

    body = captured["json"]
    assert body["model"] == "real-model"
    assert body["messages"] == [{"role": "user", "content": "go"}]
    assert body["frequency_penalty"] == 0.5
    assert "thinking_budget" not in body
    assert "authorization" not in captured.get("headers", {})


@pytest.mark.asyncio
async def test_qwen_reasoning_is_capped_without_lowering_max_tokens():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["json"] = json.loads(request.content)
        return httpx.Response(200, json=_success_payload())

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        await chat(
            client,
            base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
            api_key="sk-test",
            model="qwen3.8-max-0902",
            messages=[{"role": "user", "content": "play"}],
            temperature=0.2,
            max_tokens=16384,
            timeout_sec=30,
            extra_params={},
        )

    body = captured["json"]
    assert body["max_tokens"] == 16384
    assert body["thinking_budget"] == 1024
    assert body["stream"] is True
    assert "reasoning_effort" not in body


@pytest.mark.asyncio
async def test_explicit_thinking_budget_is_kept():
    captured = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(json.loads(request.content))
        return httpx.Response(200, json=_success_payload())

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        await chat(
            client,
            base_url="http://host/v1",
            api_key="sk-test",
            model="qwen3.8-max-0902",
            messages=[{"role": "user", "content": "play"}],
            temperature=0.2,
            max_tokens=16384,
            timeout_sec=30,
            extra_params={"thinking_budget": 256},
        )
        await chat(
            client,
            base_url="http://host/v1",
            api_key="sk-test",
            model="qwen4-max",
            messages=[{"role": "user", "content": "play"}],
            temperature=0.2,
            max_tokens=16384,
            timeout_sec=30,
            extra_params={"enable_thinking": False},
        )

    assert captured[0]["thinking_budget"] == 256
    assert captured[0]["max_tokens"] == 16384
    assert captured[1]["enable_thinking"] is False
    assert "thinking_budget" not in captured[1]


@pytest.mark.asyncio
async def test_empty_api_key_omits_authorization_header():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["headers"] = dict(request.headers)
        return httpx.Response(200, json=_success_payload())

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        await chat(
            client,
            base_url="http://host/v1",
            api_key="",
            model="m",
            messages=[],
            temperature=0.0,
            max_tokens=1,
            timeout_sec=5,
            extra_params={},
        )

    assert "authorization" not in {k.lower() for k in captured["headers"]}


@pytest.mark.asyncio
async def test_default_stream_assembles_deltas_and_keeps_the_connection_open():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["json"] = json.loads(request.content)
        captured["accept"] = request.headers.get("accept")
        chunks = [
            {"choices": [{"delta": {"reasoning_content": "先看角"}, "finish_reason": None}]},
            {"choices": [{"delta": {"content": "MOVE: "}, "finish_reason": None}]},
            {
                "choices": [{"delta": {"content": "D4"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 11, "completion_tokens": 4},
            },
        ]
        body = "".join(f"data: {json.dumps(item, ensure_ascii=False)}\n\n" for item in chunks)
        body += "data: [DONE]\n\n"
        return httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        result = await chat(
            client,
            base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
            api_key="sk-test",
            model="deepseek-v4.1-flash-1017",
            messages=[{"role": "user", "content": "play"}],
            temperature=0.2,
            max_tokens=16384,
            timeout_sec=240,
            extra_params={},
        )

    assert captured["json"]["stream"] is True
    assert captured["accept"] == "text/event-stream"
    assert result.content == "MOVE: D4"
    assert result.reasoning == "先看角"
    assert result.finish_reason == "stop"
    assert result.prompt_tokens == 11
    assert result.completion_tokens == 4


@pytest.mark.asyncio
async def test_missing_message_content_becomes_empty_string():
    payload = {
        "choices": [{"message": {"role": "assistant"}, "finish_reason": "stop"}],
        "usage": {},
    }

    transport = httpx.MockTransport(lambda r: httpx.Response(200, json=payload))
    async with httpx.AsyncClient(transport=transport) as client:
        result = await chat(
            client,
            base_url="http://host",
            api_key="k",
            model="m",
            messages=[],
            temperature=0.0,
            max_tokens=1,
            timeout_sec=5,
            extra_params={},
        )

    assert result.content == ""


@pytest.mark.asyncio
async def test_http_500_raises_llm_error():
    transport = httpx.MockTransport(
        lambda r: httpx.Response(500, json={"error": "boom"})
    )
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(LLMError):
            await chat(
                client,
                base_url="http://host/v1",
                api_key="k",
                model="m",
                messages=[],
                temperature=0.0,
                max_tokens=1,
                timeout_sec=5,
                extra_params={},
            )


@pytest.mark.asyncio
async def test_timeout_raises_llm_error():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("read timed out")

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(LLMError):
            await chat(
                client,
                base_url="http://host/v1",
                api_key="k",
                model="m",
                messages=[],
                temperature=0.0,
                max_tokens=1,
                timeout_sec=5,
                extra_params={},
            )


@pytest.mark.asyncio
async def test_connect_error_reports_actual_time_not_the_timeout_limit():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("")

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(LLMError) as exc_info:
            await chat(
                client,
                base_url="http://host/v1",
                api_key="k",
                model="m",
                messages=[],
                temperature=0.0,
                max_tokens=1,
                timeout_sec=240,
                extra_params={},
            )
    message = str(exc_info.value)
    assert "连接中断" in message
    assert "实际用时" in message
    assert "240" not in message


async def test_connect_error_raises_llm_error():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(LLMError):
            await chat(
                client,
                base_url="http://host/v1",
                api_key="k",
                model="m",
                messages=[],
                temperature=0.0,
                max_tokens=1,
                timeout_sec=5,
                extra_params={},
            )


@pytest.mark.asyncio
async def test_loopback_ignores_system_proxy(monkeypatch):
    monkeypatch.setattr(
        "httpx._utils.getproxies",
        lambda: {"http": "http://127.0.0.1:9", "https": "http://127.0.0.1:9"},
    )
    client = llm_http_client()
    try:
        local = client._transport_for_url(httpx.URL("http://127.0.0.1:8765/v1/chat/completions"))
        remote = client._transport_for_url(httpx.URL("https://api.example.com/v1/chat/completions"))
        assert local is client._transport
        assert remote is not client._transport
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_empty_timeout_and_malformed_json_produce_clear_llm_error():
    def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("")

    async with httpx.AsyncClient(transport=httpx.MockTransport(timeout_handler)) as client:
        with pytest.raises(LLMError) as exc_info:
            await chat(
                client,
                base_url="http://host/v1",
                api_key="k",
                model="m",
                messages=[],
                temperature=0.0,
                max_tokens=1,
                timeout_sec=180,
                extra_params={},
            )
        assert "ReadTimeout" in str(exc_info.value)
        assert "实际用时" in str(exc_info.value)
        assert "180 秒" in str(exc_info.value)

    def bad_json_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="not-json")

    async with httpx.AsyncClient(transport=httpx.MockTransport(bad_json_handler)) as client:
        with pytest.raises(LLMError):
            await chat(
                client,
                base_url="http://host/v1",
                api_key="k",
                model="m",
                messages=[],
                temperature=0.0,
                max_tokens=1,
                timeout_sec=5,
                extra_params={},
            )


def _client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


@pytest.mark.asyncio
async def test_proxy_connection_failure_retries_directly_and_remembers_the_host():
    _direct_hosts.clear()
    calls = []

    def proxied(request: httpx.Request) -> httpx.Response:
        calls.append("proxy")
        raise httpx.ConnectError("")

    def direct(request: httpx.Request) -> httpx.Response:
        calls.append("direct")
        return httpx.Response(200, json=_success_payload())

    kwargs = dict(
        base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
        api_key="sk-test",
        model="deepseek-v4.1-flash-1017",
        messages=[{"role": "user", "content": "play"}],
        temperature=0.2,
        max_tokens=64,
        timeout_sec=30,
        extra_params={},
    )
    result = await chat_allowing_direct(lambda: _client(proxied), lambda: _client(direct), **kwargs)
    assert result.content == "MOVE: Q16"
    assert calls == ["proxy", "direct"]

    calls.clear()
    again = await chat_allowing_direct(lambda: _client(proxied), lambda: _client(direct), **kwargs)
    assert again.content == "MOVE: Q16"
    assert calls == ["direct"]
    _direct_hosts.clear()


@pytest.mark.asyncio
async def test_http_error_does_not_bypass_the_proxy():
    _direct_hosts.clear()
    calls = []

    def proxied(request: httpx.Request) -> httpx.Response:
        calls.append("proxy")
        return httpx.Response(500, json={"error": "boom"})

    def direct(request: httpx.Request) -> httpx.Response:
        calls.append("direct")
        return httpx.Response(200, json=_success_payload())

    with pytest.raises(LLMError):
        await chat_allowing_direct(
            lambda: _client(proxied),
            lambda: _client(direct),
            base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
            api_key="sk-test",
            model="m",
            messages=[],
            temperature=0.0,
            max_tokens=8,
            timeout_sec=5,
            extra_params={"stream": False},
        )
    assert calls == ["proxy"]
    _direct_hosts.clear()