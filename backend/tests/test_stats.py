import json

from app.database import connect, init_db
from app.game_service import (
    commit_move,
    create_game,
    dashboard,
    export_jsonl,
    export_sgf,
    get_game,
    human_move,
    resign,
)
from app.model_service import create_model, update_model
from go_engine.board import BLACK, WHITE, Board
from go_engine.coordinates import gtp_to_point

API_KEY = "sk-test-12345678"


async def _model(db, model_id="deepseek-chat", name="DeepSeek"):
    return await create_model(
        db,
        name=name,
        provider="deepseek",
        base_url="http://127.0.0.1:8001/v1",
        api_key=API_KEY,
        model_id=model_id,
    )


async def _game(db, model_id, *, board_size=19, human_color="W", prompt_mode="ascii_and_history"):
    return await create_game(
        db,
        model_config_id=model_id,
        board_size=board_size,
        komi=None,
        human_color=human_color,
        prompt_mode=prompt_mode,
    )


async def _finish(db, game_id, *, winner, termination, black_score=None, white_score=None):
    conn = await connect(db)
    try:
        await conn.execute(
            """
            UPDATE games
            SET status = 'finished', winner = ?, termination = ?,
                black_score = ?, white_score = ?, finished_at = ?
            WHERE id = ?
            """,
            (winner, termination, black_score, white_score, "2026-11-25T00:00:00+00:00", game_id),
        )
        await conn.commit()
    finally:
        await conn.close()


async def _mark_undo(db, game_id):
    conn = await connect(db)
    try:
        await conn.execute("UPDATE games SET has_undo = 1 WHERE id = ?", (game_id,))
        await conn.commit()
    finally:
        await conn.close()


async def _insert_attempt(db, game_id, ply, attempt_index, error_type, latency_ms=None):
    conn = await connect(db)
    try:
        await conn.execute(
            """
            INSERT INTO llm_attempts (
                game_id, ply, attempt_index, error_type, is_valid, latency_ms,
                is_reverted, created_at
            ) VALUES (?, ?, ?, ?, 0, ?, 0, ?)
            """,
            (game_id, ply, attempt_index, error_type, latency_ms, "2026-11-25T00:00:00+00:00"),
        )
        await conn.commit()
    finally:
        await conn.close()


def _legal(coord, latency_ms):
    return {
        "attempt_index": 0,
        "prompt_messages": [{"role": "user", "content": coord}],
        "raw_content": f"MOVE: {coord}",
        "reasoning_content": None,
        "parsed_coord": coord,
        "is_valid": True,
        "error_type": None,
        "error_detail": None,
        "latency_ms": latency_ms,
        "prompt_tokens": 4,
        "completion_tokens": 2,
    }


def _row(rows, model_config_id, model_id_snapshot):
    matched = [
        row
        for row in rows
        if row["model_config_id"] == model_config_id and row["model_id_snapshot"] == model_id_snapshot
    ]
    assert len(matched) == 1
    return matched[0]


