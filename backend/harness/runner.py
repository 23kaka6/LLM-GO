import asyncio
import json
import os
import statistics
import time
from dataclasses import dataclass
from pathlib import Path

from app.game_service import replay_board
from app.llm_client import LLMError
from app.main import LiveLLM
from app.stats import RULE_ERROR_TYPES
from go_engine.board import BLACK, WHITE, IllegalMove
from go_engine.coordinates import gtp_to_point
from go_engine.prompting import parse_reply


@dataclass(frozen=True)
class PromptCandidate:
    name: str
    system_prompt: str = ""


def candidate_from_file(path: str | Path | None) -> PromptCandidate:
    if path is None:
        return PromptCandidate("baseline")
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(data, str):
        return PromptCandidate(Path(path).stem, data)
    name = str(data.get("name") or Path(path).stem)
    prompt = data.get("system_prompt")
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("Prompt 文件必须包含非空 system_prompt")
    return PromptCandidate(name, prompt)


def _messages(case: dict, candidate: PromptCandidate) -> list[dict]:
    messages = [dict(message) for message in case["messages"]]
    if candidate.system_prompt:
        if not messages or messages[0].get("role") != "system":
            raise ValueError(f"{case['case_id']} 缺少系统提示词")
        messages[0]["content"] = candidate.system_prompt
    return messages


def _percentile(values: list[float], percentile: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, round((len(ordered) - 1) * percentile))
    return ordered[index]


async def run_case(case: dict, candidate: PromptCandidate, llm) -> dict:
    board = replay_board(case["moves_before"], case["board_size"])
    color = BLACK if case["color"] == "B" else WHITE
    started = time.perf_counter()
    result = {
        "case_id": case["case_id"],
        "source_error": case["source_error"],
        "reference_coord": case.get("reference_coord"),
        "legal": False,
        "error_type": None,
        "coord": None,
        "matches_reference": None,
        "latency_ms": None,
        "prompt_tokens": None,
        "completion_tokens": None,
    }
    try:
        reply = await llm.chat(
            base_url=os.getenv("HARNESS_BASE_URL", "http://127.0.0.1:8000/v1"),
            api_key=os.getenv("HARNESS_API_KEY", ""),
            model=os.getenv("HARNESS_MODEL", ""),
            messages=_messages(case, candidate),
            temperature=0,
            max_tokens=4096,
            timeout_sec=int(os.getenv("HARNESS_TIMEOUT_SEC", "120")),
            extra_params={},
        )
    except LLMError as exc:
        result.update(error_type="api_error", error_detail=str(exc), latency_ms=int((time.perf_counter() - started) * 1000))
        return result
    parsed = parse_reply(reply.content or "", case["board_size"])
    result.update(
        latency_ms=reply.latency_ms,
        prompt_tokens=reply.prompt_tokens,
        completion_tokens=reply.completion_tokens,
        coord=parsed.coord,
        error_type=parsed.error_type,
    )
    if parsed.coord in {"PASS", "RESIGN"}:
        result["legal"] = True
    elif parsed.coord:
        try:
            row, col = gtp_to_point(parsed.coord, case["board_size"])
            board.clone().play(color, row, col)
            result["legal"] = True
        except IllegalMove as exc:
            result["error_type"] = exc.error_type
    if case.get("reference_coord"):
        result["matches_reference"] = parsed.coord == case["reference_coord"]
    return result


def summarize(results: list[dict]) -> dict:
    count = len(results)
    latencies = [item["latency_ms"] for item in results if item.get("latency_ms") is not None]
    errors = {name: 0 for name in RULE_ERROR_TYPES}
    api_errors = 0
    for item in results:
        if item.get("error_type") in errors:
            errors[item["error_type"]] += 1
        elif item.get("error_type") == "api_error":
            api_errors += 1
    references = [item for item in results if item.get("matches_reference") is not None]
    return {
        "cases": count,
        "legal_count": sum(bool(item["legal"]) for item in results),
        "legal_rate": sum(bool(item["legal"]) for item in results) / count if count else None,
        "reference_match_rate": sum(bool(item["matches_reference"]) for item in references) / len(references) if references else None,
        "errors": errors,
        "api_errors": api_errors,
        "api_error_rate": api_errors / count if count else None,
        "avg_latency_ms": statistics.mean(latencies) if latencies else None,
        "p50_latency_ms": _percentile(latencies, 0.5),
        "p95_latency_ms": _percentile(latencies, 0.95),
        "prompt_tokens": sum(item.get("prompt_tokens") or 0 for item in results),
        "completion_tokens": sum(item.get("completion_tokens") or 0 for item in results),
    }


async def run_dataset(
    cases: list[dict],
    candidate: PromptCandidate,
    *,
    llm=None,
    concurrency: int = 4,
) -> dict:
    semaphore = asyncio.Semaphore(max(1, concurrency))
    client = llm or LiveLLM()

    async def limited(case):
        async with semaphore:
            return await run_case(case, candidate, client)

    results = await asyncio.gather(*(limited(case) for case in cases))
    return {"prompt": candidate.name, "metrics": summarize(results), "results": results}
