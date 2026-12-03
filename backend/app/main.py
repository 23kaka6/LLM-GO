from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.config import DEFAULT_DATABASE, database_target
from app.database import init_db
from app.game_service import GameError
from app.llm_client import chat_allowing_direct
from go_engine.board import IllegalMove

FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
CORS_ORIGINS = [
    "http://127.0.0.1:5173",
    "http://localhost:5173",
]


async def get_db() -> str:
    path = database_target()
    if path != "mysql":
        DEFAULT_DATABASE.parent.mkdir(parents=True, exist_ok=True)
    await init_db(path)
    from app.katago_gtp import ensure_katago_opponent

    await ensure_katago_opponent(path)
    return path


def llm_http_client() -> httpx.AsyncClient:
    """Keep the system proxy for remote models, and call loopback directly.

    httpx trusts the Windows proxy registry. That proxy answers 502 for a
    model server bound to another local port, so loopback mounts stay direct.
    """
    return httpx.AsyncClient(
        mounts={
            "all://127.0.0.1": None,
            "all://localhost": None,
            "all://[::1]": None,
        }
    )


def _direct_http_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(trust_env=False)


class LiveLLM:
    async def chat(self, **kwargs):
        return await chat_allowing_direct(llm_http_client, _direct_http_client, **kwargs)


def get_llm() -> LiveLLM:
    return LiveLLM()


def raise_mapped(exc: Exception) -> None:
    if isinstance(exc, GameError):
        status_code = 404 if exc.error_type == "not_found" else exc.status_code
        raise HTTPException(
            status_code=status_code,
            detail={"error_type": exc.error_type, "message": exc.detail},
        ) from exc
    if isinstance(exc, IllegalMove):
        raise HTTPException(
            status_code=400,
            detail={"error_type": exc.error_type, "message": exc.detail},
        ) from exc
    raise exc


def create_app() -> FastAPI:
    from app.routers import dashboard, endpoints, games, models

    application = FastAPI()
    application.add_middleware(
        CORSMiddleware,
        allow_origins=CORS_ORIGINS,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    application.include_router(models.router)
    application.include_router(endpoints.router)
    application.include_router(games.router)
    application.include_router(dashboard.router)
    if FRONTEND_DIST.is_dir():
        application.mount(
            "/",
            StaticFiles(directory=str(FRONTEND_DIST), html=True),
            name="frontend",
        )
    return application


app = create_app()
