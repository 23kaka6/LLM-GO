import type {
  ModelConfig,
  ModelCreateInput,
  ModelTestResult,
  ModelUpdateInput,
} from "../types";

const API = "/api";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API}${path}`, {
    headers: { Accept: "application/json", ...init?.headers },
    ...init,
  });
  if (!response.ok) {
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
    throw new Error(message);
  }
  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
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

export const api = {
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
};