async def test_dashboard_micro_averages_settled_hands(tmp_path):
    db = str(tmp_path / "arena.db")
    await init_db(db)
    model = await _model(db)
    config_id = model["id"]

    forfeit = await _game(db, config_id, human_color="W")
    for ply_attempt in range(4):
        await _insert_attempt(db, forfeit["id"], 1, ply_attempt, "format_error")
    await _finish(db, forfeit["id"], winner="W", termination="forfeit_illegal")

    played = await _game(db, config_id, human_color="W")
    await commit_move(
        db,
        played["id"],
        actor="llm",
        coord="D4",
        attempts=[
            _legal("D4", 100),
            {
                "attempt_index": 1,
                "is_valid": False,
                "error_type": "api_error",
                "latency_ms": 9999,
                "prompt_messages": [{"role": "user", "content": "skip"}],
            },
        ],
    )
    await human_move(db, played["id"], "Q16")
    await commit_move(
        db,
        played["id"],
        actor="llm",
        coord="C6",
        attempts=[_legal("C6", 100)],
    )
    await resign(db, played["id"])

    undone = await _game(db, config_id, human_color="W")
    await _finish(db, undone["id"], winner="W", termination="forfeit_illegal")
    await _mark_undo(db, undone["id"])

    pending = await _game(db, config_id, human_color="W")
    await _insert_attempt(db, pending["id"], 1, 0, "occupied", latency_ms=50)

    rows = await dashboard(db)
    assert len(rows) == 1
    row = _row(rows, config_id, "deepseek-chat")
    assert row["game_count"] == 2
    assert row["finished_count"] == 2
    assert row["wins"] == 1
    assert row["losses"] == 1
    assert row["forfeit_illegal"] == 1
    assert row["win_rate"] == 0.5
    assert row["decision_count"] == 3
    assert row["first_legal_rate"] == 2 / 3
    assert row["avg_retries"] == 1
    assert row["violation_count"] == 4
    assert row["violations_by_type"]["format_error"] == 4
    assert row["avg_latency_ms"] == 100
    assert row["model_name"] == "DeepSeek"

    with_undo = await dashboard(db, include_undo=True)
    undo_row = _row(with_undo, config_id, "deepseek-chat")
    assert undo_row["game_count"] == 3
    assert undo_row["first_legal_rate"] == 0.5
    assert undo_row["decision_count"] == 4
    assert undo_row["avg_retries"] == 1.5
    assert undo_row["forfeit_illegal"] == 2
    assert undo_row["losses"] == 2
    assert undo_row["wins"] == 1

    including_open = await dashboard(db, finished_only=False)
    open_row = _row(including_open, config_id, "deepseek-chat")
    assert open_row["game_count"] == 3
    assert open_row["finished_count"] == 2
    assert open_row["win_rate"] == 0.5
    assert open_row["decision_count"] == 3
    assert open_row["first_legal_rate"] == 2 / 3
    assert open_row["violation_count"] == 5
    assert open_row["violations_by_type"]["occupied"] == 1
    assert open_row["avg_latency_ms"] == 250 / 3


async def test_dashboard_draw_is_not_counted_as_loss(tmp_path):
    db = str(tmp_path / "arena.db")
    await init_db(db)
    model = await _model(db)
    config_id = model["id"]

    drawn = await _game(db, config_id, human_color="W")
    await _finish(
        db,
        drawn["id"],
        winner="draw",
        termination="score",
        black_score=7.5,
        white_score=7.5,
    )

    forfeited = await _game(db, config_id, human_color="W")
    await _finish(db, forfeited["id"], winner="W", termination="forfeit_illegal")

    won = await _game(db, config_id, human_color="W")
    await _finish(db, won["id"], winner="B", termination="resign_human")

    row = _row(await dashboard(db), config_id, "deepseek-chat")
    assert row["finished_count"] == 3
    assert row["wins"] == 1
    assert row["draws"] == 1
    assert row["losses"] == 1
    assert row["forfeit_illegal"] == 1
    assert row["win_rate"] == 1 / 3


async def test_dashboard_filters_and_splits_changed_model_id(tmp_path):
    db = str(tmp_path / "arena.db")
    await init_db(db)
    model = await _model(db, model_id="model-a")
    config_id = model["id"]

    first = await _game(db, config_id, human_color="W", board_size=19, prompt_mode="ascii_and_history")
    await commit_move(db, first["id"], actor="llm", coord="D4", attempts=[_legal("D4", 10)])
    await resign(db, first["id"])

    await update_model(db, config_id, model_id="model-b")
    second = await _game(db, config_id, human_color="B", board_size=9, prompt_mode="history_only")
    await human_move(db, second["id"], "D4")
    await commit_move(db, second["id"], actor="llm", coord="E5", attempts=[_legal("E5", 30)])
    await resign(db, second["id"])

    rows = await dashboard(db)
    assert len(rows) == 2
    old = _row(rows, config_id, "model-a")
    new = _row(rows, config_id, "model-b")
    assert old["wins"] == 1
    assert old["decision_count"] == 1
    assert old["first_legal_rate"] == 1
    assert new["wins"] == 1
    assert new["model_id_snapshot"] == "model-b"
    assert new["decision_count"] == 1

    sized = await dashboard(db, board_size=9)
    assert [_row(sized, config_id, "model-b")] == [
        row for row in sized if row["model_config_id"] == config_id
    ]
    assert len(sized) == 1
    prompted = await dashboard(db, prompt_mode="ascii_and_history")
    assert len(prompted) == 1
    assert prompted[0]["model_id_snapshot"] == "model-a"


