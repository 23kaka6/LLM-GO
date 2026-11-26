import asyncio
import contextlib
import json
from collections.abc import AsyncIterator
from typing import Literal

import anyio
from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response, StreamingResponse

from app.llm_client import LLMError

from app.game_service import (
    create_game,
    enter_scoring,
    export_jsonl,
    export_sgf,
    get_game,
    human_move,
    list_games,
    resign,
    resume,
    run_ai_move,
    score_confirm,
    score_preview,
    undo,
)
from app.main import get_db, get_llm, raise_mapped
from app.schemas import DeadStones, GameCreate, HumanMove

router = APIRouter(prefix="/api/games", tags=["games"])


def _sse(event: dict) -> str:
    data = json.dumps(event["data"], ensure_ascii=False)
    return f"event: {event['event']}\ndata: {data}\n\n"


async def _empty() -> AsyncIterator[str]:
    if False:
        yield ""


class _RacingLLM:
    """Cancel an in-flight model call when the SSE client disconnects first."""

    def __init__(self, inner, disconnected: asyncio.Event) -> None:
        self.inner = inner
        self.disconnected = disconnected

    async def chat(self, **kwargs):
        if self.disconnected.is_set():
            raise LLMError("client disconnected")
        call = asyncio.create_task(self.inner.chat(**kwargs))
        stopped = asyncio.create_task(self.disconnected.wait())
        try:
            await asyncio.wait({call, stopped}, return_when=asyncio.FIRST_COMPLETED)
            if call.done() and not call.cancelled():
                return call.result()
            call.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await asyncio.shield(call)
            raise LLMError("client disconnected")
        finally:
            if not stopped.done():
                stopped.cancel()
            if not call.done():
                call.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await asyncio.shield(call)


class _DisconnectStream(StreamingResponse):
    def __init__(self, content: AsyncIterator[str], disconnected: asyncio.Event) -> None:
        super().__init__(
            content,
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )
        self.disconnected = disconnected

    async def __call__(self, scope, receive, send) -> None:
        async def listen() -> None:
            while True:
                message = await receive()
                if message["type"] == "http.disconnect":
                    self.disconnected.set()
                    return

        async with anyio.create_task_group() as task_group:
            task_group.start_soon(listen)
            try:
                await self.stream_response(send)
            finally:
                task_group.cancel_scope.cancel()


@router.post("")
async def post_game(body: GameCreate, db: str = Depends(get_db)) -> dict:
    try:
        return await create_game(db, **body.model_dump())
    except Exception as exc:
        raise_mapped(exc)


@router.get("")
async def get_games(
    model_id: int | None = None,
    board_size: int | None = None,
    prompt_mode: str | None = None,
    status: str | None = None,
    termination: str | None = None,
    include_undo: bool = True,
    limit: int = Query(default=20, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: str = Depends(get_db),
) -> dict:
    try:
        return await list_games(
            db,
            model_config_id=model_id,
            board_size=board_size,
            prompt_mode=prompt_mode,
            status=status,
            termination=termination,
            include_undo=include_undo,
            limit=limit,
            offset=offset,
        )
    except Exception as exc:
        raise_mapped(exc)


@router.get("/{game_id}")
async def get_one(game_id: int, db: str = Depends(get_db)) -> dict:
    try:
        return await get_game(db, game_id)
    except Exception as exc:
        raise_mapped(exc)


@router.post("/{game_id}/human-move")
async def post_human_move(game_id: int, body: HumanMove, db: str = Depends(get_db)) -> dict:
    try:
        return await human_move(db, game_id, body.coord)
    except Exception as exc:
        raise_mapped(exc)


@router.post("/{game_id}/ai-move")
async def post_ai_move(
    game_id: int,
    db: str = Depends(get_db),
    llm=Depends(get_llm),
):
    disconnected = asyncio.Event()
    agen = run_ai_move(db, game_id, _RacingLLM(llm, disconnected), lambda: disconnected.is_set())
    try:
        first = await anext(agen)
    except StopAsyncIteration:
        await agen.aclose()
        return _DisconnectStream(_empty(), disconnected)
    except Exception as exc:
        await agen.aclose()
        raise_mapped(exc)
    except BaseException:
        await agen.aclose()
        raise

    async def events() -> AsyncIterator[str]:
        try:
            yield _sse(first)
            while not disconnected.is_set():
                next_task = asyncio.create_task(anext(agen))
                stop_task = asyncio.create_task(disconnected.wait())
                try:
                    while not next_task.done() and not stop_task.done():
                        done, _ = await asyncio.wait(
                            {next_task, stop_task},
                            timeout=15.0,
                            return_when=asyncio.FIRST_COMPLETED,
                        )
                        if not done:
                            yield ": ping\n\n"
                    if next_task.done() and not next_task.cancelled():
                        try:
                            event = next_task.result()
                        except StopAsyncIteration:
                            return
                        yield _sse(event)
                    else:
                        return
                finally:
                    if not stop_task.done():
                        stop_task.cancel()
                    if not next_task.done():
                        next_task.cancel()
                        with contextlib.suppress(asyncio.CancelledError, StopAsyncIteration):
                            await next_task
        finally:
            await agen.aclose()

    return _DisconnectStream(events(), disconnected)


@router.post("/{game_id}/enter-scoring")
async def post_enter_scoring(game_id: int, db: str = Depends(get_db)) -> dict:
    try:
        return await enter_scoring(db, game_id)
    except Exception as exc:
        raise_mapped(exc)


@router.post("/{game_id}/undo")
async def post_undo(game_id: int, db: str = Depends(get_db)) -> dict:
    try:
        return await undo(db, game_id)
    except Exception as exc:
        raise_mapped(exc)


@router.post("/{game_id}/resign")
async def post_resign(game_id: int, db: str = Depends(get_db)) -> dict:
    try:
        return await resign(db, game_id)
    except Exception as exc:
        raise_mapped(exc)


@router.post("/{game_id}/score-preview")
async def post_score_preview(game_id: int, body: DeadStones, db: str = Depends(get_db)) -> dict:
    try:
        return await score_preview(db, game_id, body.dead)
    except Exception as exc:
        raise_mapped(exc)


@router.post("/{game_id}/score-confirm")
async def post_score_confirm(game_id: int, body: DeadStones, db: str = Depends(get_db)) -> dict:
    try:
        return await score_confirm(db, game_id, body.dead)
    except Exception as exc:
        raise_mapped(exc)


@router.post("/{game_id}/resume")
async def post_resume(game_id: int, db: str = Depends(get_db)) -> dict:
    try:
        return await resume(db, game_id)
    except Exception as exc:
        raise_mapped(exc)


@router.get("/{game_id}/export")
async def export_game(
    game_id: int,
    export_format: Literal["sgf", "jsonl"] = Query(alias="format"),
    db: str = Depends(get_db),
) -> Response:
    try:
        if export_format == "sgf":
            body = await export_sgf(db, game_id)
            media = "application/x-go-sgf; charset=utf-8"
            ext = "sgf"
        else:
            body = await export_jsonl(db, game_id)
            media = "application/x-ndjson; charset=utf-8"
            ext = "jsonl"
    except Exception as exc:
        raise_mapped(exc)
    filename = f"game-{game_id}.{ext}"
    return Response(
        content=body,
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
