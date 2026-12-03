import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";

import { api, gameExportUrl } from "../api/client";
import { matchup } from "../lib/matchup";
import { resultText } from "../lib/result";
import type { BoardSize, GameState, ModelConfig, PromptMode } from "../types";

const PAGE_SIZE = 20;

const inputClass =
  "rounded-lg border border-[var(--border)] bg-[var(--bg)] px-3 py-2 text-sm text-[var(--text-h)] outline-none focus:border-[var(--accent-border)]";

const btn =
  "inline-flex items-center justify-center rounded-lg border px-3 py-2 text-sm font-medium disabled:opacity-50";

function promptLabel(mode: PromptMode): string {
  return mode === "history_only" ? "仅历史" : "棋盘与历史";
}

function terminationLabel(term: GameState["termination"]): string {
  if (term === "score") return "点目";
  if (term === "resign_human") return "人类认输";
  if (term === "resign_llm") return "模型认输";
  if (term === "forfeit_illegal") return "模型违规";
  return "—";
}

function statusLabel(status: GameState["status"]): string {
  if (status === "playing") return "进行中";
  if (status === "scoring") return "点目中";
  return "已结束";
}

function winnerText(game: GameState): string {
  return game.status === "finished" ? resultText(game) : "—";
}

export default function HistoryPage() {
  const [models, setModels] = useState<ModelConfig[]>([]);
  const [items, setItems] = useState<GameState[]>([]);
  const [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [modelId, setModelId] = useState("");
  const [boardSize, setBoardSize] = useState("");
  const [promptMode, setPromptMode] = useState("");
  const [termination, setTermination] = useState("");
  const [includeUndo, setIncludeUndo] = useState(true);

  useEffect(() => {
    api.models.list().then(setModels).catch(() => setModels([]));
  }, []);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const result = await api.games.list({
        model_id: modelId ? Number(modelId) : undefined,
        board_size: boardSize ? (Number(boardSize) as BoardSize) : undefined,
        prompt_mode: (promptMode || undefined) as PromptMode | undefined,
        termination: (termination || undefined) as GameState["termination"] | undefined,
        include_undo: includeUndo,
        limit: PAGE_SIZE,
        offset,
      });
      setItems(result.items);
      setTotal(result.total);
    } catch (err) {
      setError(err instanceof Error ? err.message : "加载失败");
    } finally {
      setLoading(false);
    }
  }, [boardSize, includeUndo, modelId, offset, promptMode, termination]);

  useEffect(() => {
    void load();
  }, [load]);

  const removeGame = async (game: GameState) => {
    const ok = window.confirm(`删除第 ${game.id} 局（${matchup(game)}）？棋谱和模型记录会一起去掉，不能恢复。`);
    if (!ok) return;
    setError(null);
    try {
      await api.games.remove(game.id);
      if (items.length === 1 && offset > 0) {
        setOffset((value) => Math.max(0, value - PAGE_SIZE));
      } else {
        await load();
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "删除失败");
    }
  };
  const page = Math.floor(offset / PAGE_SIZE) + 1;
  const pageCount = Math.max(1, Math.ceil(total / PAGE_SIZE));

  return (
    <main className="mx-auto flex min-h-screen w-full max-w-7xl flex-col gap-6 p-5 sm:p-8">
      <header className="flex flex-wrap items-end justify-between gap-4 border-b border-[var(--border)] pb-6">
        <div>
          <p className="eyebrow">Game Archive</p>
          <h1 className="mt-2 text-3xl font-semibold text-[var(--text-h)]">对局历史</h1>
          <p className="mt-1 text-sm opacity-75">共 {total} 局 · 每一手都有据可查</p>
        </div>
        <Link to="/" className={`${btn} border-[var(--border)] bg-[var(--panel)] text-[var(--text-h)] hover:border-[var(--accent-border)]`}>
          返回首页
        </Link>
      </header>

      <section className="grid gap-4 rounded-xl border border-[var(--border)] bg-[var(--panel)] p-5 sm:grid-cols-2 lg:grid-cols-3">
        <label className="flex flex-col gap-1 text-sm">
          <span>模型</span>
          <select
            className={inputClass}
            value={modelId}
            onChange={(event) => {
              setOffset(0);
              setModelId(event.target.value);
            }}
          >
            <option value="">全部</option>
            {models.map((model) => (
              <option key={model.id} value={model.id}>
                {model.name}
              </option>
            ))}
          </select>
        </label>
        <label className="flex flex-col gap-1 text-sm">
          <span>路数</span>
          <select
            className={inputClass}
            value={boardSize}
            onChange={(event) => {
              setOffset(0);
              setBoardSize(event.target.value);
            }}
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
            onChange={(event) => {
              setOffset(0);
              setPromptMode(event.target.value);
            }}
          >
            <option value="">全部</option>
            <option value="ascii_and_history">棋盘与历史</option>
            <option value="history_only">仅历史</option>
          </select>
        </label>
        <label className="flex flex-col gap-1 text-sm">
          <span>结束原因</span>
          <select
            className={inputClass}
            value={termination}
            onChange={(event) => {
              setOffset(0);
              setTermination(event.target.value);
            }}
          >
            <option value="">全部</option>
            <option value="score">点目</option>
            <option value="resign_human">人类认输</option>
            <option value="resign_llm">模型认输</option>
            <option value="forfeit_illegal">模型违规</option>
          </select>
        </label>
        <label className="flex items-center gap-2 text-sm sm:col-span-2 lg:col-span-1">
          <input
            type="checkbox"
            checked={includeUndo}
            onChange={(event) => {
              setOffset(0);
              setIncludeUndo(event.target.checked);
            }}
          />
          包含悔棋局
        </label>
      </section>

      {error ? (
        <p role="alert" className="rounded-lg border border-red-300/60 bg-red-500/10 px-4 py-3 text-sm text-red-800">
          {error}
        </p>
      ) : null}

      <div className="overflow-x-auto rounded-xl border border-[var(--border)] bg-[var(--panel)]">
        <table className="data-table min-w-full text-left text-sm">
          <thead className="border-b border-[var(--border)] bg-[var(--accent-bg)]/60 text-xs uppercase tracking-wider text-[var(--text)]">
            <tr>
              <th className="px-3 py-2 font-medium">编号</th>
              <th className="px-3 py-2 font-medium">双方</th>
              <th className="px-3 py-2 font-medium">路数</th>
              <th className="px-3 py-2 font-medium">提示</th>
              <th className="px-3 py-2 font-medium">状态</th>
              <th className="px-3 py-2 font-medium">结果</th>
              <th className="px-3 py-2 font-medium">结束</th>
              <th className="px-3 py-2 font-medium">悔棋</th>
              <th className="px-3 py-2 font-medium">操作</th>
            </tr>
          </thead>
          <tbody>
            {loading ? (
              <tr>
                <td colSpan={9} className="px-3 py-8 text-center text-gray-500">
                  加载中…
                </td>
              </tr>
            ) : items.length === 0 ? (
              <tr>
                <td colSpan={9} className="px-3 py-8 text-center text-gray-500">
                  暂无对局
                </td>
              </tr>
            ) : (
              items.map((game) => (
                <tr key={game.id} className="border-t border-[var(--border)]">
                  <td className="px-3 py-2">{game.id}</td>
                  <td className="px-3 py-2">{matchup(game)}</td>
                  <td className="px-3 py-2">{game.board_size}</td>
                  <td className="px-3 py-2">{promptLabel(game.prompt_mode)}</td>
                  <td className="px-3 py-2">{statusLabel(game.status)}</td>
                  <td className="px-3 py-2">{winnerText(game)}</td>
                  <td className="px-3 py-2">{terminationLabel(game.termination)}</td>
                  <td className="px-3 py-2">{game.has_undo ? "是" : "否"}</td>
                  <td className="px-3 py-2">
                    <div className="flex flex-wrap gap-2">
                      {game.status !== "finished" ? (
                        <Link
                          to={`/play/${game.id}`}
                          className={`${btn} border-[var(--accent-border)] bg-[var(--accent)] text-white`}
                        >
                          继续
                        </Link>
                      ) : null}
                      <Link
                        to={`/replay/${game.id}`}
                        className={`${btn} border-[var(--border)] text-[var(--text-h)]`}
                      >
                        复盘
                      </Link>
                      <a
                        href={gameExportUrl(game.id, "sgf")}
                        className={`${btn} border-[var(--border)]`}
                      >
                        SGF
                      </a>
                      <a
                        href={gameExportUrl(game.id, "jsonl")}
                        className={`${btn} border-[var(--border)]`}
                      >
                        JSONL
                      </a>
                      <button
                        type="button"
                        className={`${btn} border-red-300/60 text-red-700 hover:bg-red-500/10`}
                        onClick={() => void removeGame(game)}
                      >
                        删除
                      </button>
                    </div>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      <div className="flex items-center justify-between gap-3 text-sm">
        <button
          type="button"
          className={`${btn} border-[var(--border)] bg-[var(--panel)] disabled:cursor-not-allowed`}
          disabled={offset === 0 || loading}
          onClick={() => setOffset((value) => Math.max(0, value - PAGE_SIZE))}
        >
          上一页
        </button>
        <span>
          第 {page} / {pageCount} 页
        </span>
        <button
          type="button"
          className={`${btn} border-[var(--border)] bg-[var(--panel)] disabled:cursor-not-allowed`}
          disabled={offset + PAGE_SIZE >= total || loading}
          onClick={() => setOffset((value) => value + PAGE_SIZE)}
        >
          下一页
        </button>
      </div>
    </main>
  );
}