async def test_export_sgf_drops_reverted_moves_and_formats_result(tmp_path):
    db = str(tmp_path / "arena.db")
    await init_db(db)
    model = await _model(db)
    game = await _game(db, model["id"], human_color="B", board_size=19)
    await human_move(db, game["id"], "D4")
    await commit_move(db, game["id"], actor="llm", coord="Q16", attempts=[_legal("Q16", 8)])
    from app.game_service import undo

    await undo(db, game["id"])
    await human_move(db, game["id"], "PASS")
    await commit_move(db, game["id"], actor="llm", coord="PASS", attempts=[_legal("PASS", 8)])
    text = await export_sgf(db, game["id"])
    assert ";B[dp]" not in text
    assert ";W[qd]" not in text
    assert ";B[]" in text
    assert ";W[]" in text
    state = await get_game(db, game["id"])
    assert f"PB[Human]PW[DeepSeek]" in text
    assert f"DT[{state['created_at'][:10]}]" in text

    scored = await _game(db, model["id"], human_color="B")
    await _finish(
        db,
        scored["id"],
        winner="B",
        termination="score",
        black_score=10,
        white_score=6.5,
    )
    assert "RE[B+3.5]" in await export_sgf(db, scored["id"])

    resigned = await _game(db, model["id"], human_color="B")
    await resign(db, resigned["id"])
    resigned_text = await export_sgf(db, resigned["id"])
    assert "RE[W+R]" in resigned_text
    assert "RESIGN" not in resigned_text

    forfeited = await _game(db, model["id"], human_color="W")
    await _finish(db, forfeited["id"], winner="W", termination="forfeit_illegal")
    assert "RE[W+F]" in await export_sgf(db, forfeited["id"])


def _ascii_with(size, coord):
    board = Board(size)
    point = gtp_to_point(coord, size)
    board.grid[point[0]][point[1]] = BLACK
    board.seen.add(board.position_hash())
    return board.to_ascii(point)


async def test_export_jsonl_keeps_attempts_and_position_before_decision(tmp_path):
    db = str(tmp_path / "arena.db")
    await init_db(db)
    model = await _model(db, model_id="jsonl-model")
    game = await _game(db, model["id"], human_color="B", board_size=19)
    kept_messages = [{"role": "user", "content": "KEEP-THIS"}]
    await human_move(db, game["id"], "D4")
    await commit_move(
        db,
        game["id"],
        actor="llm",
        coord="Q16",
        attempts=[
            {
                **_legal("Q16", 12),
                "prompt_messages": [{"role": "user", "content": "reverted-prompt"}],
                "reasoning_content": "old",
            }
        ],
    )
    from app.game_service import undo

    await undo(db, game["id"])
    await human_move(db, game["id"], "C6")
    await commit_move(
        db,
        game["id"],
        actor="llm",
        coord="E5",
        attempts=[
            {
                **_legal("E5", 18),
                "prompt_messages": kept_messages,
                "reasoning_content": "kept-thought",
            }
        ],
    )

    raw = await export_jsonl(db, game["id"])
    lines = [json.loads(line) for line in raw.splitlines() if line.strip()]
    assert len(lines) == 2
    reverted, current = lines
    for line in lines:
        assert "attempts" in line
        assert "is_reverted" in line
        assert "board_ascii_before" in line
        assert "move_history_before" in line

    assert reverted["is_reverted"] is True
    assert reverted["ply"] == 2
    assert reverted["final_coord"] == "Q16"
    assert reverted["succeeded"] is False
    assert reverted["move_history_before"] == [{"color": "B", "coord": "D4"}]
    assert reverted["board_ascii_before"] == _ascii_with(19, "D4")
    assert reverted["attempts"][0]["prompt_messages"] == [{"role": "user", "content": "reverted-prompt"}]
    assert "D4" not in current["board_ascii_before"] or "C6" in current["board_ascii_before"]

    assert current["is_reverted"] is False
    assert current["game_id"] == game["id"]
    assert current["model_id"] == "jsonl-model"
    assert current["board_size"] == 19
    assert current["ply"] == 2
    assert current["color"] == "W"
    assert current["move_history_before"] == [{"color": "B", "coord": "C6"}]
    assert current["board_ascii_before"] == _ascii_with(19, "C6")
    assert "D4" not in {
        (item["color"], item["coord"]) for item in current["move_history_before"]
    }
    assert current["final_coord"] == "E5"
    assert current["succeeded"] is True
    assert current["attempts"][0]["prompt_messages"] == kept_messages
    assert current["attempts"][0]["reasoning_content"] == "kept-thought"
    assert current["attempts"][0]["parsed_coord"] == "E5"
    assert current["attempts"][0]["is_valid"] is True
    assert current["attempts"][0]["latency_ms"] == 18
    state = await get_game(db, game["id"])
    assert current["game_winner"] == state["winner"]
    assert current["game_termination"] == state["termination"]


