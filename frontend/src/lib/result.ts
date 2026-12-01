import type { GameState } from "../types";

type ResultFields = Pick<GameState, "winner" | "termination" | "black_score" | "white_score">;

function colorName(side: "B" | "W"): string {
  return side === "B" ? "黑" : "白";
}

function trimNumber(value: number): string {
  return Number(value.toFixed(2)).toString();
}

/** Chinese area scoring: the gap in 子 is half the gap in points. */
export function marginText(blackScore: number, whiteScore: number): string {
  const points = Math.abs(blackScore - whiteScore);
  return `${trimNumber(points / 2)} 子（${trimNumber(points)} 目）`;
}

export function resultText(game: ResultFields): string {
  const { winner, termination } = game;
  if (winner === "draw") return "和棋";
  if (winner !== "B" && winner !== "W") return "未分胜负";
  const name = colorName(winner);
  const loser = colorName(winner === "B" ? "W" : "B");
  if (termination === "score" && game.black_score != null && game.white_score != null) {
    return `${name}胜 ${marginText(game.black_score, game.white_score)}`;
  }
  if (termination === "resign_human" || termination === "resign_llm") {
    return `${name}中盘胜（${loser}认输）`;
  }
  if (termination === "forfeit_illegal") return `${name}胜（${loser}违规判负）`;
  return `${name}胜`;
}

export function leadText(blackLead: number): string {
  if (Math.abs(blackLead) < 0.05) return "双方均势";
  const side = blackLead > 0 ? "黑" : "白";
  return `${side}领先约 ${marginText(blackLead, 0)}`;
}
