import asyncio
import contextlib
import json
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import datetime, timezone

import anyio

from app.database import connect
from app.llm_client import LLMError
from app.model_service import mask_api_key
from app.stats import RULE_ERROR_TYPES, measure_game, summarize_game
from go_engine.board import BLACK, EMPTY, WHITE, Board, IllegalMove
from go_engine.coordinates import classify_token, gtp_to_point, point_to_gtp
from go_engine.prompting import append_correction, initial_messages, parse_reply, reasoning_to_store
from go_engine.sgf import moves_to_sgf

_DEFAULT_KOMI = {9: 5.5, 13: 7.5, 19: 7.5}
_PROMPT_MODES = {"ascii_and_history", "history_only"}
_TRUNCATION_NOTE = "输出因达到 max_tokens 截断"
_game_locks: dict[tuple[int, int], asyncio.Lock] = {}
_thinking_since: dict[int, str] = {}


class GameError(Exception):
    status_code = 400

    def __init__(self, error_type: str, detail: str) -> None:
        super().__init__(detail)
        self.error_type = error_type
        self.detail = detail


class GameConflict(GameError):
    status_code = 409

    def __init__(self, detail: str) -> None:
        super().__init__("conflict", detail)


class GameNotFound(GameError):
    status_code = 404

    def __init__(self, detail: str = "对局不存在") -> None:
        super().__init__("not_found", detail)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _as_bool(value: object) -> bool:
    return bool(value)


def _parse_json(value, default):
    if value is None or value == "":
        return default
    if isinstance(value, (list, dict)):
        return value
    return json.loads(value)


def _opponent(color: str) -> str:
    return "W" if color == "B" else "B"


def _captured_of(move: dict) -> list[str]:
    if isinstance(move.get("captured"), list):
        return [str(coord) for coord in move["captured"]]
    return [str(coord) for coord in _parse_json(move.get("captured_coords_json"), [])]


def _normalize_action(coord: str, size: int) -> tuple[str, tuple[int, int] | None]:
    kind, point = classify_token(str(coord).strip(), size)
    if kind == "pass":
        return "PASS", None
    if kind == "resign":
        return "RESIGN", None
    if kind == "point" and point is not None:
        return point_to_gtp(point[0], point[1], size), point
    shown = str(coord).strip().upper()
    if kind == "out_of_bounds":
        raise IllegalMove("out_of_bounds", f"坐标 {shown} 超出 {size} 路棋盘，或使用了不存在的列")
    raise IllegalMove("format", f"{coord} 不是合法坐标、PASS 或 RESIGN")


def replay_board(moves: list[dict], size: int) -> Board:
    """Rebuild the board from recorded moves and their recorded captures.

    Reverted moves and RESIGN are skipped. PASS does not change the grid.
    Captures come from the move record, so a placed position is reproduced
    even when a stone would already have been removed by a fresh Board.play.
    """
    board = Board(size)
    ordered = sorted(moves, key=lambda move: (move.get("ply") or 0, move.get("id") or 0))
    for move in ordered:
        if _as_bool(move.get("is_reverted")):
            continue
        coord = str(move.get("coord", "")).strip().upper()
        if coord == "RESIGN":
            continue
        if coord == "PASS":
            board.seen.add(board.position_hash())
            continue
        row, col = gtp_to_point(coord, size)
        board.grid[row][col] = BLACK if move.get("color") == "B" else WHITE
        for captured in _captured_of(move):
            captured_row, captured_col = gtp_to_point(captured, size)
            board.grid[captured_row][captured_col] = EMPTY
        board.seen.add(board.position_hash())
    return board


@asynccontextmanager
async def _connection(path: str):
    conn = await connect(path)
    try:
        yield conn
    finally:
        await conn.close()


def _move_from_row(row) -> dict:
    return {
        "id": row["id"],
        "game_id": row["game_id"],
        "ply": row["ply"],
        "actor": row["actor"],
        "color": row["color"],
        "coord": row["coord"],
        "captured": _parse_json(row["captured_coords_json"], []),
        "board_hash": row["board_hash"],
        "is_reverted": _as_bool(row["is_reverted"]),
        "created_at": row["created_at"],
    }


def _attempt_from_row(row) -> dict:
    is_valid = row["is_valid"]
    if is_valid is not None:
        is_valid = _as_bool(is_valid)
    return {
        "id": row["id"],
        "game_id": row["game_id"],
        "ply": row["ply"],
        "attempt_index": row["attempt_index"],
        "prompt_messages": _parse_json(row["prompt_messages_json"], None),
        "raw_content": row["raw_content"],
        "reasoning_content": row["reasoning_content"],
        "finish_reason": row["finish_reason"],
        "parsed_coord": row["parsed_coord"],
        "is_valid": is_valid,
        "error_type": row["error_type"],
        "error_detail": row["error_detail"],
        "latency_ms": row["latency_ms"],
        "prompt_tokens": row["prompt_tokens"],
        "completion_tokens": row["completion_tokens"],
        "is_reverted": _as_bool(row["is_reverted"]),
        "created_at": row["created_at"],
    }


def _active(moves: list[dict]) -> list[dict]:
    return [move for move in moves if not move["is_reverted"]]


def _players(game) -> dict:
    raw = game["players_json"] if "players_json" in game.keys() else None
    if raw:
        data = json.loads(raw) if isinstance(raw, str) else raw
        if isinstance(data, dict) and "black" in data and "white" in data:
            return data
    human = str(game["human_color"]).upper()
    model = {
        "kind": "model",
        "model_config_id": game["model_config_id"],
        "name": game["model_name"],
        "model_id": game["model_id_snapshot"],
        "snapshot": json.loads(game["model_config_snapshot_json"]),
    }
    person = {"kind": "human", "name": "人类"}
    if human == "W":
        return {"black": model, "white": person}
    return {"black": person, "white": model}


def _side_player(game, color: str) -> dict:
    players = _players(game)
    return players["black" if color == "B" else "white"]


def _side_is_human(game, color: str) -> bool:
    return _side_player(game, color).get("kind") != "model"


def _public_player(player: dict) -> dict:
    if player.get("kind") != "model":
        return {"kind": "human", "name": "人类", "model_id": None, "model_config_id": None}
    return {
        "kind": "model",
        "name": player.get("name"),
        "model_id": player.get("model_id"),
        "model_config_id": player.get("model_config_id"),
    }


def _to_move(game, status: str, active_moves: list[dict]) -> str | None:
    if status != "playing":
        return None
    color = "B" if len(active_moves) % 2 == 0 else "W"
    return "human" if _side_is_human(game, color) else "llm"


def _stones(board: Board) -> list[dict]:
    stones = []
    for row in range(board.size):
        for col in range(board.size):
            cell = board.grid[row][col]
            if cell == EMPTY:
                continue
            stones.append(
                {
                    "coord": point_to_gtp(row, col, board.size),
                    "color": "B" if cell == BLACK else "W",
                }
            )
    return stones


def _public_snapshot(raw: str | None) -> str | None:
    """Mask api_key for callers. The database column keeps the raw key."""
    if raw is None:
        return None
    data = json.loads(raw)
    if not isinstance(data, dict):
        return raw
    secret = data.pop("api_key", None)
    if isinstance(secret, str):
        data["api_key_masked"] = mask_api_key(secret)
    return json.dumps(data, ensure_ascii=False)