def _ascii_stones(size, stones):
    board = Board(size)
    last = None
    for coord, color in stones:
        point = gtp_to_point(coord, size)
        board.grid[point[0]][point[1]] = color
        last = point
    return board.to_ascii(last)


def _jsonl(raw):
    return [json.loads(line) for line in raw.splitlines() if line.strip()]


async def test_jsonl_decision_without_move_uses_unreverted_mainline(tmp_path):
    db = str(tmp_path / "arena.db")
    await init_db(db)
    model = await _model(db)

    pending = await _game(db, model["id"], human_color="B")
    await human_move(db, pending["id"], "D4")
    await _insert_attempt(db, pending["id"], 2, 0, "occupied", latency_ms=40)
    pending_lines = _jsonl(await export_jsonl(db, pending["id"]))
    assert len(pending_lines) == 1
    assert pending_lines[0]["final_coord"] is None
    assert pending_lines[0]["succeeded"] is False
    assert pending_lines[0]["is_reverted"] is False
    assert pending_lines[0]["color"] == "W"
    assert pending_lines[0]["move_history_before"] == [{"color": "B", "coord": "D4"}]
    assert pending_lines[0]["board_ascii_before"] == _ascii_with(19, "D4")

    forfeited = await _game(db, model["id"], human_color="W")
    await commit_move(db, forfeited["id"], actor="llm", coord="D4", attempts=[_legal("D4", 15)])
    await human_move(db, forfeited["id"], "Q16")
    for index in range(4):
        await _insert_attempt(db, forfeited["id"], 3, index, "format_error")
    await _finish(db, forfeited["id"], winner="W", termination="forfeit_illegal")
    lines = _jsonl(await export_jsonl(db, forfeited["id"]))
    forfeit_line = [line for line in lines if line["final_coord"] is None][0]
    assert forfeit_line["ply"] == 3
    assert forfeit_line["color"] == "B"
    assert forfeit_line["is_reverted"] is False
    assert forfeit_line["succeeded"] is False
    assert forfeit_line["game_termination"] == "forfeit_illegal"
    assert forfeit_line["move_history_before"] == [
        {"color": "B", "coord": "D4"},
        {"color": "W", "coord": "Q16"},
    ]
    assert forfeit_line["board_ascii_before"] == _ascii_stones(
        19, [("D4", BLACK), ("Q16", WHITE)]
    )
    assert len(forfeit_line["attempts"]) == 4


