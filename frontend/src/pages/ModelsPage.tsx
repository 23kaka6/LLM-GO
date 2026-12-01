import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowLeft, Loader2, PlugZap, Plus, Save, Trash2 } from "lucide-react";

import { api } from "../api/client";
import type { ApiEndpoint, ModelConfig, ModelTestResult } from "../types";

const inputClass =
  "rounded-lg border border-[var(--border)] bg-[var(--bg)] px-3 py-2 text-sm text-[var(--text-h)] outline-none focus:border-[var(--accent-border)]";

const btnBase =
  "inline-flex items-center gap-2 rounded-lg px-3 py-2 text-sm font-medium disabled:opacity-50";

type EndpointForm = {
  name: string;
  provider: string;
  base_url: string;
  api_key: string;
};

type ModelDraft = {
  name: string;
  model_id: string;
  temperature: string;
  max_tokens: string;
  timeout_sec: string;
};

const emptyEndpoint = (): EndpointForm => ({
  name: "",
  provider: "",
  base_url: "",
  api_key: "",
});

const emptyModel = (): ModelDraft => ({
  name: "",
  model_id: "",
  temperature: "0.2",
  max_tokens: "16384",
  timeout_sec: "240",
});

function draftFromModel(model: ModelConfig): ModelDraft {
  return {
    name: model.name,
    model_id: model.model_id,
    temperature: String(model.temperature),
    max_tokens: String(model.max_tokens),
    timeout_sec: String(model.timeout_sec),
  };
}