def _present_loaded(game_row, moves: list[dict], attempts: list[dict]) -> dict:
    active = _active(moves)
    next_ply = len(active) + 1
    attempts_by_ply: dict[int, list[dict]] = {}
    pending = []
    for attempt in attempts:
        if attempt["is_reverted"]:
            continue
        if attempt["ply"] == next_ply:
            pending.append(attempt)
            continue
        attempts_by_ply.setdefault(attempt["ply"], []).append(attempt)

    public_moves = []
    for move in active:
        public = dict(move)
        public["attempts"] = attempts_by_ply.get(move["ply"], [])
        public_moves.append(public)

    board = replay_board(moves, game_row["board_size"])
    to_move = _to_move(game_row, game_row["status"], active)
    started = game_row["thinking_started_at"] if to_move == "llm" else None
    players = _players(game_row)
    payload = {
        "id": game_row["id"],
        "model_config_id": game_row["model_config_id"],
        "model_name": game_row["model_name"],
        "model_id_snapshot": game_row["model_id_snapshot"],
        "model_config_snapshot_json": _public_snapshot(game_row["model_config_snapshot_json"]),
        "board_size": game_row["board_size"],
        "komi": game_row["komi"],
        "human_color": game_row["human_color"],
        "prompt_mode": game_row["prompt_mode"],
        "max_retries": game_row["max_retries"],
        "status": game_row["status"],
        "winner": game_row["winner"],
        "termination": game_row["termination"],
        "black_score": game_row["black_score"],
        "white_score": game_row["white_score"],
        "dead_stones": _parse_json(game_row["dead_stones_json"], []),
        "has_undo": _as_bool(game_row["has_undo"]),
        "created_at": game_row["created_at"],
        "finished_at": game_row["finished_at"],
        "stones": _stones(board),
        "to_move": to_move,
        "thinking_since": started or None,
        "black_player": _public_player(players["black"]),
        "white_player": _public_player(players["white"]),
        "moves": public_moves,
        "pending_attempts": pending,
        "stats": summarize_game(moves, attempts, game_row["termination"]),
    }
    return payload


async def _fetch_game(conn, game_id: int):
    return await (await conn.execute("SELECT * FROM games WHERE id = ?", (game_id,))).fetchone()


async def _fetch_moves(conn, game_id: int) -> list[dict]:
    rows = await (
        await conn.execute(
            "SELECT * FROM moves WHERE game_id = ? ORDER BY ply, id",
            (game_id,),
        )
    ).fetchall()
    return [_move_from_row(row) for row in rows]


async def _fetch_attempts(conn, game_id: int) -> list[dict]:
    rows = await (
        await conn.execute(
            "SELECT * FROM llm_attempts WHERE game_id = ? ORDER BY ply, attempt_index, id",
            (game_id,),
        )
    ).fetchall()
    return [_attempt_from_row(row) for row in rows]


async def _load(conn, game_id: int):
    game = await _fetch_game(conn, game_id)
    if game is None:
        return None
    moves = await _fetch_moves(conn, game_id)
    attempts = await _fetch_attempts(conn, game_id)
    return game, moves, attempts


async def _present(conn, game_id: int) -> dict:
    loaded = await _load(conn, game_id)
    if loaded is None:
        raise GameNotFound()
    return _present_loaded(*loaded)


def _validate_create(board_size: int, prompt_mode: str) -> str:
    if board_size not in _DEFAULT_KOMI:
        raise GameError("invalid", "棋盘路数只支持 9、13、19")
    if prompt_mode not in _PROMPT_MODES:
        raise GameError("invalid", "prompt_mode 必须是 ascii_and_history 或 history_only")
    return prompt_mode


async def _resolve_player(conn, choice: dict | None, legacy_human: bool, legacy_model: dict | None) -> dict:
    if choice is None:
        if legacy_human:
            return {"kind": "human", "name": "人类"}
        return legacy_model
    kind = str(choice.get("kind") or "").lower()
    if kind == "human":
        return {"kind": "human", "name": "人类"}
    if kind != "model":
        raise GameError("invalid", "执棋方只能是 human 或 model")
    model_id = choice.get("model_config_id")
    if model_id is None:
        raise GameError("invalid", "模型一方必须选择一个模型")
    row = await (
        await conn.execute(
            "SELECT * FROM model_configs WHERE id = ? AND is_deleted = 0",
            (int(model_id),),
        )
    ).fetchone()
    if row is None:
        raise GameError("not_found", "模型配置不存在")
    return {
        "kind": "model",
        "model_config_id": row["id"],
        "name": row["name"],
        "model_id": row["model_id"],
        "snapshot": dict(row),
    }


async def create_game(
    db: str,
    *,
    model_config_id: int | None,
    board_size: int,
    komi: float | None,
    human_color: str | None,
    prompt_mode: str,
    black: dict | None = None,
    white: dict | None = None,
) -> dict:
    mode = _validate_create(board_size, prompt_mode)
    chosen_komi = _DEFAULT_KOMI[board_size] if komi is None else float(komi)
    async with _connection(db) as conn:
        if black is None and white is None:
            if model_config_id is None or not human_color:
                raise GameError("invalid", "请指定黑白双方")
            color = human_color.upper()
            if color not in {"B", "W"}:
                raise GameError("invalid", "human_color 必须是 B 或 W")
            row = await (
                await conn.execute(
                    "SELECT * FROM model_configs WHERE id = ? AND is_deleted = 0",
                    (model_config_id,),
                )
            ).fetchone()
            if row is None:
                raise GameError("not_found", "模型配置不存在")
            legacy_model = {
                "kind": "model",
                "model_config_id": row["id"],
                "name": row["name"],
                "model_id": row["model_id"],
                "snapshot": dict(row),
            }
            black_player = await _resolve_player(conn, None, color == "B", legacy_model)
            white_player = await _resolve_player(conn, None, color == "W", legacy_model)
        else:
            if black is None or white is None:
                raise GameError("invalid", "请同时指定黑方和白方")
            black_player = await _resolve_player(conn, black, False, None)
            white_player = await _resolve_player(conn, white, False, None)
        players = {"black": black_player, "white": white_player}
        model_sides = [player for player in (black_player, white_player) if player["kind"] == "model"]
        if model_sides:
            primary = model_sides[0]
            stored_model_id = primary["model_config_id"]
            stored_name = primary["name"]
            stored_model = primary["model_id"]
            stored_snapshot = json.dumps(primary["snapshot"], ensure_ascii=False)
        else:
            any_model = await (
                await conn.execute(
                    "SELECT * FROM model_configs WHERE is_deleted = 0 ORDER BY id LIMIT 1"
                )
            ).fetchone()
            if any_model is None:
                raise GameError("invalid", "还没有模型配置，暂时不能创建对局")
            stored_model_id = any_model["id"]
            stored_name = "人类对局"
            stored_model = "human"
            stored_snapshot = json.dumps(dict(any_model), ensure_ascii=False)
        humans = [color for color, player in (("B", black_player), ("W", white_player)) if player["kind"] == "human"]
        stored_human = humans[0] if len(humans) == 1 else "B"
        cursor = await conn.execute(
            """
            INSERT INTO games (
                model_config_id, model_name, model_id_snapshot, model_config_snapshot_json,
                board_size, komi, human_color, prompt_mode, max_retries,
                status, has_undo, players_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 3, 'playing', 0, ?, ?)
            """,
            (
                stored_model_id,
                stored_name,
                stored_model,
                stored_snapshot,
                board_size,
                chosen_komi,
                stored_human,
                mode,
                json.dumps(players, ensure_ascii=False),
                _now(),
            ),
        )
        await conn.commit()
        return await _present(conn, cursor.lastrowid)


async def get_game(db: str, game_id: int) -> dict:
    async with _connection(db) as conn:
        return await _present(conn, game_id)


