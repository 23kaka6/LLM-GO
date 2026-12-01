from fastapi import APIRouter, Depends, HTTPException, Response

from app.main import get_db
from app.model_service import (
    create_endpoint,
    create_model,
    list_endpoints,
    soft_delete_endpoint,
    update_endpoint,
)
from app.schemas import EndpointCreate, EndpointModelCreate, EndpointUpdate

router = APIRouter(prefix="/api/endpoints", tags=["endpoints"])


def _missing() -> HTTPException:
    return HTTPException(
        status_code=404,
        detail={"error_type": "not_found", "message": "接口不存在"},
    )


@router.get("")
async def get_endpoints(db: str = Depends(get_db)) -> list[dict]:
    return await list_endpoints(db)


@router.post("")
async def post_endpoint(body: EndpointCreate, db: str = Depends(get_db)) -> dict:
    return await create_endpoint(db, **body.model_dump())


@router.put("/{endpoint_id}")
async def put_endpoint(
    endpoint_id: int, body: EndpointUpdate, db: str = Depends(get_db)
) -> dict:
    updated = await update_endpoint(db, endpoint_id, **body.model_dump(exclude_unset=True))
    if updated is None:
        raise _missing()
    return updated


@router.delete("/{endpoint_id}", status_code=204)
async def delete_endpoint(endpoint_id: int, db: str = Depends(get_db)) -> Response:
    await soft_delete_endpoint(db, endpoint_id)
    return Response(status_code=204)


@router.post("/{endpoint_id}/models")
async def post_endpoint_model(
    endpoint_id: int, body: EndpointModelCreate, db: str = Depends(get_db)
) -> dict:
    created = await create_model(
        db,
        name=body.name,
        provider="",
        base_url="",
        api_key="",
        model_id=body.model_id,
        temperature=body.temperature,
        max_tokens=body.max_tokens,
        timeout_sec=body.timeout_sec,
        extra_params=body.extra_params,
        endpoint_id=endpoint_id,
    )
    if created is None:
        raise _missing()
    created.pop("api_key", None)
    return created
