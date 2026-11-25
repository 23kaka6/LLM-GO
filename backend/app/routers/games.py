import json
from collections.abc import AsyncIterator
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response, StreamingResponse

from app.game_service import (
    create_game,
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
    request: Request,
    db: str = Depends(get_db),
    llm=Depends(get_llm),
):
    stopped = False

    def is_disconnected() -> bool:
        return stopped

    agen = run_ai_move(db, game_id, llm, is_disconnected)
    try:
        first = await anext(agen)
    except StopAsyncIteration:
        await agen.aclose()
        return StreamingResponse(_empty(), media_type="text/event-stream")
    except Exception as exc:
        await agen.aclose()
        raise_mapped(exc)
    except BaseException:
        await agen.aclose()
        raise

    async def events() -> AsyncIterator[str]:
        nonlocal stopped
        try:
            yield _sse(first)
            async for event in agen:
                if stopped or await request.is_disconnected():
                    stopped = True
                    break
                yield _sse(event)
        finally:
            stopped = True
            await agen.aclose()

    return StreamingResponse(events(), media_type="text/event-stream")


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
