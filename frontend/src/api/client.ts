import type {
  ApiErrorData,
  AttemptFailedData,
  AttemptStartData,
  DashboardParams,
  DashboardRow,
  GameCreateInput,
  GameListParams,
  GameListResponse,
  GameOverData,
  GameState,
  ApiEndpoint,
  ModelConfig,
  ModelCreateInput,
  ModelTestResult,
  ModelUpdateInput,
  MoveCommittedData,
  ScorePreview,
  Situation,
} from "../types";

const API = "/api";

async function errorMessage(response: Response): Promise<string> {
  let message = response.statusText;
  try {
    const body = (await response.json()) as { detail?: { message?: string } | string };
    if (typeof body.detail === "string") {
      message = body.detail;
    } else if (body.detail?.message) {
      message = body.detail.message;
    }
  } catch {
    /* keep status text */
  }
  return message;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API}${path}`, {
    headers: { Accept: "application/json", ...init?.headers },
    ...init,
  });
  if (!response.ok) {
    throw new Error(await errorMessage(response));
  }
  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}

export type SseMessage = {
  event: string;
  data: unknown;
};

export type SseHandlers = {
  attempt_start?: (data: AttemptStartData) => void;
  attempt_failed?: (data: AttemptFailedData) => void;
  move_committed?: (data: MoveCommittedData) => void;
  game_over?: (data: GameOverData) => void;
  api_error?: (data: ApiErrorData) => void;
};

function parseSseBlock(raw: string): SseMessage | null {
  let event = "message";
  const dataLines: string[] = [];
  for (const line of raw.split("\n")) {
    if (!line || line.startsWith(":")) continue;
    if (line.startsWith("event:")) {
      event = line.slice("event:".length).trim();
      continue;
    }
    if (line.startsWith("data:")) {
      const value = line.slice("data:".length);
      dataLines.push(value.startsWith(" ") ? value.slice(1) : value);
    }
  }
  if (dataLines.length === 0) return null;
  const payload = dataLines.join("\n");
  try {
    return { event, data: JSON.parse(payload) as unknown };
  } catch {
    return { event, data: payload };
  }
}

export function createSseParser() {
  let buffer = "";
  const push = (chunk: string): SseMessage[] => {
    buffer += chunk.replaceAll("\r", "");
    const messages: SseMessage[] = [];
    while (true) {
      const sep = buffer.indexOf("\n\n");
      if (sep < 0) break;
      const raw = buffer.slice(0, sep);
      buffer = buffer.slice(sep + 2);
      const message = parseSseBlock(raw);
      if (message) messages.push(message);
    }
    return messages;
  };
  return {
    push,
    finish(): SseMessage[] {
      if (buffer.trim() === "") {
        buffer = "";
        return [];
      }
      return push("\n\n");
    },
  };
}

export function isCommittedMove(message: SseMessage): boolean {
  return message.event === "move_committed";
}

function emitSse(message: SseMessage, handlers: SseHandlers) {
  switch (message.event) {
    case "attempt_start":
      handlers.attempt_start?.(message.data as AttemptStartData);
      return;
    case "attempt_failed":
      handlers.attempt_failed?.(message.data as AttemptFailedData);
      return;
    case "move_committed":
      if (isCommittedMove(message)) {
        handlers.move_committed?.(message.data as MoveCommittedData);
      }
      return;
    case "game_over":
      handlers.game_over?.(message.data as GameOverData);
      return;
    case "api_error":
      handlers.api_error?.(message.data as ApiErrorData);
      return;
    default:
      return;
  }
}

async function readSse(response: Response, handlers: SseHandlers) {
  const reader = response.body?.getReader();
  if (!reader) return;
  const decoder = new TextDecoder();
  const parser = createSseParser();
  const emitChunk = (chunk: string) => {
    for (const message of parser.push(chunk)) emitSse(message, handlers);
  };
  while (true) {
    const { done, value } = await reader.read();
    if (done) {
      emitChunk(decoder.decode());
      for (const message of parser.finish()) emitSse(message, handlers);
      return;
    }
    emitChunk(decoder.decode(value, { stream: true }));
  }
}

function jsonBody(body: unknown): RequestInit {
  return {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  };
}

export function buildModelUpdateBody(input: ModelUpdateInput): Record<string, unknown> {
  const body: Record<string, unknown> = {};
  if (input.name !== undefined) body.name = input.name;
  if (input.provider !== undefined) body.provider = input.provider;
  if (input.base_url !== undefined) body.base_url = input.base_url;
  if (input.api_key !== undefined && input.api_key !== "") {
    body.api_key = input.api_key;
  }
  if (input.model_id !== undefined) body.model_id = input.model_id;
  if (input.temperature !== undefined) body.temperature = input.temperature;
  if (input.max_tokens !== undefined) body.max_tokens = input.max_tokens;
  if (input.timeout_sec !== undefined) body.timeout_sec = input.timeout_sec;
  if (input.extra_params !== undefined) body.extra_params = input.extra_params;
  return body;
}

function searchParams(input: Record<string, string | number | boolean | undefined>): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(input)) {
    if (value === undefined || value === "") continue;
    params.set(key, String(value));
  }
  const query = params.toString();
  return query ? `?${query}` : "";
}

export function gameExportUrl(gameId: number, format: "sgf" | "jsonl"): string {
  return `${API}/games/${gameId}/export?format=${format}`;
}

export const api = {
  dashboard: {
    list: (params: DashboardParams = {}) =>
      request<DashboardRow[]>(
        `/dashboard${searchParams({
          board_size: params.board_size,
          prompt_mode: params.prompt_mode || undefined,
          include_undo: params.include_undo,
          finished_only: params.finished_only,
        })}`,
      ),
  },
  endpoints: {
    list: () => request<ApiEndpoint[]>("/endpoints"),
    create: (body: { name: string; provider: string; base_url: string; api_key: string }) =>
      request<ApiEndpoint>("/endpoints", jsonBody(body)),
    update: (
      id: number,
      body: { name?: string; provider?: string; base_url?: string; api_key?: string },
    ) =>
      request<ApiEndpoint>(`/endpoints/${id}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }),
    remove: (id: number) => request<void>(`/endpoints/${id}`, { method: "DELETE" }),
    addModel: (
      id: number,
      body: {
        name: string;
        model_id: string;
        temperature?: number;
        max_tokens?: number;
        timeout_sec?: number;
        extra_params?: Record<string, unknown> | null;
      },
    ) => request<ModelConfig>(`/endpoints/${id}/models`, jsonBody(body)),
  },
  models: {
    list: () => request<ModelConfig[]>("/models"),
    create: (body: ModelCreateInput) =>
      request<ModelConfig>("/models", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }),
    update: (id: number, input: ModelUpdateInput) =>
      request<ModelConfig>(`/models/${id}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(buildModelUpdateBody(input)),
      }),
    remove: (id: number) => request<void>(`/models/${id}`, { method: "DELETE" }),
    test: (id: number) =>
      request<ModelTestResult>(`/models/${id}/test`, { method: "POST" }),
  },
  games: {
    list: (params: GameListParams = {}) =>
      request<GameListResponse>(
        `/games${searchParams({
          model_id: params.model_id,
          board_size: params.board_size,
          prompt_mode: params.prompt_mode || undefined,
          termination: params.termination || undefined,
          include_undo: params.include_undo,
          limit: params.limit,
          offset: params.offset,
        })}`,
      ),
    create: (body: GameCreateInput) => request<GameState>("/games", jsonBody(body)),
    get: (id: number) => request<GameState>(`/games/${id}`),
    remove: (id: number) => request<void>(`/games/${id}`, { method: "DELETE" }),
    humanMove: (id: number, coord: string) =>
      request<GameState>(`/games/${id}/human-move`, jsonBody({ coord })),
    undo: (id: number) => request<GameState>(`/games/${id}/undo`, { method: "POST" }),
    resign: (id: number) => request<GameState>(`/games/${id}/resign`, { method: "POST" }),
    enterScoring: (id: number) =>
      request<GameState>(`/games/${id}/enter-scoring`, { method: "POST" }),
    scorePreview: (id: number, dead: string[]) =>
      request<ScorePreview>(`/games/${id}/score-preview`, jsonBody({ dead })),
    scoreConfirm: (id: number, dead: string[]) =>
      request<GameState>(`/games/${id}/score-confirm`, jsonBody({ dead })),
    resume: (id: number) => request<GameState>(`/games/${id}/resume`, { method: "POST" }),
    situation: (id: number) => request<Situation>(`/games/${id}/situation`),
    aiMove: async (id: number, handlers: SseHandlers, signal?: AbortSignal) => {
      const response = await fetch(`${API}/games/${id}/ai-move`, {
        method: "POST",
        headers: { Accept: "text/event-stream" },
        signal,
      });
      if (!response.ok) {
        throw new Error(await errorMessage(response));
      }
      await readSse(response, handlers);
    },
  },
};