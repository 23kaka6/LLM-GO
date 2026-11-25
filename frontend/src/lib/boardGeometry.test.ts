import { describe, expect, it } from "vitest";

import {
  groupCoords,
  nearestIntersection,
  pointToGtp,
  starPoints,
} from "./boardGeometry";

describe("boardGeometry", () => {
  it("keeps GTP rank 1 at the bottom and skips I", () => {
    expect(pointToGtp(18, 0, 19)).toBe("A1");
    expect(pointToGtp(15, 3, 19)).toBe("D4");
    expect(starPoints(19)).toContainEqual([15, 3]);
    expect(nearestIntersection(0, 0, 19, 0, 10)).toBe("A19");
  });

  it("lists standard star points for 9 and 13", () => {
    const nine = starPoints(9);
    expect(nine).toContainEqual([2, 2]);
    expect(nine).toContainEqual([4, 4]);
    expect(nine).toContainEqual([6, 6]);

    const thirteen = starPoints(13);
    expect(thirteen).toContainEqual([3, 3]);
    expect(thirteen).toContainEqual([6, 6]);
    expect(thirteen).toContainEqual([9, 9]);
  });

  it("returns only the connected same-color group", () => {
    const stones = [
      { coord: "D4", color: "B" as const },
      { coord: "E4", color: "B" as const },
      { coord: "F4", color: "B" as const },
      { coord: "G4", color: "B" as const },
      { coord: "Q16", color: "W" as const },
    ];
    const group = groupCoords(stones, "E4");
    expect(group).toHaveLength(4);
    expect(group.sort()).toEqual(["D4", "E4", "F4", "G4"]);
    expect(group).not.toContain("Q16");
  });
});