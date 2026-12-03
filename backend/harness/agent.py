import argparse
import asyncio
import hashlib
import json
import os
from collections import Counter
from pathlib import Path

from app.main import LiveLLM
from harness.dataset import load_dataset
from harness.runner import PromptCandidate, run_dataset

_OPTIMIZER_INSTRUCTION = """你是围棋评测提示词优化 Agent。根据提供的真实错误聚类和基线指标，提出 2 个可验证的系统提示词候选。
只优化系统提示词，不得改变围棋规则、坐标、输出协议或建议模型违规。提示词必须要求最后一行输出 MOVE: <坐标|PASS|RESIGN>。
避免冗长说教，优先修复格式错误、占点、自杀和打劫问题。只返回 JSON，不要 Markdown：
{"candidates":[{"name":"候选名","system_prompt":"完整系统提示词"}]}"""


def split_cases(cases: list[dict]) -> tuple[list[dict], list[dict]]:
    train, validation = [], []
    for case in cases:
        bucket = int(hashlib.sha256(case["case_id"].encode()).hexdigest()[:8], 16) % 5
        (validation if bucket == 0 else train).append(case)
    if not validation:
        validation.append(train.pop())
    return train, validation


def parse_candidates(text: str) -> list[PromptCandidate]:
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError("优化 Agent 未返回 JSON")
    payload = json.loads(text[start : end + 1])
    items = payload.get("candidates")
    if not isinstance(items, list) or not items:
        raise ValueError("优化 Agent 未返回候选提示词")
    candidates = []
    for item in items[:2]:
        name = str(item.get("name") or "candidate").strip()
        prompt = item.get("system_prompt")
        if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 12000:
            raise ValueError("候选提示词为空或过长")
        if "MOVE:" not in prompt:
            raise ValueError("候选提示词缺少 MOVE: 输出协议")
        candidates.append(PromptCandidate(name[:80], prompt.strip()))
    return candidates


def _score(report: dict) -> tuple[float, float, float]:
    metrics = report["metrics"]
    return (
        metrics["legal_rate"] or 0,
        metrics["reference_match_rate"] or 0,
        -(metrics["avg_latency_ms"] or 0),
    )


async def propose_candidates(cases: list[dict], baseline: dict, previous: list[dict]) -> list[PromptCandidate]:
    errors = Counter(case["source_error"] for case in cases)
    prompt = json.dumps(
        {
            "case_count": len(cases),
            "source_errors": errors,
            "baseline_metrics": baseline["metrics"],
            "previous_candidates": previous[-4:],
        },
        ensure_ascii=False,
    )
    llm = LiveLLM()
    reply = await llm.chat(
        base_url=os.getenv("HARNESS_BASE_URL", "http://127.0.0.1:8000/v1"),
        api_key=os.getenv("HARNESS_API_KEY", ""),
        model=os.getenv("HARNESS_OPTIMIZER_MODEL") or os.getenv("HARNESS_MODEL", ""),
        messages=[
            {"role": "system", "content": _OPTIMIZER_INSTRUCTION},
            {"role": "user", "content": prompt},
        ],
        temperature=0.4,
        max_tokens=6000,
        timeout_sec=int(os.getenv("HARNESS_TIMEOUT_SEC", "120")),
        extra_params={},
    )
    return parse_candidates(reply.content or "")


async def optimize(
    dataset: str | Path,
    output_dir: str | Path,
    *,
    iterations: int = 2,
    train_limit: int = 20,
    validation_limit: int = 10,
    concurrency: int = 4,
) -> dict:
    cases = load_dataset(dataset)
    if len(cases) < 4:
        raise ValueError("优化至少需要 4 个回归案例")
    train, validation = split_cases(cases)
    train, validation = train[:train_limit], validation[:validation_limit]
    baseline = await run_dataset(validation, PromptCandidate("baseline"), concurrency=concurrency)
    best = baseline
    history = []
    for iteration in range(1, max(1, iterations) + 1):
        proposed = await propose_candidates(train, baseline, history)
        ranked = []
        for candidate in proposed:
            train_report = await run_dataset(train, candidate, concurrency=concurrency)
            ranked.append((_score(train_report), candidate, train_report))
        _, candidate, train_report = max(ranked, key=lambda item: item[0])
        validation_report = await run_dataset(validation, candidate, concurrency=concurrency)
        record = {
            "iteration": iteration,
            "candidate": candidate.name,
            "system_prompt": candidate.system_prompt,
            "train": train_report["metrics"],
            "validation": validation_report["metrics"],
            "selected": _score(validation_report) > _score(best),
        }
        history.append(record)
        if record["selected"]:
            best = validation_report
    target = Path(output_dir)
    target.mkdir(parents=True, exist_ok=True)
    (target / "best-prompt.json").write_text(
        json.dumps({"name": best["prompt"], "system_prompt": _best_prompt(best, history)}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    report = {
        "dataset": str(Path(dataset).resolve()),
        "train_cases": len(train),
        "validation_cases": len(validation),
        "baseline": baseline["metrics"],
        "best": best["metrics"],
        "history": history,
        "auto_applied": False,
    }
    (target / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def _best_prompt(best: dict, history: list[dict]) -> str:
    if best["prompt"] == "baseline":
        from go_engine.prompting import _SYSTEM_PROMPT

        return _SYSTEM_PROMPT
    candidate = next((item for item in reversed(history) if item["candidate"] == best["prompt"]), None)
    if candidate is None:
        raise ValueError("找不到最佳候选提示词")
    return candidate["system_prompt"]


def main() -> None:
    parser = argparse.ArgumentParser(description="基于回归集优化围棋系统提示词")
    parser.add_argument("--dataset", default="harness-data/regression.jsonl")
    parser.add_argument("--output", default="harness-data/optimization")
    parser.add_argument("--iterations", type=int, default=2)
    parser.add_argument("--train-limit", type=int, default=20)
    parser.add_argument("--validation-limit", type=int, default=10)
    parser.add_argument("--concurrency", type=int, default=4)
    args = parser.parse_args()
    report = asyncio.run(
        optimize(
            args.dataset,
            args.output,
            iterations=args.iterations,
            train_limit=args.train_limit,
            validation_limit=args.validation_limit,
            concurrency=args.concurrency,
        )
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
