export type ModelConfig = {
  id: number;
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