async def delete_game(db: str, game_id: int) -> None:
    await cancel_live_turn(game_id)
    async with _connection(db) as conn:
        row = await _fetch_game(conn, game_id)
        if row is None:
            raise GameNotFound()
        try:
            await conn.execute("DELETE FROM llm_attempts WHERE game_id = ?", (game_id,))
            await conn.execute("DELETE FROM moves WHERE game_id = ?", (game_id,))
            await conn.execute("DELETE FROM games WHERE id = ?", (game_id,))
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise


async def list_games(
    db: str,
    *,
    model_config_id: int | None,
    board_size: int | None,
    prompt_mode: str | None,
    status: str | None,
    termination: str | None,
    include_undo: bool,
    limit: int,
    offset: int,
) -> dict:
    clauses = ["1 = 1"]
    args: list[object] = []
    if model_config_id is not None:
        clauses.append(
            """(
                model_config_id = ?
                OR CAST(json_extract(players_json, '$.black.model_config_id') AS CHAR) = ?
                OR CAST(json_extract(players_json, '$.white.model_config_id') AS CHAR) = ?
            )"""
        )
        args.extend([model_config_id, model_config_id, model_config_id])
    if board_size is not None:
        clauses.append("board_size = ?")
        args.append(board_size)
    if prompt_mode is not None:
        clauses.append("prompt_mode = ?")
        args.append(prompt_mode)
    if status is not None:
        clauses.append("status = ?")
        args.append(status)
    if termination is not None:
        clauses.append("termination = ?")
        args.append(termination)
    if not include_undo:
        clauses.append("has_undo = 0")
    where = " AND ".join(clauses)
    async with _connection(db) as conn:
        total_row = await (
            await conn.execute(f"SELECT COUNT(*) AS n FROM games WHERE {where}", args)
        ).fetchone()
        id_rows = await (
            await conn.execute(
                f"SELECT id FROM games WHERE {where} ORDER BY id DESC LIMIT ? OFFSET ?",
                (*args, limit, offset),
            )
        ).fetchall()
        items = [await _present(conn, row["id"]) for row in id_rows]
    return {"items": items, "total": total_row["n"]}


async def _insert_attempt(conn, game_id: int, ply: int, attempt: dict, now: str) -> None:
    messages = attempt.get("prompt_messages")
    if messages is None and "prompt_messages_json" in attempt:
        messages_json = attempt["prompt_messages_json"]
    elif messages is None:
        messages_json = None
    else:
        messages_json = json.dumps(messages, ensure_ascii=False)
    is_valid = attempt.get("is_valid")
    if isinstance(is_valid, bool):
        is_valid = int(is_valid)
    await conn.execute(
        """
        INSERT INTO llm_attempts (
            game_id, ply, attempt_index, prompt_messages_json, raw_content,
            reasoning_content, finish_reason, parsed_coord, is_valid, error_type,
            error_detail, latency_ms, prompt_tokens, completion_tokens,
            is_reverted, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
        """,
        (
            game_id,
            attempt.get("ply", ply),
            attempt.get("attempt_index", 0),
            messages_json,
            attempt.get("raw_content"),
            attempt.get("reasoning_content"),
            attempt.get("finish_reason"),
            attempt.get("parsed_coord"),
            is_valid,
            attempt.get("error_type"),
            attempt.get("error_detail"),
            attempt.get("latency_ms"),
            attempt.get("prompt_tokens"),
            attempt.get("completion_tokens"),
            attempt.get("created_at", now),
        ),
    )


async def commit_move(
    db: str,
    game_id: int,
    *,
    actor: str,
    coord: str,
    attempts: list[dict] | None = None,
) -> dict:
    if actor not in {"human", "llm"}:
        raise GameError("invalid", "actor 必须是 human 或 llm")
    async with _connection(db) as conn:
        loaded = await _load(conn, game_id)
        if loaded is None:
            raise GameNotFound()
        game, moves, _attempt_rows = loaded
        canon, point = _normalize_action(coord, game["board_size"])
        if game["status"] == "finished":
            raise GameConflict("对局已结束")
        if game["status"] != "playing" and not (
            game["status"] == "scoring" and canon == "RESIGN" and actor == "human"
        ):
            raise GameConflict("当前不能落子")

        active = _active(moves)
        side = "B" if len(active) % 2 == 0 else "W"
        expected_actor = "human" if _side_is_human(game, side) else "llm"
        humans = [color for color in ("B", "W") if _side_is_human(game, color)]
        if canon == "RESIGN" and actor == "human" and len(humans) == 1:
            move_color = humans[0]
        else:
            if actor != expected_actor:
                raise GameConflict("还没轮到你落子")
            move_color = side

        board = replay_board(moves, game["board_size"])
        captured: list[str] = []
        if point is not None:
            color_int = BLACK if move_color == "B" else WHITE
            captured_points = board.play(color_int, point[0], point[1])
            captured = [point_to_gtp(row, col, game["board_size"]) for row, col in captured_points]
        digest = board.position_hash()
        ply = len(active) + 1
        now = _now()
        try:
            await conn.execute(
                """
                INSERT INTO moves (
                    game_id, ply, actor, color, coord, captured_coords_json,
                    board_hash, is_reverted, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?)
                """,
                (
                    game_id,
                    ply,
                    actor,
                    move_color,
                    canon,
                    json.dumps(captured, ensure_ascii=False),
                    digest,
                    now,
                ),
            )
            for attempt in attempts or []:
                await _insert_attempt(conn, game_id, ply, attempt, now)
            if canon == "RESIGN":
                winner = _opponent(move_color)
                termination = "resign_human" if actor == "human" else "resign_llm"
                await conn.execute(
                    """
                    UPDATE games
                    SET status = 'finished', winner = ?, termination = ?, finished_at = ?
                    WHERE id = ?
                    """,
                    (winner, termination, now, game_id),
                )
            elif canon == "PASS" and active and str(active[-1]["coord"]).upper() == "PASS":
                await conn.execute(
                    "UPDATE games SET status = 'scoring' WHERE id = ?",
                    (game_id,),
                )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise
        return await _present(conn, game_id)


async def human_move(db: str, game_id: int, coord: str) -> dict:
    return await commit_move(db, game_id, actor="human", coord=coord)


def _undo_ids(active: list[dict], pending: list[dict]) -> list[int]:
    if not active and not pending:
        raise GameConflict("没有可悔的着法")
    if pending or (active and active[-1]["actor"] == "human"):
        if active and active[-1]["actor"] == "human":
            return [active[-1]["id"]]
        return []
    revert = [active[-1]["id"]]
    if len(active) >= 2 and active[-2]["actor"] == "human":
        revert.append(active[-2]["id"])
    return revert


async def _mark_reverted(conn, game_id: int, move_ids: list[int], plies: set[int], pending_ids: list[int]) -> None:
    for move_id in move_ids:
        await conn.execute("UPDATE moves SET is_reverted = 1 WHERE id = ?", (move_id,))
    attempt_ids = set(pending_ids)
    if plies:
        rows = await (
            await conn.execute(
                f"""
                SELECT id FROM llm_attempts
                WHERE game_id = ? AND is_reverted = 0 AND ply IN ({", ".join("?" for _ in plies)})
                """,
                (game_id, *plies),
            )
        ).fetchall()
        attempt_ids.update(row["id"] for row in rows)
    for attempt_id in attempt_ids:
        await conn.execute(
            "UPDATE llm_attempts SET is_reverted = 1 WHERE id = ?",
            (attempt_id,),
        )


