import argparse
import asyncio
import json
from pathlib import Path

from app.config import database_target
from harness.dataset import build_dataset, load_dataset
from harness.runner import candidate_from_file, run_dataset


def _write_report(report: dict, path: str | None) -> None:
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if path:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text + "\n", encoding="utf-8")
    print(text)


def main() -> None:
    parser = argparse.ArgumentParser(description="LLM 围棋对局回归 Harness")
    commands = parser.add_subparsers(dest="command", required=True)

    build = commands.add_parser("build", help="从对局数据库提取规则错误回归集")
    build.add_argument("--output", default="harness-data/regression.jsonl")
    build.add_argument("--model-id", type=int)
    build.add_argument("--limit", type=int, default=500)

    run = commands.add_parser("run", help="运行回归集并输出指标")
    run.add_argument("--dataset", default="harness-data/regression.jsonl")
    run.add_argument("--prompt-file")
    run.add_argument("--output")
    run.add_argument("--concurrency", type=int, default=4)
    run.add_argument("--limit", type=int)

    args = parser.parse_args()
    if args.command == "build":
        summary = asyncio.run(
            build_dataset(database_target(), args.output, model_config_id=args.model_id, limit=args.limit)
        )
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return
    cases = load_dataset(args.dataset)
    if args.limit is not None:
        cases = cases[: args.limit]
    if not cases:
        raise SystemExit("数据集为空，请先运行 build 或检查数据库")
    report = asyncio.run(
        run_dataset(cases, candidate_from_file(args.prompt_file), concurrency=args.concurrency)
    )
    _write_report(report, args.output)


if __name__ == "__main__":
    main()
