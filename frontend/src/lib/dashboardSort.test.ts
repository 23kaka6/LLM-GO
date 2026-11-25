import { describe, expect, it } from "vitest";

import { sortDashboardRows, type DashboardSortKey } from "./dashboardSort";

type Row = {
  model_name: string;
  win_rate: number | null;
  first_legal_rate: number | null;
  violation_count: number;
  avg_latency_ms: number | null;
};

function row(
  name: string,
  first_legal_rate: number | null,
  overrides: Partial<Row> = {},
): Row {
  return {
    model_name: name,
    win_rate: 0.5,
    first_legal_rate,
    violation_count: 0,
    avg_latency_ms: 100,
    ...overrides,
  };
}

describe("sortDashboardRows", () => {
  it("places null first_legal_rate last when sorting descending", () => {
    const rows = [
      row("null-a", null),
      row("high", 0.9),
      row("null-b", null),
      row("low", 0.2),
    ];
    const sorted = sortDashboardRows(rows, "first_legal_rate", "desc");
    expect(sorted.map((item) => item.model_name)).toEqual([
      "high",
      "low",
      "null-a",
      "null-b",
    ]);
  });

  it("sorts by win_rate descending", () => {
    const rows = [
      row("a", 0.5, { win_rate: 0.1 }),
      row("b", 0.5, { win_rate: 0.8 }),
    ];
    const sorted = sortDashboardRows(rows, "win_rate" as DashboardSortKey, "desc");
    expect(sorted.map((item) => item.model_name)).toEqual(["b", "a"]);
  });
});