async def undo(db: str, game_id: int) -> dict:
    async with _connection(db) as conn:
        loaded = await _load(conn, game_id)
        if loaded is None:
            raise GameNotFound()
        game, moves, attempts = loaded
        if game["status"] != "playing":
            raise GameConflict("当前状态不能悔棋")
        active = _active(moves)
        next_ply = len(active) + 1
        pending = [
            attempt
            for attempt in attempts
            if not attempt["is_reverted"] and attempt["ply"] == next_ply
        ]
        move_ids = _undo_ids(active, pending)
        if not move_ids and not pending:
            raise GameConflict("没有可悔的着法")
        plies = {move["ply"] for move in active if move["id"] in move_ids}
        try:
            await _mark_reverted(
                conn,
                game_id,
                move_ids,
                plies,
                [attempt["id"] for attempt in pending],
            )
            await conn.execute("UPDATE games SET has_undo = 1 WHERE id = ?", (game_id,))
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise
        return await _present(conn, game_id)


async def resign(db: str, game_id: int) -> dict:
    return await commit_move(db, game_id, actor="human", coord="RESIGN")


async def enter_scoring(db: str, game_id: int) -> dict:
    if _game_lock(game_id).locked():
        raise GameConflict("模型正在思考，请稍后再进入点目")
    async with _connection(db) as conn:
        loaded = await _load(conn, game_id)
        if loaded is None:
            raise GameNotFound()
        game, _moves, _attempts = loaded
        if game["status"] != "playing":
            raise GameConflict("当前状态不能进入点目")
        try:
            await conn.execute("UPDATE games SET status = 'scoring' WHERE id = ?", (game_id,))
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise
        return await _present(conn, game_id)


def _dead_points(board: Board, dead: list[str]) -> tuple[set[tuple[int, int]], list[str]]:
    points: set[tuple[int, int]] = set()
    canonical: list[str] = []
    for coord in dead:
        kind, point = classify_token(str(coord).strip(), board.size)
        shown = str(coord).strip().upper()
        if kind != "point" or point is None:
            if kind == "out_of_bounds":
                raise GameError("out_of_bounds", f"死子坐标 {shown} 超出棋盘")
            raise GameError("format", f"死子坐标 {coord} 无效")
        row, col = point
        label = point_to_gtp(row, col, board.size)
        if board.grid[row][col] == EMPTY:
            raise GameError("empty", f"死子坐标 {label} 是空点")
        if (row, col) not in points:
            points.add((row, col))
            canonical.append(label)
    canonical.sort()
    return points, canonical


async def _scoring_board(conn, game_id: int):
    loaded = await _load(conn, game_id)
    if loaded is None:
        raise GameNotFound()
    game, moves, _attempts = loaded
    if game["status"] != "scoring":
        raise GameConflict("当前不在点目阶段")
    board = replay_board(moves, game["board_size"])
    return game, board


async def score_preview(db: str, game_id: int, dead: list[str]) -> dict:
    async with _connection(db) as conn:
        game, board = await _scoring_board(conn, game_id)
        points, canonical = _dead_points(board, dead)
        result = board.score(points, float(game["komi"]))
    return {
        "black": result.black,
        "white": result.white,
        "winner": result.winner,
        "points": result.points,
        "dead": canonical,
    }


async def score_confirm(db: str, game_id: int, dead: list[str]) -> dict:
    async with _connection(db) as conn:
        game, board = await _scoring_board(conn, game_id)
        points, canonical = _dead_points(board, dead)
        result = board.score(points, float(game["komi"]))
        try:
            await conn.execute(
                """
                UPDATE games
                SET status = 'finished', winner = ?, termination = 'score',
                    black_score = ?, white_score = ?, dead_stones_json = ?, finished_at = ?
                WHERE id = ?
                """,
                (
                    result.winner,
                    result.black,
                    result.white,
                    json.dumps(canonical, ensure_ascii=False),
                    _now(),
                    game_id,
                ),
            )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise
        return await _present(conn, game_id)


async def situation(db: str, game_id: int) -> dict:
    """KataGo's estimate of the current position, plus a plain area count."""
    from app.katago_gtp import KataGoError, engine_for, katago_available

    async with _connection(db) as conn:
        loaded = await _load(conn, game_id)
    if loaded is None:
        raise GameNotFound()
    game, moves, _attempts = loaded
    active = _active(moves)
    size = int(game["board_size"])
    komi = float(game["komi"])
    counted = replay_board(moves, size).score(set(), komi)
    payload = {
        "move_number": len(active),
        "to_play": "B" if len(active) % 2 == 0 else "W",
        "black_area": counted.black,
        "white_area": counted.white,
        "source": "count",
        "black_win_rate": None,
        "black_lead": round(counted.black - counted.white, 2),
        "ownership": None,
        "note": None,
    }
    if not katago_available():
        payload["note"] = "KataGo 不可用，只按当前盘面数子，没有判断死活"
        return payload
    played = [
        (move["color"], move["coord"])
        for move in active
        if str(move["coord"]).strip().upper() != "RESIGN"
    ]
    try:
        extra_params, _timeout_sec = _katago_options(game)
        estimate = await engine_for(extra_params).evaluate(
            size=size,
            komi=komi,
            moves=played,
            settings=extra_params,
        )
    except KataGoError as exc:
        payload["note"] = f"KataGo 估计失败：{exc}。只按当前盘面数子，没有判断死活"
        return payload
    payload.update(source="katago", **estimate)
    return payload


def _game_lock(game_id: int) -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    key = (int(game_id), id(loop))
    lock = _game_locks.get(key)
    if lock is None:
        lock = asyncio.Lock()
        _game_locks[key] = lock
    return lock


def _next_rule_index(attempts: list[dict], ply: int) -> int:
    """Unreverted attempts on this ply, excluding api_error rows."""
    return sum(
        1
        for attempt in attempts
        if not attempt["is_reverted"]
        and attempt["ply"] == ply
        and attempt.get("error_type") != "api_error"
    )


def _prompt_messages(game, moves: list[dict], attempts: list[dict], ply: int) -> list[dict]:
    active = _active(moves)
    board = replay_board(moves, game["board_size"])
    history = [(move["color"], move["coord"]) for move in active]
    last = None
    if active:
        coord = str(active[-1]["coord"]).strip().upper()
        if coord not in {"PASS", "RESIGN"}:
            last = gtp_to_point(coord, game["board_size"])
    to_play = "B" if len(active) % 2 == 0 else "W"
    tactical = (
        board.tactical_summary(BLACK if to_play == "B" else WHITE, last)
        if game["prompt_mode"] == "ascii_and_history"
        else ""
    )
    messages = initial_messages(
        size=game["board_size"],
        komi=float(game["komi"]),
        to_play=to_play,
        mode=game["prompt_mode"],
        ascii_board=board.to_ascii(last),
        history=history,
        tactical_summary=tactical or None,
    )
    failures = [
        attempt
        for attempt in attempts
        if not attempt["is_reverted"]
        and attempt["ply"] == ply
        and attempt.get("error_type") not in (None, "api_error")
    ]
    failures.sort(key=lambda attempt: (attempt["attempt_index"], attempt["id"]))
    for attempt in failures:
        truncated = (
            attempt.get("finish_reason") == "length" and attempt.get("error_type") == "format_error"
        )
        messages = append_correction(
            messages,
            attempt.get("raw_content") or "",
            attempt.get("error_detail") or "",
            truncated,
            attempt.get("error_type"),
        )
    return messages


def _call_args(game, live_model=None, snapshot: dict | None = None, api_key: str | None = None) -> dict:
    """Keep the model chosen at creation. A replaced API key is read live."""
    del live_model
    if snapshot is None:
        snapshot = json.loads(game["model_config_snapshot_json"])
    extra_raw = snapshot.get("extra_params_json") or "{}"
    extra = json.loads(extra_raw or "{}") if isinstance(extra_raw, str) else dict(extra_raw or {})
    return {
        "base_url": str(snapshot["base_url"]).strip(),
        "api_key": api_key or snapshot["api_key"],
        "model": str(snapshot["model_id"]).strip(),
        "temperature": snapshot["temperature"],
        "max_tokens": snapshot["max_tokens"],
        "timeout_sec": snapshot["timeout_sec"],
        "extra_params": extra,
    }


