export type ModelConfig = {
  id: number;
  endpoint_id?: number | null;
  name: string;
  provider: string;
  base_url: string;
  api_key_masked: string;
  model_id: string;
  temperature: number;
  max_tokens: number;
  timeout_sec: number;
  extra_params: Record<string, unknown> | null;
  created_at?: string;
  updated_at?: string;
};

export type ApiEndpoint = {
  id: number;
  name: string;
  provider: string;
  base_url: string;
  api_key_masked: string;
  models: ModelConfig[];
};

export type ModelCreateInput = {
  name: string;
  provider: string;
  base_url: string;
  api_key: string;
  model_id: string;
  temperature?: number;
  max_tokens?: number;
  timeout_sec?: number;
  extra_params?: Record<string, unknown> | null;
};

export type ModelUpdateInput = {
  name?: string;
  provider?: string;
  base_url?: string;
  api_key?: string;
  model_id?: string;
  temperature?: number;
  max_tokens?: number;
  timeout_sec?: number;
  extra_params?: Record<string, unknown> | null;
};

export type ModelTestResult = {
  latency_ms: number | null;
  error: string | null;
};

export type StoneColor = "B" | "W";

export type BoardSize = 9 | 13 | 19;

export type PromptMode = "ascii_and_history" | "history_only";

export type GameStatus = "playing" | "scoring" | "finished";

export type GameStats = {
  violation_count: number;
  violations_by_type: Record<string, number>;
  decision_count: number;
  first_legal_rate: number | null;
  avg_retries: number | null;
  avg_latency_ms: number | null;
};

export type GameAttempt = {
  id?: number;
  ply: number;
  attempt_index: number;
  raw_content: string | null;
  reasoning_content: string | null;
  error_type: string | null;
  error_detail: string | null;
  is_valid?: boolean | null;
  latency_ms?: number | null;
  prompt_messages?: Array<{ role: string; content: string }> | null;
};

export type DashboardRow = {
  model_config_id: number;
  model_id_snapshot: string | null;
  model_name: string | null;
  game_count: number;
  finished_count: number;
  wins: number;
  losses: number;
  draws: number;
  forfeit_illegal: number;
  win_rate: number | null;
  decision_count: number;
  first_legal_rate: number | null;
  violation_count: number;
  violations_by_type: Record<string, number>;
  avg_retries: number | null;
  avg_latency_ms: number | null;
};

export type DashboardParams = {
  board_size?: BoardSize;
  prompt_mode?: PromptMode | "";
  include_undo?: boolean;
  finished_only?: boolean;
};

export type GameListParams = {
  model_id?: number;
  board_size?: number;
  prompt_mode?: PromptMode | "";
  termination?: GameState["termination"] | "";
  include_undo?: boolean;
  limit?: number;
  offset?: number;
};

export type GameListResponse = {
  items: GameState[];
  total: number;
};

export type GameMove = {
  id: number;
  ply: number;
  actor: "human" | "llm";
  color: StoneColor;
  coord: string;
  captured: string[];
  attempts?: GameAttempt[];
};

export type GameState = {
  id: number;
  model_config_id: number;
  model_name: string;
  has_undo?: boolean;
  created_at?: string;
  finished_at?: string | null;
  board_size: BoardSize;
  komi: number;
  human_color: StoneColor;
  prompt_mode: PromptMode;
  status: GameStatus;
  winner: "B" | "W" | "draw" | null;
  termination: "score" | "resign_human" | "resign_llm" | "forfeit_illegal" | null;
  black_score: number | null;
  white_score: number | null;
  dead_stones: string[];
  stones: Array<{ coord: string; color: StoneColor }>;
  to_move: "human" | "llm" | null;
  thinking_since?: string | null;
  black_player?: { kind: "human" | "model"; name: string | null; model_id: string | null; model_config_id: number | null };
  white_player?: { kind: "human" | "model"; name: string | null; model_id: string | null; model_config_id: number | null };
  moves: GameMove[];
  pending_attempts: GameAttempt[];
  stats: GameStats;
};

export type GameCreateInput = {
  model_config_id?: number;
  board_size: BoardSize;
  komi?: number | null;
  human_color?: StoneColor;
  prompt_mode: PromptMode;
  black?: { kind: "human" | "model"; model_config_id?: number };
  white?: { kind: "human" | "model"; model_config_id?: number };
};

export type ScorePreview = {
  black: number;
  white: number;
  winner: "B" | "W" | "draw";
  points: Record<string, string>;
  dead: string[];
};

export type Situation = {
  move_number: number;
  to_play: "B" | "W";
  black_area: number;
  white_area: number;
  source: "katago" | "count";
  black_win_rate: number | null;
  black_lead: number;
  ownership: Record<string, number> | null;
  note: string | null;
};

export type AttemptStartData = {
  ply: number;
  attempt_index: number;
  started_at?: string;
};

export type AttemptFailedData = {
  ply: number;
  attempt_index: number;
  error_type: string | null;
  error_detail: string | null;
  raw_content: string | null;
  reasoning_content: string | null;
  latency_ms?: number | null;
};

export type MoveCommittedData = {
  move: GameMove;
  attempt: GameAttempt | null;
  game_state: GameState;
  stats: GameStats;
};

export type GameOverData = {
  winner: "B" | "W" | "draw" | null;
  termination: GameState["termination"];
  game_state: GameState;
  stats: GameStats;
};

export type ApiErrorData = {
  message: string;
  retryable?: boolean;
};