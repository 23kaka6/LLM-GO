import type { GameState } from "../types";

function sideName(player: GameState["black_player"], fallback: string): string {
  if (!player) return fallback;
  return player.kind === "human" ? "人类" : player.name || "模型";
}

export function matchup(game: GameState): string {
  const black = sideName(game.black_player, game.human_color === "B" ? "人类" : game.model_name);
  const white = sideName(game.white_player, game.human_color === "W" ? "人类" : game.model_name);
  return `黑 ${black} · 白 ${white}`;
}
