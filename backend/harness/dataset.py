import json
from collections import Counter
from pathlib import Path

from app.game_service import _prompt_messages, list_games, replay_board
from app.stats import RULE_ERROR_TYPES


def load_dataset(path: str | Path) -> list[dict]:
    cases = []
    with Path(path).open(encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            case = json.loads(line)
            if case.get("schema_version") != 1:
                raise ValueError(f"第 {line_number} 行数据集版本不受支持")
            if not case.get("messages") or "moves_before" not in case:
                raise ValueError(f"第 {line_number} 行缺少 messages 或 moves_before")
            cases.append(case)
    return cases


def write_dataset(cases: list[dict], path: str | Path) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8", newline="\n") as handle:
        for case in cases:
            handle.write(json.dumps(case, ensure_ascii=False) + "\n")


async def build_dataset(
    db: str,
    output: str | Path,
    *,
    model_config_id: int | None = None,
    limit: int = 500,
) -> dict:
    cases: list[dict] = []
    offset = 0
    while len(cases) < limit:
        page = await list_games(
            db,
            model_config_id=model_config_id,
            board_size=None,
            prompt_mode=None,
            status=None,
            termination=None,
            include_undo=True,
            limit=200,
            offset=offset,
        )
        for game in page["items"]:
            moves = [move for move in game["moves"] if not move.get("is_reverted")]
            attempts = [attempt for move in moves for attempt in move.get("attempts", [])]
            attempts.extend(game.get("pending_attempts", []))
            for attempt in sorted(attempts, key=lambda item: (item["ply"], item["attempt_index"], item.get("id") or 0)):
                if attempt.get("is_reverted") or attempt.get("error_type") not in RULE_ERROR_TYPES:
                    continue
                ply = attempt["ply"]
                before = [move for move in moves if move["ply"] < ply]
                replay_board(before, game["board_size"])
                later_valid = next(
                    (
                        item
                        for item in sorted(attempts, key=lambda entry: entry["attempt_index"])
                        if item["ply"] == ply
                        and item["attempt_index"] > attempt["attempt_index"]
                        and item.get("is_valid")
                    ),
                    None,
                )
                committed = next((move for move in moves if move["ply"] == ply), None)
                reference = later_valid or committed
                cases.append(
                    {
                        "schema_version": 1,
                        "case_id": f"game-{game['id']}-ply-{ply}-attempt-{attempt['attempt_index']}-{attempt.get('id') or 'pending'}",
                        "game_id": game["id"],
                        "ply": ply,
                        "color": "B" if (ply - 1) % 2 == 0 else "W",
                        "board_size": game["board_size"],
                        "komi": game["komi"],
                        "prompt_mode": game["prompt_mode"],
                        "source_error": attempt["error_type"],
                        "messages": attempt.get("prompt_messages") or _prompt_messages(game, moves, attempts, ply),
                        "moves_before": [
                            {"color": move["color"], "coord": move["coord"]}
                            for move in before
                        ],
                        "reference_coord": reference.get("coord") if reference else None,
                        "reference_kind": "corrected_attempt" if later_valid else "committed_move" if committed else None,
                    }
                )
                if len(cases) >= limit:
                    break
            if len(cases) >= limit:
                break
        offset += len(page["items"])
        if offset >= page["total"] or not page["items"]:
            break
    write_dataset(cases, output)
    return {
        "cases": len(cases),
        "errors": dict(Counter(case["source_error"] for case in cases)),
        "output": str(Path(output).resolve()),
    }
