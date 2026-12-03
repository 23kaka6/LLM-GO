import asyncio
import json

from fastapi.testclient import TestClient

from app.database import init_db
from app.game_service import get_game
from app.llm_client import LLMResult
from app.main import app, get_db, get_llm

API_KEY = "sk-test-12345678"
ORIGIN = "http://127.0.0.1:5173"
LOCAL_ORIGIN = "http://localhost:5173"


def reply(content: str, latency_ms: int = 7) -> LLMResult:
    return LLMResult(
        content=content,
        reasoning=None,
        finish_reason="stop",
        prompt_tokens=3,
        completion_tokens=2,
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


def _use(db: str, llm: ScriptedLLM):
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_llm] = lambda: llm


async def test_http_api_covers_models_games_sse_dashboard_and_export(tmp_path):
    db = str(tmp_path / "api.db")
    await init_db(db)
    llm = ScriptedLLM(
        [
            reply("pong", latency_ms=15),
            reply("MOVE: E5"),
            reply("MOVE: PASS"),
        ]
    )
    _use(db, llm)
    try:
        with TestClient(app) as client:
            created = client.post(
                "/api/models",
                json={
                    "name": "DeepSeek",
                    "provider": "deepseek",
                    "base_url": "http://127.0.0.1:8001/v1",
                    "api_key": API_KEY,
                    "model_id": "deepseek-chat",
                    "temperature": 0.2,
                    "max_tokens": 4096,
                    "timeout_sec": 120,
                    "extra_params": {},
                },
            )
            assert created.status_code == 200
            model = created.json()
            assert model["name"] == "DeepSeek"
            assert "api_key" not in model
            assert API_KEY not in created.text
            assert model["api_key_masked"].startswith("sk-")

            listed = client.get("/api/models")
            assert listed.status_code == 200
            assert len(listed.json()) == 1
            assert API_KEY not in listed.text

            tested = client.post(f"/api/models/{model['id']}/test")
            assert tested.status_code == 200
            assert tested.json()["latency_ms"] == 15
            assert tested.json()["error"] is None
            assert API_KEY not in tested.text
            assert llm.calls[0]["api_key"] == API_KEY
            assert llm.calls[0]["model"] == "deepseek-chat"

            renamed = client.put(
                f"/api/models/{model['id']}",
                json={"name": "DeepSeek-R1"},
            )
            assert renamed.status_code == 200
            assert renamed.json()["name"] == "DeepSeek-R1"
            assert "api_key" not in renamed.json()

            missing_model = client.put("/api/models/99999", json={"name": "nope"})
            assert missing_model.status_code == 404

            game = client.post(
                "/api/games",
                json={
                    "model_config_id": model["id"],
                    "board_size": 9,
                    "komi": 5.5,
                    "human_color": "B",
                    "prompt_mode": "ascii_and_history",
                },
            )
            assert game.status_code == 200
            state = game.json()
            gid = state["id"]
            assert state["status"] == "playing"
            assert API_KEY not in game.text
            assert "api_key" not in json.loads(state["model_config_snapshot_json"])

            illegal = client.post(f"/api/games/{gid}/human-move", json={"coord": "ZZ"})
            assert illegal.status_code == 400

            moved = client.post(f"/api/games/{gid}/human-move", json={"coord": "D4"})
            assert moved.status_code == 200
            assert moved.json()["moves"][-1]["coord"] == "D4"
            assert API_KEY not in moved.text

            undone = client.post(f"/api/games/{gid}/undo")
            assert undone.status_code == 200
            assert undone.json()["moves"] == []

            empty_undo = client.post(f"/api/games/{gid}/undo")
            assert empty_undo.status_code == 409

            moved = client.post(f"/api/games/{gid}/human-move", json={"coord": "D4"})
            assert moved.status_code == 200

            with client.stream("POST", f"/api/games/{gid}/ai-move") as streamed:
                assert streamed.status_code == 200
                assert streamed.headers["content-type"].startswith("text/event-stream")
                body = "".join(streamed.iter_text())
            assert "move_committed" in body
            assert API_KEY not in body

            detail = client.get(f"/api/games/{gid}")
            assert detail.status_code == 200
            assert detail.json()["moves"][-1]["coord"] == "E5"
            assert API_KEY not in detail.text

            missing = client.get("/api/games/99999")
            assert missing.status_code == 404

            page = client.get("/api/games", params={"limit": 1})
            assert page.status_code == 200
            payload = page.json()
            assert payload["total"] == 1
            assert len(payload["items"]) == 1
            assert API_KEY not in page.text

            board = client.get(
                "/api/dashboard",
                params={
                    "board_size": 9,
                    "prompt_mode": "ascii_and_history",
                    "include_undo": "true",
                    "finished_only": "false",
                },
            )
            assert board.status_code == 200
            rows = board.json()
            assert rows[0]["model_config_id"] == model["id"]
            assert rows[0]["game_count"] >= 1

            exported = client.get(f"/api/games/{gid}/export", params={"format": "sgf"})
            assert exported.status_code == 200
            assert "filename" in exported.headers["content-disposition"]
            assert exported.headers["content-disposition"].endswith('.sgf"') or ".sgf" in exported.headers["content-disposition"]
            assert exported.text.startswith("(")

            jsonl = client.get(f"/api/games/{gid}/export", params={"format": "jsonl"})
            assert jsonl.status_code == 200
            assert "filename" in jsonl.headers["content-disposition"]
            assert ".jsonl" in jsonl.headers["content-disposition"]

            ai_turn = client.post(
                "/api/games",
                json={
                    "model_config_id": model["id"],
                    "board_size": 9,
                    "komi": None,
                    "human_color": "W",
                    "prompt_mode": "history_only",
                },
            )
            assert ai_turn.status_code == 200
            conflict = client.post(
                f"/api/games/{ai_turn.json()['id']}/human-move",
                json={"coord": "D4"},
            )
            assert conflict.status_code == 409

            resigned = client.post(
                "/api/games",
                json={
                    "model_config_id": model["id"],
                    "board_size": 9,
                    "human_color": "B",
                    "prompt_mode": "history_only",
                },
            )
            assert resigned.status_code == 200
            rid = resigned.json()["id"]
            done = client.post(f"/api/games/{rid}/resign")
            assert done.status_code == 200
            assert done.json()["status"] == "finished"
            assert done.json()["termination"] == "resign_human"

            scoring = client.post(
                "/api/games",
                json={
                    "model_config_id": model["id"],
                    "board_size": 9,
                    "human_color": "B",
                    "prompt_mode": "ascii_and_history",
                },
            )
            sid = scoring.json()["id"]
            assert client.post(f"/api/games/{sid}/human-move", json={"coord": "PASS"}).status_code == 200
            with client.stream("POST", f"/api/games/{sid}/ai-move") as streamed:
                assert streamed.status_code == 200
                assert "move_committed" in "".join(streamed.iter_text())
            early = client.post(f"/api/games/{gid}/score-preview", json={"dead": []})
            assert early.status_code == 409
            preview = client.post(f"/api/games/{sid}/score-preview", json={"dead": []})
            assert preview.status_code == 200
            assert "winner" in preview.json()
            resumed = client.post(f"/api/games/{sid}/resume")
            assert resumed.status_code == 200
            assert resumed.json()["status"] == "playing"
            assert client.post(f"/api/games/{sid}/human-move", json={"coord": "PASS"}).status_code == 200
            confirmed = client.post(f"/api/games/{sid}/score-confirm", json={"dead": []})
            assert confirmed.status_code == 200
            assert confirmed.json()["status"] == "finished"
            assert confirmed.json()["termination"] == "score"

            cors = client.get("/api/models", headers={"Origin": ORIGIN})
            assert cors.headers["access-control-allow-origin"] == ORIGIN
            local = client.get("/api/models", headers={"Origin": LOCAL_ORIGIN})
            assert local.headers["access-control-allow-origin"] == LOCAL_ORIGIN

            removed = client.delete(f"/api/models/{model['id']}")
            assert removed.status_code == 204
            assert client.get("/api/models").json() == []
            assert client.put(f"/api/models/{model['id']}", json={"name": "gone"}).status_code == 404
            assert client.delete(f"/api/models/{model['id']}").status_code == 404
            assert client.post(f"/api/models/{model['id']}/test").status_code == 404
    finally:
        app.dependency_overrides.clear()