async def test_jsonl_reverted_generations_do_not_share_attempts(tmp_path):
    db = str(tmp_path / "arena.db")
    await init_db(db)
    model = await _model(db)
    game = await _game(db, model["id"], human_color="W")
    from app.game_service import undo

    await commit_move(
        db,
        game["id"],
        actor="llm",
        coord="D4",
        attempts=[
            {
                **_legal("D4", 10),
                "prompt_messages": [{"role": "user", "content": "GEN-1"}],
            }
        ],
    )
    await undo(db, game["id"])
    await commit_move(
        db,
        game["id"],
        actor="llm",
        coord="C6",
        attempts=[
            {
                **_legal("C6", 11),
                "prompt_messages": [{"role": "user", "content": "GEN-2"}],
            }
        ],
    )
    await undo(db, game["id"])

    lines = _jsonl(await export_jsonl(db, game["id"]))
    assert [line["final_coord"] for line in lines] == ["D4", "C6"]
    assert [line["ply"] for line in lines] == [1, 1]
    assert all(line["is_reverted"] for line in lines)
    assert [attempt["prompt_messages"] for attempt in lines[0]["attempts"]] == [
        [{"role": "user", "content": "GEN-1"}]
    ]
    assert [attempt["prompt_messages"] for attempt in lines[1]["attempts"]] == [
        [{"role": "user", "content": "GEN-2"}]
    ]
    assert "GEN-2" not in json.dumps(lines[0]["attempts"])
    assert "GEN-1" not in json.dumps(lines[1]["attempts"])


async def test_jsonl_undone_attempt_without_move_stays_its_own_row(tmp_path):
    db = str(tmp_path / "arena.db")
    await init_db(db)
    model = await _model(db)
    game = await _game(db, model["id"], human_color="W")
    conn = await connect(db)
    try:
        await conn.execute(
            """
            INSERT INTO llm_attempts (
                game_id, ply, attempt_index, prompt_messages_json, error_type,
                is_valid, is_reverted, created_at
            ) VALUES (?, 1, 0, ?, 'format_error', 0, 0, ?)
            """,
            (
                game["id"],
                json.dumps([{"role": "user", "content": "UNDONE"}], ensure_ascii=False),
                "2026-11-25T00:00:00+00:00",
            ),
        )
        await conn.commit()
    finally:
        await conn.close()
    from app.game_service import undo

    await undo(db, game["id"])
    await commit_move(
        db,
        game["id"],
        actor="llm",
        coord="D4",
        attempts=[
            {
                **_legal("D4", 12),
                "prompt_messages": [{"role": "user", "content": "KEPT"}],
            }
        ],
    )

    lines = _jsonl(await export_jsonl(db, game["id"]))
    assert len(lines) == 2
    undone = [line for line in lines if line["final_coord"] is None]
    assert len(undone) == 1
    assert undone[0]["is_reverted"] is True
    assert undone[0]["succeeded"] is False
    assert undone[0]["attempts"][0]["prompt_messages"] == [{"role": "user", "content": "UNDONE"}]
    assert undone[0]["move_history_before"] == [{"color": "B", "coord": "D4"}]
    played = [line for line in lines if line["final_coord"] == "D4"][0]
    assert [attempt["prompt_messages"] for attempt in played["attempts"]] == [
        [{"role": "user", "content": "KEPT"}]
    ]
    assert "UNDONE" not in json.dumps(played["attempts"])

    await undo(db, game["id"])
    lines = _jsonl(await export_jsonl(db, game["id"]))
    assert len(lines) == 2
    by_coord = {line["final_coord"]: line for line in lines}
    assert "UNDONE" not in json.dumps(by_coord["D4"]["attempts"])
    assert "KEPT" not in json.dumps(by_coord[None]["attempts"])
    assert by_coord["D4"]["is_reverted"] is True
    assert by_coord[None]["is_reverted"] is True
    assert by_coord[None]["move_history_before"] == []


