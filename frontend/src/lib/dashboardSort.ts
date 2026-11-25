export type DashboardSortKey =
  | "win_rate"
  | "first_legal_rate"
  | "violation_count"
  | "avg_latency_ms";

export type DashboardSortableRow = {
  win_rate: number | null;
  first_legal_rate: number | null;
  violation_count: number;
  avg_latency_ms: number | null;
};

function compareMetric(
  a: number | null,
  b: number | null,
  direction: "asc" | "desc",
): number {
  if (a === null && b === null) return 0;
  if (a === null) return direction === "desc" ? 1 : -1;
  if (b === null) return direction === "desc" ? -1 : 1;
  if (a === b) return 0;
  return direction === "desc" ? b - a : a - b;
}

export function sortDashboardRows<T extends DashboardSortableRow>(
  rows: T[],
  key: DashboardSortKey,
  direction: "asc" | "desc",
): T[] {
  return [...rows].sort((left, right) => {
    const a = left[key];
    const b = right[key];
    if (key === "violation_count") {
      const av = a as number;
      const bv = b as number;
      if (av === bv) return 0;
      return direction === "desc" ? bv - av : av - bv;
    }
    return compareMetric(a as number | null, b as number | null, direction);
  });
}