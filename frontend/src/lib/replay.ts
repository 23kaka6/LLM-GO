import { gtpToPoint, pointToGtp } from "./boardGeometry";

export type ReplayMove = {
  id?: number;
  ply: number;
  actor?: "human" | "llm";
  color: "B" | "W";
  coord: string;
  captured?: string[];
  is_reverted?: boolean;
};

function isReverted(move: ReplayMove): boolean {
  return Boolean(move.is_reverted);
}

function moveOrder(a: ReplayMove, b: ReplayMove): number {
  const plyDelta = a.ply - b.ply;
  if (plyDelta !== 0) return plyDelta;
  return (a.id ?? 0) - (b.id ?? 0);
}

export function activeMoves(moves: ReplayMove[]): ReplayMove[] {
  return [...moves].filter((move) => !isReverted(move)).sort(moveOrder);
}

export function visiblePrefix(
  moves: ReplayMove[],
  cursor: number,
): { prefix: ReplayMove[]; lastMove: ReplayMove | null } {
  const clamped = Math.max(0, Math.min(cursor, activeMoves(moves).length));
  const prefix = activeMoves(moves).slice(0, clamped);
  const lastMove = prefix.length > 0 ? prefix[prefix.length - 1]! : null;
  return { prefix, lastMove };
}

export function replayStones(
  moves: ReplayMove[],
  size: number,
): Array<{ coord: string; color: "B" | "W" }> {
  const grid: Array<Array<"B" | "W" | null>> = Array.from({ length: size }, () =>
    Array(size).fill(null),
  );
  for (const move of moves) {
    if (isReverted(move)) continue;
    const token = move.coord.trim().toUpperCase();
    if (token === "RESIGN" || token === "PASS") continue;
    const point = gtpToPoint(token, size);
    if (!point) continue;
    const [row, col] = point;
    grid[row]![col]! = move.color;
    for (const captured of move.captured ?? []) {
      const capPoint = gtpToPoint(captured.trim().toUpperCase(), size);
      if (!capPoint) continue;
      const [r, c] = capPoint;
      grid[r]![c] = null;
    }
  }
  const stones: Array<{ coord: string; color: "B" | "W" }> = [];
  for (let row = 0; row < size; row += 1) {
    for (let col = 0; col < size; col += 1) {
      const color = grid[row]![col];
      if (color) stones.push({ coord: pointToGtp(row, col, size), color });
    }
  }
  return stones;
}

export function lastBoardCoord(moves: ReplayMove[]): string | null {
  for (let index = moves.length - 1; index >= 0; index -= 1) {
    const token = moves[index]!.coord.trim().toUpperCase();
    if (token && token !== "PASS" && token !== "RESIGN") return moves[index]!.coord;
  }
  return null;
}