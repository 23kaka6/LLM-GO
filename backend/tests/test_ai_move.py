import asyncio
import contextlib
import json

from app.database import connect, init_db
from app.game_service import _game_lock, create_game, get_game, human_move, run_ai_move, subscribe_ai_move
from app.llm_client import LLMError, LLMResult
from app.model_service import create_model
from go_engine.board import Board
from go_engine.prompting import append_correction, initial_messages, parse_reply

API_KEY = "sk-test-12345678"


def reply(
    content: str,
    finish_reason: str = "stop",
    reasoning: str | None = None,
    prompt_tokens: int = 3,
    completion_tokens: int = 2,
    latency_ms: int = 7,
) -> LLMResult:
    return LLMResult(
        content=content,
        reasoning=reasoning,
        finish_reason=finish_reason,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        latency_ms=latency_ms,
    )


class ScriptedLLM:
    def __init__(self, script: list[LLMResult | Exception]):
        self.script = list(script)
        self.calls: list[dict] = []

    async def chat(
        self,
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
        self.calls.append(
            {
                "base_url": base_url,
                "api_key": api_key,
                "model": model,
                "messages": messages,
                "temperature": temperature,
                "max_tokens": max_tokens,
                "timeout_sec": timeout_sec,
                "extra_params": extra_params,
            }
        )
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


async def start_game(tmp_path, human_color="B", board_size=19, komi=None, prompt_mode="ascii_and_history"):
    db = str(tmp_path / "arena.db")
    await init_db(db)
    model = await create_model(
        db,
        name="DeepSeek",
        provider="deepseek",
        base_url="http://127.0.0.1:8001/v1",
        api_key=API_KEY,
        model_id="deepseek-chat",
    )
    game = await create_game(
        db,
        model_config_id=model["id"],
        board_size=board_size,
        komi=komi,
        human_color=human_color,
        prompt_mode=prompt_mode,
    )
    return db, game


async def _raw_snapshot(db: str, game_id: int) -> dict:
    conn = await connect(db)
    try:
        row = await (
            await conn.execute(
                "SELECT model_config_snapshot_json FROM games WHERE id = ?",
                (game_id,),
            )
        ).fetchone()
    finally:
        await conn.close()
    return json.loads(row["model_config_snapshot_json"])


def _opening_messages() -> list[dict]:
    return initial_messages(
        size=19,
        komi=7.5,
        to_play="B",
        mode="ascii_and_history",
        ascii_board=Board(19).to_ascii(),
        history=[],
    )


async def _drain(agen):
    return [event async for event in agen]


async def _wait_for_lock_waiter(game_id: int) -> None:
    lock = _game_lock(game_id)
    for _ in range(100):
        waiters = getattr(lock, "_waiters", None)
        if waiters:
            return
        await asyncio.sleep(0.01)
    raise AssertionError("第二路请求没有停在这一手的锁上")


async def test_third_retry_forfeits_and_keeps_earlier_errors(tmp_path):
    db, game = await start_game(tmp_path, human_color="W")
    llm = ScriptedLLM([reply("没有坐标")] * 4)
    events = [event async for event in run_ai_move(db, game["id"], llm, lambda: False)]
    assert events[-1]["event"] == "game_over"
    assert events[-1]["data"]["termination"] == "forfeit_illegal"
    assert events[-1]["data"]["winner"] == "W"
    state = await get_game(db, game["id"])
    assert len(state["pending_attempts"]) == 4
    assert state["stats"]["violation_count"] == 4
    assert state["stats"]["first_legal_rate"] == 0
    assert [event["event"] for event in events] == [
        "attempt_start",
        "attempt_failed",
        "attempt_start",
        "attempt_failed",
        "attempt_start",
        "attempt_failed",
        "attempt_start",
        "attempt_failed",
        "game_over",
    ]
    assert [attempt["attempt_index"] for attempt in state["pending_attempts"]] == [0, 1, 2, 3]
    assert [attempt["error_type"] for attempt in state["pending_attempts"]] == ["format_error"] * 4
    assert len(llm.calls) == 4
    assert state["status"] == "finished"
    assert state["moves"] == []


async def test_think_tag_is_stored_when_api_reasoning_is_empty(tmp_path):
    db, game = await start_game(tmp_path, human_color="W")
    llm = ScriptedLLM(
        [
            reply("<think>MOVE: A1\n先占角</think>\n没有坐标", reasoning=None),
            reply("<think>MOVE: A1</think>\nMOVE: D4", reasoning="API 已给出推理"),
        ]
    )
    events = [event async for event in run_ai_move(db, game["id"], llm, lambda: False)]
    assert events[1]["event"] == "attempt_failed"
    assert events[1]["data"]["reasoning_content"] == "MOVE: A1\n先占角"
    assert events[1]["data"]["error_type"] == "format_error"
    state = await get_game(db, game["id"])
    attempts = state["moves"][0]["attempts"]
    failed = next(attempt for attempt in attempts if attempt["error_type"] == "format_error")
    legal = next(attempt for attempt in attempts if attempt["is_valid"])
    assert failed["reasoning_content"] == "MOVE: A1\n先占角"
    assert failed["parsed_coord"] is None
    assert legal["reasoning_content"] == "API 已给出推理"
    assert legal["parsed_coord"] == "D4"
    assert state["moves"][0]["coord"] == "D4"


async def test_api_error_does_not_consume_retry_slot(tmp_path):
    db, game = await start_game(tmp_path, human_color="W")
    first = ScriptedLLM([reply("MOVE: Z9"), LLMError("timeout")])
    events = [event async for event in run_ai_move(db, game["id"], first, lambda: False)]
    assert events[-1]["event"] == "api_error"
    state = await get_game(db, game["id"])
    assert state["status"] == "playing"
    assert [a["attempt_index"] for a in state["pending_attempts"]] == [0, 1]
    second = ScriptedLLM([reply("MOVE: D4")])
    done = [event async for event in run_ai_move(db, game["id"], second, lambda: False)]
    assert done[-1]["event"] == "move_committed"
    state = await get_game(db, game["id"])
    assert state["stats"]["violation_count"] == 1
    assert state["stats"]["violations_by_type"]["out_of_bounds"] == 1
    assert "api_error" not in state["stats"]["violations_by_type"]
    assert [event["event"] for event in events] == [
        "attempt_start",
        "attempt_failed",
        "attempt_start",
        "api_error",
    ]
    assert events[-1]["data"]["retryable"] is True
    assert events[-1]["data"]["message"] == "timeout"
    raw = await _raw_snapshot(db, game["id"])
    assert API_KEY not in game["model_config_snapshot_json"]
    assert raw["api_key"] == API_KEY
    assert second.calls[0]["api_key"] == raw["api_key"]
    assert second.calls[0]["model"] == "deepseek-chat"
    assert second.calls[0]["base_url"] == "http://127.0.0.1:8001/v1"
    assert second.calls[0]["extra_params"] == {}
    detail = parse_reply("MOVE: Z9", 19).error_detail
    expected = append_correction(_opening_messages(), "MOVE: Z9", detail, False)
    assert second.calls[0]["messages"] == expected
    attempts = state["moves"][0]["attempts"]
    assert [attempt["attempt_index"] for attempt in attempts if attempt["error_type"] == "api_error"] == [1]
    assert [attempt["attempt_index"] for attempt in attempts if attempt["is_valid"]] == [1]
    assert state["moves"][0]["coord"] == "D4"
    assert state["status"] == "playing"


async def test_length_with_move_is_legal_and_without_move_is_format_error(tmp_path):
    db, game = await start_game(tmp_path, human_color="W")
    llm = ScriptedLLM([
        reply("", finish_reason="length"),
        reply("MOVE: D4", finish_reason="length"),
    ])
    events = [event async for event in run_ai_move(db, game["id"], llm, lambda: False)]
    assert events[1]["data"]["error_type"] == "format_error"
    assert "max_tokens" in events[1]["data"]["error_detail"]
    assert "输出因达到 max_tokens 截断" in events[1]["data"]["error_detail"]
    assert events[-1]["event"] == "move_committed"
    assert [event["event"] for event in events] == [
        "attempt_start",
        "attempt_failed",
        "attempt_start",
        "move_committed",
    ]
    state = await get_game(db, game["id"])
    assert state["status"] == "playing"
    assert state["moves"][0]["coord"] == "D4"
    assert state["stats"]["violation_count"] == 1
    assert state["stats"]["violations_by_type"]["format_error"] == 1
    correction = llm.calls[1]["messages"][-1]["content"]
    assert "输出因达到 max_tokens 截断" in correction
    assert "请缩短推理" in correction


async def test_disconnect_before_second_request_keeps_playing(tmp_path):
    db, game = await start_game(tmp_path, human_color="W")
    llm = ScriptedLLM([reply("没有坐标")] * 4)

    def is_disconnected():
        return len(llm.calls) >= 1

    events = [event async for event in run_ai_move(db, game["id"], llm, is_disconnected)]
    assert len(llm.calls) == 1
    assert [event["event"] for event in events] == ["attempt_start", "attempt_failed"]
    state = await get_game(db, game["id"])
    assert state["status"] == "playing"
    assert state["winner"] is None
    assert state["termination"] is None
    assert state["stats"]["violation_count"] == 1
    assert len(state["pending_attempts"]) == 1
    assert state["pending_attempts"][0]["error_type"] == "format_error"
    assert state["pending_attempts"][0]["attempt_index"] == 0


async def test_second_request_waits_for_the_inflight_move(tmp_path):
    db, game = await start_game(tmp_path, human_color="W")

    class HoldingLLM(ScriptedLLM):
        def __init__(self):
            super().__init__([reply("MOVE: D4")])
            self.started = asyncio.Event()
            self.release = asyncio.Event()

        async def chat(self, **kwargs):
            self.started.set()
            await self.release.wait()
            return await super().chat(**kwargs)

    holder = HoldingLLM()
    collected = asyncio.create_task(_drain(run_ai_move(db, game["id"], holder, lambda: False)))
    await asyncio.wait_for(holder.started.wait(), timeout=2)
    second = ScriptedLLM([reply("MOVE: Q16")])
    follow = asyncio.create_task(_drain(run_ai_move(db, game["id"], second, lambda: False)))
    await _wait_for_lock_waiter(game["id"])
    assert second.calls == []
    mid = await get_game(db, game["id"])
    assert mid["moves"] == []
    holder.release.set()
    first_events = await asyncio.wait_for(collected, timeout=2)
    second_events = await asyncio.wait_for(follow, timeout=2)
    assert first_events[-1]["event"] == "move_committed"
    assert [event["event"] for event in second_events] == ["attempt_start", "move_committed"]
    assert second_events[-1]["data"]["move"]["coord"] == "D4"
    assert second.calls == []
    final = await get_game(db, game["id"])
    assert [move["coord"] for move in final["moves"]] == ["D4"]
    assert final["status"] == "playing"


async def test_follower_plays_when_the_holder_is_cancelled(tmp_path):
    db, game = await start_game(tmp_path, human_color="W")

    class HoldingLLM(ScriptedLLM):
        def __init__(self):
            super().__init__([reply("MOVE: D4")])
            self.started = asyncio.Event()
            self.release = asyncio.Event()

        async def chat(self, **kwargs):
            self.started.set()
            await self.release.wait()
            return await super().chat(**kwargs)

    holder = HoldingLLM()
    collected = asyncio.create_task(_drain(run_ai_move(db, game["id"], holder, lambda: False)))
    await asyncio.wait_for(holder.started.wait(), timeout=2)
    second = ScriptedLLM([reply("MOVE: Q16")])
    follow = asyncio.create_task(_drain(run_ai_move(db, game["id"], second, lambda: False)))
    await _wait_for_lock_waiter(game["id"])
    collected.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await collected
    events = await asyncio.wait_for(follow, timeout=2)
    assert events[-1]["event"] == "move_committed"
    assert events[-1]["data"]["move"]["coord"] == "Q16"
    assert len(second.calls) == 1
    final = await get_game(db, game["id"])
    assert [move["coord"] for move in final["moves"]] == ["Q16"]


async def test_leaving_the_page_keeps_the_model_thinking(tmp_path):
    db, game = await start_game(tmp_path, human_color="W")

    class HoldingLLM(ScriptedLLM):
        def __init__(self):
            super().__init__([reply("MOVE: D4")])
            self.started = asyncio.Event()
            self.release = asyncio.Event()
            self.cancelled = asyncio.Event()

        async def chat(self, **kwargs):
            self.started.set()
            try:
                await self.release.wait()
            except asyncio.CancelledError:
                self.cancelled.set()
                raise
            return await super().chat(**kwargs)

    holder = HoldingLLM()
    first = subscribe_ai_move(db, game["id"], holder, lambda: False)
    opened = await anext(first)
    assert opened["event"] == "attempt_start"
    started_at = opened["data"]["started_at"]
    await first.aclose()
    await asyncio.sleep(0.05)
    assert not holder.cancelled.is_set()
    mid = await get_game(db, game["id"])
    assert mid["thinking_since"] == started_at
    assert mid["moves"] == []

    second_llm = ScriptedLLM([reply("MOVE: Q16")])
    follow = subscribe_ai_move(db, game["id"], second_llm, lambda: False)
    replayed = await anext(follow)
    assert replayed["event"] == "attempt_start"
    assert replayed["data"]["started_at"] == started_at
    assert second_llm.calls == []

    holder.release.set()
    events = [replayed]
    async for event in follow:
        events.append(event)
    assert events[-1]["event"] == "move_committed"
    assert events[-1]["data"]["move"]["coord"] == "D4"
    assert len(holder.calls) == 1
    assert second_llm.calls == []
    final = await get_game(db, game["id"])
    assert final["thinking_since"] is None
    assert [move["coord"] for move in final["moves"]] == ["D4"]


async def test_saved_thinking_clock_is_reused_after_refresh(tmp_path):
    db, game = await start_game(tmp_path, human_color="W")
    saved = "2026-11-26T01:02:03+00:00"
    conn = await connect(db)
    try:
        await conn.execute(
            "UPDATE games SET thinking_started_at = ? WHERE id = ?",
            (saved, game["id"]),
        )
        await conn.commit()
    finally:
        await conn.close()
    llm = ScriptedLLM([reply("MOVE: D4")])
    events = [event async for event in subscribe_ai_move(db, game["id"], llm, lambda: False)]
    starts = [event for event in events if event["event"] == "attempt_start"]
    assert starts[0]["data"]["started_at"] == saved
    final = await get_game(db, game["id"])
    assert final["moves"][0]["coord"] == "D4"
    assert final["thinking_since"] is None


async def test_fourth_attempt_can_still_be_legal(tmp_path):
    db, game = await start_game(tmp_path, human_color="W")
    llm = ScriptedLLM([reply("没有坐标")] * 3 + [reply("MOVE: D4")])
    events = [event async for event in run_ai_move(db, game["id"], llm, lambda: False)]
    assert events[-1]["event"] == "move_committed"
    assert all(event["event"] != "game_over" for event in events)
    state = await get_game(db, game["id"])
    assert state["status"] == "playing"
    assert state["stats"]["violation_count"] == 3
    assert state["moves"][0]["coord"] == "D4"
    assert [attempt["attempt_index"] for attempt in state["moves"][0]["attempts"]] == [0, 1, 2, 3]
    assert state["moves"][0]["attempts"][-1]["is_valid"] is True


async def test_api_error_at_attempt_three_does_not_forfeit(tmp_path):
    db, game = await start_game(tmp_path, human_color="W")
    first = ScriptedLLM([reply("没有坐标")] * 3 + [LLMError("timeout")])
    events = [event async for event in run_ai_move(db, game["id"], first, lambda: False)]
    assert events[-1]["event"] == "api_error"
    state = await get_game(db, game["id"])
    assert state["status"] == "playing"
    assert state["termination"] is None
    assert state["stats"]["violation_count"] == 3
    assert [attempt["attempt_index"] for attempt in state["pending_attempts"]] == [0, 1, 2, 3]
    assert state["pending_attempts"][-1]["error_type"] == "api_error"
    second = ScriptedLLM([reply("MOVE: D4")])
    done = [event async for event in run_ai_move(db, game["id"], second, lambda: False)]
    assert done[-1]["event"] == "move_committed"
    state = await get_game(db, game["id"])
    assert state["status"] == "playing"
    assert state["termination"] is None
    valid = [attempt for attempt in state["moves"][0]["attempts"] if attempt["is_valid"]]
    assert valid[0]["attempt_index"] == 3
    assert state["stats"]["violation_count"] == 3


async def test_pass_and_resign_commit_move(tmp_path):
    db, game = await start_game(tmp_path, human_color="W")
    passed = ScriptedLLM([reply("MOVE: PASS")])
    events = [event async for event in run_ai_move(db, game["id"], passed, lambda: False)]
    assert events[-1]["event"] == "move_committed"
    state = await get_game(db, game["id"])
    assert state["status"] == "playing"
    assert state["to_move"] == "human"
    assert state["moves"][-1]["coord"] == "PASS"
    assert state["moves"][-1]["actor"] == "llm"

    await human_move(db, game["id"], "D4")
    resigned = ScriptedLLM([reply("MOVE: RESIGN")])
    done = [event async for event in run_ai_move(db, game["id"], resigned, lambda: False)]
    assert done[-1]["event"] == "game_over"
    assert done[-1]["data"]["termination"] == "resign_llm"
    assert done[-1]["data"]["winner"] == "W"
    state = await get_game(db, game["id"])
    assert state["status"] == "finished"
    assert state["termination"] == "resign_llm"
    assert state["winner"] == "W"
    assert state["moves"][-1]["coord"] == "RESIGN"
    assert state["moves"][-1]["actor"] == "llm"


async def test_occupied_point_consumes_a_rule_attempt(tmp_path):
    db, game = await start_game(tmp_path, human_color="B")
    await human_move(db, game["id"], "D4")
    llm = ScriptedLLM([reply("MOVE: D4"), reply("MOVE: Q16")])
    events = [event async for event in run_ai_move(db, game["id"], llm, lambda: False)]
    assert events[1]["event"] == "attempt_failed"
    assert events[1]["data"]["error_type"] == "occupied"
    assert events[1]["data"]["error_detail"] == "该交叉点已有棋子"
    assert events[-1]["event"] == "move_committed"
    state = await get_game(db, game["id"])
    assert state["moves"][-1]["coord"] == "Q16"
    assert state["stats"]["violation_count"] == 1
    assert state["stats"]["violations_by_type"]["occupied"] == 1
    assert "该交叉点已有棋子" in llm.calls[1]["messages"][-1]["content"]


async def test_game_keeps_the_model_selected_at_the_start(tmp_path):
    from app.model_service import update_model

    db, game = await start_game(tmp_path, human_color="W")
    original = game["model_id_snapshot"]
    await update_model(
        db,
        game["model_config_id"],
        name="改后的模型",
        model_id="qwen3.8-max-0902",
        base_url="https://example.invalid/v1",
        api_key="sk-rotated-key-9999",
        max_tokens=16384,
    )
    llm = ScriptedLLM([reply("MOVE: Q16")])
    events = [event async for event in run_ai_move(db, game["id"], llm, lambda: False)]
    assert events[-1]["event"] == "move_committed"
    assert llm.calls[0]["model"] == original
    assert llm.calls[0]["base_url"] == "http://127.0.0.1:8001/v1"
    assert llm.calls[0]["api_key"] == "sk-rotated-key-9999"
    state = await get_game(db, game["id"])
    assert state["model_name"] == "DeepSeek"
    assert state["model_id_snapshot"] == original
