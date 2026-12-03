import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";

import { api } from "../api/client";
import GoBoard, { type TerritoryKind } from "../components/GoBoard";
import MoveLog, { RULE_ERROR_LABELS, RULE_ERROR_ORDER } from "../components/MoveLog";
import NewGameModal from "../components/NewGameModal";
import { groupCoords } from "../lib/boardGeometry";
import { matchup } from "../lib/matchup";
import { leadText, marginText, resultText } from "../lib/result";
import type {
  AttemptFailedData,
  AttemptStartData,
  BoardSize,
  GameAttempt,
  GameMove,
  GameState,
  ScorePreview,
  Situation,
} from "../types";

const btn =
  "inline-flex items-center justify-center rounded-lg border px-3 py-2 text-sm font-medium disabled:opacity-50";

function earliestTime(first?: string | null, second?: string | null): string | null {
  const picks = [first, second].filter((value): value is string => Boolean(value));
  let best: string | null = null;
  let bestMs = Number.POSITIVE_INFINITY;
  for (const value of picks) {
    const parsed = Date.parse(value);
    if (Number.isFinite(parsed) && parsed < bestMs) {
      best = value;
      bestMs = parsed;
    }
  }
  return best;
}

function sideText(player: GameState["black_player"], fallback: string): string {
  if (!player) return fallback;
  return player.kind === "human" ? "人类" : player.name || "模型";
}

function switchStatus(game: GameState): string {
  if (game.status === "scoring") return "点目中";
  if (game.status === "finished") return "已结束";
  if (game.thinking_since) return "思考中";
  if (game.to_move === "human") return "轮到你";
  return "轮到模型";
}

