import { describe, expect, it } from "vitest";

import { visiblePrefix } from "./replay";

describe("visiblePrefix", () => {
  it("at cursor 2 keeps the first two non-reverted main-line moves and the last move at that point", () => {
    const moves = [
      { ply: 1, color: "B" as const, coord: "D4", is_reverted: false },
      { ply: 2, color: "W" as const, coord: "Q16", is_reverted: true },
      { ply: 2, color: "W" as const, coord: "E4", is_reverted: false },
      { ply: 3, color: "B" as const, coord: "F4", is_reverted: false },
    ];
    const { prefix, lastMove } = visiblePrefix(moves, 2);
    expect(prefix.map((move) => move.coord)).toEqual(["D4", "E4"]);
    expect(lastMove?.coord).toBe("E4");
    expect(lastMove?.ply).toBe(2);
  });
});