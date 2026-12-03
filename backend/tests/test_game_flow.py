import json

import pytest

from app.database import connect, init_db
from app.game_service import (
    GameConflict,
    GameError,
    GameNotFound,
    commit_move,
    create_game,
    delete_game,
    get_game,
    human_move,
    list_games,
    replay_board,
    resign,
    resume,
    score_confirm,
    score_preview,
    undo,
)
from app.model_service import create_model, update_model
from app.stats import summarize_game
from go_engine.board import BLACK, EMPTY, WHITE, Board, IllegalMove
from go_engine.coordinates import gtp_to_point, point_to_gtp

API_KEY = "sk-test-12345678"
RING = ["B2", "C2", "D2", "B3", "D3", "B4", "C4", "D4"]


async def start_game(
    tmp_path,
    human_color="B",
    board_size=19,
    komi=None,
    prompt_mode="ascii_and_history",
):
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


async def count_rows(db, table):
    if table not in {"moves", "llm_attempts", "games", "model_configs"}:
        raise AssertionError(table)
    conn = await connect(db)
    try:
        row = await (await conn.execute(f"SELECT COUNT(*) AS n FROM {table}")).fetchone()
        return row["n"]
    finally:
        await conn.close()


async def all_moves(db, game_id):
    conn = await connect(db)
    try:
        rows = await (
            await conn.execute(
                "SELECT * FROM moves WHERE game_id = ? ORDER BY id",
                (game_id,),
            )
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        await conn.close()


async def all_attempts(db, game_id):
    conn = await connect(db)
    try:
        rows = await (
            await conn.execute(
                "SELECT * FROM llm_attempts WHERE game_id = ? ORDER BY id",
                (game_id,),
            )
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        await conn.close()


async def _snapshot_column(db, game_id) -> str:
    conn = await connect(db)
    try:
        row = await (
            await conn.execute(
                "SELECT model_config_snapshot_json FROM games WHERE id = ?",
                (game_id,),
            )
        ).fetchone()
        return row["model_config_snapshot_json"]
    finally:
        await conn.close()


async def insert_move(db, game_id, ply, actor, color, coord):
    conn = await connect(db)
    try:
        await conn.execute(
            """
            INSERT INTO moves (
                game_id, ply, actor, color, coord, captured_coords_json,
                board_hash, is_reverted, created_at
            ) VALUES (?, ?, ?, ?, ?, '[]', '', 0, ?)
            """,
            (game_id, ply, actor, color, coord, "2026-11-25T00:00:00+00:00"),
        )
        await conn.commit()
    finally:
        await conn.close()


async def insert_attempt(db, game_id, ply, attempt_index, error_type):
    conn = await connect(db)
    try:
        await conn.execute(
            """
            INSERT INTO llm_attempts (
                game_id, ply, attempt_index, error_type, is_valid, is_reverted, created_at
            ) VALUES (?, ?, ?, ?, 0, 0, ?)
            """,
            (game_id, ply, attempt_index, error_type, "2026-11-25T00:00:00+00:00"),
        )
        await conn.commit()
    finally:
        await conn.close()


async def dead_ring_scoring_game(tmp_path):
    """Task 4 dead-stone position: black ring plus white C3, still on the board.

    C3 has no liberties, so Board.play cannot leave it in place. The rows are the
    same placed position as test_dead_stone_becomes_opponent_territory.
    """
    db, game = await start_game(tmp_path, human_color="B", board_size=9, komi=None)
    ply = 1
    for coord in RING:
        await insert_move(db, game["id"], ply, "human", "B", coord)
        ply += 1
    await insert_move(db, game["id"], ply, "llm", "W", "C3")
    await commit_move(db, game["id"], actor="llm", coord="PASS")
    await human_move(db, game["id"], "PASS")
    return db, game


def _list_kwargs(**overrides):
    params = {
        "model_config_id": None,
        "board_size": None,
        "prompt_mode": None,
        "status": None,
        "termination": None,
        "include_undo": True,
        "limit": 10,
        "offset": 0,
    }
    params.update(overrides)
    return params


async def test_two_passes_enter_scoring_and_resume_does_not_count_as_undo(tmp_path):
    db, game = await start_game(tmp_path, human_color="B")
    await human_move(db, game["id"], "PASS")
    state = await commit_move(db, game["id"], actor="llm", coord="PASS")
    assert state["status"] == "scoring"
    resumed = await resume(db, game["id"])
    assert resumed["status"] == "playing"
    assert resumed["to_move"] == "human"
    assert resumed["has_undo"] is False


async def test_undo_marks_rows_reverted(tmp_path):
    db, game = await start_game(tmp_path, human_color="B")
    await human_move(db, game["id"], "D4")
    await commit_move(db, game["id"], actor="llm", coord="Q16")
    state = await undo(db, game["id"])
    assert state["stones"] == []
    assert state["has_undo"] is True
    assert await count_rows(db, "moves") == 2
    assert all(row["is_reverted"] for row in await all_moves(db, game["id"]))


async def test_human_move_off_turn_is_a_conflict(tmp_path):
    db, game = await start_game(tmp_path, human_color="B")
    await human_move(db, game["id"], "D4")
    with pytest.raises(GameConflict):
        await human_move(db, game["id"], "D5")
    assert await count_rows(db, "moves") == 1


async def test_occupied_point_returns_occupied_and_writes_no_move(tmp_path):
    db, game = await start_game(tmp_path, human_color="B")
    await human_move(db, game["id"], "D4")
    await commit_move(db, game["id"], actor="llm", coord="Q16")
    with pytest.raises(IllegalMove) as exc:
        await human_move(db, game["id"], "D4")
    assert exc.value.error_type == "occupied"
    assert exc.value.detail == "该交叉点已有棋子"
    assert await count_rows(db, "moves") == 2


async def test_score_confirm_dead_ring_is_black_81_white_5_5(tmp_path):
    db, game = await dead_ring_scoring_game(tmp_path)
    state = await get_game(db, game["id"])
    assert state["komi"] == 5.5
    assert state["status"] == "scoring"
    colors = {stone["coord"]: stone["color"] for stone in state["stones"]}
    assert colors["C3"] == "W"
    for coord in RING:
        assert colors[coord] == "B"

    preview = await score_preview(db, game["id"], ["C3"])
    assert preview["black"] == 81
    assert preview["white"] == 5.5
    assert preview["winner"] == "B"
    assert preview["points"]["C3"] == "territory_b"
    assert preview["points"]["A1"] == "territory_b"
    assert (await get_game(db, game["id"]))["status"] == "scoring"

    confirmed = await score_confirm(db, game["id"], ["C3"])
    assert confirmed["black_score"] == 81
    assert confirmed["white_score"] == 5.5
    assert confirmed["winner"] == "B"
    assert confirmed["status"] == "finished"
    assert confirmed["termination"] == "score"
    assert confirmed["to_move"] is None
    assert confirmed["dead_stones"] == ["C3"]


async def test_empty_dead_coordinate_rejected_by_preview_and_confirm(tmp_path):
    db, game = await dead_ring_scoring_game(tmp_path)
    with pytest.raises(GameError) as preview_exc:
        await score_preview(db, game["id"], ["A1"])
    assert preview_exc.value.error_type == "empty"
    with pytest.raises(GameError) as confirm_exc:
        await score_confirm(db, game["id"], ["C3", "A1"])
    assert confirm_exc.value.error_type == "empty"
    current = await get_game(db, game["id"])
    assert current["status"] == "scoring"
    assert current["black_score"] is None
    assert current["finished_at"] is None


async def test_resume_keeps_both_passes_when_model_passed_last(tmp_path):
    db, game = await start_game(tmp_path, human_color="B")
    await human_move(db, game["id"], "PASS")
    await commit_move(db, game["id"], actor="llm", coord="PASS")
    resumed = await resume(db, game["id"])
    assert resumed["status"] == "playing"
    assert resumed["to_move"] == "human"
    assert resumed["has_undo"] is False
    assert [move["coord"] for move in resumed["moves"]] == ["PASS", "PASS"]
    rows = await all_moves(db, game["id"])
    assert len(rows) == 2
    assert all(not row["is_reverted"] for row in rows)


async def test_resume_reverts_only_human_pass_and_does_not_set_undo(tmp_path):
    db, game = await start_game(tmp_path, human_color="B")
    await human_move(db, game["id"], "D4")
    await commit_move(db, game["id"], actor="llm", coord="PASS")
    await human_move(db, game["id"], "PASS")
    assert (await get_game(db, game["id"]))["status"] == "scoring"
    resumed = await resume(db, game["id"])
    assert resumed["status"] == "playing"
    assert resumed["to_move"] == "human"
    assert resumed["has_undo"] is False
    assert [move["coord"] for move in resumed["moves"]] == ["D4", "PASS"]
    rows = await all_moves(db, game["id"])
    assert len(rows) == 3
    human_pass = [row for row in rows if row["actor"] == "human" and row["coord"] == "PASS"]
    assert len(human_pass) == 1
    assert human_pass[0]["is_reverted"]
    llm_pass = [row for row in rows if row["actor"] == "llm"]
    assert llm_pass[0]["is_reverted"] == 0
    assert {stone["coord"] for stone in resumed["stones"]} == {"D4"}


async def test_list_games_limit_offset_and_total(tmp_path):
    db, first = await start_game(tmp_path)
    second = await create_game(
        db,
        model_config_id=first["model_config_id"],
        board_size=9,
        komi=None,
        human_color="B",
        prompt_mode="ascii_and_history",
    )
    third = await create_game(
        db,
        model_config_id=first["model_config_id"],
        board_size=13,
        komi=None,
        human_color="W",
        prompt_mode="history_only",
    )
    full = await list_games(db, **_list_kwargs(limit=10, offset=0))
    assert full["total"] == 3
    assert [game["id"] for game in full["items"]] == [third["id"], second["id"], first["id"]]
    page = await list_games(db, **_list_kwargs(limit=1, offset=0))
    assert page["total"] == 3
    assert len(page["items"]) == 1
    assert page["items"][0]["id"] == third["id"]
    for key in ("stones", "to_move", "moves", "pending_attempts", "stats"):
        assert key in page["items"][0]
    mid = await list_games(db, **_list_kwargs(limit=1, offset=1))
    assert mid["total"] == 3
    assert [game["id"] for game in mid["items"]] == [second["id"]]


async def test_list_games_filters_undo_size_prompt_and_termination(tmp_path):
    db, first = await start_game(tmp_path, board_size=19)
    second = await create_game(
        db,
        model_config_id=first["model_config_id"],
        board_size=9,
        komi=None,
        human_color="W",
        prompt_mode="history_only",
    )
    await human_move(db, first["id"], "D4")
    await undo(db, first["id"])
    await resign(db, second["id"])

    hidden = await list_games(db, **_list_kwargs(include_undo=False))
    assert hidden["total"] == 1
    assert hidden["items"][0]["id"] == second["id"]

    only_nine = await list_games(db, **_list_kwargs(board_size=9))
    assert [game["id"] for game in only_nine["items"]] == [second["id"]]
    assert only_nine["items"][0]["komi"] == 5.5

    history = await list_games(db, **_list_kwargs(prompt_mode="history_only"))
    assert [game["id"] for game in history["items"]] == [second["id"]]

    resigned = await list_games(db, **_list_kwargs(termination="resign_human"))
    assert [game["id"] for game in resigned["items"]] == [second["id"]]
    assert resigned["items"][0]["winner"] == "B"
    assert resigned["items"][0]["status"] == "finished"

    by_model = await list_games(db, **_list_kwargs(model_config_id=first["model_config_id"]))
    assert by_model["total"] == 2


async def test_list_games_records_both_sides_and_filters_either_model(tmp_path):
    db, first = await start_game(tmp_path)
    other = await create_model(
        db,
        name="KataGo",
        provider="katago",
        base_url="http://127.0.0.1:9",
        api_key="local",
        model_id="kata1",
    )
    game = await create_game(
        db,
        model_config_id=None,
        board_size=19,
        komi=7.5,
        human_color=None,
        prompt_mode="ascii_and_history",
        black={"kind": "model", "model_config_id": first["model_config_id"]},
        white={"kind": "model", "model_config_id": other["id"]},
    )
    listed = await list_games(db, **_list_kwargs())
    row = next(item for item in listed["items"] if item["id"] == game["id"])
    assert row["black_player"]["name"] == "DeepSeek"
    assert row["white_player"]["name"] == "KataGo"
    by_white = await list_games(db, **_list_kwargs(model_config_id=other["id"]))
    assert [item["id"] for item in by_white["items"]] == [game["id"]]


async def test_create_game_snapshots_raw_api_key_and_defaults_komi(tmp_path):
    db, game = await start_game(tmp_path, human_color="B", board_size=9, komi=None)
    assert game["status"] == "playing"
    assert game["to_move"] == "human"
    assert game["stones"] == []
    assert game["moves"] == []
    assert game["pending_attempts"] == []
    assert game["has_undo"] is False
    assert game["komi"] == 5.5
    assert game["stats"]["violation_count"] == 0
    assert game["stats"]["decision_count"] == 0
    assert API_KEY not in game["model_config_snapshot_json"]
    snapshot = json.loads(game["model_config_snapshot_json"])
    assert snapshot["model_id"] == "deepseek-chat"
    assert snapshot["base_url"] == "http://127.0.0.1:8001/v1"
    assert snapshot.get("api_key") != API_KEY
    stored = await _snapshot_column(db, game["id"])
    assert json.loads(stored)["api_key"] == API_KEY

    await update_model(db, game["model_config_id"], api_key="sk-rotated-key-9999")
    again = await get_game(db, game["id"])
    assert API_KEY not in json.dumps(again)
    assert json.loads(await _snapshot_column(db, game["id"]))["api_key"] == API_KEY
    listed = await list_games(db, **_list_kwargs())
    assert listed["items"]
    assert all(API_KEY not in item["model_config_snapshot_json"] for item in listed["items"])

    common = {
        "model_config_id": game["model_config_id"],
        "human_color": "B",
        "prompt_mode": "ascii_and_history",
    }
    assert (await create_game(db, board_size=13, komi=None, **common))["komi"] == 7.5
    assert (await create_game(db, board_size=19, komi=None, **common))["komi"] == 7.5
    assert (await create_game(db, board_size=9, komi=0.5, **common))["komi"] == 0.5
    white = await create_game(
        db,
        model_config_id=game["model_config_id"],
        board_size=9,
        komi=None,
        human_color="W",
        prompt_mode="history_only",
    )
    assert white["to_move"] == "llm"
    assert white["prompt_mode"] == "history_only"

    with pytest.raises(GameNotFound):
        await get_game(db, 9999)


async def test_undo_with_pending_attempts_reverts_attempts_and_human_move(tmp_path):
    db, game = await start_game(tmp_path, human_color="B")
    await human_move(db, game["id"], "D4")
    await insert_attempt(db, game["id"], 2, 0, "occupied")
    waiting = await get_game(db, game["id"])
    assert waiting["to_move"] == "llm"
    assert [attempt["error_type"] for attempt in waiting["pending_attempts"]] == ["occupied"]
    assert waiting["stats"]["violation_count"] == 1
    assert waiting["stats"]["decision_count"] == 0

    state = await undo(db, game["id"])
    assert state["stones"] == []
    assert state["has_undo"] is True
    assert state["to_move"] == "human"
    assert state["pending_attempts"] == []
    assert state["stats"]["violation_count"] == 0
    assert await count_rows(db, "moves") == 1
    assert await count_rows(db, "llm_attempts") == 1
    assert all(row["is_reverted"] for row in await all_moves(db, game["id"]))
    assert all(row["is_reverted"] for row in await all_attempts(db, game["id"]))


async def test_resign_lets_the_model_win_without_clearing_stones(tmp_path):
    db, game = await start_game(tmp_path, human_color="B", board_size=9)
    await human_move(db, game["id"], "D4")
    state = await resign(db, game["id"])
    assert state["status"] == "finished"
    assert state["winner"] == "W"
    assert state["termination"] == "resign_human"
    assert state["to_move"] is None
    assert {stone["coord"] for stone in state["stones"]} == {"D4"}
    rows = await all_moves(db, game["id"])
    assert [row["coord"] for row in rows] == ["D4", "RESIGN"]
    assert rows[-1]["actor"] == "human"
    assert rows[-1]["color"] == "B"
    with pytest.raises(GameConflict):
        await human_move(db, game["id"], "E5")


async def test_undo_rejected_while_scoring_keeps_passes(tmp_path):
    db, game = await start_game(tmp_path, human_color="B")
    await human_move(db, game["id"], "PASS")
    await commit_move(db, game["id"], actor="llm", coord="PASS")
    with pytest.raises(GameConflict):
        await undo(db, game["id"])
    rows = await all_moves(db, game["id"])
    assert len(rows) == 2
    assert all(not row["is_reverted"] for row in rows)
    assert (await get_game(db, game["id"]))["has_undo"] is False


async def test_committed_capture_is_removed_from_stones(tmp_path):
    db, game = await start_game(tmp_path, human_color="B", board_size=9)
    await human_move(db, game["id"], "C4")
    await commit_move(db, game["id"], actor="llm", coord="D4")
    await human_move(db, game["id"], "E4")
    await commit_move(db, game["id"], actor="llm", coord="PASS")
    await human_move(db, game["id"], "D5")
    await commit_move(db, game["id"], actor="llm", coord="PASS")
    state = await human_move(db, game["id"], "D3")
    coords = {stone["coord"]: stone["color"] for stone in state["stones"]}
    assert "D4" not in coords
    assert coords["D3"] == "B"
    assert coords["C4"] == "B"
    assert coords["E4"] == "B"
    assert coords["D5"] == "B"
    capturing = [move for move in state["moves"] if move["coord"] == "D3"][0]
    assert capturing["captured"] == ["D4"]


async def test_ko_recapture_is_rejected_and_not_stored(tmp_path):
    db, game = await start_game(tmp_path, human_color="B", board_size=9)
    placed = [
        ("C5", "W"),
        ("C3", "W"),
        ("B4", "W"),
        ("C4", "B"),
        ("D5", "B"),
        ("D3", "B"),
        ("E4", "B"),
    ]
    for ply, (coord, color) in enumerate(placed, start=1):
        actor = "human" if color == "B" else "llm"
        await insert_move(db, game["id"], ply, actor, color, coord)
    state = await commit_move(db, game["id"], actor="llm", coord="D4")
    assert {stone["coord"] for stone in state["stones"]} == {
        "C5",
        "C3",
        "B4",
        "D5",
        "D3",
        "E4",
        "D4",
    }
    with pytest.raises(IllegalMove) as exc:
        await human_move(db, game["id"], "C4")
    assert exc.value.error_type == "ko_violation"
    assert await count_rows(db, "moves") == 8


def test_replay_ignores_reverted_and_resign():
    moves = [
        {"ply": 1, "color": "B", "coord": "D4", "is_reverted": 0, "captured": []},
        {"ply": 2, "color": "W", "coord": "Q16", "is_reverted": 1, "captured": []},
        {"ply": 3, "color": "W", "coord": "RESIGN", "is_reverted": 0, "captured": []},
    ]
    board = replay_board(moves, 19)
    d4 = gtp_to_point("D4", 19)
    q16 = gtp_to_point("Q16", 19)
    assert board.grid[d4[0]][d4[1]] == BLACK
    assert board.grid[q16[0]][q16[1]] == EMPTY


def test_replay_matches_engine_including_capture():
    size = 9
    script = [
        ("B", "C4"),
        ("W", "D4"),
        ("B", "E4"),
        ("W", "PASS"),
        ("B", "D5"),
        ("W", "PASS"),
        ("B", "D3"),
    ]
    board = Board(size)
    moves = []
    for ply, (color, coord) in enumerate(script, start=1):
        captured = []
        if coord != "PASS":
            captured_points = board.play(
                BLACK if color == "B" else WHITE,
                *gtp_to_point(coord, size),
            )
            captured = [point_to_gtp(row, col, size) for row, col in captured_points]
        moves.append(
            {
                "ply": ply,
                "color": color,
                "coord": coord,
                "is_reverted": False,
                "captured": captured,
            }
        )
    replayed = replay_board(moves, size)
    assert replayed.grid == board.grid
    assert replayed.seen == board.seen


def test_replay_holds_dead_ring_and_scores_like_task_4():
    moves = [
        {"ply": index, "color": "B", "coord": coord, "is_reverted": 0, "captured": []}
        for index, coord in enumerate(RING, start=1)
    ]
    moves.append({"ply": 9, "color": "W", "coord": "C3", "is_reverted": 0, "captured": []})
    board = replay_board(moves, 9)
    score = board.score({gtp_to_point("C3", 9)}, 5.5)
    assert score.points["C3"] == "territory_b"
    assert score.points["A1"] == "territory_b"
    assert score.black == 81
    assert score.white == 5.5


def test_pending_rule_errors_count_before_the_hand_settles():
    stats = summarize_game(
        [],
        [
            {
                "ply": 1,
                "attempt_index": 0,
                "error_type": "format_error",
                "is_reverted": 0,
                "is_valid": 0,
                "latency_ms": 10,
            }
        ],
        None,
    )
    assert stats["violation_count"] == 1
    assert stats["decision_count"] == 0
    assert stats["first_legal_rate"] is None
    assert stats["violations_by_type"]["format_error"] == 1
    assert "api_error" not in stats["violations_by_type"]


def test_forfeit_and_settled_attempts_use_micro_rules():
    forfeit = summarize_game(
        [],
        [
            {
                "ply": 1,
                "attempt_index": index,
                "error_type": "occupied",
                "is_reverted": 0,
                "is_valid": 0,
                "latency_ms": 5,
            }
            for index in range(4)
        ],
        "forfeit_illegal",
    )
    assert forfeit["violation_count"] == 4
    assert forfeit["decision_count"] == 1
    assert forfeit["first_legal_rate"] == 0
    assert forfeit["avg_retries"] == 3
    assert forfeit["avg_latency_ms"] == 5

    settled = summarize_game(
        [{"ply": 1, "actor": "llm", "coord": "D4", "is_reverted": 0}],
        [
            {
                "ply": 1,
                "attempt_index": 0,
                "error_type": "out_of_bounds",
                "is_valid": 0,
                "is_reverted": 0,
                "latency_ms": 100,
            },
            {
                "ply": 1,
                "attempt_index": 1,
                "error_type": None,
                "is_valid": 1,
                "is_reverted": 0,
                "latency_ms": 40,
            },
            {
                "ply": 1,
                "attempt_index": 2,
                "error_type": "api_error",
                "is_valid": 0,
                "is_reverted": 0,
                "latency_ms": 999,
            },
            {
                "ply": 1,
                "attempt_index": 3,
                "error_type": "suicide",
                "is_valid": 0,
                "is_reverted": 1,
                "latency_ms": 1,
            },
        ],
        None,
    )
    assert settled["violation_count"] == 1
    assert settled["violations_by_type"]["out_of_bounds"] == 1
    assert settled["violations_by_type"]["suicide"] == 0
    assert "api_error" not in settled["violations_by_type"]
    assert settled["decision_count"] == 1
    assert settled["first_legal_rate"] == 0
    assert settled["avg_retries"] == 1
    assert settled["avg_latency_ms"] == 70


@pytest.mark.asyncio
async def test_delete_game_removes_moves_and_attempts(tmp_path):
    db, game = await start_game(tmp_path)
    await human_move(db, game["id"], "Q16")
    await delete_game(db, game["id"])
    with pytest.raises(GameNotFound):
        await get_game(db, game["id"])
    listed = await list_games(db, **_list_kwargs())
    assert listed["total"] == 0
    conn = await connect(db)
    try:
        moves = await (await conn.execute("SELECT COUNT(*) AS n FROM moves")).fetchone()
        attempts = await (await conn.execute("SELECT COUNT(*) AS n FROM llm_attempts")).fetchone()
    finally:
        await conn.close()
    assert moves["n"] == 0
    assert attempts["n"] == 0


@pytest.mark.asyncio
async def test_delete_missing_game(tmp_path):
    db, _game = await start_game(tmp_path)
    with pytest.raises(GameNotFound):
        await delete_game(db, 999)
