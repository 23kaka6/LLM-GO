import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";

import { api } from "../api/client";
import GoBoard, { type TerritoryKind } from "../components/GoBoard";
import MoveLog, { RULE_ERROR_LABELS, RULE_ERROR_ORDER } from "../components/MoveLog";
import NewGameModal from "../components/NewGameModal";
import { groupCoords } from "../lib/boardGeometry";
import type {
  AttemptFailedData,
  AttemptStartData,
  BoardSize,
  GameAttempt,
  GameMove,
  GameState,
  ScorePreview,
} from "../types";

const btn =
  "inline-flex items-center justify-center rounded-lg border px-3 py-2 text-sm font-medium disabled:opacity-50";

const TERRITORY_KINDS = new Set<TerritoryKind>([
  "territory_b",
  "territory_w",
  "dame",
  "live_b",
  "live_w",
  "dead",
]);

function isAbortError(err: unknown): boolean {
  return err instanceof Error && err.name === "AbortError";
}

function boardSizeOf(size: number): BoardSize {
  if (size === 9 || size === 13 || size === 19) return size;
  return 19;
}

function shouldAutoFirstMove(game: GameState): boolean {
  return (
    game.human_color === "W" &&
    game.moves.length === 0 &&
    game.status === "playing" &&
    game.to_move === "llm" &&
    !game.pending_attempts.some((attempt) => attempt.error_type === "api_error")
  );
}

function formatRate(rate: number | null): string {
  if (rate == null) return "—";
  return `${(rate * 100).toFixed(1)}%`;
}

function sideLabel(side: "B" | "W" | "draw" | null | undefined): string {
  if (side === "B") return "黑胜";
  if (side === "W") return "白胜";
  if (side === "draw") return "和棋";
  return "未分胜负";
}

function resultText(game: GameState): string {
  const reason =
    game.termination === "score"
      ? "点目"
      : game.termination === "resign_human"
        ? "人类认输"
        : game.termination === "resign_llm"
          ? "模型认输"
          : game.termination === "forfeit_illegal"
            ? "模型违规判负"
            : "";
  const scores =
    game.black_score != null && game.white_score != null
      ? `（黑 ${game.black_score} / 白 ${game.white_score}）`
      : "";
  return [sideLabel(game.winner), reason, scores].filter(Boolean).join(" · ");
}