async def _current_api_key(db: str, player: dict | None) -> str | None:
    if not isinstance(player, dict) or player.get("kind") == "human":
        return None
    snapshot = player.get("snapshot") if isinstance(player.get("snapshot"), dict) else {}
    raw_id = player.get("model_config_id", snapshot.get("id"))
    try:
        config_id = int(raw_id)
    except (TypeError, ValueError):
        return None
    async with _connection(db) as conn:
        row = await (
            await conn.execute(
                "SELECT api_key FROM model_configs WHERE id = ?",
                (config_id,),
            )
        ).fetchone()
        if row is None:
            model_id = player.get("model_id") or snapshot.get("model_id")
            if model_id:
                row = await (
                    await conn.execute(
                        """
                        SELECT api_key FROM model_configs
                        WHERE model_id = ? AND is_deleted = 0
                        ORDER BY id DESC LIMIT 1
                        """,
                        (str(model_id),),
                    )
                ).fetchone()
    if row is None:
        return None
    key = row["api_key"]
    return key if isinstance(key, str) and key.strip() else None


def _classify_result(result, size: int, board: Board, color: str) -> dict:
    parsed = parse_reply(result.content or "", size)
    if parsed.coord in {"PASS", "RESIGN"}:
        return {
            "legal": True,
            "coord": parsed.coord,
            "error_type": None,
            "error_detail": None,
            "parsed_coord": parsed.coord,
            "truncated": False,
        }
    if parsed.coord is None:
        error_type = parsed.error_type or "format_error"
        detail = parsed.error_detail or ""
        truncated = result.finish_reason == "length" and error_type == "format_error"
        if truncated and _TRUNCATION_NOTE not in detail:
            detail = f"{detail}{_TRUNCATION_NOTE}"
        return {
            "legal": False,
            "coord": None,
            "error_type": error_type,
            "error_detail": detail,
            "parsed_coord": None,
            "truncated": truncated,
        }
    row, col = gtp_to_point(parsed.coord, size)
    stone = BLACK if color == "B" else WHITE
    try:
        board.clone().play(stone, row, col)
    except IllegalMove as exc:
        return {
            "legal": False,
            "coord": parsed.coord,
            "error_type": exc.error_type,
            "error_detail": exc.detail,
            "parsed_coord": parsed.coord,
            "truncated": False,
        }
    return {
        "legal": True,
        "coord": parsed.coord,
        "error_type": None,
        "error_detail": None,
        "parsed_coord": parsed.coord,
        "truncated": False,
    }


def _attempt_payload(attempt_index: int, messages: list[dict], *, result=None, outcome=None, error_type=None, error_detail=None) -> dict:
    if result is None:
        return {
            "attempt_index": attempt_index,
            "prompt_messages": messages,
            "raw_content": None,
            "reasoning_content": None,
            "finish_reason": None,
            "parsed_coord": None,
            "is_valid": False,
            "error_type": error_type,
            "error_detail": error_detail,
            "latency_ms": None,
            "prompt_tokens": None,
            "completion_tokens": None,
        }
    legal = bool(outcome and outcome["legal"])
    return {
        "attempt_index": attempt_index,
        "prompt_messages": messages,
        "raw_content": result.content,
        "reasoning_content": reasoning_to_store(result.content, result.reasoning),
        "finish_reason": result.finish_reason,
        "parsed_coord": None if outcome is None else outcome["parsed_coord"],
        "is_valid": legal,
        "error_type": None if outcome is None else outcome["error_type"],
        "error_detail": None if outcome is None else outcome["error_detail"],
        "latency_ms": result.latency_ms,
        "prompt_tokens": result.prompt_tokens,
        "completion_tokens": result.completion_tokens,
    }


async def _record_attempt(db: str, game_id: int, ply: int, attempt: dict) -> None:
    async with _connection(db) as conn:
        try:
            await _insert_attempt(conn, game_id, ply, attempt, _now())
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise


async def _forfeit_illegal(db: str, game_id: int, winner: str) -> None:
    async with _connection(db) as conn:
        try:
            await conn.execute(
                """
                UPDATE games
                SET status = 'finished', winner = ?, termination = 'forfeit_illegal', finished_at = ?
                WHERE id = ? AND status != 'finished'
                """,
                (winner, _now(), game_id),
            )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise


def _pending_api_detail(state: dict) -> str | None:
    for attempt in reversed(state.get("pending_attempts") or []):
        if attempt.get("error_type") == "api_error":
            return attempt.get("error_detail") or "模型请求失败"
    return None


def _game_over_event(state: dict) -> dict:
    return {
        "event": "game_over",
        "data": {
            "winner": state["winner"],
            "termination": state["termination"],
            "game_state": state,
            "stats": state["stats"],
        },
    }


def _move_committed_event(state: dict) -> dict:
    move = state["moves"][-1]
    valid = [attempt for attempt in move.get("attempts", []) if attempt.get("is_valid")]
    return {
        "event": "move_committed",
        "data": {
            "move": move,
            "attempt": valid[-1] if valid else None,
            "game_state": state,
            "stats": state["stats"],
        },
    }


async def run_ai_move(
    db: str,
    game_id: int,
    llm,
    is_disconnected: Callable[[], bool],
) -> AsyncIterator[dict]:
    """Stream one model turn. Rule attempts are 0..max_retries; api_error stops the turn.

    The api_error row keeps the attempt_index already chosen for that request, so
    the next call resumes on the same index. A disconnect checked before a request
    leaves the game playing. A second caller waits for the in-flight turn: it
    reports that result when the turn finishes, and only calls the model if the
    first request released the lock without a move or a stored API error.
    """
    lock = _game_lock(game_id)
    following = lock.locked()
    if following:
        async with _connection(db) as conn:
            loaded = await _load(conn, game_id)
        if loaded is None:
            raise GameNotFound()
        game, moves, attempts = loaded
        ply = len(_active(moves)) + 1
        yield {
            "event": "attempt_start",
            "data": {"ply": ply, "attempt_index": _next_rule_index(attempts, ply)},
        }
    await lock.acquire()
    try:
        if following:
            state = await get_game(db, game_id)
            if state["status"] != "playing" or state["to_move"] != "llm":
                if state["moves"]:
                    yield _move_committed_event(state)
                if state["status"] == "finished":
                    yield _game_over_event(state)
                return
            api_detail = _pending_api_detail(state)
            if api_detail is not None:
                yield {
                    "event": "api_error",
                    "data": {"message": api_detail, "retryable": True},
                }
                return
        while True:
            if is_disconnected():
                return
            async with _connection(db) as conn:
                loaded = await _load(conn, game_id)
            if loaded is None:
                raise GameNotFound()
            game, moves, attempts = loaded
            if game["status"] != "playing":
                raise GameConflict("当前不能落子")
            active = _active(moves)
            side = "B" if len(active) % 2 == 0 else "W"
            if _side_is_human(game, side):
                raise GameConflict("还没轮到模型落子")
            player = _side_player(game, side)
            snapshot = player.get("snapshot")
            ply = len(active) + 1
            attempt_index = _next_rule_index(attempts, ply)
            max_retries = int(game["max_retries"])
            if attempt_index > max_retries:
                await _forfeit_illegal(db, game_id, _opponent(side))
                yield _game_over_event(await get_game(db, game_id))
                return

            messages = _prompt_messages(game, moves, attempts, ply)
            yield {"event": "attempt_start", "data": {"ply": ply, "attempt_index": attempt_index}}
            try:
                result = await llm.chat(
                    messages=messages,
                    **_call_args(
                        game,
                        snapshot=snapshot,
                        api_key=await _current_api_key(db, player),
                    ),
                )
            except LLMError as exc:
                await _record_attempt(
                    db,
                    game_id,
                    ply,
                    _attempt_payload(
                        attempt_index,
                        messages,
                        error_type="api_error",
                        error_detail=str(exc),
                    ),
                )
                yield {
                    "event": "api_error",
                    "data": {"message": str(exc), "retryable": True},
                }
                return

            board = replay_board(moves, game["board_size"])
            outcome = _classify_result(result, game["board_size"], board, side)
            attempt = _attempt_payload(attempt_index, messages, result=result, outcome=outcome)
            if outcome["legal"]:
                await _store_thinking_since(db, game_id, None)
                state = await commit_move(
                    db,
                    game_id,
                    actor="llm",
                    coord=outcome["coord"],
                    attempts=[attempt],
                )
                yield _move_committed_event(state)
                if state["status"] == "finished":
                    yield _game_over_event(state)
                return

            await _record_attempt(db, game_id, ply, attempt)
            yield {
                "event": "attempt_failed",
                "data": {
                    "ply": ply,
                    "attempt_index": attempt_index,
                    "error_type": outcome["error_type"],
                    "error_detail": outcome["error_detail"],
                    "raw_content": result.content,
                    "reasoning_content": attempt["reasoning_content"],
                    "latency_ms": result.latency_ms,
                },
            }
            if attempt_index >= max_retries:
                await _forfeit_illegal(db, game_id, _opponent(side))
                yield _game_over_event(await get_game(db, game_id))
                return
    finally:
        lock.release()