export default function ModelsPage() {
  const [endpoints, setEndpoints] = useState<ApiEndpoint[]>([]);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [form, setForm] = useState<EndpointForm>(emptyEndpoint);
  const [maskedKey, setMaskedKey] = useState<string | null>(null);
  const [drafts, setDrafts] = useState<Record<number, ModelDraft>>({});
  const [freshModel, setFreshModel] = useState<ModelDraft>(emptyModel);
  const [loading, setLoading] = useState(true);
  const [busyKey, setBusyKey] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [savedKey, setSavedKey] = useState<string | null>(null);
  const noticeTimer = useRef<number | null>(null);
  const [testResult, setTestResult] = useState<ModelTestResult | null>(null);

  const refresh = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const list = await api.endpoints.list();
      setEndpoints(list);
      setSelectedId((current) => current ?? list[0]?.id ?? null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "加载失败");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const selected = endpoints.find((item) => item.id === selectedId) ?? null;
  const busy = busyKey !== null;

  const flash = (key: string, text: string) => {
    setSavedKey(key);
    setNotice(text);
    if (noticeTimer.current) window.clearTimeout(noticeTimer.current);
    noticeTimer.current = window.setTimeout(() => setNotice(null), 2800);
  };

  useEffect(() => {
    if (!selected) {
      setForm(emptyEndpoint());
      setMaskedKey(null);
      setDrafts({});
      return;
    }
    setForm({
      name: selected.name,
      provider: selected.provider,
      base_url: selected.base_url,
      api_key: "",
    });
    setMaskedKey(selected.api_key_masked);
    setDrafts(Object.fromEntries(selected.models.map((model) => [model.id, draftFromModel(model)])));
  }, [selected]);

  const setEndpointField = (key: keyof EndpointForm, value: string) => {
    setSavedKey((current) => (current === "endpoint" ? null : current));
    setForm((prev) => ({ ...prev, [key]: value }));
  };

  const setModelField = (id: number, key: keyof ModelDraft, value: string) => {
    setDrafts((prev) => ({ ...prev, [id]: { ...prev[id], [key]: value } }));
  };

  const saveEndpoint = async () => {
    setBusyKey("endpoint");
    setError(null);
    setNotice(null);
    try {
      if (selectedId === null) {
        const created = await api.endpoints.create(form);
        setEndpoints((prev) => [...prev, created]);
        setSelectedId(created.id);
        flash("endpoint", `已创建接口「${created.name}」`);
      } else {
        const updated = await api.endpoints.update(selectedId, {
          name: form.name,
          provider: form.provider,
          base_url: form.base_url,
          api_key: form.api_key.trim() ? form.api_key : undefined,
        });
        if (!updated) throw new Error("接口不存在");
        setEndpoints((prev) => prev.map((item) => (item.id === updated.id ? updated : item)));
        flash("endpoint", `已保存接口「${updated.name}」`);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存失败");
    } finally {
      setBusyKey(null);
    }
  };

  const addModel = async () => {
    if (selectedId === null) return;
    setBusyKey("add");
    setError(null);
    setNotice(null);
    try {
      await api.endpoints.addModel(selectedId, {
        name: freshModel.name,
        model_id: freshModel.model_id,
        temperature: Number(freshModel.temperature),
        max_tokens: Number(freshModel.max_tokens),
        timeout_sec: Number(freshModel.timeout_sec),
      });
      setFreshModel(emptyModel());
      await refresh();
      flash("add", `已添加模型「${freshModel.name || freshModel.model_id}」`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "添加模型失败");
    } finally {
      setBusyKey(null);
    }
  };

  const saveModel = async (modelId: number) => {
    const draft = drafts[modelId];
    if (!draft) return;
    setBusyKey(`model-${modelId}`);
    setError(null);
    setNotice(null);
    try {
      await api.models.update(modelId, {
        name: draft.name,
        model_id: draft.model_id,
        temperature: Number(draft.temperature),
        max_tokens: Number(draft.max_tokens),
        timeout_sec: Number(draft.timeout_sec),
      });
      await refresh();
      flash(`model-${modelId}`, `已保存模型「${draft.name || draft.model_id}」`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存模型失败");
    } finally {
      setBusyKey(null);
    }
  };

  const removeModel = async (model: ModelConfig) => {
    if (!window.confirm(`删除模型「${model.name}」？已有对局仍使用开局时选定的模型。`)) return;
    setBusyKey(`delete-model-${model.id}`);
    setError(null);
    setNotice(null);
    try {
      await api.models.remove(model.id);
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "删除失败");
    } finally {
      setBusyKey(null);
    }
  };

  const testModel = async (modelId: number) => {
    setBusyKey(`test-${modelId}`);
    setTestResult(null);
    setNotice(null);
    try {
      setTestResult(await api.models.test(modelId));
    } catch (err) {
      setError(err instanceof Error ? err.message : "测试失败");
    } finally {
      setBusyKey(null);
    }
  };

  return (
    <div className="min-h-screen bg-[var(--bg)] text-[var(--text)]">
      <header className="flex flex-wrap items-end justify-between gap-3 px-6 py-5">
        <div>
          <h1 className="!mb-1 text-3xl">模型配置</h1>
          <p className="text-sm opacity-80">一个接口可以挂多个模型。开局时选择其中一个，整局锁定。</p>
        </div>
        <Link
          to="/"
          className="inline-flex items-center gap-2 rounded-full border border-[var(--border)] bg-[var(--panel)] px-4 py-2 text-sm text-[var(--text-h)]"
        >
          <ArrowLeft className="size-4" aria-hidden />
          返回首页
        </Link>
      </header>

      <div className="mx-auto grid max-w-6xl gap-6 p-6 lg:grid-cols-[minmax(0,240px)_1fr]">
        <aside className="flex flex-col gap-3">
          <button
            type="button"
            onClick={() => {
              setSelectedId(null);
              setForm(emptyEndpoint());
              setMaskedKey(null);
            }}
            className="inline-flex items-center justify-center gap-2 rounded-lg border border-[var(--border)] bg-[var(--accent-bg)] px-3 py-2 text-sm font-medium text-[var(--text-h)]"
          >
            <Plus className="size-4" aria-hidden />
            新建接口
          </button>
          {loading ? <p className="text-sm opacity-70">加载中…</p> : null}
          <ul className="flex flex-col gap-1">
            {endpoints.map((endpoint) => (
              <li key={endpoint.id}>
                <button
                  type="button"
                  onClick={() => setSelectedId(endpoint.id)}
                  className={`w-full rounded-lg border px-3 py-2 text-left text-sm ${
                    selectedId === endpoint.id
                      ? "border-[var(--accent-border)] bg-[var(--accent-bg)]"
                      : "border-transparent hover:border-[var(--border)]"
                  }`}
                >
                  <span className="font-medium text-[var(--text-h)]">{endpoint.name}</span>
                  <span className="mt-0.5 block text-xs opacity-75">
                    {endpoint.models.length} 个模型
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </aside>

        <section className="rounded-xl border border-[var(--border)] bg-[var(--panel)] p-5">
          {error ? (
            <p role="alert" className="mb-4 rounded-lg border border-red-300/50 bg-red-500/10 px-3 py-2 text-sm text-red-800">
              {error}
            </p>
          ) : null}
          {notice ? (
            <p role="status" className="mb-4 rounded-lg border border-emerald-600/30 bg-emerald-600/10 px-3 py-2 text-sm text-emerald-900">
              {notice}
            </p>
          ) : null}
          <div className="grid gap-4 sm:grid-cols-2">
            <label className="flex flex-col gap-1 text-sm">
              <span>接口名称</span>
              <input className={inputClass} value={form.name} onChange={(event) => setEndpointField("name", event.target.value)} />
            </label>
            <label className="flex flex-col gap-1 text-sm">
              <span>供应商标签</span>
              <input className={inputClass} value={form.provider} onChange={(event) => setEndpointField("provider", event.target.value)} />
            </label>
            <label className="flex flex-col gap-1 text-sm sm:col-span-2">
              <span>Base URL</span>
              <input className={inputClass} value={form.base_url} onChange={(event) => setEndpointField("base_url", event.target.value)} />
            </label>
            <label className="flex flex-col gap-1 text-sm sm:col-span-2">
              <span>密钥</span>
              {maskedKey ? <span className="text-xs opacity-75">已保存：{maskedKey}（留空表示不修改）</span> : null}
              <input className={inputClass} type="password" value={form.api_key} onChange={(event) => setEndpointField("api_key", event.target.value)} autoComplete="new-password" />
            </label>
          </div>
          <div className="mt-4 flex flex-wrap gap-2">
            <button type="button" className={`${btnBase} bg-[var(--accent)] text-white`} disabled={busy} onClick={() => void saveEndpoint()}>
              {busyKey === "endpoint" ? <Loader2 className="size-4 animate-spin" /> : <Save className="size-4" />}
              {busyKey === "endpoint" ? "保存中…" : savedKey === "endpoint" ? "已保存" : "保存接口"}
            </button>
            {selectedId !== null ? (
              <button
                type="button"
                className={`${btnBase} border border-red-300/50 text-red-700`}
                disabled={busy}
                onClick={() => {
                  if (window.confirm("删除这个接口及其下的模型？")) {
                    void api.endpoints.remove(selectedId).then(() => {
                      setSelectedId(null);
                      void refresh();
                    });
                  }
                }}
              >
                <Trash2 className="size-4" />
                删除接口
              </button>
            ) : null}
          </div>

          {selected ? (
            <div className="mt-8 flex flex-col gap-3">
              <h2 className="!mb-0 text-lg">该接口下的模型</h2>
              {selected.models.map((model) => {
                const draft = drafts[model.id] ?? draftFromModel(model);
                return (
                  <div key={model.id} className="grid gap-2 rounded-lg border border-[var(--border)] p-3 sm:grid-cols-[1fr_1fr_7rem_7rem_auto]">
                    <input className={inputClass} value={draft.name} onChange={(event) => setModelField(model.id, "name", event.target.value)} placeholder="显示名" />
                    <input className={inputClass} value={draft.model_id} onChange={(event) => setModelField(model.id, "model_id", event.target.value)} placeholder="模型 ID" />
                    <input className={inputClass} value={draft.max_tokens} onChange={(event) => setModelField(model.id, "max_tokens", event.target.value)} aria-label="max_tokens" />
                    <input className={inputClass} value={draft.timeout_sec} onChange={(event) => setModelField(model.id, "timeout_sec", event.target.value)} aria-label="timeout" />
                    <div className="flex gap-2">
                      <button type="button" className={btnBase} disabled={busy} onClick={() => void saveModel(model.id)}>
                        {busyKey === `model-${model.id}` ? "保存中…" : savedKey === `model-${model.id}` ? "已保存" : "保存"}
                      </button>
                      <button type="button" className={btnBase} disabled={busy} onClick={() => void testModel(model.id)}>
                        <PlugZap className="size-4" />
                      </button>
                      <button type="button" className={btnBase} disabled={busy} onClick={() => void removeModel(model)}>
                        <Trash2 className="size-4" />
                      </button>
                    </div>
                  </div>
                );
              })}
              <div className="grid gap-2 rounded-lg border border-dashed border-[var(--border)] p-3 sm:grid-cols-[1fr_1fr_7rem_7rem_auto]">
                <input className={inputClass} value={freshModel.name} onChange={(event) => setFreshModel({ ...freshModel, name: event.target.value })} placeholder="新模型显示名" />
                <input className={inputClass} value={freshModel.model_id} onChange={(event) => setFreshModel({ ...freshModel, model_id: event.target.value })} placeholder="模型 ID" />
                <input className={inputClass} value={freshModel.max_tokens} onChange={(event) => setFreshModel({ ...freshModel, max_tokens: event.target.value })} aria-label="新模型 max_tokens" />
                <input className={inputClass} value={freshModel.timeout_sec} onChange={(event) => setFreshModel({ ...freshModel, timeout_sec: event.target.value })} aria-label="新模型 timeout" />
                <button type="button" className={`${btnBase} bg-[var(--accent)] text-white`} disabled={busy || !freshModel.model_id.trim()} onClick={() => void addModel()}>
                  {busyKey === "add" ? <Loader2 className="size-4 animate-spin" /> : <Plus className="size-4" />}
                  {busyKey === "add" ? "添加中…" : "添加"}
                </button>
              </div>
              {testResult ? (
                <p className="text-sm">{testResult.error ? `连接失败：${testResult.error}` : `连接成功，耗时 ${testResult.latency_ms} ms`}</p>
              ) : null}
            </div>
          ) : (
            <p className="mt-6 text-sm opacity-75">先保存接口，再往里面添加模型。</p>
          )}
        </section>
      </div>
    </div>
  );
}
