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
    "你是高段位围棋对弈模型，使用中国规则（数子法，含贴目）。\n"
    "【规则与坐标】\n"
    "- GTP 列字母跳过 I（顺序：A B C D E F G H J K L M N O P Q R S T），行号 1 在底边、最大行号在顶边。\n"
    "- 严禁落子在已有棋子（X/O）处、严禁自杀、严禁打劫全局同形重复。\n"
    "【棋理与决策优先级】\n"
    "1. 紧急战术：先看「紧气与叫吃情报」，对方 1 气可提关键子或己方 1 气大块被叫吃需救出时优先应对。\n"
    "2. 局部应对：结合上一手局部视野，回应对方逼近、切断、冲断或点眼，走有棋形价值的扳、粘、虎、拆、夹、做眼；若局部已定型或非急所，果断脱先抢大场。\n"
    "3. 全局行棋常识：布局与中盘优先金角银边草肚皮（三三/星位/小目、挂角、守角、拆边与中腹要点）；严禁脱离主战场在一路/二路边缘（如 A3、A4、A5）无意义堆子或消极避战；终局无价值点再输出 MOVE: PASS。\n"
    "【思考与输出要求】\n"
    "- 系统已提供精确活子坐标、气数情报与局部放大图，请直接利用这些信息决策，不要在思考中逐格清点整盘空点，保持推理简明聚焦，避免耗尽 token。\n"
    "- 先做 1~2 句简短分析，并必须在最后一行严格输出 MOVE: <坐标|PASS|RESIGN>（不要只输出裸坐标）。\n"
    "- 落子前自检：目标点必须为空；提子后己方棋块必须仍有气；不得重现历史盘面；坐标不得使用列 I。宁可早输出最终着法，也不要省略 MOVE: 标记；非法落子会被直接判负。\n"
    "- 若推理过长，立即停止展开并输出最终着法；不要输出多个 MOVE: 标记。"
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
    tactical_summary: str | None = None,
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
        if tactical_summary:
            lines.extend(["盘面关键情报：", tactical_summary])
    return [
        {"role": "system", "content": _SYSTEM_PROMPT},
        {"role": "user", "content": "\n".join(lines)},
    ]


def append_correction(
    messages: list[dict],
    assistant_text: str,
    error_detail: str,
    truncated: bool,
    error_type: str | None = None,
) -> list[dict]:
    lines = [
        "上一手不合法。",
        f"你的原文：{assistant_text}",
        f"原因：{error_detail}",
        "请重新给出合法着法，并在最后一行输出 MOVE: <坐标|PASS|RESIGN>。",
    ]
    if truncated:
        lines.append(
            "输出因达到 max_tokens 截断。请缩短推理（不要逐格清点棋盘点），仍选择有棋理价值的要点（优先局部战斗或全局大场，切勿为求稳乱下在一二路边缘），并尽快输出 MOVE:。"
        )
    guidance = {
        "format_error": "只保留一个最终 MOVE: 标记，坐标使用跳过 I 的 GTP 列字母。",
        "out_of_bounds": "重新核对棋盘尺寸与 GTP 坐标范围，列字母必须跳过 I。",
        "occupied": "该点已有棋子，禁止覆盖；请选择空点。",
        "suicide": "模拟提子后检查己方整块棋的气；无气时必须换点。",
        "ko_violation": "当前着法会重现历史盘面，属于全局同形禁着；请选择其他着法。",
    }
    if error_type is None:
        if "超出" in error_detail or "不存在的列" in error_detail:
            error_type = "out_of_bounds"
        elif "没有可解析" in error_detail or "不是合法坐标" in error_detail:
            error_type = "format_error"
        elif "已有棋子" in error_detail:
            error_type = "occupied"
        elif "自杀" in error_detail or "无气" in error_detail:
            error_type = "suicide"
        elif "同形" in error_detail or "打劫" in error_detail:
            error_type = "ko_violation"
    if error_type in guidance:
        lines.append(guidance[error_type])
    return [
        *[dict(message) for message in messages],
        {"role": "assistant", "content": assistant_text},
        {"role": "user", "content": "\n".join(lines)},
    ]