async def test_jsonl_api_error_without_move_stays_apart_from_later_move(tmp_path):
    db = str(tmp_path / "arena.db")
    await init_db(db)
    model = await _model(db)
    game = await _game(db, model["id"], human_color="B")
    await human_move(db, game["id"], "D4")
    conn = await connect(db)
    try:
        await conn.execute(
            """
            INSERT INTO llm_attempts (
                game_id, ply, attempt_index, prompt_messages_json, error_type,
                is_valid, is_reverted, created_at
            ) VALUES (?, 2, 0, ?, 'api_error', 0, 0, ?)
            """,
            (
                game["id"],
                json.dumps([{"role": "user", "content": "API-OLD"}], ensure_ascii=False),
                "2026-11-25T00:00:02+00:00",
            ),
        )
        await conn.commit()
    finally:
        await conn.close()
    from app.game_service import undo

    await undo(db, game["id"])
    await human_move(db, game["id"], "C6")
    await commit_move(
        db,
        game["id"],
        actor="llm",
        coord="Q16",
        attempts=[
            {
                **_legal("Q16", 9),
                "prompt_messages": [{"role": "user", "content": "KEPT"}],
            }
        ],
    )
    await undo(db, game["id"])
    conn = await connect(db)
    try:
        await conn.execute(
            "UPDATE moves SET created_at = ? WHERE game_id = ? AND coord = 'D4'",
            ("2026-11-25T00:00:01+00:00", game["id"]),
        )
        await conn.execute(
            "UPDATE moves SET created_at = ? WHERE game_id = ? AND coord = 'C6'",
            ("2026-11-25T00:00:03+00:00", game["id"]),
        )
        await conn.execute(
            "UPDATE moves SET created_at = ? WHERE game_id = ? AND coord = 'Q16'",
            ("2026-11-25T00:00:04+00:00", game["id"]),
        )
        await conn.execute(
            """
            UPDATE llm_attempts SET created_at = ?
            WHERE game_id = ? AND error_type IS NULL
            """,
            ("2026-11-25T00:00:04+00:00", game["id"]),
        )
        await conn.commit()
    finally:
        await conn.close()

    lines = _jsonl(await export_jsonl(db, game["id"]))
    assert len(lines) == 2
    by_coord = {line["final_coord"]: line for line in lines}
    assert [attempt["prompt_messages"] for attempt in by_coord["Q16"]["attempts"]] == [
        [{"role": "user", "content": "KEPT"}]
    ]
    assert "API-OLD" not in json.dumps(by_coord["Q16"]["attempts"])
    assert by_coord[None]["is_reverted"] is True
    assert [attempt["prompt_messages"] for attempt in by_coord[None]["attempts"]] == [
        [{"role": "user", "content": "API-OLD"}]
    ]
    assert "KEPT" not in json.dumps(by_coord[None]["attempts"])


async def test_jsonl_api_error_stays_with_move_when_no_move_is_between(tmp_path):
    db = str(tmp_path / "arena.db")
    await init_db(db)
    model = await _model(db)
    game = await _game(db, model["id"], human_color="W")
    conn = await connect(db)
    try:
        await conn.execute(
            """
            INSERT INTO llm_attempts (
                game_id, ply, attempt_index, prompt_messages_json, error_type,
                is_valid, is_reverted, created_at
            ) VALUES (?, 1, 0, ?, 'api_error', 0, 0, ?)
            """,
            (
                game["id"],
                json.dumps([{"role": "user", "content": "API-ERR"}], ensure_ascii=False),
                "2026-11-25T00:00:00+00:00",
            ),
        )
        await conn.commit()
    finally:
        await conn.close()
    await commit_move(
        db,
        game["id"],
        actor="llm",
        coord="D4",
        attempts=[
            {
                **_legal("D4", 9),
                "prompt_messages": [{"role": "user", "content": "KEPT"}],
            }
        ],
    )
    from app.game_service import undo

    await undo(db, game["id"])
    lines = _jsonl(await export_jsonl(db, game["id"]))
    assert len(lines) == 1
    assert lines[0]["final_coord"] == "D4"
    assert lines[0]["is_reverted"] is True
    assert [attempt["prompt_messages"] for attempt in lines[0]["attempts"]] == [
        [{"role": "user", "content": "API-ERR"}],
        [{"role": "user", "content": "KEPT"}],
    ]
