import { useEffect, useState } from "react";
import { Link } from "react-router-dom";

import { api } from "../api/client";
import type { ApiEndpoint, BoardSize, GameState, PromptMode } from "../types";

const DEFAULT_KOMI: Record<BoardSize, number> = { 9: 5.5, 13: 7.5, 19: 7.5 };

const inputClass =
  "rounded-lg border border-[var(--border)] bg-[var(--bg)] px-3 py-2 text-sm text-[var(--text-h)] outline-none focus:border-[var(--accent-border)]";

type NewGameModalProps = {
  open: boolean;
  onClose: () => void;
  onCreated: (game: GameState) => void;
};

function endpointLabel(endpoint: ApiEndpoint): string {
  return endpoint.name || endpoint.provider || `接口 #${endpoint.id}`;
}

export default function NewGameModal({ open, onClose, onCreated }: NewGameModalProps) {
  const [endpoints, setEndpoints] = useState<ApiEndpoint[]>([]);
  const [blackChoice, setBlackChoice] = useState<string>("human");
  const [whiteChoice, setWhiteChoice] = useState<string>("human");
  const [boardSize, setBoardSize] = useState<BoardSize>(19);
  const [komi, setKomi] = useState(String(DEFAULT_KOMI[19]));
  const [promptMode, setPromptMode] = useState<PromptMode>("ascii_and_history");
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    setLoading(true);
    setError(null);
    void api.endpoints
      .list()
      .then((list) => {
        if (cancelled) return;
        setEndpoints(list);
        const firstModel = list.flatMap((endpoint) => endpoint.models)[0];
        setBlackChoice("human");
        setWhiteChoice(firstModel ? String(firstModel.id) : "human");
      })
      .catch((err: unknown) => {
        if (!cancelled) setError(err instanceof Error ? err.message : "加载模型失败");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [open]);

  if (!open) return null;

  const modelOptions = endpoints.flatMap((endpoint) =>
    endpoint.models.map((model) => ({
      id: model.id,
      label: `${endpointLabel(endpoint)} · ${model.name}`,
    })),
  );

  const sidePayload = (choice: string) =>
    choice === "human"
      ? { kind: "human" as const }
      : { kind: "model" as const, model_config_id: Number(choice) };

  const changeSize = (size: BoardSize) => {
    setBoardSize(size);
    setKomi(String(DEFAULT_KOMI[size]));
  };

  const submit = async () => {
    const komiValue = Number(komi);
    if (!Number.isFinite(komiValue)) {
      setError("贴目须为数字");
      return;
    }
    if ((blackChoice !== "human" && !blackChoice) || (whiteChoice !== "human" && !whiteChoice)) {
      setError("请选择黑白双方");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const game = await api.games.create({
        board_size: boardSize,
        komi: komiValue,
        prompt_mode: promptMode,
        black: sidePayload(blackChoice),
        white: sidePayload(whiteChoice),
      });
      onCreated(game);
    } catch (err) {
      setError(err instanceof Error ? err.message : "创建对局失败");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-40 flex items-center justify-center bg-black/50 p-4"
      onClick={onClose}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="new-game-title"
        className="w-full max-w-lg rounded-xl border border-[var(--border)] bg-[var(--bg)] p-5 text-left shadow-[var(--shadow)]"
        onClick={(event) => event.stopPropagation()}
      >
        <h2 id="new-game-title" className="!mb-4 text-lg">
          新开局
        </h2>
        {error ? (
          <p className="mb-3 rounded-lg border border-red-300/50 bg-red-500/10 px-3 py-2 text-sm text-red-800 dark:text-red-200">
            {error}
          </p>
        ) : null}
        {loading ? <p className="mb-3 text-sm opacity-70">加载模型…</p> : null}
        {!loading && endpoints.length === 0 ? (
          <p className="mb-3 text-sm">
            还没有接口。请先前往
            <Link to="/models" className="mx-1 text-[var(--text-h)] underline" onClick={onClose}>
              模型配置
            </Link>
            添加。
          </p>
        ) : null}
        <div className="grid grid-cols-2 gap-3">
          <label className="flex flex-col gap-1 text-sm">
            <span className="text-[var(--text-h)]">路数</span>
            <select
              className={inputClass}
              value={boardSize}
              onChange={(event) => changeSize(Number(event.target.value) as BoardSize)}
            >
              <option value={9}>9 路</option>
              <option value={13}>13 路</option>
              <option value={19}>19 路</option>
            </select>
          </label>
          <label className="flex flex-col gap-1 text-sm">
            <span className="text-[var(--text-h)]">贴目</span>
            <input className={inputClass} inputMode="decimal" value={komi} onChange={(event) => setKomi(event.target.value)} />
          </label>
          <label className="col-span-2 flex flex-col gap-1 text-sm">
            <span className="text-[var(--text-h)]">提示模式</span>
            <select
              className={inputClass}
              value={promptMode}
              onChange={(event) => setPromptMode(event.target.value as PromptMode)}
            >
              <option value="ascii_and_history">棋盘与历史</option>
              <option value="history_only">仅历史</option>
            </select>
          </label>
          <label className="col-span-2 flex flex-col gap-1 text-sm">
            <span className="text-[var(--text-h)]">黑方</span>
            <select className={inputClass} value={blackChoice} onChange={(event) => setBlackChoice(event.target.value)}>
              <option value="human">人类</option>
              {modelOptions.map((model) => (
                <option key={`b-${model.id}`} value={model.id}>
                  {model.label}
                </option>
              ))}
            </select>
          </label>
          <label className="col-span-2 flex flex-col gap-1 text-sm">
            <span className="text-[var(--text-h)]">白方</span>
            <select className={inputClass} value={whiteChoice} onChange={(event) => setWhiteChoice(event.target.value)}>
              <option value="human">人类</option>
              {modelOptions.map((model) => (
                <option key={`w-${model.id}`} value={model.id}>
                  {model.label}
                </option>
              ))}
            </select>
            <span className="text-xs opacity-75">双方都可以是人类或模型。开局后本局锁定所选模型。</span>
          </label>
        </div>
        <div className="mt-5 flex justify-end gap-2">
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-[var(--border)] px-3 py-2 text-sm"
          >
            取消
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => void submit()}
            className="rounded-lg border border-[var(--accent-border)] bg-[var(--accent)] px-3 py-2 text-sm font-medium text-white disabled:opacity-50"
          >
            新开局
          </button>
        </div>
      </div>
    </div>
  );
}
