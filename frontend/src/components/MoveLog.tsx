import { useEffect, useRef } from "react";

import type { GameAttempt, GameMove } from "../types";

export const RULE_ERROR_ORDER = [
  "format_error",
  "out_of_bounds",
  "occupied",
  "suicide",
  "ko_violation",
] as const;

export const RULE_ERROR_LABELS: Record<(typeof RULE_ERROR_ORDER)[number], string> = {
  format_error: "格式错误",
  out_of_bounds: "越界",
  occupied: "占点",
  suicide: "自杀",
  ko_violation: "打劫",
};

type MoveLogProps = {
  moves: GameMove[];
  pendingAttempts: GameAttempt[];
};

function errorLabel(errorType: string | null): string {
  if (errorType && errorType in RULE_ERROR_LABELS) {
    return RULE_ERROR_LABELS[errorType as keyof typeof RULE_ERROR_LABELS];
  }
  return errorType ?? "失败";
}

function ruleFailures(attempts: GameAttempt[] | undefined): GameAttempt[] {
  return (attempts ?? []).filter((attempt) => {
    if (attempt.error_type === "api_error" || attempt.is_valid) return false;
    return Boolean(attempt.error_type);
  });
}

function coordText(coord: string): string {
  const token = coord.toUpperCase();
  if (token === "PASS") return "停一手";
  if (token === "RESIGN") return "认输";
  return coord;
}

function spent(ms: number): string {
  const seconds = ms / 1000;
  if (seconds < 10) return `${seconds.toFixed(1)} 秒`;
  const whole = Math.round(seconds);
  const minutes = Math.floor(whole / 60);
  const rest = whole % 60;
  if (minutes === 0) return `${whole} 秒`;
  return `${minutes} 分 ${rest} 秒`;
}

function moveSpent(move: GameMove): string | null {
  const valid = [...(move.attempts ?? [])].reverse().find((attempt) => attempt.is_valid && attempt.latency_ms != null);
  if (!valid || valid.latency_ms == null) return null;
  return spent(valid.latency_ms);
}

function AttemptCard({ attempt }: { attempt: GameAttempt }) {
  return (
    <details className="rounded-lg border border-amber-400/70 bg-amber-500/10 px-3 py-2 text-amber-950 dark:text-amber-100">
      <summary className="cursor-pointer text-sm font-medium">
        第 {attempt.attempt_index + 1} 次失败 · {errorLabel(attempt.error_type)}
      </summary>
      <div className="mt-2 space-y-2 text-xs">
        <div>
          <p className="font-medium">原文</p>
          <pre className="mt-1 whitespace-pre-wrap break-words font-mono">
            {attempt.raw_content || "（无）"}
          </pre>
        </div>
        <div>
          <p className="font-medium">思考</p>
          <pre className="mt-1 whitespace-pre-wrap break-words font-mono">
            {attempt.reasoning_content || "（无）"}
          </pre>
        </div>
        <div>
          <p className="font-medium">纠错原因</p>
          <pre className="mt-1 whitespace-pre-wrap break-words font-mono">
            {attempt.error_detail || "（无）"}
          </pre>
        </div>
      </div>
    </details>
  );
}

export default function MoveLog({ moves, pendingAttempts }: MoveLogProps) {
  const listRef = useRef<HTMLDivElement>(null);
  const pending = ruleFailures(pendingAttempts);

  useEffect(() => {
    const list = listRef.current;
    if (!list) return;
    list.scrollTop = list.scrollHeight;
  }, [moves.length, pending.length]);

  return (
    <section className="flex min-h-0 flex-1 flex-col gap-2">
      <h2 className="!mb-0 shrink-0 text-base">着法</h2>
      <div ref={listRef} className="flex min-h-0 flex-1 flex-col gap-2 overflow-y-auto pr-1">
        {moves.length === 0 && pending.length === 0 ? (
          <p className="text-sm opacity-70">还没有着法。</p>
        ) : null}
        {moves.map((move) => {
          const failures = ruleFailures(move.attempts);
          const elapsed = moveSpent(move);
          return (
            <article key={move.id} className="rounded-lg border border-[var(--border)] px-3 py-2 text-sm">
              <p className="text-[var(--text-h)]">
                第 {move.ply} 手 · {move.color === "B" ? "黑" : "白"} ·{" "}
                {move.actor === "human" ? "人类" : "模型"} · {coordText(move.coord)}
                {elapsed ? ` · 耗时 ${elapsed}` : ""}
              </p>
              {failures.length > 0 ? (
                <div className="mt-2 flex flex-col gap-2">
                  <p className="text-xs font-medium text-amber-800 dark:text-amber-200">
                    重试 {failures.length} 次后落下
                  </p>
                  {failures.map((attempt) => (
                    <AttemptCard key={`${move.ply}-${attempt.attempt_index}`} attempt={attempt} />
                  ))}
                </div>
              ) : null}
            </article>
          );
        })}
        {pending.length > 0 ? (
          <article className="rounded-lg border border-amber-400/70 bg-amber-500/10 px-3 py-2">
            <p className="text-sm font-medium text-amber-950 dark:text-amber-100">尚未落子</p>
            <div className="mt-2 flex flex-col gap-2">
              {pending.map((attempt) => (
                <AttemptCard key={`pending-${attempt.ply}-${attempt.attempt_index}`} attempt={attempt} />
              ))}
            </div>
          </article>
        ) : null}
      </div>
    </section>
  );
}