function GameSwitcher({ currentId }: { currentId: number }) {
  const navigate = useNavigate();
  const rootRef = useRef<HTMLDivElement>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const [open, setOpen] = useState(false);
  const [items, setItems] = useState<GameState[]>([]);
  const [loading, setLoading] = useState(false);
  const [panel, setPanel] = useState<{ top: number; left: number; width: number } | null>(null);

  const placePanel = () => {
    const button = buttonRef.current;
    if (!button) return;
    const rect = button.getBoundingClientRect();
    const width = Math.min(288, window.innerWidth - 16);
    const left = Math.min(Math.max(8, rect.right - width), window.innerWidth - width - 8);
    setPanel({ top: rect.bottom + 8, left, width });
  };

  useEffect(() => {
    if (!open) return;
    placePanel();
    let cancelled = false;
    setLoading(true);
    void api.games
      .list({ include_undo: true, limit: 20, offset: 0 })
      .then((result) => {
        if (cancelled) return;
        const ranked = result.items
          .filter((game) => game.status !== "finished")
          .sort((a, b) => b.id - a.id);
        setItems(ranked);
      })
      .catch(() => {
        if (!cancelled) setItems([]);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    const onPointer = (event: MouseEvent) => {
      if (!rootRef.current?.contains(event.target as Node)) setOpen(false);
    };
    const onLayout = () => placePanel();
    document.addEventListener("mousedown", onPointer);
    window.addEventListener("resize", onLayout);
    return () => {
      cancelled = true;
      document.removeEventListener("mousedown", onPointer);
      window.removeEventListener("resize", onLayout);
    };
  }, [open]);

  return (
    <div ref={rootRef} className="relative">
      <button
        ref={buttonRef}
        type="button"
        className={`${btn} border-[var(--border)]`}
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
      >
        切换对局
      </button>
      {open && panel ? (
        <div
          className="fixed z-30 overflow-hidden rounded-xl border border-[var(--border)] bg-[var(--panel)] shadow-[var(--shadow)]"
          style={{ top: panel.top, left: panel.left, width: panel.width }}
        >
          {loading ? <p className="px-3 py-3 text-sm opacity-70">加载对局…</p> : null}
          {!loading && items.length === 0 ? <p className="px-3 py-3 text-sm opacity-70">没有进行中的对局</p> : null}
          <ul className="max-h-72 overflow-y-auto">
            {items.map((item) => {
              const current = item.id === currentId;
              return (
                <li key={item.id}>
                  <button
                    type="button"
                    disabled={current}
                    onClick={() => {
                      setOpen(false);
                      navigate(`/play/${item.id}`);
                    }}
                    className={`flex w-full items-start justify-between gap-3 px-3 py-2 text-left text-sm disabled:cursor-default ${
                      current ? "bg-[var(--accent-bg)]" : "hover:bg-[var(--accent-bg)]"
                    }`}
                  >
                    <span className="min-w-0">
                      <span className="block truncate font-medium text-[var(--text-h)]">
                        第 {item.id} 局 · {matchup(item)}
                      </span>
                      <span className="block truncate text-xs opacity-70">
                        {item.board_size} 路 · {item.moves.length} 手
                        {current ? " · 当前" : ""}
                      </span>
                    </span>
                    <span className="shrink-0 text-xs text-[var(--text-h)]">{switchStatus(item)}</span>
                  </button>
                </li>
              );
            })}
          </ul>
        </div>
      ) : null}
    </div>
  );
}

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

const MODEL_BUSY = "模型正在思考这一手";

async function watchModelTurn(
  gameId: number,
  current: () => boolean,
  applyState: (game: GameState) => void,
  reportError: (message: string | null) => void,
  signal?: AbortSignal,
): Promise<boolean> {
  const deadline = Date.now() + 240_000;
  while (current() && !signal?.aborted && Date.now() < deadline) {
    await new Promise((resolve) => window.setTimeout(resolve, 1000));
    if (!current() || signal?.aborted) return true;
    try {
      const fresh = await api.games.get(gameId);
      if (!current()) return true;
      const pendingApi = [...fresh.pending_attempts].reverse().find((attempt) => attempt.error_type === "api_error");
      if (pendingApi) {
        reportError(pendingApi.error_detail || "模型请求失败");
        return true;
      }
      if (fresh.to_move !== "llm" || fresh.status !== "playing") {
        applyState(fresh);
        reportError(null);
        return true;
      }
    } catch (err) {
      if (signal?.aborted || isAbortError(err)) return true;
    }
  }
  return false;
}

function shouldAutoModelMove(game: GameState): boolean {
  return (
    game.status === "playing" &&
    game.to_move === "llm" &&
    !game.pending_attempts.some((attempt) => attempt.error_type === "api_error")
  );
}

function formatElapsed(seconds: number): string {
  const minutes = Math.floor(seconds / 60);
  const rest = seconds % 60;
  if (minutes <= 0) return `${rest} 秒`;
  return `${minutes} 分 ${rest.toString().padStart(2, "0")} 秒`;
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

function finalText(game: GameState): string {
  const scores =
    game.black_score != null && game.white_score != null
      ? `黑 ${game.black_score} / 白 ${game.white_score}（含贴目）`
      : "";
  return [resultText(game), scores].filter(Boolean).join(" · ");
}

const OWNED = 0.35;
const LOST = -0.6;

function situationMarks(view: Situation | null, stones: GameState["stones"]) {
  const territory: Record<string, TerritoryKind> = {};
  const dead: string[] = [];
  if (!view?.ownership) return { territory, dead };
  const colors = new Map(stones.map((stone) => [stone.coord.toUpperCase(), stone.color]));
  for (const [coord, black] of Object.entries(view.ownership)) {
    const stone = colors.get(coord.toUpperCase());
    if (stone === "B" && black < LOST) dead.push(coord.toUpperCase());
    else if (stone === "W" && -black < LOST) dead.push(coord.toUpperCase());
    else if (!stone && black > OWNED) territory[coord] = "territory_b";
    else if (!stone && black < -OWNED) territory[coord] = "territory_w";
  }
  return { territory, dead };
}

function scoreBreakdown(preview: ScorePreview) {
  const counts = { blackStones: 0, blackTerritory: 0, whiteStones: 0, whiteTerritory: 0, dame: 0 };
  for (const kind of Object.values(preview.points)) {
    if (kind === "live_b") counts.blackStones += 1;
    else if (kind === "territory_b") counts.blackTerritory += 1;
    else if (kind === "live_w") counts.whiteStones += 1;
    else if (kind === "territory_w") counts.whiteTerritory += 1;
    else if (kind === "dame") counts.dame += 1;
  }
  return counts;
}

function SituationPanel({
  view,
  loading,
  error,
}: {
  view: Situation | null;
  loading: boolean;
  error: string | null;
}) {
  return (
    <section className="flex shrink-0 flex-col gap-1 rounded-lg border border-sky-400/50 bg-sky-500/10 px-3 py-2 text-sm">
      <h2 className="!mb-0 text-base">
        当前局势
        {view ? (
          <span className="ml-2 text-xs font-normal opacity-70">
            第 {view.move_number} 手后 · 轮到{view.to_play === "B" ? "黑" : "白"}方{loading ? " · 更新中…" : ""}
          </span>
        ) : null}
      </h2>
      {error ? <p className="text-red-700">局势分析失败：{error}</p> : null}
      {!error && !view ? <p className="opacity-80">正在分析当前局势…</p> : null}
      {view ? (
        <>
          <p className="font-medium text-[var(--text-h)]">{leadText(view.black_lead)}</p>
          {view.black_win_rate != null ? (
            <p>
              黑胜率 <span className="font-medium text-[var(--text-h)]">{formatRate(view.black_win_rate)}</span>
            </p>
          ) : null}
          <p className="text-xs opacity-80">
            {view.source === "katago"
              ? `KataGo 原始网络形势估计（含后续变化，不等于当前数子）：黑 ${view.black_area} / 白 ${view.white_area}（含贴目）。圆点为预计归属，红叉为可能被吃的棋子。`
              : `${view.note ?? "只按当前盘面数子"}：黑 ${view.black_area} / 白 ${view.white_area}（含贴目）`}
          </p>
        </>
      ) : null}
    </section>
  );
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
  const [elapsedSec, setElapsedSec] = useState(0);
  const [liveFailures, setLiveFailures] = useState<AttemptFailedData[]>([]);
  const [dead, setDead] = useState<string[]>([]);
  const [territory, setTerritory] = useState<Record<string, TerritoryKind>>({});
  const [preview, setPreview] = useState<ScorePreview | null>(null);
  const [scoreHint, setScoreHint] = useState<string | null>(null);
  const [showNumbers, setShowNumbers] = useState(false);
  const [modalOpen, setModalOpen] = useState(false);
  const situationSeq = useRef(0);
  const [situationOpen, setSituationOpen] = useState(false);
  const [situation, setSituation] = useState<Situation | null>(null);
  const [situationLoading, setSituationLoading] = useState(false);
  const [situationError, setSituationError] = useState<string | null>(null);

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
    async (signal?: AbortSignal, allowFollow = true) => {
      const token = epoch.current;
      const current = () => token === epoch.current && !signal?.aborted;
      if (!current()) return;
      setBusy(true);
      setApiError(null);
      setThinking(null);
      let followed = false;
      const applyState = (fresh: GameState) => {
        setGame(fresh);
        if (fresh.status === "scoring") {
          setDead([]);
          setTerritory({});
          setScoreHint(null);
          void loadPreview(fresh.id, fresh.dead_stones ?? []);
        }
      };
      let nextModelTurn = false;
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
              applyState({ ...data.game_state, thinking_since: null });
              setThinking(null);
              setLiveFailures([]);
              nextModelTurn = data.game_state.status === "playing" && data.game_state.to_move === "llm";
            },
            game_over: (data) => {
              if (!current()) return;
              setGame(data.game_state);
              setLiveFailures([]);
              setThinking(null);
              nextModelTurn = false;
            },
            api_error: (data) => {
              if (!current()) return;
              if (data.message === MODEL_BUSY && allowFollow) {
                followed = true;
                setApiError(null);
                return;
              }
              setApiError(data.message || "模型请求失败");
              setThinking(null);
              nextModelTurn = false;
            },
          },
          signal,
        );
        if (followed && allowFollow && current()) {
          const settled = await watchModelTurn(numericId, current, applyState, setApiError, signal);
          if (!settled && current()) {
            await runAi(signal, false);
            return;
          }
        }
        if (nextModelTurn && current()) {
          await runAi(signal, allowFollow);
        }
      } catch (err) {
        if (!current() || isAbortError(err)) return;
        const message = err instanceof Error ? err.message : "模型请求失败";
        if (message === MODEL_BUSY && allowFollow && current()) {
          const settled = await watchModelTurn(numericId, current, applyState, setApiError, signal);
          if (!settled && current()) {
            await runAi(signal, false);
            return;
          }
          return;
        }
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
    setSituationOpen(false);
    setSituation(null);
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
          setScoreHint(null);
          await loadPreview(loaded.id, loaded.dead_stones ?? []);
        } else {
          setDead(loaded.dead_stones ?? []);
        }
        if (cancelled || ac.signal.aborted) return;
        if (shouldAutoModelMove(loaded)) await runAi(ac.signal);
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
        setScoreHint(null);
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
      setScoreHint(null);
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
    setScoreHint(null);
    void loadPreview(game.id, []);
  };

  const onApplyKataGoDead = async () => {
    if (!game || game.status !== "scoring" || busy) return;
    setBusy(true);
    setActionError(null);
    try {
      const view = await api.games.situation(game.id);
      const suggested = situationMarks(view, game.stones).dead;
      if (suggested.length === 0) {
        setScoreHint("KataGo 没有给出明确的死子建议；请人工确认死活。");
        return;
      }
      const next = [...new Set([...dead, ...suggested])];
      const added = next.length - dead.length;
      setScoreHint(
        `KataGo 建议 ${suggested.length} 颗死子，本次新增 ${added} 颗；已加入待确认标记，请人工核对后再结算。`,
      );
      await loadPreview(game.id, next);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "KataGo 死活分析失败");
    } finally {
      setBusy(false);
    }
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
      setScoreHint(null);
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

  const modelThinking = Boolean(
    game &&
      game.status === "playing" &&
      game.to_move === "llm" &&
      !apiError &&
      (busy || thinking || game.thinking_since),
  );
  const humanTurn = game?.status === "playing" && game.to_move === "human" && !busy;
  const thinkingSince = earliestTime(thinking?.started_at, game?.thinking_since);

  useEffect(() => {
    if (!modelThinking) {
      setElapsedSec(0);
      return;
    }
    const parsed = thinkingSince ? Date.parse(thinkingSince) : Number.NaN;
    const origin = Number.isFinite(parsed) ? parsed : Date.now();
    const tick = () => setElapsedSec(Math.max(0, Math.floor((Date.now() - origin) / 1000)));
    tick();
    const timer = window.setInterval(tick, 1000);
    return () => window.clearInterval(timer);
  }, [modelThinking, thinkingSince]);
  const situationGameId = game?.id;
  const situationPlies = game?.moves.length ?? 0;
  const showSituation = situationOpen && game?.status === "playing";
  useEffect(() => {
    if (!showSituation || !situationGameId) return;
    const seq = ++situationSeq.current;
    setSituationLoading(true);
    setSituationError(null);
    api.games
      .situation(situationGameId)
      .then((view) => {
        if (seq === situationSeq.current) setSituation(view);
      })
      .catch((err) => {
        if (seq === situationSeq.current) setSituationError(err instanceof Error ? err.message : "请求失败");
      })
      .finally(() => {
        if (seq === situationSeq.current) setSituationLoading(false);
      });
  }, [showSituation, situationGameId, situationPlies]);
  const marks = situationMarks(showSituation ? situation : null, game?.stones ?? []);

  const captures = captureCounts(game?.moves ?? []);
  const pending = mergePending(game?.pending_attempts ?? [], liveFailures);
  const canUndo =
    game?.status === "playing" &&
    !busy &&
    ((game.moves.length ?? 0) > 0 || pending.length > 0 || Boolean(apiError));
  const counts = preview ? scoreBreakdown(preview) : null;
  const enteredByPasses = game?.moves.slice(-2).every((move) => move.coord.toUpperCase() === "PASS") ?? false;

  return (
    <div className="flex h-full min-h-0 w-full flex-col gap-3 overflow-hidden p-4 text-left md:p-5">
      <header className="flex shrink-0 flex-wrap items-start justify-between gap-3 border-b border-[var(--border)] pb-3">
        <div>
          <h2 className="!mb-1 text-xl">对弈</h2>
          {game ? (
            <p className="text-sm">
              黑 {sideText(game.black_player, game.human_color === "B" ? "人类" : game.model_name)} · 白{" "}
              {sideText(game.white_player, game.human_color === "W" ? "人类" : game.model_name)} · {game.board_size} 路 · 贴目 {game.komi} · {promptLabel(game.prompt_mode)}
            </p>
          ) : (
            <p className="text-sm opacity-70">加载对局</p>
          )}
        </div>
        <div className="flex flex-wrap gap-2">
          {game ? <GameSwitcher currentId={game.id} /> : null}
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
          className="flex shrink-0 flex-wrap items-center justify-between gap-3 rounded-lg border border-red-300/60 bg-red-500/10 px-3 py-2 text-sm text-red-800"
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
        <p className="rounded-lg border border-red-300/50 bg-red-500/10 px-3 py-2 text-sm text-red-800">
          {actionError}
        </p>
      ) : null}
      {error && !game ? (
        <p className="rounded-lg border border-red-300/50 bg-red-500/10 px-3 py-2 text-sm text-red-800">
          {error}
        </p>
      ) : null}
      {loading && !game ? <p className="text-sm opacity-70">加载对局…</p> : null}

      {game ? (
        <div className="grid min-h-0 flex-1 grid-rows-[minmax(0,1fr)_minmax(11rem,34%)] items-stretch gap-4 overflow-hidden lg:grid-cols-[minmax(0,1fr)_22rem] lg:grid-rows-1">
          <section className="flex min-h-0 flex-col gap-2 overflow-hidden">
            <div className="flex min-h-0 flex-1 items-center justify-center [container-type:size]">
            <GoBoard
              size={boardSizeOf(game.board_size)}
              stones={game.stones}
              lastMove={lastCoord(game.moves)}
              mode={game.status === "scoring" ? "score" : "play"}
              deadCoords={showSituation ? marks.dead : dead}
              territory={showSituation ? marks.territory : territory}
              nextColor={game.moves.length % 2 === 0 ? "B" : "W"}
              showCoords
              moveNumbers={showNumbers ? moveNumberMap(game.moves) : {}}
              onPlace={(coord) => void playCoord(coord)}
              onToggleDead={onToggleDead}
              fit
              className="max-h-full max-w-full"
            />
            </div>
            <div className="flex h-11 shrink-0 items-center">
              {modelThinking ? (
                <div className="flex h-full min-w-0 flex-1 items-center gap-3 rounded-lg border border-[var(--accent-border)] bg-[var(--accent-bg)] px-3 text-sm text-[var(--text-h)]">
                  <span className="inline-block size-2 shrink-0 animate-pulse rounded-full bg-[var(--accent)]" />
                  <span className="truncate">
                    模型正在思考
                    {thinking ? `第 ${thinking.ply} 手（第 ${thinking.attempt_index + 1} 次尝试）` : ""}
                    ，已用 {formatElapsed(elapsedSec)}
                  </span>
                </div>
              ) : (
                <p className="truncate text-sm text-[var(--text-h)]">
                  {game.status === "playing" && game.to_move === "human"
                    ? `轮到${game.moves.length % 2 === 0 ? "黑" : "白"}方`
                    : null}
                  {game.status === "playing" && game.to_move === "llm" && apiError ? "模型请求未完成" : null}
                  {game.status === "scoring" ? "点目：点击棋子切换整块死活" : null}
                  {game.status === "finished" ? `对局结束 · ${finalText(game)}` : null}
                </p>
              )}
            </div>
            {game.status === "scoring" && preview && counts ? (
              <div className="flex shrink-0 flex-col gap-1 rounded-lg border border-amber-400/50 bg-amber-500/10 px-3 py-2 text-sm">
                <p className="font-medium text-[var(--text-h)]">
                  中国规则算目预览：黑 {preview.black} 目 · 白 {preview.white} 目（含贴目 {game.komi}） ·{" "}
                  {preview.winner === "draw"
                    ? "和棋"
                    : `${sideLabel(preview.winner)} ${marginText(preview.black, preview.white)}`}
                </p>
                <p className="text-xs opacity-80">
                  黑：{counts.blackStones} 子 + {counts.blackTerritory} 空 = {preview.black}；白：
                  {counts.whiteStones} 子 + {counts.whiteTerritory} 空 + {game.komi} 贴目 = {preview.white}。
                  双方共有空点 {counts.dame} 个，不计入任何一方。
                </p>
                {!enteredByPasses ? (
                  <p className="text-xs text-amber-900">
                    本局未经双方连续停一手，由手动算目进入；请先确认死子，未标记的棋子都会按活子计分。
                  </p>
                ) : null}
                {scoreHint ? <p className="text-xs text-amber-900">{scoreHint}</p> : null}
                <p className="text-xs opacity-80">
                  点击棋盘上的棋子可标记或取消整块死子（当前已标死子 {dead.length} 颗），确认无误后点击「确认结算」结束对局。
                </p>
              </div>
            ) : null}
            <div className="flex shrink-0 flex-wrap gap-2">
              {game.status === "playing" ? (
                <>
                  <button
                    type="button"
                    className={`${btn} ${situationOpen ? "border-sky-400/70 bg-sky-500/10" : "border-[var(--border)]"}`}
                    onClick={() => setSituationOpen((open) => !open)}
                  >
                    {situationOpen ? "隐藏局势" : "查看局势"}
                  </button>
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
                    手动结束并算目
                  </button>
                  <button
                    type="button"
                    className={`${btn} border-red-300/70 text-red-700`}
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
                    className={`${btn} border-sky-400/70 text-sky-800`}
                    disabled={busy}
                    onClick={() => void onApplyKataGoDead()}
                  >
                    应用 KataGo 死子建议
                  </button>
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

          <aside className="flex h-full min-h-0 flex-col gap-4 overflow-hidden rounded-xl border border-[var(--border)] bg-[var(--panel)] p-4">
            <section className="flex shrink-0 flex-col gap-3">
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
            {showSituation ? (
              <SituationPanel view={situation} loading={situationLoading} error={situationError} />
            ) : null}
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
