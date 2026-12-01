import json

from fastapi import APIRouter, Depends, HTTPException, Response

from app.database import connect
from app.llm_client import LLMError
from app.main import get_db, get_llm
from app.model_service import create_model, get_model, list_models, soft_delete_model, update_model
from app.schemas import ModelCreate, ModelUpdate

router = APIRouter(prefix="/api/models", tags=["models"])


def _public(model: dict) -> dict:
    copied = dict(model)
    copied.pop("api_key", None)
    return copied


async def _active_row(path: str, model_id: int):
    conn = await connect(path)
    try:
        return await (
            await conn.execute(
                "SELECT * FROM model_configs WHERE id = ? AND is_deleted = 0",
                (model_id,),
            )
        ).fetchone()
    finally:
        await conn.close()


def _missing() -> HTTPException:
    return HTTPException(
        status_code=404,
        detail={"error_type": "not_found", "message": "模型配置不存在"},
    )


@router.get("")
async def get_models(db: str = Depends(get_db)) -> list[dict]:
    return [_public(model) for model in await list_models(db)]


@router.post("")
async def post_model(body: ModelCreate, db: str = Depends(get_db)) -> dict:
    created = await create_model(db, **body.model_dump())
    return _public(created)


@router.put("/{model_id}")
async def put_model(model_id: int, body: ModelUpdate, db: str = Depends(get_db)) -> dict:
    if await get_model(db, model_id) is None:
        raise _missing()
    updated = await update_model(db, model_id, **body.model_dump(exclude_unset=True))
    if updated is None:
        raise _missing()
    return _public(updated)


@router.delete("/{model_id}", status_code=204)
async def delete_model(model_id: int, db: str = Depends(get_db)) -> Response:
    if await get_model(db, model_id) is None:
        raise _missing()
    await soft_delete_model(db, model_id)
    return Response(status_code=204)


@router.post("/{model_id}/test")
async def test_model(model_id: int, db: str = Depends(get_db), llm=Depends(get_llm)) -> dict:
    row = await _active_row(db, model_id)
    if row is None:
        raise _missing()
    raw_extra = row["extra_params_json"] or "{}"
    extra = json.loads(raw_extra) if isinstance(raw_extra, str) else dict(raw_extra)
    try:
        result = await llm.chat(
            base_url=row["base_url"],
            api_key=row["api_key"],
            model=row["model_id"],
            messages=[{"role": "user", "content": "ping"}],
            temperature=row["temperature"],
            max_tokens=row["max_tokens"],
            timeout_sec=row["timeout_sec"],
            extra_params=extra,
        )
    except LLMError as exc:
        return {"latency_ms": None, "error": str(exc)}
    return {"latency_ms": result.latency_ms, "error": None}