async def test_unknown_model_config_is_404_and_rule_errors_stay_400(tmp_path):
    db = str(tmp_path / "api.db")
    await init_db(db)
    app.dependency_overrides[get_db] = lambda: db
    try:
        with TestClient(app) as client:
            missing = client.post(
                "/api/games",
                json={
                    "model_config_id": 99999,
                    "board_size": 9,
                    "human_color": "B",
                    "prompt_mode": "ascii_and_history",
                },
            )
            assert missing.status_code == 404

            ruled = client.post(
                "/api/games",
                json={
                    "model_config_id": 99999,
                    "board_size": 8,
                    "human_color": "B",
                    "prompt_mode": "ascii_and_history",
                },
            )
            assert ruled.status_code == 400
    finally:
        app.dependency_overrides.clear()


class HangingLLM:
    def __init__(self) -> None:
        self.started = asyncio.Event()
        self.release = asyncio.Event()
        self.cancelled = asyncio.Event()
        self.calls: list[dict] = []

    async def chat(self, **kwargs) -> LLMResult:
        self.calls.append(kwargs)
        self.started.set()
        try:
            await self.release.wait()
        except asyncio.CancelledError:
            self.cancelled.set()
            raise
        return reply("MOVE: E5")


async def test_disconnect_during_model_call_keeps_thinking_and_then_commits(tmp_path):
    db = str(tmp_path / "api.db")
    await init_db(db)
    llm = HangingLLM()
    _use(db, llm)
    try:
        with TestClient(app) as client:
            created = client.post(
                "/api/models",
                json={
                    "name": "DeepSeek",
                    "provider": "deepseek",
                    "base_url": "http://127.0.0.1:8001/v1",
                    "api_key": API_KEY,
                    "model_id": "deepseek-chat",
                },
            )
            assert created.status_code == 200
            game = client.post(
                "/api/games",
                json={
                    "model_config_id": created.json()["id"],
                    "board_size": 9,
                    "human_color": "W",
                    "prompt_mode": "ascii_and_history",
                },
            )
            assert game.status_code == 200
            gid = game.json()["id"]

        sent_request = False
        client_gone = asyncio.Event()

        async def receive():
            nonlocal sent_request
            if not sent_request:
                sent_request = True
                return {"type": "http.request", "body": b"", "more_body": False}
            await client_gone.wait()
            return {"type": "http.disconnect"}

        scope = {
            "type": "http",
            "asgi": {"version": "3.0", "spec_version": "2.4"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": f"/api/games/{gid}/ai-move",
            "raw_path": f"/api/games/{gid}/ai-move".encode(),
            "query_string": b"",
            "headers": [(b"host", b"test")],
            "client": ("127.0.0.1", 50000),
            "server": ("test", 80),
            "root_path": "",
        }

        async def send(message):
            return None

        task = asyncio.create_task(app(scope, receive, send))
        await asyncio.wait_for(llm.started.wait(), timeout=2)
        client_gone.set()
        await asyncio.wait_for(task, timeout=2)
        assert not llm.cancelled.is_set()
        mid = await get_game(db, gid)
        assert mid["moves"] == []
        assert mid["thinking_since"]
        llm.release.set()
        for _ in range(50):
            state = await get_game(db, gid)
            if state["moves"]:
                break
            await asyncio.sleep(0.02)
        else:
            raise AssertionError("后台思考没有落下")
        assert [move["coord"] for move in state["moves"]] == ["E5"]
        assert state["thinking_since"] is None
        assert len(llm.calls) == 1
    finally:
        app.dependency_overrides.clear()


async def test_enter_scoring_directly_and_score_or_resume(tmp_path):
    db = str(tmp_path / "api.db")
    await init_db(db)
    app.dependency_overrides[get_db] = lambda: db
    try:
        with TestClient(app) as client:
            model = client.post(
                "/api/models",
                json={
                    "name": "Spark",
                    "provider": "xfyun",
                    "base_url": "http://127.0.0.1:8001/v1",
                    "api_key": API_KEY,
                    "model_id": "spark-x2.6",
                },
            ).json()
            game = client.post(
                "/api/games",
                json={
                    "model_config_id": model["id"],
                    "board_size": 9,
                    "human_color": "B",
                    "prompt_mode": "ascii_and_history",
                },
            ).json()
            gid = game["id"]
            assert client.post(f"/api/games/{gid}/human-move", json={"coord": "D4"}).status_code == 200

            scoring = client.post(f"/api/games/{gid}/enter-scoring")
            assert scoring.status_code == 200
            assert scoring.json()["status"] == "scoring"
            assert client.post(f"/api/games/{gid}/enter-scoring").status_code == 409

            preview = client.post(f"/api/games/{gid}/score-preview", json={"dead": []})
            assert preview.status_code == 200
            assert preview.json()["black"] == 81.0
            assert preview.json()["white"] == 5.5

            resumed = client.post(f"/api/games/{gid}/resume")
            assert resumed.status_code == 200
            assert resumed.json()["status"] == "playing"
            assert resumed.json()["has_undo"] is False

            assert client.post(f"/api/games/{gid}/enter-scoring").status_code == 200
            finished = client.post(f"/api/games/{gid}/score-confirm", json={"dead": []})
            assert finished.status_code == 200
            assert finished.json()["status"] == "finished"
            assert finished.json()["termination"] == "score"
            assert finished.json()["winner"] == "B"
            assert finished.json()["black_score"] == 81.0
            assert finished.json()["white_score"] == 5.5
    finally:
        app.dependency_overrides.clear()
