import { useCallback, useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { api } from "../api/client";
import { RULE_ERROR_LABELS, RULE_ERROR_ORDER } from "../components/MoveLog";
import {
  sortDashboardRows,
  type DashboardSortKey,
} from "../lib/dashboardSort";
import type { DashboardRow, PromptMode } from "../types";

const inputClass =
  "rounded-lg border border-[var(--border)] bg-[var(--bg)] px-3 py-2 text-sm text-[var(--text-h)] outline-none focus:border-[var(--accent-border)]";

const btn =
  "inline-flex items-center justify-center rounded-lg border px-3 py-2 text-sm font-medium";

const STACK_COLORS: Record<(typeof RULE_ERROR_ORDER)[number], string> = {
  format_error: "#9c3b2e",
  out_of_bounds: "#c4893a",
  occupied: "#6b4f3a",
  suicide: "#3f6b58",
  ko_violation: "#8a6232",
};

function modelLabel(row: DashboardRow): string {
  return row.model_name ?? row.model_id_snapshot ?? `配置 #${row.model_config_id}`;
}

function pct(value: number | null): string {
  if (value === null) return "—";
  return `${(value * 100).toFixed(1)}%`;
}

function ms(value: number | null): string {
  if (value === null) return "—";
  return `${Math.round(value)} ms`;
}

type ChartRow = {
  label: string;
  firstLegalPct: number | null;
  avgLatencyMs: number | null;
} & Record<(typeof RULE_ERROR_ORDER)[number], number>;

function sortIndicator(active: boolean, direction: "asc" | "desc"): string {
  if (!active) return "↕";
  return direction === "asc" ? "↑" : "↓";
}

export default function DashboardPage() {
  const [rows, setRows] = useState<DashboardRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [boardSize, setBoardSize] = useState("");
  const [promptMode, setPromptMode] = useState("");
  const [includeUndo, setIncludeUndo] = useState(false);
  const [finishedOnly, setFinishedOnly] = useState(true);

  const [sortKey, setSortKey] = useState<DashboardSortKey>("win_rate");
  const [sortDir, setSortDir] = useState<"asc" | "desc">("desc");

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    setRows([]);
    try {
      const data = await api.dashboard.list({
        board_size: boardSize ? (Number(boardSize) as 9 | 13 | 19) : undefined,
        prompt_mode: (promptMode || undefined) as PromptMode | undefined,
        include_undo: includeUndo,
        finished_only: finishedOnly,
      });
      setRows(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "加载失败");
      setRows([]);
    } finally {
      setLoading(false);
    }
  }, [boardSize, finishedOnly, includeUndo, promptMode]);

  useEffect(() => {
    void load();
  }, [load]);

  const sortedRows = useMemo(
    () => sortDashboardRows(rows, sortKey, sortDir),
    [rows, sortKey, sortDir],
  );

  const chartData: ChartRow[] = useMemo(
    () =>
      sortedRows.map((row) => {
        const base: ChartRow = {
          label: modelLabel(row),
          firstLegalPct:
            row.first_legal_rate !== null ? row.first_legal_rate * 100 : null,
          avgLatencyMs: row.avg_latency_ms,
        } as ChartRow;
        for (const key of RULE_ERROR_ORDER) {
          base[key] = row.violations_by_type[key] ?? 0;
        }
        return base;
      }),
    [sortedRows],
  );

  const toggleSort = (key: DashboardSortKey) => {
    if (sortKey === key) {
      setSortDir((dir) => (dir === "desc" ? "asc" : "desc"));
      return;
    }
    setSortKey(key);
    setSortDir("desc");
  };

  const hasGames = rows.length > 0;

  return (
    <main className="mx-auto flex min-h-screen w-full max-w-7xl flex-col gap-6 p-5 sm:p-8">
      <header className="flex flex-wrap items-end justify-between gap-4 border-b border-[var(--border)] pb-6">
        <div>
          <p className="eyebrow">Model Performance</p>
          <h1 className="mt-2 text-3xl font-semibold text-[var(--text-h)]">多模型看板</h1>
          <p className="mt-1 text-sm opacity-75">按模型汇总胜率、首次合法率、犯错分布与耗时</p>
        </div>
        <Link to="/" className={`${btn} border-[var(--border)] bg-[var(--panel)] text-[var(--text-h)] hover:border-[var(--accent-border)]`}>
          返回首页
        </Link>
      </header>

      <section className="grid gap-4 rounded-xl border border-[var(--border)] bg-[var(--panel)] p-5 sm:grid-cols-2 lg:grid-cols-4">
        <label className="flex flex-col gap-1 text-sm">
          <span>路数</span>
          <select
            className={inputClass}
            value={boardSize}
            onChange={(event) => setBoardSize(event.target.value)}
          >
            <option value="">全部</option>
            <option value="9">9</option>
            <option value="13">13</option>
            <option value="19">19</option>
          </select>
        </label>
        <label className="flex flex-col gap-1 text-sm">
          <span>提示模式</span>
          <select
            className={inputClass}
            value={promptMode}
            onChange={(event) => setPromptMode(event.target.value)}
          >
            <option value="">全部</option>
            <option value="ascii_and_history">棋盘与历史</option>
            <option value="history_only">仅历史</option>
          </select>
        </label>
        <label className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={includeUndo}
            onChange={(event) => setIncludeUndo(event.target.checked)}
          />
          包含悔棋局
        </label>
        <label className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={finishedOnly}
            onChange={(event) => setFinishedOnly(event.target.checked)}
          />
          仅完赛对局
        </label>
      </section>

      {error ? (
        <p role="alert" className="rounded-lg border border-red-300/60 bg-red-500/10 px-4 py-3 text-sm text-red-800">
          {error}
        </p>
      ) : null}

      {loading ? (
        <p className="text-sm text-[var(--text)]">加载中…</p>
      ) : null}

      {!loading && !error && !hasGames ? (
        <div className="empty-state text-sm">
          当前筛选条件下没有对局数据。请调整路数、提示模式，或取消「仅完赛对局」后再查看。
        </div>
      ) : null}

      {!loading && hasGames ? (
        <>
          <h2 className="section-title">汇总表</h2>
          <div className="overflow-x-auto rounded-xl border border-[var(--border)] bg-[var(--panel)]">
            <table className="data-table min-w-full text-left text-sm">
              <thead className="border-b border-[var(--border)] bg-[var(--accent-bg)]/60 text-xs uppercase tracking-wider">
                <tr>
                  <th className="px-3 py-2 font-medium">模型</th>
                  <th className="px-3 py-2 font-medium">对局数</th>
                  <th className="px-3 py-2 font-medium">胜 / 负 / 和</th>
                  <th className="px-3 py-2 font-medium">违规判负</th>
                  <th className="px-3 py-2 font-medium">
                    <button
                      type="button"
                      className="inline-flex items-center gap-1"
                      onClick={() => toggleSort("win_rate")}
                    >
                      胜率 {sortIndicator(sortKey === "win_rate", sortDir)}
                    </button>
                  </th>
                  <th className="px-3 py-2 font-medium">
                    <button
                      type="button"
                      className="inline-flex items-center gap-1"
                      onClick={() => toggleSort("first_legal_rate")}
                    >
                      首次合法率 {sortIndicator(sortKey === "first_legal_rate", sortDir)}
                    </button>
                  </th>
                  <th className="px-3 py-2 font-medium">
                    <button
                      type="button"
                      className="inline-flex items-center gap-1"
                      onClick={() => toggleSort("violation_count")}
                    >
                      犯错数 {sortIndicator(sortKey === "violation_count", sortDir)}
                    </button>
                  </th>
                  <th className="px-3 py-2 font-medium">
                    <button
                      type="button"
                      className="inline-flex items-center gap-1"
                      onClick={() => toggleSort("avg_latency_ms")}
                    >
                      平均耗时 {sortIndicator(sortKey === "avg_latency_ms", sortDir)}
                    </button>
                  </th>
                </tr>
              </thead>
              <tbody>
                {sortedRows.map((row) => (
                  <tr
                    key={`${row.model_config_id}-${row.model_id_snapshot ?? ""}`}
                    className="border-b border-[var(--border)] last:border-b-0"
                  >
                    <td className="px-3 py-2">{modelLabel(row)}</td>
                    <td className="px-3 py-2">{row.game_count}</td>
                    <td className="px-3 py-2">
                      {row.wins} / {row.losses} / {row.draws}
                    </td>
                    <td className="px-3 py-2">{row.forfeit_illegal}</td>
                    <td className="px-3 py-2">{pct(row.win_rate)}</td>
                    <td className="px-3 py-2">{pct(row.first_legal_rate)}</td>
                    <td className="px-3 py-2">{row.violation_count}</td>
                    <td className="px-3 py-2">{ms(row.avg_latency_ms)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <section className="grid gap-6 lg:grid-cols-1">
            <div className="rounded-xl border border-[var(--border)] bg-[var(--panel)] p-5">
              <h2 className="mb-4 text-base font-medium text-[var(--text-h)]">首次合法率</h2>
              <ResponsiveContainer width="100%" height={280}>
                <BarChart data={chartData} margin={{ top: 8, right: 8, left: 0, bottom: 8 }}>
                  <CartesianGrid strokeDasharray="3 3" opacity={0.3} />
                  <XAxis dataKey="label" tick={{ fontSize: 12 }} interval={0} angle={-20} textAnchor="end" height={60} />
                  <YAxis unit="%" domain={[0, 100]} tick={{ fontSize: 12 }} />
                  <Tooltip
                    formatter={(value) =>
                      value == null ? "无数据" : `${Number(value).toFixed(1)}%`
                    }
                  />
                  <Bar
                    isAnimationActive={false}
                    dataKey="firstLegalPct"
                    name="首次合法率"
                    fill="#a44332"
                    radius={[4, 4, 0, 0]}
                  />
                </BarChart>
              </ResponsiveContainer>
            </div>

            <div className="rounded-xl border border-[var(--border)] bg-[var(--panel)] p-5">
              <h2 className="mb-4 text-base font-medium text-[var(--text-h)]">五类错误分布</h2>
              <ResponsiveContainer width="100%" height={300}>
                <BarChart data={chartData} margin={{ top: 8, right: 8, left: 0, bottom: 8 }}>
                  <CartesianGrid strokeDasharray="3 3" opacity={0.3} />
                  <XAxis dataKey="label" tick={{ fontSize: 12 }} interval={0} angle={-20} textAnchor="end" height={60} />
                  <YAxis allowDecimals={false} tick={{ fontSize: 12 }} />
                  <Tooltip />
                  <Legend />
                  {RULE_ERROR_ORDER.map((key) => (
                    <Bar
                      key={key}
                      isAnimationActive={false}
                      dataKey={key}
                      name={RULE_ERROR_LABELS[key]}
                      stackId="violations"
                      fill={STACK_COLORS[key]}
                    />
                  ))}
                </BarChart>
              </ResponsiveContainer>
            </div>

            <div className="rounded-xl border border-[var(--border)] bg-[var(--panel)] p-5">
              <h2 className="mb-4 text-base font-medium text-[var(--text-h)]">平均单次尝试耗时</h2>
              <ResponsiveContainer width="100%" height={280}>
                <BarChart data={chartData} margin={{ top: 8, right: 8, left: 0, bottom: 8 }}>
                  <CartesianGrid strokeDasharray="3 3" opacity={0.3} />
                  <XAxis dataKey="label" tick={{ fontSize: 12 }} interval={0} angle={-20} textAnchor="end" height={60} />
                  <YAxis unit=" ms" tick={{ fontSize: 12 }} />
                  <Tooltip
                    formatter={(value) =>
                      value == null ? "无数据" : ms(Number(value))
                    }
                  />
                  <Bar
                    isAnimationActive={false}
                    dataKey="avgLatencyMs"
                    name="平均耗时"
                    fill="#4f6959"
                    radius={[4, 4, 0, 0]}
                  />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </section>
        </>
      ) : null}
    </main>
  );
}