class _LiveTurn:
    def __init__(self, game_id: int, started_at: str) -> None:
        self.game_id = game_id
        self.started_at = started_at
        self.events: list[dict] = []
        self.subscribers: list[asyncio.Queue] = []
        self.finished = False
        self.lock = asyncio.Lock()
        self.task: asyncio.Task | None = None


_live_turns: dict[int, _LiveTurn] = {}
_live_guard = asyncio.Lock()


def _stamp_turn(turn: _LiveTurn, event: dict) -> dict:
    if event.get("event") == "attempt_start" and isinstance(event.get("data"), dict):
        event["data"] = {**event["data"], "started_at": turn.started_at}
    return event


async def _publish_turn(turn: _LiveTurn, event: dict | None) -> None:
    async with turn.lock:
        if event is not None:
            _stamp_turn(turn, event)
            turn.events.append(event)
        else:
            turn.finished = True
        targets = list(turn.subscribers)
        if event is None:
            turn.subscribers.clear()
    for queue in targets:
        queue.put_nowait(event)


async def _saved_thinking_since(db: str, game_id: int) -> str | None:
    async with _connection(db) as conn:
        row = await (
            await conn.execute(
                "SELECT thinking_started_at FROM games WHERE id = ?",
                (game_id,),
            )
        ).fetchone()
    if row is None:
        return None
    value = row["thinking_started_at"]
    return str(value) if value else None


async def _store_thinking_since(db: str, game_id: int, started_at: str | None) -> None:
    async with _connection(db) as conn:
        await conn.execute(
            "UPDATE games SET thinking_started_at = ? WHERE id = ?",
            (started_at, game_id),
        )
        await conn.commit()


def _is_katago(game) -> bool:
    raw = game["model_config_snapshot_json"]
    snapshot = json.loads(raw) if isinstance(raw, str) else dict(raw or {})
    return str(snapshot.get("provider", "")).lower() == "katago"


def _katago_options(game, side: str | None = None) -> tuple[dict, int]:
    if side is not None:
        player = _side_player(game, side)
        snapshot = player.get("snapshot") or {}
    else:
        raw = game["model_config_snapshot_json"]
        snapshot = json.loads(raw) if isinstance(raw, str) else dict(raw or {})
    extra_params = snapshot.get("extra_params")
    if not isinstance(extra_params, dict):
        raw_params = snapshot.get("extra_params_json")
        extra_params = json.loads(raw_params) if isinstance(raw_params, str) and raw_params else {}
    return extra_params or {}, max(1, int(snapshot.get("timeout_sec") or 120))


async def run_katago_move(db: str, game_id: int) -> AsyncIterator[dict]:
    """Ask the local KataGo process for one move and commit it."""
    from app.katago_gtp import KataGoError, engine_for

    async with _connection(db) as conn:
        loaded = await _load(conn, game_id)
    if loaded is None:
        raise GameNotFound()
    game, moves, _attempts = loaded
    if game["status"] != "playing":
        raise GameConflict("当前不能落子")
    active = _active(moves)
    side = "B" if len(active) % 2 == 0 else "W"
    if _side_is_human(game, side):
        raise GameConflict("还没轮到模型落子")
    ply = len(active) + 1
    yield {"event": "attempt_start", "data": {"ply": ply, "attempt_index": 0}}
    started = time.perf_counter()
    try:
        extra_params, timeout_sec = _katago_options(game, side)
        coord = await asyncio.wait_for(
            engine_for(extra_params).generate_move(
                size=int(game["board_size"]),
                komi=float(game["komi"]),
                moves=[(move["color"], move["coord"]) for move in active],
                to_play=side,
                settings=extra_params,
            ),
            timeout=timeout_sec,
        )
    except (KataGoError, asyncio.TimeoutError) as exc:
        detail = "KataGo 思考超时" if isinstance(exc, asyncio.TimeoutError) else str(exc)
        raise GameError("api_error", detail) from exc
    latency_ms = int((time.perf_counter() - started) * 1000)
    await _store_thinking_since(db, game_id, None)
    state = await commit_move(
        db,
        game_id,
        actor="llm",
        coord=coord,
        attempts=[
            {
                "attempt_index": 0,
                "prompt_messages": [],
                "raw_content": f"MOVE: {coord}",
                "reasoning_content": None,
                "finish_reason": "stop",
                "parsed_coord": coord,
                "is_valid": True,
                "error_type": None,
                "error_detail": None,
                "latency_ms": latency_ms,
                "prompt_tokens": None,
                "completion_tokens": None,
            }
        ],
    )
    yield _move_committed_event(state)
    if state["status"] == "finished":
        yield _game_over_event(state)


async def _drive_turn(db: str, game_id: int, llm, turn: _LiveTurn) -> None:
    with anyio.CancelScope(shield=True):
        try:
            async with _connection(db) as conn:
                loaded = await _load(conn, game_id)
            if loaded is not None:
                game, moves, _attempts = loaded
                active = _active(moves)
                side = "B" if len(active) % 2 == 0 else "W"
                player = _side_player(game, side)
                provider = ""
                if player.get("kind") == "model":
                    provider = str((player.get("snapshot") or {}).get("provider", "")).lower()
                stream = run_katago_move(db, game_id) if provider == "katago" else run_ai_move(db, game_id, llm, lambda: False)
            else:
                stream = run_ai_move(db, game_id, llm, lambda: False)
            async for event in stream:
                await _publish_turn(turn, event)
        except Exception as exc:
            await _publish_turn(
                turn,
                {"event": "api_error", "data": {"message": str(exc), "retryable": True}},
            )
        finally:
            _thinking_since.pop(game_id, None)
            await _store_thinking_since(db, game_id, None)
            await _publish_turn(turn, None)
            async with _live_guard:
                if _live_turns.get(game_id) is turn:
                    _live_turns.pop(game_id, None)


