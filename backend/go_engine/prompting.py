import re
from dataclasses import dataclass

from go_engine.coordinates import classify_token, point_to_gtp

_THINK_RE = re.compile(r"<think>.*?</think>", re.IGNORECASE | re.DOTALL)
_THINK_INNER_RE = re.compile(r"<think>(.*?)</think>", re.IGNORECASE | re.DOTALL)
_MARKER_RE = re.compile(
    r"(?:\*{1,2}|`)?[ \t]*\bMOVE[ \t]*:[ \t]*",
    re.IGNORECASE,
)
_TOKEN_RE = re.compile(r"(\S+)")
_WRAPPER_RE = re.compile(r"^(?:`|\*{1,2})[ \t]*")

_SYSTEM_PROMPT = (
    "你是围棋对弈模型，使用中国规则。"
    "GTP 列字母跳过 I（顺序为 A B C D E F G H J K L M N O P Q R S T）。"
    "禁止自杀。禁止打劫（不得使全局棋形重复）。"
    "可以先做简短局面分析，但只能在最后一行给出 MOVE: <坐标|PASS|RESIGN>。"
    "不要只输出裸坐标。"
)


@dataclass(frozen=True)
class ParsedReply:
    coord: str | None
    error_type: str | None
    error_detail: str | None


def _token_after_marker(text: str, end: int) -> str:
    rest = _WRAPPER_RE.sub("", text[end:], count=1)
    match = _TOKEN_RE.match(rest)
    if not match:
        return ""
    return match.group(1).strip("*`")


def reasoning_to_store(content: str | None, api_reasoning: str | None) -> str | None:
    """Keep API reasoning. If it is empty, keep text from think tags instead."""
    if isinstance(api_reasoning, str) and api_reasoning.strip():
        return api_reasoning
    if not isinstance(content, str) or not content:
        return None
    parts = [chunk.strip() for chunk in _THINK_INNER_RE.findall(content)]
    text = "\n".join(part for part in parts if part)
    return text or None


def parse_reply(text: str, size: int) -> ParsedReply:
    cleaned = _THINK_RE.sub("", text)
    matches = list(_MARKER_RE.finditer(cleaned))
    if not matches:
        return ParsedReply(
            None,
            "format_error",
            "回复中没有可解析的 MOVE:。请在最后一行输出 MOVE: <坐标|PASS|RESIGN>。",
        )

    token = _token_after_marker(cleaned, matches[-1].end())
    category, point = classify_token(token, size)
    if category == "point" and point is not None:
        return ParsedReply(point_to_gtp(point[0], point[1], size), None, None)
    if category == "pass":
        return ParsedReply("PASS", None, None)
    if category == "resign":
        return ParsedReply("RESIGN", None, None)
    if category == "out_of_bounds":
        shown = token.upper()
        return ParsedReply(
            None,
            "out_of_bounds",
            f"坐标 {shown} 超出 {size} 路棋盘，或使用了不存在的列（列字母跳过 I）。",
        )
    return ParsedReply(
        None,
        "format_error",
        f"MOVE: 后面的 {token} 不是合法坐标、PASS 或 RESIGN。",
    )


def _history_text(history: list[tuple[str, str]]) -> str:
    if not history:
        return "（尚无着法）"
    return ", ".join(
        f"{index}. {color} {coord}" for index, (color, coord) in enumerate(history, start=1)
    )


def _side_name(to_play: str) -> str:
    if to_play == "B":
        return "黑"
    if to_play == "W":
        return "白"
    return to_play


def initial_messages(
    *,
    size: int,
    komi: float,
    to_play: str,
    mode: str,
    ascii_board: str,
    history: list[tuple[str, str]],
) -> list[dict]:
    if mode not in {"ascii_and_history", "history_only"}:
        raise ValueError(mode)

    lines = [
        f"棋盘尺寸：{size} 路",
        f"贴目：{komi}",
        f"轮到：{_side_name(to_play)}（{to_play}）",
        f"着法历史：{_history_text(history)}",
    ]
    if mode == "ascii_and_history":
        lines.extend(["当前盘面：", ascii_board])
    return [
        {"role": "system", "content": _SYSTEM_PROMPT},
        {"role": "user", "content": "\n".join(lines)},
    ]


def append_correction(
    messages: list[dict],
    assistant_text: str,
    error_detail: str,
    truncated: bool,
) -> list[dict]:
    lines = [
        "上一手不合法。",
        f"你的原文：{assistant_text}",
        f"原因：{error_detail}",
        "请重新给出合法着法，并在最后一行输出 MOVE: <坐标|PASS|RESIGN>。",
    ]
    if truncated:
        lines.append("输出因达到 max_tokens 截断。请缩短推理并尽快输出 MOVE:。")
    return [
        *[dict(message) for message in messages],
        {"role": "assistant", "content": assistant_text},
        {"role": "user", "content": "\n".join(lines)},
    ]
