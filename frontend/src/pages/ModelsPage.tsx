import { useCallback, useEffect, useState } from "react";
import { Copy, Loader2, PlugZap, Plus, Save, Trash2 } from "lucide-react";

import { api } from "../api/client";
import type { ModelConfig, ModelTestResult } from "../types";

const inputClass =
  "rounded-lg border border-[var(--border)] bg-[var(--bg)] px-3 py-2 text-sm text-[var(--text-h)] outline-none focus:border-[var(--accent-border)]";

const btnBase =
  "inline-flex items-center gap-2 rounded-lg px-3 py-2 text-sm font-medium disabled:opacity-50";

type FormState = {
  name: string;
  provider: string;
  base_url: string;
  api_key: string;
  model_id: string;
  temperature: string;
  max_tokens: string;
  timeout_sec: string;
  extra_json: string;
};

const emptyForm = (): FormState => ({
  name: "",
  provider: "",
  base_url: "",
  api_key: "",
  model_id: "",
  temperature: "0.2",
  max_tokens: "4096",
  timeout_sec: "120",
  extra_json: "{}",
});

function formFromModel(model: ModelConfig): FormState {
  return {
    name: model.name,
    provider: model.provider,
    base_url: model.base_url,
    api_key: "",
    model_id: model.model_id,
    temperature: String(model.temperature),
    max_tokens: String(model.max_tokens),
    timeout_sec: String(model.timeout_sec),
    extra_json: JSON.stringify(model.extra_params ?? {}, null, 2),
  };
}

function parseExtraJson(raw: string): Record<string, unknown> | null {
  const trimmed = raw.trim();
  if (!trimmed) return {};
  const parsed = JSON.parse(trimmed) as unknown;
  if (parsed === null || typeof parsed !== "object" || Array.isArray(parsed)) {
    throw new Error("额外 JSON 须为对象");
  }
  return parsed as Record<string, unknown>;
}

