"""Per-game compliance stats. Reverted rows are ignored.

Settled model decisions are non-reverted model moves, plus the unfinished ply
when the game ended by forfeit_illegal. An in-progress retry is not a decision,
but its five rule errors already count. api_error is neither a violation nor a
latency sample. Average retries use the successful attempt_index, or 3 on forfeit.
"""

RULE_ERROR_TYPES = (
    "format_error",
    "out_of_bounds",
    "occupied",
    "suicide",
    "ko_violation",
)


def _as_bool(value: object) -> bool:
    return bool(value)


def measure_game(
    moves: list[dict],
    attempts: list[dict],
    termination: str | None,
) -> dict:
    """Additive counts for one game. Rates are computed once from the sums."""
    active_moves = [move for move in moves if not _as_bool(move.get("is_reverted"))]
    active_attempts = [
        attempt for attempt in attempts if not _as_bool(attempt.get("is_reverted"))
    ]

    violations_by_type = {name: 0 for name in RULE_ERROR_TYPES}
    for attempt in active_attempts:
        error_type = attempt.get("error_type")
        if error_type in violations_by_type:
            violations_by_type[error_type] += 1

    decisions: list[tuple[int, bool]] = []
    for move in active_moves:
        if move.get("actor") != "llm":
            continue
        ply_attempts = [
            attempt for attempt in active_attempts if attempt.get("ply") == move.get("ply")
        ]
        decisions.append(_decision(ply_attempts))
    if termination == "forfeit_illegal":
        decisions.append((3, False))

    latencies = [
        attempt["latency_ms"]
        for attempt in active_attempts
        if attempt.get("error_type") != "api_error" and attempt.get("latency_ms") is not None
    ]
    return {
        "violation_count": sum(violations_by_type.values()),
        "violations_by_type": violations_by_type,
        "decision_count": len(decisions),
        "first_legal_count": sum(1 for _, first_legal in decisions if first_legal),
        "retry_sum": sum(index for index, _ in decisions),
        "latency_sum": sum(latencies),
        "latency_count": len(latencies),
    }


def _decision(attempts: list[dict]) -> tuple[int, bool]:
    first_legal = not any(
        attempt.get("attempt_index") == 0 and attempt.get("error_type") in RULE_ERROR_TYPES
        for attempt in attempts
    )
    valid = [attempt for attempt in attempts if _as_bool(attempt.get("is_valid"))]
    if valid:
        index = max(int(attempt.get("attempt_index") or 0) for attempt in valid)
    elif attempts:
        ruled = [attempt for attempt in attempts if attempt.get("error_type") != "api_error"]
        pool = ruled or attempts
        index = max(int(attempt.get("attempt_index") or 0) for attempt in pool)
    else:
        index = 0
    return index, first_legal


def summarize_game(
    moves: list[dict],
    attempts: list[dict],
    termination: str | None,
) -> dict:
    measured = measure_game(moves, attempts, termination)
    decision_count = measured["decision_count"]
    if decision_count == 0:
        first_legal_rate = None
        avg_retries = None
    else:
        first_legal_rate = measured["first_legal_count"] / decision_count
        avg_retries = measured["retry_sum"] / decision_count
    latency_count = measured["latency_count"]
    avg_latency_ms = measured["latency_sum"] / latency_count if latency_count else None
    return {
        "violation_count": measured["violation_count"],
        "violations_by_type": measured["violations_by_type"],
        "decision_count": decision_count,
        "first_legal_rate": first_legal_rate,
        "avg_retries": avg_retries,
        "avg_latency_ms": avg_latency_ms,
    }
