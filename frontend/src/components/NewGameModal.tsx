import { useEffect, useState } from "react";
import { Link } from "react-router-dom";

import { api } from "../api/client";
import type { BoardSize, GameState, ModelConfig, PromptMode, StoneColor } from "../types";

const DEFAULT_KOMI: Record<BoardSize, number> = { 9: 5.5, 13: 7.5, 19: 7.5 };

const inputClass =
  "rounded-lg border border-[var(--border)] bg-[var(--bg)] px-3 py-2 text-sm text-[var(--text-h)] outline-none focus:border-[var(--accent-border)]";

type NewGameModalProps = {
  open: boolean;
  onClose: () => void;
  onCreated: (game: GameState) => void;
};

export default function NewGameModal({ open, onClose, onCreated }: NewGameModalProps) {
  const [models, setModels] = useState<ModelConfig[]>([]);
  const [modelId, setModelId] = useState<number | "">("");
  const [boardSize, setBoardSize] = useState<BoardSize>(19);
  const [humanColor, setHumanColor] = useState<StoneColor>("B");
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
    void api.models
      .list()
      .then((list) => {
        if (cancelled) return;
        setModels(list);
        setModelId((current) => {
          if (current !== "" && list.some((model) => model.id === current)) return current;
          return list[0]?.id ?? "";
        });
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

  const changeSize = (size: BoardSize) => {
    setBoardSize(size);
    setKomi(String(DEFAULT_KOMI[size]));
  };

  const submit = async () => {
    if (modelId === "") {
      setError("请先选择模型");
      return;
    }
    const komiValue = Number(komi);
    if (!Number.isFinite(komiValue)) {
      setError("贴目须为数字");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const game = await api.games.create({
        model_config_id: modelId,
        board_size: boardSize,
        komi: komiValue,
        human_color: humanColor,
        prompt_mode: promptMode,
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
      className="fixed inset-0 z-20 flex items-center justify-center bg-black/40 p-4"
      onClick={onClose}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="new-game-title"
        className="w-full max-w-md rounded-xl border border-[var(--border)] bg-[var(--bg)] p-5 text-left shadow-[var(--shadow)]"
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
        {!loading && models.length === 0 ? (
          <p className="mb-3 text-sm">
            还没有模型。请先前往
            <Link to="/models" className="mx-1 text-[var(--text-h)] underline" onClick={onClose}>
              模型配置
            </Link>
            添加。
          </p>
        ) : null}
        <div className="grid gap-3">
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
            <span className="text-[var(--text-h)]">执色</span>
            <select
              className={inputClass}
              value={humanColor}
              onChange={(event) => setHumanColor(event.target.value as StoneColor)}
            >
              <option value="B">执黑</option>
              <option value="W">执白</option>
            </select>
          </label>
          <label className="flex flex-col gap-1 text-sm">
            <span className="text-[var(--text-h)]">贴目</span>
            <input className={inputClass} inputMode="decimal" value={komi} onChange={(event) => setKomi(event.target.value)} />
          </label>
          <label className="flex flex-col gap-1 text-sm">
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
          <label className="flex flex-col gap-1 text-sm">
            <span className="text-[var(--text-h)]">模型</span>
            <select
              className={inputClass}
              value={modelId}
              onChange={(event) => setModelId(event.target.value === "" ? "" : Number(event.target.value))}
            >
              {models.length === 0 ? <option value="">无可用模型</option> : null}
              {models.map((model) => (
                <option key={model.id} value={model.id}>
                  {model.name}（{model.model_id}）
                </option>
              ))}
            </select>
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
            disabled={busy || modelId === ""}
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