export default function ModelsPage() {
  const [models, setModels] = useState<ModelConfig[]>([]);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [form, setForm] = useState<FormState>(emptyForm);
  const [maskedKey, setMaskedKey] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [testResult, setTestResult] = useState<ModelTestResult | null>(null);

  const refresh = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const list = await api.models.list();
      setModels(list);
    } catch (err) {
      setError(err instanceof Error ? err.message : "加载失败");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const startNew = () => {
    setSelectedId(null);
    setForm(emptyForm());
    setMaskedKey(null);
    setTestResult(null);
    setError(null);
  };

  const selectModel = (model: ModelConfig) => {
    setSelectedId(model.id);
    setForm(formFromModel(model));
    setMaskedKey(model.api_key_masked);
    setTestResult(null);
    setError(null);
  };

  const setField = (key: keyof FormState, value: string) => {
    setForm((prev) => ({ ...prev, [key]: value }));
  };

  const handleSave = async () => {
    setBusy(true);
    setError(null);
    try {
      const extra_params = parseExtraJson(form.extra_json);
      const temperature = Number(form.temperature);
      const max_tokens = Number(form.max_tokens);
      const timeout_sec = Number(form.timeout_sec);
      if (Number.isNaN(temperature) || Number.isNaN(max_tokens) || Number.isNaN(timeout_sec)) {
        throw new Error("temperature、max_tokens、timeout 须为数字");
      }

      if (selectedId === null) {
        if (!form.api_key.trim()) {
          throw new Error("新建配置须填写密钥");
        }
        const created = await api.models.create({
          name: form.name.trim(),
          provider: form.provider.trim(),
          base_url: form.base_url.trim(),
          api_key: form.api_key.trim(),
          model_id: form.model_id.trim(),
          temperature,
          max_tokens,
          timeout_sec,
          extra_params,
        });
        await refresh();
        selectModel(created);
      } else {
        const payload: Parameters<typeof api.models.update>[1] = {
          name: form.name.trim(),
          provider: form.provider.trim(),
          base_url: form.base_url.trim(),
          model_id: form.model_id.trim(),
          temperature,
          max_tokens,
          timeout_sec,
          extra_params,
        };
        if (form.api_key.trim()) {
          payload.api_key = form.api_key.trim();
        }
        const updated = await api.models.update(selectedId, payload);
        await refresh();
        selectModel(updated);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存失败");
    } finally {
      setBusy(false);
    }
  };

  const handleCopy = () => {
    const suffix = " 副本";
    setSelectedId(null);
    setForm({
      ...form,
      name: form.name.trim() ? `${form.name.trim()}${suffix}` : suffix.trim(),
      api_key: "",
    });
    setMaskedKey(null);
    setTestResult(null);
    setError(null);
  };

  const handleDelete = async () => {
    if (selectedId === null) return;
    if (!window.confirm("确定软删除该模型配置？")) return;
    setBusy(true);
    setError(null);
    try {
      await api.models.remove(selectedId);
      startNew();
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "删除失败");
    } finally {
      setBusy(false);
    }
  };

  const handleTest = async () => {
    if (selectedId === null) {
      setError("请先保存配置后再测试连接");
      return;
    }
    setBusy(true);
    setError(null);
    setTestResult(null);
    try {
      const result = await api.models.test(selectedId);
      setTestResult(result);
    } catch (err) {
      setError(err instanceof Error ? err.message : "测试失败");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="min-h-screen bg-[var(--bg)] text-[var(--text)]">
      <header className="border-b border-[var(--border)] px-6 py-4">
        <h1 className="text-xl font-semibold text-[var(--text-h)]">模型配置</h1>
        <p className="mt-1 text-sm opacity-80">
          管理 OpenAI 兼容接入：保存、复制、软删除与连接测试。
        </p>
      </header>

      <div className="mx-auto grid max-w-6xl gap-6 p-6 lg:grid-cols-[minmax(0,240px)_1fr]">
        <aside className="flex flex-col gap-3">
          <button
            type="button"
            onClick={startNew}
            className="inline-flex items-center justify-center gap-2 rounded-lg border border-[var(--border)] bg-[var(--accent-bg)] px-3 py-2 text-sm font-medium text-[var(--text-h)] hover:border-[var(--accent-border)]"
          >
            <Plus className="size-4" aria-hidden />
            新建配置
          </button>
          {loading ? (
            <p className="text-sm opacity-70">加载中…</p>
          ) : models.length === 0 ? (
            <p className="text-sm opacity-70">暂无配置，点击上方新建。</p>
          ) : (
            <ul className="flex flex-col gap-1">
              {models.map((m) => (
                <li key={m.id}>
                  <button
                    type="button"
                    onClick={() => selectModel(m)}
                    className={`w-full rounded-lg border px-3 py-2 text-left text-sm transition ${
                      selectedId === m.id
                        ? "border-[var(--accent-border)] bg-[var(--accent-bg)] text-[var(--text-h)]"
                        : "border-transparent hover:border-[var(--border)] hover:bg-[var(--social-bg)]"
                    }`}
                  >
                    <span className="font-medium text-[var(--text-h)]">{m.name}</span>
                    <span className="mt-0.5 block text-xs opacity-75">{m.provider}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </aside>

        <section className="rounded-xl border border-[var(--border)] bg-[var(--bg)] p-5 shadow-[var(--shadow)]">
          {error ? (
            <p className="mb-4 rounded-lg border border-red-300/50 bg-red-500/10 px-3 py-2 text-sm text-red-800 dark:text-red-200">
              {error}
            </p>
          ) : null}

          <div className="grid gap-4 sm:grid-cols-2">
            <label className="flex flex-col gap-1 text-sm">
              <span className="text-[var(--text-h)]">名称</span>
              <input
                className={inputClass}
                value={form.name}
                onChange={(e) => setField("name", e.target.value)}
                autoComplete="off"
              />
            </label>
            <label className="flex flex-col gap-1 text-sm">
              <span className="text-[var(--text-h)]">供应商标签</span>
              <input
                className={inputClass}
                value={form.provider}
                onChange={(e) => setField("provider", e.target.value)}
                placeholder="如 DeepSeek、OpenAI、vLLM"
                autoComplete="off"
              />
            </label>
            <label className="flex flex-col gap-1 text-sm sm:col-span-2">
              <span className="text-[var(--text-h)]">Base URL</span>
              <input
                className={inputClass}
                value={form.base_url}
                onChange={(e) => setField("base_url", e.target.value)}
                placeholder="https://api.example.com/v1"
                autoComplete="off"
              />
            </label>
            <label className="flex flex-col gap-1 text-sm sm:col-span-2">
              <span className="text-[var(--text-h)]">密钥</span>
              {maskedKey ? (
                <span className="text-xs opacity-75">
                  已保存：{maskedKey}（留空表示不修改）
                </span>
              ) : (
                <span className="text-xs opacity-75">新建时必填</span>
              )}
              <input
                className={`${inputClass} font-mono`}
                type="password"
                value={form.api_key}
                onChange={(e) => setField("api_key", e.target.value)}
                autoComplete="new-password"
              />
            </label>
            <label className="flex flex-col gap-1 text-sm sm:col-span-2">
              <span className="text-[var(--text-h)]">模型 ID</span>
              <input
                className={inputClass}
                value={form.model_id}
                onChange={(e) => setField("model_id", e.target.value)}
                autoComplete="off"
              />
            </label>
            <label className="flex flex-col gap-1 text-sm">
              <span className="text-[var(--text-h)]">temperature</span>
              <input
                className={inputClass}
                inputMode="decimal"
                value={form.temperature}
                onChange={(e) => setField("temperature", e.target.value)}
              />
            </label>
            <label className="flex flex-col gap-1 text-sm">
              <span className="text-[var(--text-h)]">max_tokens</span>
              <input
                className={inputClass}
                inputMode="numeric"
                value={form.max_tokens}
                onChange={(e) => setField("max_tokens", e.target.value)}
              />
            </label>
            <label className="flex flex-col gap-1 text-sm">
              <span className="text-[var(--text-h)]">timeout（秒）</span>
              <input
                className={inputClass}
                inputMode="numeric"
                value={form.timeout_sec}
                onChange={(e) => setField("timeout_sec", e.target.value)}
              />
            </label>
            <label className="flex flex-col gap-1 text-sm sm:col-span-2">
              <span className="text-[var(--text-h)]">额外 JSON</span>
              <textarea
                className={`${inputClass} min-h-[120px] font-mono text-xs`}
                value={form.extra_json}
                onChange={(e) => setField("extra_json", e.target.value)}
                spellCheck={false}
              />
            </label>
          </div>

          {testResult ? (
            <div
              className={`mt-4 rounded-lg border px-3 py-2 text-sm ${
                testResult.error
                  ? "border-amber-400/40 bg-amber-500/10"
                  : "border-emerald-400/40 bg-emerald-500/10"
              }`}
            >
              {testResult.error ? (
                <span>连接失败：{testResult.error}</span>
              ) : (
                <span>连接成功，耗时 {testResult.latency_ms} ms</span>
              )}
            </div>
          ) : null}

          <div className="mt-6 flex flex-wrap gap-2">
            <button
              type="button"
              disabled={busy}
              onClick={() => void handleSave()}
              className={`${btnBase} border border-[var(--accent-border)] bg-[var(--accent)] text-white`}
            >
              {busy ? <Loader2 className="size-4 animate-spin" aria-hidden /> : <Save className="size-4" aria-hidden />}
              保存
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={handleCopy}
              className={`${btnBase} border border-[var(--border)] bg-[var(--social-bg)]`}
            >
              <Copy className="size-4" aria-hidden />
              复制为新配置
            </button>
            <button
              type="button"
              disabled={busy || selectedId === null}
              onClick={() => void handleTest()}
              className={`${btnBase} border border-[var(--border)] bg-[var(--social-bg)]`}
            >
              <PlugZap className="size-4" aria-hidden />
              测试连接
            </button>
            <button
              type="button"
              disabled={busy || selectedId === null}
              onClick={() => void handleDelete()}
              className={`${btnBase} border border-red-300/50 text-red-700 dark:text-red-300`}
            >
              <Trash2 className="size-4" aria-hidden />
              软删除
            </button>
          </div>
        </section>
      </div>
    </div>
  );
}