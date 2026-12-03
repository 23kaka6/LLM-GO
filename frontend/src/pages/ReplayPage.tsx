import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";

import { api } from "../api/client";
import GoBoard from "../components/GoBoard";
import { RULE_ERROR_LABELS } from "../components/MoveLog";
import { matchup } from "../lib/matchup";
import { lastBoardCoord, replayStones, visiblePrefix } from "../lib/replay";
import { resultText } from "../lib/result";
import type { BoardSize, GameAttempt, GameMove, GameState } from "../types";

const btn =
  "inline-flex items-center justify-center rounded-lg border px-3 py-2 text-sm font-medium disabled:opacity-50";

function boardSizeOf(size: number): BoardSize {
  if (size === 9 || size === 13 || size === 19) return size;
  return 19;
}

function coordText(coord: string): string {
  const token = coord.toUpperCase();
  if (token === "PASS") return "停一手";
  if (token === "RESIGN") return "认输";
  return coord;
}

function moveNumberMap(moves: GameMove[]): Record<string, number> {
  const placed = new Map<string, number>();
  for (const move of moves) {
    const coord = move.coord.toUpperCase();
    if (coord === "PASS" || coord === "RESIGN") continue;
    placed.set(coord, move.ply);
    for (const captured of move.captured ?? []) placed.delete(captured.toUpperCase());
  }
  return Object.fromEntries(placed);
}

function PromptBlock({ messages }: { messages: GameAttempt["prompt_messages"] }) {
  if (!messages || messages.length === 0) {
    return <p className="text-xs text-gray-500">（无提示词）</p>;
  }
  return (
    <div className="space-y-2">
      {messages.map((message, index) => (
        <article
          key={`${message.role}-${index}`}
          className="rounded-lg border border-[var(--border)] bg-[var(--bg)] p-2"
        >
          <p className="text-xs font-medium text-gray-500">{message.role}</p>
          <pre className="mt-1 whitespace-pre-wrap break-words font-mono text-xs">
            {message.content}
          </pre>
        </article>
      ))}
    </div>
  );
}

function terminationLabel(term: GameState["termination"]): string {
  if (term === "score") return "点目";
  if (term === "resign_human") return "人类认输";
  if (term === "resign_llm") return "模型认输";
  if (term === "forfeit_illegal") return "模型违规判负";
  return "未终局";
}

function AttemptPanel({ attempts }: { attempts: GameAttempt[] }) {
  const sorted = [...attempts].sort(
    (a, b) => a.attempt_index - b.attempt_index || (a.id ?? 0) - (b.id ?? 0),
  );
  if (sorted.length === 0) {
    return <p className="text-sm text-gray-500">该手没有模型尝试记录。</p>;
  }
  return (
    <div className="space-y-3">
      {sorted.map((attempt) => (
        <details
          key={attempt.id}
          open={attempt.is_valid === true}
          className="rounded-lg border border-[var(--border)] bg-[var(--accent-bg)]/30 p-3"
        >
          <summary className="cursor-pointer text-sm font-medium">
            第 {attempt.attempt_index + 1} 次
            {attempt.is_valid
              ? " · 有效"
              : attempt.error_type
                ? ` · ${RULE_ERROR_LABELS[attempt.error_type as keyof typeof RULE_ERROR_LABELS] ?? attempt.error_type}`
                : ""}
            {attempt.latency_ms != null ? ` · ${attempt.latency_ms} ms` : ""}
          </summary>
          <div className="mt-3 space-y-3 text-xs">
            <div>
              <p className="font-medium">提示词</p>
              <div className="mt-1">
                <PromptBlock messages={attempt.prompt_messages} />
              </div>
            </div>
            <div>
              <p className="font-medium">思考</p>
              <pre className="mt-1 whitespace-pre-wrap break-words font-mono">
                {attempt.reasoning_content || "（无）"}
              </pre>
            </div>
            <div>
              <p className="font-medium">原文</p>
              <pre className="mt-1 whitespace-pre-wrap break-words font-mono">
                {attempt.raw_content || "（无）"}
              </pre>
            </div>
            {attempt.error_detail ? (
              <div>
                <p className="font-medium">纠错</p>
                <pre className="mt-1 whitespace-pre-wrap break-words font-mono">
                  {attempt.error_detail}
                </pre>
              </div>
            ) : null}
          </div>
        </details>
      ))}
    </div>
  );
}

