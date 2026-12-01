from fastapi import APIRouter, Depends

from app.game_service import dashboard
from app.main import get_db, raise_mapped

router = APIRouter(prefix="/api", tags=["dashboard"])


@router.get("/dashboard")
async def get_dashboard(
    board_size: int | None = None,
    prompt_mode: str | None = None,
    include_undo: bool = False,
    finished_only: bool = True,
    db: str = Depends(get_db),
) -> list[dict]:
    try:
        return await dashboard(
            db,
            board_size=board_size,
            prompt_mode=prompt_mode,
            include_undo=include_undo,
            finished_only=finished_only,
        )
    except Exception as exc:
        raise_mapped(exc)