async def _ensure_turn(db: str, game_id: int, llm) -> _LiveTurn:
    async with _live_guard:
        current = _live_turns.get(game_id)
        if current is not None and not current.finished:
            return current
        started = await _saved_thinking_since(db, game_id) or _now()
        await _store_thinking_since(db, game_id, started)
        turn = _LiveTurn(game_id, started)
        _live_turns[game_id] = turn
        _thinking_since[game_id] = started
        turn.task = asyncio.create_task(_drive_turn(db, game_id, llm, turn))
        return turn


async def cancel_live_turn(game_id: int) -> None:
    async with _live_guard:
        turn = _live_turns.get(game_id)
        task = turn.task if turn is not None else None
    if task is None:
        return
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task


async def subscribe_ai_move(
    db: str,
    game_id: int,
    llm,
    is_disconnected: Callable[[], bool],
) -> AsyncIterator[dict]:
    """Follow the game's model turn. Closing this stream does not stop the model."""
    turn = await _ensure_turn(db, game_id, llm)
    queue: asyncio.Queue = asyncio.Queue()
    async with turn.lock:
        for event in turn.events:
            queue.put_nowait(event)
        if turn.finished:
            queue.put_nowait(None)
        else:
            turn.subscribers.append(queue)
    try:
        while not is_disconnected():
            event = await queue.get()
            if event is None:
                return
            yield event
    finally:
        async with turn.lock:
            if queue in turn.subscribers:
                turn.subscribers.remove(queue)


def _model_color(human_color: str) -> str:
    return "W" if human_color == "B" else "B"


def _margin_text(black_score: float, white_score: float) -> str:
    margin = abs(float(black_score) - float(white_score))
    return f"{margin:.10f}".rstrip("0").rstrip(".")


def _sgf_result(game) -> str:
    termination = game["termination"]
    winner = game["winner"]
    if termination == "score":
        black_score = game["black_score"]
        white_score = game["white_score"]
        if (
            winner not in {"B", "W"}
            or black_score is None
            or white_score is None
            or float(black_score) == float(white_score)
        ):
            return "0"
        return f"{winner}+{_margin_text(black_score, white_score)}"
    if termination in {"resign_human", "resign_llm"} and winner in {"B", "W"}:
        return f"{winner}+R"
    if termination == "forfeit_illegal" and winner in {"B", "W"}:
        return f"{winner}+F"
    return ""


def _was_reverted_before(moves: list[dict], move: dict, anchor_id: int) -> bool:
    if not move["is_reverted"]:
        return False
    return any(
        other["id"] > move["id"] and other["id"] < anchor_id and other["ply"] <= move["ply"]
        for other in moves
    )


def _mainline_before(moves: list[dict], ply: int, anchor_id: int) -> list[dict]:
    prefix = [
        move
        for move in moves
        if move["id"] < anchor_id
        and move["ply"] < ply
        and not _was_reverted_before(moves, move, anchor_id)
    ]
    prefix.sort(key=lambda move: (move["ply"], move["id"]))
    return prefix


def _ascii_before(moves: list[dict], size: int) -> str:
    playable = [dict(move, is_reverted=False) for move in moves]
    board = replay_board(playable, size)
    last = None
    for move in playable:
        coord = str(move.get("coord", "")).strip().upper()
        if coord and coord not in {"PASS", "RESIGN"}:
            last = gtp_to_point(coord, size)
    return board.to_ascii(last)


def _history_before(moves: list[dict]) -> list[dict]:
    return [{"color": move["color"], "coord": move["coord"]} for move in moves]


def _export_attempt(attempt: dict) -> dict:
    return {
        "attempt_index": attempt["attempt_index"],
        "prompt_messages": attempt["prompt_messages"],
        "raw_content": attempt["raw_content"],
        "reasoning_content": attempt["reasoning_content"],
        "parsed_coord": attempt["parsed_coord"],
        "is_valid": attempt["is_valid"],
        "error_type": attempt["error_type"],
        "error_detail": attempt["error_detail"],
        "latency_ms": attempt["latency_ms"],
        "prompt_tokens": attempt["prompt_tokens"],
        "completion_tokens": attempt["completion_tokens"],
    }


def _unreverted_mainline(moves: list[dict]) -> list[dict]:
    active = [move for move in moves if not move["is_reverted"]]
    active.sort(key=lambda move: (move["ply"], move["id"]))
    return active


def _attempt_stamp(attempt: dict) -> str:
    return attempt.get("created_at") or ""


def _move_strictly_between(previous: dict, attempt: dict, moves: list[dict]) -> bool:
    """True when any move, human or model, was recorded between two attempts.

    Comparison uses created_at only. Attempt ids and move ids stay apart.
    """
    start = _attempt_stamp(previous)
    end = _attempt_stamp(attempt)
    return any(start < (move.get("created_at") or "") < end for move in moves)


def _generation_break(previous: dict, attempt: dict, moves: list[dict]) -> bool:
    """A later decision on the same ply starts again at attempt_index 0.

    An api_error and the next rule attempt share an index when they are one
    thinking session. They stay together unless a move row sits strictly
    between their timestamps.
    """
    prev_index = int(previous.get("attempt_index") or 0)
    index = int(attempt.get("attempt_index") or 0)
    if index > prev_index:
        return False
    if index == prev_index and previous.get("error_type") == "api_error":
        return _move_strictly_between(previous, attempt, moves)
    return True


def _generation_groups(attempts: list[dict], moves: list[dict]) -> list[list[dict]]:
    ordered = sorted(
        attempts,
        key=lambda attempt: (
            _attempt_stamp(attempt),
            int(attempt.get("attempt_index") or 0),
            attempt.get("id") or 0,
        ),
    )
    groups: list[list[dict]] = []
    current: list[dict] = []
    for attempt in ordered:
        if current and _generation_break(current[-1], attempt, moves):
            groups.append(current)
            current = []
        current.append(attempt)
    if current:
        groups.append(current)
    return groups


def _attempts_for_move(move: dict, moves: list[dict], attempts: list[dict]) -> list[dict]:
    """Attempts recorded for this move's generation.

    The window stops at the previous model move on this ply. Inside that
    window, a reverted streak that ended with no move is its own generation
    and is not copied onto this move. Attempt ids are never compared to move ids.
    """
    siblings = sorted(
        (
            other
            for other in moves
            if other["actor"] == "llm" and other["ply"] == move["ply"]
        ),
        key=lambda other: (other.get("created_at") or "", other["id"]),
    )
    prev_stamp = None
    for sibling in siblings:
        if sibling["id"] == move["id"]:
            break
        prev_stamp = sibling.get("created_at") or ""
    move_stamp = move.get("created_at") or ""
    window = []
    for attempt in attempts:
        if attempt.get("ply") != move["ply"]:
            continue
        stamp = _attempt_stamp(attempt)
        if prev_stamp is not None and stamp <= prev_stamp:
            continue
        if stamp > move_stamp:
            continue
        window.append(attempt)
    for group in _generation_groups(window, moves):
        if any(_attempt_stamp(attempt) == move_stamp for attempt in group):
            return group
    return []


def _jsonl_record(game, ply: int, prefix: list[dict], move: dict | None, attempts: list[dict]) -> dict:
    if move is None:
        color = "B" if len(prefix) % 2 == 0 else "W"
        final_coord = None
        succeeded = False
        is_reverted = bool(attempts) and all(attempt["is_reverted"] for attempt in attempts)
    else:
        color = move["color"]
        final_coord = move["coord"]
        succeeded = not move["is_reverted"]
        is_reverted = move["is_reverted"]
    ordered = sorted(attempts, key=lambda attempt: (attempt["attempt_index"], attempt["id"]))
    return {
        "game_id": game["id"],
        "model_id": game["model_id_snapshot"],
        "board_size": game["board_size"],
        "komi": game["komi"],
        "prompt_mode": game["prompt_mode"],
        "ply": ply,
        "color": color,
        "board_ascii_before": _ascii_before(prefix, game["board_size"]),
        "move_history_before": _history_before(prefix),
        "attempts": [_export_attempt(attempt) for attempt in ordered],
        "final_coord": final_coord,
        "succeeded": succeeded,
        "is_reverted": is_reverted,
        "game_winner": game["winner"],
        "game_termination": game["termination"],
    }