export default function ReplayPage() {
  const params = useParams();
  const gameId = Number(params.id);
  const [game, setGame] = useState<GameState | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [cursor, setCursor] = useState(0);
  const [selectedPly, setSelectedPly] = useState<number | null>(null);
  const [showNumbers, setShowNumbers] = useState(false);

  const line = useMemo(() => game?.moves ?? [], [game?.moves]);
  const pendingAttempts = useMemo(() => game?.pending_attempts ?? [], [game?.pending_attempts]);
  const pendingPly = pendingAttempts[0]?.ply ?? null;
  const maxCursor = line.length;

  const { prefix } = useMemo(
    () => visiblePrefix(game?.moves ?? [], cursor),
    [cursor, game?.moves],
  );

  const stones = useMemo(() => {
    if (!game) return [];
    return replayStones(prefix, game.board_size);
  }, [game, prefix]);

  const lastMove = useMemo(() => lastBoardCoord(prefix as GameMove[]), [prefix]);
  const numbers = useMemo(() => moveNumberMap(prefix as GameMove[]), [prefix]);

  const selectedMove = useMemo(() => {
    if (selectedPly == null) return null;
    return line.find((move) => move.ply === selectedPly) ?? null;
  }, [line, selectedPly]);

  const load = useCallback(async () => {
    if (!Number.isFinite(gameId) || gameId <= 0) {
      setError("无效对局编号");
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const state = await api.games.get(gameId);
      setGame(state);
      setCursor(state.moves.length);
      setSelectedPly(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "加载失败");
    } finally {
      setLoading(false);
    }
  }, [gameId]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      if (target?.closest("summary, input, select, textarea, [contenteditable='true']")) return;
      if (event.key === "ArrowLeft") {
        event.preventDefault();
        setCursor((value) => Math.max(0, value - 1));
      }
      if (event.key === "ArrowRight") {
        event.preventDefault();
        setCursor((value) => Math.min(maxCursor, value + 1));
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [maxCursor]);

  useEffect(() => {
    if (selectedPly == null) return;
    const move = line.find((item) => item.ply === selectedPly);
    if (!move) {
      if (pendingPly != null && selectedPly === pendingPly) {
        setCursor(line.length);
        return;
      }
      setSelectedPly(null);
      return;
    }
    const index = line.indexOf(move);
    if (index >= 0) setCursor(index + 1);
  }, [line, pendingPly, selectedPly]);

  if (loading) {
    return (
      <main className="flex min-h-screen items-center justify-center p-6 text-sm text-gray-500">
        加载中…
      </main>
    );
  }

  if (error || !game) {
    return (
      <main className="mx-auto flex min-h-screen max-w-lg flex-col items-center justify-center gap-4 p-6 text-center">
        <p role="alert" className="text-red-700">{error ?? "未找到对局"}</p>
        <Link to="/history" className={`${btn} border-[var(--border)] bg-[var(--panel)]`}>
          返回历史
        </Link>
      </main>
    );
  }

  return (
    <main className="mx-auto flex min-h-screen w-full max-w-7xl flex-col gap-6 p-5 sm:p-8">
      <header className="flex flex-wrap items-end justify-between gap-4 border-b border-[var(--border)] pb-6">
        <div>
          <p className="eyebrow">Game Review</p>
          <h1 className="mt-2 text-3xl font-semibold text-[var(--text-h)]">
            复盘 · 对局 #{game.id}
          </h1>
          <p className="text-sm text-[var(--text)]">
            {matchup(game)} · {game.board_size} 路 · 第 {cursor} / {maxCursor} 手
          </p>
          <p className="text-sm text-[var(--text-h)]">
            结果 {resultText(game)} · 终局 {terminationLabel(game.termination)}
            {game.black_score != null && game.white_score != null
              ? ` · 黑 ${game.black_score} / 白 ${game.white_score}`
              : ""}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Link to="/history" className={`${btn} border-[var(--border)] bg-[var(--panel)]`}>
            历史列表
          </Link>
          <Link to={`/play/${game.id}`} className={`${btn} border-[var(--border)] bg-[var(--panel)]`}>
            对弈页
          </Link>
        </div>
      </header>

      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_360px]">
        <section className="flex flex-col items-center gap-4">
          <GoBoard
            size={boardSizeOf(game.board_size)}
            stones={stones}
            lastMove={lastMove}
            moveNumbers={showNumbers ? numbers : {}}
            showCoords
            mode="play"
          />
          <div className="flex flex-wrap items-center justify-center gap-2">
            <button
              type="button"
              className={`${btn} border-[var(--border)] bg-[var(--panel)]`}
              disabled={cursor === 0}
              onClick={() => setCursor(0)}
            >
              首手
            </button>
            <button
              type="button"
              className={`${btn} border-[var(--border)] bg-[var(--panel)]`}
              disabled={cursor === 0}
              onClick={() => setCursor((value) => Math.max(0, value - 1))}
            >
              上一手
            </button>
            <button
              type="button"
              className={`${btn} border-[var(--border)] bg-[var(--panel)]`}
              disabled={cursor >= maxCursor}
              onClick={() => setCursor((value) => Math.min(maxCursor, value + 1))}
            >
              下一手
            </button>
            <button
              type="button"
              className={`${btn} border-[var(--border)] bg-[var(--panel)]`}
              disabled={cursor >= maxCursor}
              onClick={() => setCursor(maxCursor)}
            >
              末手
            </button>
            <button
              type="button"
              className={`${btn} border-[var(--accent-border)] bg-[var(--accent-bg)]`}
              aria-pressed={showNumbers}
              onClick={() => setShowNumbers((value) => !value)}
            >
              {showNumbers ? "隐藏手数" : "显示手数"}
            </button>
          </div>
          <p className="text-xs text-gray-500">可用键盘 ← → 步进</p>
        </section>

        <aside className="flex flex-col gap-4">
          <section className="rounded-xl border border-[var(--border)] bg-[var(--panel)] p-4">
            <h2 className="text-sm font-semibold text-[var(--text-h)]">着法列表</h2>
            <ol className="mt-2 max-h-64 space-y-1 overflow-y-auto text-sm">
              {line.map((move) => {
                const active = selectedPly === move.ply;
                return (
                  <li key={move.id}>
                    <button
                      type="button"
                      className={`w-full rounded-lg px-2 py-1 text-left ${
                        active
                          ? "bg-[var(--accent)] text-white"
                          : "hover:bg-[var(--accent-bg)]"
                      }`}
                      onClick={() => setSelectedPly(move.ply)}
                    >
                      {move.ply}. {move.color === "B" ? "黑" : "白"}{" "}
                      {move.actor === "llm" ? "模型" : "人类"} · {coordText(move.coord)}
                    </button>
                  </li>
                );
              })}
              {pendingPly != null ? (
                <li key={`pending-${pendingPly}`}>
                  <button
                    type="button"
                    className={`w-full rounded-lg px-2 py-1 text-left ${
                      selectedPly === pendingPly
                        ? "bg-[var(--accent)] text-white"
                        : "hover:bg-[var(--accent-bg)]"
                    }`}
                    onClick={() => setSelectedPly(pendingPly)}
                  >
                    {pendingPly}. 未落子 · 模型 {pendingAttempts.length} 次尝试
                    {game.termination === "forfeit_illegal" ? " · 违规判负" : ""}
                  </button>
                </li>
              ) : null}
            </ol>
          </section>

          {selectedMove?.actor === "llm" ? (
            <section className="rounded-xl border border-[var(--border)] bg-[var(--panel)] p-4">
              <h2 className="text-sm font-semibold text-[var(--text-h)]">
                模型第 {selectedMove.ply} 手
              </h2>
              <AttemptPanel attempts={selectedMove.attempts ?? []} />
            </section>
          ) : pendingPly != null &&
            (selectedPly === pendingPly || (selectedPly == null && cursor >= maxCursor)) ? (
            <section className="rounded-xl border border-[var(--border)] bg-[var(--panel)] p-4">
              <h2 className="text-sm font-semibold text-[var(--text-h)]">
                第 {pendingPly} 手尚未落子
                {game.termination === "forfeit_illegal" ? " · 模型违规判负" : ""}
              </h2>
              <div className="mt-3">
                <AttemptPanel attempts={pendingAttempts} />
              </div>
            </section>
          ) : selectedMove ? (
            <section className="rounded-xl border border-[var(--border)] p-3 text-sm text-[var(--text)]">
              该手为人类落子，无模型尝试记录。
            </section>
          ) : (
            <section className="rounded-xl border border-dashed border-[var(--border)] p-3 text-sm text-gray-500">
              点击列表中的模型手，查看全部尝试、提示词与思考。
            </section>
          )}
        </aside>
      </div>
    </main>
  );
}