function captureCounts(moves: GameMove[]): { black: number; white: number } {
  let black = 0;
  let white = 0;
  for (const move of moves) {
    const count = move.captured?.length ?? 0;
    if (move.color === "B") black += count;
    else white += count;
  }
  return { black, white };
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

function lastCoord(moves: GameMove[]): string | null {
  for (let index = moves.length - 1; index >= 0; index -= 1) {
    const coord = moves[index]?.coord ?? "";
    const token = coord.toUpperCase();
    if (token && token !== "PASS" && token !== "RESIGN") return coord;
  }
  return null;
}

function territoryOf(points: Record<string, string>): Record<string, TerritoryKind> {
  const next: Record<string, TerritoryKind> = {};
  for (const [coord, kind] of Object.entries(points)) {
    if (TERRITORY_KINDS.has(kind as TerritoryKind)) next[coord] = kind as TerritoryKind;
  }
  return next;
}

function mergePending(stored: GameAttempt[], live: AttemptFailedData[]): GameAttempt[] {
  const map = new Map<string, GameAttempt>();
  for (const attempt of stored) {
    map.set(`${attempt.ply}:${attempt.attempt_index}`, attempt);
  }
  for (const attempt of live) {
    map.set(`${attempt.ply}:${attempt.attempt_index}`, { ...attempt, is_valid: false });
  }
  return [...map.values()].sort((a, b) => a.ply - b.ply || a.attempt_index - b.attempt_index);
}

function promptLabel(mode: GameState["prompt_mode"]): string {
  return mode === "history_only" ? "仅历史" : "棋盘与历史";
}

export default function ArenaPage() {
  const params = useParams();
  const navigate = useNavigate();
  const numericId = Number(params.id);
  const previewSeq = useRef(0);
  const epoch = useRef(0);

  const [game, setGame] = useState<GameState | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [apiError, setApiError] = useState<string | null>(null);
  const [thinking, setThinking] = useState<AttemptStartData | null>(null);
  const [liveFailures, setLiveFailures] = useState<AttemptFailedData[]>([]);
  const [dead, setDead] = useState<string[]>([]);
  const [territory, setTerritory] = useState<Record<string, TerritoryKind>>({});
  const [preview, setPreview] = useState<ScorePreview | null>(null);
  const [showNumbers, setShowNumbers] = useState(false);
  const [modalOpen, setModalOpen] = useState(false);

  const loadPreview = useCallback(async (gameId: number, deadList: string[]) => {
    const seq = ++previewSeq.current;
    try {
      const result = await api.games.scorePreview(gameId, deadList);
      if (seq !== previewSeq.current) return;
      setPreview(result);
      setDead(result.dead);
      setTerritory(territoryOf(result.points));
    } catch (err) {
      if (seq !== previewSeq.current) return;
      setActionError(err instanceof Error ? err.message : "点目预览失败");
    }
  }, []);

  const runAi = useCallback(
    async (signal?: AbortSignal) => {
      const token = epoch.current;
      const current = () => token === epoch.current && !signal?.aborted;
      if (!current()) return;
      setBusy(true);
      setApiError(null);
      setThinking(null);
      try {
        await api.games.aiMove(
          numericId,
          {
            attempt_start: (data) => {
              if (current()) setThinking(data);
            },
            attempt_failed: (data) => {
              if (!current()) return;
              setLiveFailures((existing) => {
                const key = `${data.ply}:${data.attempt_index}`;
                return [
                  ...existing.filter((item) => `${item.ply}:${item.attempt_index}` !== key),
                  data,
                ];
              });
            },
            move_committed: (data) => {
              if (!current()) return;
              setGame(data.game_state);
              setLiveFailures([]);
              if (data.game_state.status === "scoring") {
                setDead([]);
                setTerritory({});
                void loadPreview(data.game_state.id, []);
              }
            },
            game_over: (data) => {
              if (!current()) return;
              setGame(data.game_state);
              setLiveFailures([]);
              setThinking(null);
            },
            api_error: (data) => {
              if (!current()) return;
              setApiError(data.message || "模型请求失败");
              setThinking(null);
            },
          },
          signal,
        );
      } catch (err) {
        if (!current() || isAbortError(err)) return;
        const message = err instanceof Error ? err.message : "模型请求失败";
        try {
          const fresh = await api.games.get(numericId);
          if (!current()) return;
          setGame(fresh);
          if (fresh.to_move === "human" || fresh.status !== "playing") {
            setApiError(null);
            return;
          }
        } catch {
          /* 保留横幅 */
        }
        if (current()) setApiError(message);
      } finally {
        if (current()) {
          setBusy(false);
          setThinking(null);
        }
      }
    },
    [loadPreview, numericId],
  );

  useEffect(() => {
    const ac = new AbortController();
    const token = epoch.current + 1;
    epoch.current = token;
    previewSeq.current += 1;
    let cancelled = false;
    setBusy(false);
    setGame(null);
    setLiveFailures([]);
    setPreview(null);
    setDead([]);
    setTerritory({});
    setApiError(null);
    setActionError(null);
    setError(null);
    setThinking(null);
    setLoading(true);

    if (!Number.isInteger(numericId) || numericId <= 0) {
      setError("对局不存在");
      setLoading(false);
      return () => {
        cancelled = true;
        ac.abort();
      };
    }

    void (async () => {
      try {
        const loaded = await api.games.get(numericId);
        if (cancelled) return;
        setGame(loaded);
        setLoading(false);
        const pendingApi = [...loaded.pending_attempts].reverse().find((attempt) => attempt.error_type === "api_error");
        if (pendingApi) setApiError(pendingApi.error_detail || "模型请求失败");
        if (loaded.status === "scoring") {
          await loadPreview(loaded.id, loaded.dead_stones ?? []);
        } else {
          setDead(loaded.dead_stones ?? []);
        }
        if (cancelled || ac.signal.aborted) return;
        if (shouldAutoFirstMove(loaded)) await runAi(ac.signal);
      } catch (err) {
        if (cancelled || isAbortError(err)) return;
        setError(err instanceof Error ? err.message : "加载对局失败");
        setLoading(false);
      }
    })();

    return () => {
      cancelled = true;
      ac.abort();
    };
  }, [loadPreview, numericId, runAi]);

  const playCoord = async (coord: string) => {
    if (!game || busy || game.status !== "playing" || game.to_move !== "human") return;
    const token = epoch.current;
    setBusy(true);
    setActionError(null);
    try {
      const next = await api.games.humanMove(game.id, coord);
      if (token !== epoch.current) return;
      setGame(next);
      setLiveFailures([]);
      if (next.status === "scoring") {
        setDead([]);
        setTerritory({});
        await loadPreview(next.id, []);
        return;
      }
      if (next.status === "playing" && next.to_move === "llm") await runAi();
    } catch (err) {
      if (token === epoch.current) setActionError(err instanceof Error ? err.message : "落子失败");
    } finally {
      if (token === epoch.current) setBusy(false);
    }
  };

  const onUndo = async () => {
    if (!game || busy || game.status !== "playing") return;
    setBusy(true);
    setActionError(null);
    try {
      const next = await api.games.undo(game.id);
      setGame(next);
      setLiveFailures([]);
      setApiError(null);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "悔棋失败");
    } finally {
      setBusy(false);
    }
  };

  const onResign = async () => {
    if (!game || busy || game.status !== "playing") return;
    setBusy(true);
    setActionError(null);
    try {
      setGame(await api.games.resign(game.id));
      setLiveFailures([]);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "认输失败");
    } finally {
      setBusy(false);
    }
  };

  const onEnterScoring = async () => {
    if (!game || busy || game.status !== "playing") return;
    setBusy(true);
    setActionError(null);
    setApiError(null);
    try {
      const next = await api.games.enterScoring(game.id);
      setGame(next);
      setLiveFailures([]);
      setDead([]);
      await loadPreview(next.id, []);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "无法进入算目");
    } finally {
      setBusy(false);
    }
  };

  const onResetDead = () => {
    if (!game || game.status !== "scoring" || busy) return;
    setDead([]);
    void loadPreview(game.id, []);
  };

  const onConfirm = async () => {
    if (!game || busy || game.status !== "scoring") return;
    setBusy(true);
    setActionError(null);
    try {
      const next = await api.games.scoreConfirm(game.id, dead);
      setGame(next);
      setDead(next.dead_stones ?? dead);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "结算失败");
    } finally {
      setBusy(false);
    }
  };

  const onResume = async () => {
    if (!game || busy || game.status !== "scoring") return;
    setBusy(true);
    setActionError(null);
    try {
      const next = await api.games.resume(game.id);
      setGame(next);
      setDead([]);
      setTerritory({});
      setPreview(null);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "无法继续对弈");
    } finally {
      setBusy(false);
    }
  };

  const onToggleDead = (coord: string) => {
    if (!game || game.status !== "scoring" || busy) return;
    const size = boardSizeOf(game.board_size);
    const group = groupCoords(game.stones, coord, size);
    if (group.length === 0) return;
    const marked = new Set(dead);
    const next = group.every((item) => marked.has(item))
      ? dead.filter((item) => !group.includes(item))
      : [...new Set([...dead, ...group])];
    setDead(next);
    void loadPreview(game.id, next);
  };

  const humanTurn = game?.status === "playing" && game.to_move === "human" && !busy;
  const captures = captureCounts(game?.moves ?? []);
  const pending = mergePending(game?.pending_attempts ?? [], liveFailures);
  const canUndo =
    game?.status === "playing" &&
    !busy &&
    ((game.moves.length ?? 0) > 0 || pending.length > 0 || Boolean(apiError));

  return (
    <div className="flex w-full flex-col gap-4 p-4 text-left md:p-6">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="!mb-1 text-xl">对弈</h2>
          {game ? (
            <p className="text-sm">
              {game.model_name} · {game.board_size} 路 · 贴目 {game.komi} ·{" "}
              {game.human_color === "B" ? "你执黑" : "你执白"} · {promptLabel(game.prompt_mode)}
            </p>
          ) : (
            <p className="text-sm opacity-70">加载对局</p>
          )}
        </div>
        <div className="flex flex-wrap gap-2">
          <button type="button" className={`${btn} border-[var(--border)]`} onClick={() => setModalOpen(true)}>
            新开局
          </button>
          <Link to="/models" className={`${btn} border-[var(--border)]`}>
            模型配置
          </Link>
          <Link to="/" className={`${btn} border-[var(--border)]`}>
            首页
          </Link>
        </div>
      </header>

      {apiError ? (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-red-300/60 bg-red-500/10 px-3 py-2 text-sm text-red-800 dark:text-red-200"
        >
          <p>模型请求失败：{apiError}</p>
          <button
            type="button"
            className={`${btn} border-red-300/70`}
            disabled={busy}
            onClick={() => void runAi()}
          >
            重试模型请求
          </button>
        </div>
      ) : null}

      {actionError ? (
        <p className="rounded-lg border border-red-300/50 bg-red-500/10 px-3 py-2 text-sm text-red-800 dark:text-red-200">
          {actionError}
        </p>
      ) : null}
      {error && !game ? (
        <p className="rounded-lg border border-red-300/50 bg-red-500/10 px-3 py-2 text-sm text-red-800 dark:text-red-200">
          {error}
        </p>
      ) : null}
      {loading && !game ? <p className="text-sm opacity-70">加载对局…</p> : null}

      {game ? (
        <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_22rem]">
          <section className="flex flex-col gap-3">
            <GoBoard
              size={boardSizeOf(game.board_size)}
              stones={game.stones}
              lastMove={lastCoord(game.moves)}
              mode={game.status === "scoring" ? "score" : "play"}
              deadCoords={dead}
              territory={territory}
              nextColor={game.moves.length % 2 === 0 ? "B" : "W"}
              showCoords
              moveNumbers={showNumbers ? moveNumberMap(game.moves) : {}}
              onPlace={(coord) => void playCoord(coord)}
              onToggleDead={onToggleDead}
              className="w-full"
            />
            <p className="text-sm text-[var(--text-h)]">
              {game.status === "playing" && game.to_move === "human" ? "轮到你落子" : null}
              {game.status === "playing" && game.to_move === "llm" && !apiError ? "轮到模型" : null}
              {game.status === "playing" && game.to_move === "llm" && apiError ? "模型请求未完成" : null}
              {game.status === "scoring" ? "点目：点击棋子切换整块死活" : null}
              {game.status === "finished" ? `对局结束 · ${resultText(game)}` : null}
            </p>
            {thinking || (busy && game.to_move === "llm") ? (
              <p className="text-sm">
                {thinking
                  ? `模型正在思考第 ${thinking.ply} 手（第 ${thinking.attempt_index + 1} 次尝试）`
                  : "模型正在思考…"}
              </p>
            ) : null}
            {game.status === "scoring" && preview ? (
              <div className="flex flex-col gap-1 rounded-lg border border-amber-400/50 bg-amber-500/10 px-3 py-2 text-sm">
                <p className="font-medium text-[var(--text-h)]">
                  中国规则算目预览：黑 {preview.black} 目 · 白 {preview.white} 目（含贴目 {game.komi}） ·{" "}
                  {preview.winner === "draw"
                    ? "和棋"
                    : `${sideLabel(preview.winner)}（差 ${Math.abs(preview.black - preview.white)} 目）`}
                </p>
                <p className="text-xs opacity-80">
                  点击棋盘上的棋子可标记或取消整块死子（当前已标死子 {dead.length} 颗），确认无误后点击「确认结算」结束对局。
                </p>
              </div>
            ) : null}
            <div className="flex flex-wrap gap-2">
              {game.status === "playing" ? (
                <>
                  <button type="button" className={`${btn} border-[var(--border)]`} disabled={!humanTurn} onClick={() => void playCoord("PASS")}>
                    停一手
                  </button>
                  <button type="button" className={`${btn} border-[var(--border)]`} disabled={!canUndo} onClick={() => void onUndo()}>
                    悔棋
                  </button>
                  <button
                    type="button"
                    className={`${btn} border-[var(--accent-border)] text-[var(--accent)]`}
                    disabled={busy}
                    onClick={() => void onEnterScoring()}
                  >
                    结束对局算目
                  </button>
                  <button
                    type="button"
                    className={`${btn} border-red-300/70 text-red-700 dark:text-red-300`}
                    disabled={busy}
                    onClick={() => void onResign()}
                  >
                    认输
                  </button>
                </>
              ) : null}
              {game.status === "scoring" ? (
                <>
                  <button
                    type="button"
                    className={`${btn} border-[var(--accent-border)] bg-[var(--accent)] text-white`}
                    disabled={busy}
                    onClick={() => void onConfirm()}
                  >
                    确认结算
                  </button>
                  <button
                    type="button"
                    className={`${btn} border-[var(--border)]`}
                    disabled={busy || dead.length === 0}
                    onClick={onResetDead}
                  >
                    重置死子
                  </button>
                  <button type="button" className={`${btn} border-[var(--border)]`} disabled={busy} onClick={() => void onResume()}>
                    继续对弈
                  </button>
                </>
              ) : null}
              {game.status === "finished" ? (
                <>
                  <Link to={`/replay/${game.id}`} className={`${btn} border-[var(--border)]`}>
                    复盘本局
                  </Link>
                  <Link to="/dashboard" className={`${btn} border-[var(--border)]`}>
                    多模型看板
                  </Link>
                </>
              ) : null}
            </div>
          </section>

          <aside className="flex flex-col gap-4 rounded-xl border border-[var(--border)] p-4">
            <section className="flex flex-col gap-3">
              <h2 className="!mb-0 text-base">本局统计</h2>
              <p className="text-sm">
                首次合法率 <span className="font-medium text-[var(--text-h)]">{formatRate(game.stats.first_legal_rate)}</span>
              </p>
              <p className="text-sm">
                总犯错 <span className="font-medium text-[var(--text-h)]">{game.stats.violation_count}</span>
              </p>
              <ul className="flex flex-wrap gap-2">
                {RULE_ERROR_ORDER.map((key) => (
                  <li key={key} className="rounded-full border border-[var(--border)] px-2 py-1 text-xs">
                    {RULE_ERROR_LABELS[key]} {game.stats.violations_by_type[key] ?? 0}
                  </li>
                ))}
              </ul>
              <p className="text-sm">
                黑方提子 {captures.black} · 白方提子 {captures.white}
              </p>
              <label className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  checked={showNumbers}
                  onChange={(event) => setShowNumbers(event.target.checked)}
                />
                显示手数
              </label>
            </section>
            <MoveLog moves={game.moves} pendingAttempts={pending} />
          </aside>
        </div>
      ) : null}

      <NewGameModal
        open={modalOpen}
        onClose={() => setModalOpen(false)}
        onCreated={(created) => {
          setModalOpen(false);
          navigate(`/play/${created.id}`);
        }}
      />
    </div>
  );
}