def _jsonl_records(game, moves: list[dict], attempts: list[dict]) -> list[dict]:
    records = []
    consumed: set[int] = set()
    for move in moves:
        if move["actor"] != "llm":
            continue
        matched = _attempts_for_move(move, moves, attempts)
        consumed.update(attempt["id"] for attempt in matched)
        prefix = _mainline_before(moves, move["ply"], move["id"])
        record = _jsonl_record(game, move["ply"], prefix, move, matched)
        records.append((move["ply"], move.get("created_at") or "", 0, move["id"], record))
    leftover: dict[int, list[dict]] = {}
    for attempt in attempts:
        if attempt["id"] in consumed:
            continue
        leftover.setdefault(attempt["ply"], []).append(attempt)
    mainline = _unreverted_mainline(moves)
    for ply, pending in leftover.items():
        for seq, group in enumerate(_generation_groups(pending, moves)):
            record = _jsonl_record(game, ply, mainline, None, group)
            stamp = min(_attempt_stamp(attempt) for attempt in group)
            records.append((ply, stamp, 1, seq, record))
    records.sort(key=lambda item: (item[0], item[1], item[2], item[3]))
    return [record for _, _, _, _, record in records]


def _dashboard_row(model_config_id: int, model_id_snapshot: str | None, items: list[tuple]) -> dict:
    violations = {name: 0 for name in RULE_ERROR_TYPES}
    decision_count = 0
    first_legal_count = 0
    retry_sum = 0
    latency_sum = 0
    latency_count = 0
    finished_count = 0
    wins = 0
    losses = 0
    draws = 0
    forfeit_illegal = 0
    latest_name = None
    latest_id = -1
    for item in items:
        if len(item) == 4:
            game, moves, attempts, model_color = item
        else:
            game, moves, attempts = item
            model_color = _model_color(game["human_color"])
        if game["id"] >= latest_id:
            latest_id = game["id"]
            latest_name = _side_player(game, model_color).get("name") or game["model_name"]
        model_moves = [move for move in moves if move.get("color") == model_color]
        model_attempts = [
            attempt
            for attempt in attempts
            if (int(attempt.get("ply") or 0) % 2 == 1) == (model_color == "B")
        ]
        termination = game["termination"]
        if termination == "forfeit_illegal" and game["winner"] == model_color:
            termination = None
        measured = measure_game(model_moves, model_attempts, termination)
        for name in RULE_ERROR_TYPES:
            violations[name] += measured["violations_by_type"][name]
        decision_count += measured["decision_count"]
        first_legal_count += measured["first_legal_count"]
        retry_sum += measured["retry_sum"]
        latency_sum += measured["latency_sum"]
        latency_count += measured["latency_count"]
        if game["status"] != "finished":
            continue
        finished_count += 1
        if game["termination"] == "forfeit_illegal" and game["winner"] != model_color:
            forfeit_illegal += 1
            losses += 1
        elif game["winner"] == "draw":
            draws += 1
        elif game["winner"] == model_color:
            wins += 1
        else:
            losses += 1
    return {
        "model_config_id": model_config_id,
        "model_id_snapshot": model_id_snapshot,
        "model_name": latest_name,
        "game_count": len(items),
        "finished_count": finished_count,
        "wins": wins,
        "losses": losses,
        "draws": draws,
        "forfeit_illegal": forfeit_illegal,
        "win_rate": wins / finished_count if finished_count else None,
        "decision_count": decision_count,
        "first_legal_rate": first_legal_count / decision_count if decision_count else None,
        "violation_count": sum(violations.values()),
        "violations_by_type": violations,
        "avg_retries": retry_sum / decision_count if decision_count else None,
        "avg_latency_ms": latency_sum / latency_count if latency_count else None,
    }


async def dashboard(
    db: str,
    *,
    board_size: int | None = None,
    prompt_mode: str | None = None,
    include_undo: bool = False,
    finished_only: bool = True,
) -> list[dict]:
    clauses = ["1 = 1"]
    args: list[object] = []
    if board_size is not None:
        clauses.append("board_size = ?")
        args.append(board_size)
    if prompt_mode is not None:
        clauses.append("prompt_mode = ?")
        args.append(prompt_mode)
    if not include_undo:
        clauses.append("has_undo = 0")
    if finished_only:
        clauses.append("status = 'finished'")
    where = " AND ".join(clauses)
    grouped: dict[tuple, list] = {}
    async with _connection(db) as conn:
        rows = await (
            await conn.execute(f"SELECT id FROM games WHERE {where} ORDER BY id", args)
        ).fetchall()
        for row in rows:
            loaded = await _load(conn, row["id"])
            if loaded is None:
                continue
            game, moves, attempts = loaded
            players = _players(game)
            for color, player in (("B", players["black"]), ("W", players["white"])):
                if player.get("kind") != "model":
                    continue
                key = (player.get("model_config_id"), player.get("model_id"))
                grouped.setdefault(key, []).append((game, moves, attempts, color))
    result = [
        _dashboard_row(config_id, model_id, items)
        for (config_id, model_id), items in grouped.items()
    ]
    result.sort(key=lambda row: (row["model_config_id"], row["model_id_snapshot"] or ""))
    return result


async def export_sgf(db: str, game_id: int) -> str:
    async with _connection(db) as conn:
        loaded = await _load(conn, game_id)
        if loaded is None:
            raise GameNotFound()
        game, moves, _attempts = loaded
    active = [move for move in moves if not move["is_reverted"]]
    active.sort(key=lambda move: (move["ply"], move["id"]))
    players = _players(game)
    black_name = "Human" if players["black"].get("kind") != "model" else (players["black"].get("name") or "Model")
    white_name = "Human" if players["white"].get("kind") != "model" else (players["white"].get("name") or "Model")
    created = game["created_at"] or ""
    return moves_to_sgf(
        size=game["board_size"],
        komi=float(game["komi"]),
        black_name=black_name,
        white_name=white_name,
        result=_sgf_result(game),
        date=created[:10],
        moves=[(move["color"], move["coord"]) for move in active],
    )


async def export_jsonl(db: str, game_id: int) -> str:
    async with _connection(db) as conn:
        loaded = await _load(conn, game_id)
        if loaded is None:
            raise GameNotFound()
        game, moves, attempts = loaded
    records = _jsonl_records(game, moves, attempts)
    if not records:
        return ""
    return "\n".join(json.dumps(record, ensure_ascii=False) for record in records) + "\n"


async def resume(db: str, game_id: int) -> dict:
    async with _connection(db) as conn:
        loaded = await _load(conn, game_id)
        if loaded is None:
            raise GameNotFound()
        game, moves, _attempts = loaded
        if game["status"] != "scoring":
            raise GameConflict("当前不在点目阶段")
        active = _active(moves)
        try:
            if (
                active
                and active[-1]["actor"] == "human"
                and str(active[-1]["coord"]).upper() == "PASS"
            ):
                await _mark_reverted(
                    conn,
                    game_id,
                    [active[-1]["id"]],
                    {active[-1]["ply"]},
                    [],
                )
            await conn.execute("UPDATE games SET status = 'playing' WHERE id = ?", (game_id,))
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise
        return await _present(conn, game_id)
