import { useCallback, useEffect, useId, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowLeft, Cpu, Loader2, PlugZap, Plus, Save, Trash2 } from "lucide-react";

import { api } from "../api/client";
import type { ApiEndpoint, ModelConfig, ModelTestResult } from "../types";

const inputClass =
  "w-full min-w-0 rounded-lg border border-[var(--border)] bg-[var(--bg)] px-3 py-2 text-sm text-[var(--text-h)] outline-none focus:border-[var(--accent-border)]";

const btnBase =
  "inline-flex items-center gap-2 rounded-lg px-3 py-2 text-sm font-medium disabled:opacity-50";

const paramNameClass = "font-[var(--mono)] text-[10px] font-normal uppercase tracking-wide text-[var(--text)]";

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
  device: string;
  rules: string;
  max_visits: string;
  max_time: string;
  num_search_threads: string;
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
  device: "NPU",
  rules: "chinese",
  max_visits: "100",
  max_time: "15",
  num_search_threads: "1",
});

function draftFromModel(model: ModelConfig): ModelDraft {
  const extra = model.extra_params ?? {};
  return {
    name: model.name,
    model_id: model.model_id,
    temperature: String(model.temperature),
    max_tokens: String(model.max_tokens),
    timeout_sec: String(model.timeout_sec),
    device: String(extra.device ?? "NPU"),
    rules: String(extra.rules ?? "chinese"),
    max_visits: String(extra.max_visits ?? 100),
    max_time: String(extra.max_time ?? 15),
    num_search_threads: String(extra.num_search_threads ?? 1),
  };
}

function isKatago(provider: string) {
  return provider.trim().toLowerCase() === "katago";
}

function validateDraft(draft: ModelDraft, katago: boolean) {
  if (!draft.model_id.trim()) return "请填写 model_id";
  const rules: Array<{ key: keyof ModelDraft; min: number; max: number; integer?: boolean }> = katago
    ? [
        { key: "device", min: 0, max: 0 },
        { key: "max_visits", min: 1, max: 1_000_000, integer: true },
        { key: "max_time", min: 1, max: 3600, integer: true },
        { key: "num_search_threads", min: 1, max: 128, integer: true },
        { key: "timeout_sec", min: 1, max: 3600, integer: true },
      ]
    : [
        { key: "temperature", min: 0, max: 2 },
        { key: "max_tokens", min: 1, max: 1_000_000, integer: true },
        { key: "timeout_sec", min: 1, max: 3600, integer: true },
      ];
  if (katago && !["NPU", "GPU", "CPU"].includes(draft.device)) return "device 仅支持 NPU、GPU 或 CPU";
  for (const rule of rules) {
    if (rule.key === "device") continue;
    const value = Number(draft[rule.key]);
    if (!Number.isFinite(value) || value < rule.min || value > rule.max || (rule.integer && !Number.isInteger(value))) {
      return `${rule.key} 必须是 ${rule.min} 到 ${rule.max} 之间的${rule.integer ? "整数" : "数值"}`;
    }
  }
  return null;
}

function katagoExtraParams(draft: ModelDraft, current?: Record<string, unknown>) {
  return {
    ...current,
    device: draft.device,
    rules: draft.rules,
    max_visits: Number(draft.max_visits),
    max_time: Number(draft.max_time),
    num_search_threads: Number(draft.num_search_threads),
  };
}

type NumberFieldProps = {
  label: string;
  parameter: string;
  hint: string;
  value: string;
  min: number;
  max: number;
  step?: number;
  onChange: (value: string) => void;
};

function NumberField({ label, parameter, hint, value, min, max, step = 1, onChange }: NumberFieldProps) {
  const id = useId();
  return (
    <label htmlFor={id} className="flex min-w-0 flex-col gap-1 text-sm">
      <span className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5 text-[var(--text-h)]">
        {label}
        <code className={paramNameClass}>{parameter}</code>
      </span>
      <input
        id={id}
        className={inputClass}
        type="number"
        inputMode="decimal"
        min={min}
        max={max}
        step={step}
        value={value}
        onChange={(event) => onChange(event.target.value)}
      />
      <span className="text-xs leading-5 text-[var(--text)]">{hint}</span>
    </label>
  );
}

type ModelFieldsProps = {
  draft: ModelDraft;
  katago: boolean;
  onChange: (key: keyof ModelDraft, value: string) => void;
};

function ModelFields({ draft, katago, onChange }: ModelFieldsProps) {
  const nameId = useId();
  const modelId = useId();
  const deviceId = useId();
  const rulesId = useId();
  return (
    <div className="flex flex-col gap-5">
      <div className="grid gap-4 sm:grid-cols-2">
        <label htmlFor={nameId} className="flex flex-col gap-1 text-sm">
          <span className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5 text-[var(--text-h)]">
            显示名 <code className={paramNameClass}>name</code>
          </span>
          <input id={nameId} className={inputClass} value={draft.name} onChange={(event) => onChange("name", event.target.value)} placeholder="例如：DeepSeek V4" />
        </label>
        <label htmlFor={modelId} className="flex flex-col gap-1 text-sm">
          <span className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5 text-[var(--text-h)]">
            {katago ? "权重名称" : "模型 ID"} <code className={paramNameClass}>model_id</code>
          </span>
          <input
            id={modelId}
            className={inputClass}
            value={draft.model_id}
            readOnly={katago}
            onChange={(event) => onChange("model_id", event.target.value)}
            placeholder={katago ? "自动检测的 KataGo 权重" : "例如：deepseek-chat"}
          />
          <span className="text-xs leading-5 text-[var(--text)]">
            {katago ? "引擎与权重从 third_party/katago 自动检测。" : "调用模型接口时发送的模型标识。"}
          </span>
        </label>
      </div>

      {katago ? (
        <section className="rounded-lg border border-[var(--border)] bg-[var(--moss-bg)] p-4" aria-labelledby={`${deviceId}-title`}>
          <div className="mb-4 flex items-center gap-2">
            <Cpu className="size-4 text-[var(--moss)]" aria-hidden />
            <h3 id={`${deviceId}-title`} className="!mb-0 text-sm font-semibold text-[var(--text-h)]">KataGo 专属配置</h3>
          </div>
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
            <label htmlFor={deviceId} className="flex flex-col gap-1 text-sm">
              <span className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5 text-[var(--text-h)]">
                推理设备 <code className={paramNameClass}>device</code>
              </span>
              <select id={deviceId} className={inputClass} value={draft.device} onChange={(event) => onChange("device", event.target.value)}>
                <option value="NPU">Intel NPU</option>
                <option value="GPU">GPU / OpenVINO</option>
                <option value="CPU">CPU</option>
              </select>
              <span className="text-xs leading-5 text-[var(--text)]">切换设备后，下次落子使用对应引擎进程。</span>
            </label>
            <label htmlFor={rulesId} className="flex flex-col gap-1 text-sm">
              <span className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5 text-[var(--text-h)]">
                行棋规则 <code className={paramNameClass}>rules</code>
              </span>
              <input id={rulesId} className={`${inputClass} bg-[var(--code-bg)]`} value="chinese（中国规则）" readOnly />
              <span className="text-xs leading-5 text-[var(--text)]">与平台提子、禁自杀和数子结算保持一致。</span>
            </label>
            <NumberField label="搜索着数" parameter="max_visits" hint="每步最多搜索的着数，越大越强也越慢。" value={draft.max_visits} min={1} max={1_000_000} onChange={(value) => onChange("max_visits", value)} />
            <NumberField label="思考时限" parameter="max_time" hint="KataGo 单步搜索秒数上限。" value={draft.max_time} min={1} max={3600} onChange={(value) => onChange("max_time", value)} />
            <NumberField label="搜索线程" parameter="num_search_threads" hint="NPU 建议从 1 开始，按 benchmark 调整。" value={draft.num_search_threads} min={1} max={128} onChange={(value) => onChange("num_search_threads", value)} />
            <NumberField label="请求超时" parameter="timeout_sec" hint="平台等待 KataGo 回复的秒数上限。" value={draft.timeout_sec} min={1} max={3600} onChange={(value) => onChange("timeout_sec", value)} />
          </div>
        </section>
      ) : (
        <section className="rounded-lg border border-[var(--border)] bg-[var(--bg)] p-4" aria-label="LLM 推理参数">
          <h3 className="!mb-4 text-sm font-semibold text-[var(--text-h)]">LLM 推理参数</h3>
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
            <NumberField label="采样温度" parameter="temperature" hint="0–2；越低越稳定，越高越多样。" value={draft.temperature} min={0} max={2} step={0.1} onChange={(value) => onChange("temperature", value)} />
            <NumberField label="输出上限" parameter="max_tokens" hint="单次回复最多生成的 Token 数。" value={draft.max_tokens} min={1} max={1_000_000} onChange={(value) => onChange("max_tokens", value)} />
            <NumberField label="请求超时" parameter="timeout_sec" hint="等待模型接口回复的秒数上限。" value={draft.timeout_sec} min={1} max={3600} onChange={(value) => onChange("timeout_sec", value)} />
          </div>
        </section>
      )}
    </div>
  );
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
  const endpointProvider = selected?.provider ?? form.provider;
  const katagoEndpoint = isKatago(endpointProvider);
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
      const payload = {
        name: form.name,
        provider: form.provider,
        base_url: katagoEndpoint ? "third_party/katago" : form.base_url,
        api_key: form.api_key,
      };
      if (selectedId === null) {
        const created = await api.endpoints.create(payload);
        setEndpoints((prev) => [...prev, created]);
        setSelectedId(created.id);
        flash("endpoint", `已创建接口「${created.name}」`);
      } else {
        const updated = await api.endpoints.update(selectedId, {
          name: payload.name,
          provider: payload.provider,
          base_url: payload.base_url,
          api_key: payload.api_key.trim() ? payload.api_key : undefined,
        });
        if (!updated) throw new Error("接口不存在");
        setEndpoints((prev) => prev.map((item) => item.id === updated.id ? updated : item));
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
    const invalid = validateDraft(freshModel, katagoEndpoint);
    if (invalid) {
      setError(invalid);
      return;
    }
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
        extra_params: katagoEndpoint ? katagoExtraParams(freshModel) : undefined,
      });
      flash("add", `已添加模型「${freshModel.name || freshModel.model_id}」`);
      setFreshModel(emptyModel());
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "添加模型失败");
    } finally {
      setBusyKey(null);
    }
  };

  const saveModel = async (model: ModelConfig) => {
    const draft = drafts[model.id];
    if (!draft) return;
    const katago = isKatago(model.provider);
    const invalid = validateDraft(draft, katago);
    if (invalid) {
      setError(invalid);
      return;
    }
    setBusyKey(`model-${model.id}`);
    setError(null);
    setNotice(null);
    try {
      await api.models.update(model.id, {
        name: draft.name,
        model_id: draft.model_id,
        temperature: Number(draft.temperature),
        max_tokens: Number(draft.max_tokens),
        timeout_sec: Number(draft.timeout_sec),
        extra_params: katago ? katagoExtraParams(draft, model.extra_params ?? {}) : undefined,
      });
      await refresh();
      flash(`model-${model.id}`, `已保存模型「${draft.name || draft.model_id}」`);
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
      <header className="mx-auto flex w-full max-w-7xl flex-wrap items-end justify-between gap-4 border-b border-[var(--border)] px-5 pb-6 pt-8 sm:px-8">
        <div>
          <p className="eyebrow">Model Registry</p>
          <h1 className="!mb-1 mt-2 text-3xl">模型配置</h1>
          <p className="text-sm opacity-80">一个接口可以挂多个模型。开局时选择其中一个，整局锁定。</p>
        </div>
        <Link to="/" className="inline-flex items-center gap-2 rounded-lg border border-[var(--border)] bg-[var(--panel)] px-4 py-2 text-sm text-[var(--text-h)] hover:border-[var(--accent-border)]">
          <ArrowLeft className="size-4" aria-hidden />
          返回首页
        </Link>
      </header>

      <div className="mx-auto grid w-full max-w-7xl gap-6 p-5 sm:p-8 lg:grid-cols-[minmax(0,240px)_minmax(0,1fr)]">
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
                  <span className="mt-0.5 block text-xs opacity-75">{endpoint.models.length} 个模型</span>
                </button>
              </li>
            ))}
          </ul>
        </aside>

        <section className="rounded-xl border border-[var(--border)] bg-[var(--panel)] p-5">
          {error ? (
            <p role="alert" className="mb-4 rounded-lg border border-red-300/50 bg-red-500/10 px-3 py-2 text-sm text-red-800">{error}</p>
          ) : null}
          {notice ? (
            <p role="status" className="mb-4 rounded-lg border border-emerald-600/30 bg-emerald-600/10 px-3 py-2 text-sm text-emerald-900">{notice}</p>
          ) : null}
          <div className="grid gap-4 sm:grid-cols-2">
            <label className="flex flex-col gap-1 text-sm">
              <span className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5 text-[var(--text-h)]">接口名称 <code className={paramNameClass}>name</code></span>
              <input className={inputClass} value={form.name} onChange={(event) => setEndpointField("name", event.target.value)} />
            </label>
            <label className="flex flex-col gap-1 text-sm">
              <span className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5 text-[var(--text-h)]">供应商标签 <code className={paramNameClass}>provider</code></span>
              <input className={inputClass} value={form.provider} onChange={(event) => setEndpointField("provider", event.target.value)} placeholder="katago / openai / deepseek" />
            </label>
            <label className="flex flex-col gap-1 text-sm sm:col-span-2">
              <span className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5 text-[var(--text-h)]">
                {katagoEndpoint ? "KataGo 安装目录" : "接口地址"} <code className={paramNameClass}>base_url</code>
              </span>
              <input
                className={`${inputClass} ${katagoEndpoint ? "bg-[var(--code-bg)]" : ""}`}
                value={katagoEndpoint ? "third_party/katago" : form.base_url}
                readOnly={katagoEndpoint}
                onChange={(event) => setEndpointField("base_url", event.target.value)}
                placeholder={katagoEndpoint ? "third_party/katago" : "https://api.example.com/v1"}
              />
              {katagoEndpoint ? <span className="text-xs text-[var(--text)]">本地引擎路径自动检测，无需填写 API 密钥。</span> : null}
            </label>
            {!katagoEndpoint ? (
              <label className="flex flex-col gap-1 text-sm sm:col-span-2">
                <span className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5 text-[var(--text-h)]">密钥 <code className={paramNameClass}>api_key</code></span>
                {maskedKey ? <span className="text-xs opacity-75">已保存：{maskedKey}（留空表示不修改）</span> : null}
                <input className={inputClass} type="password" value={form.api_key} onChange={(event) => setEndpointField("api_key", event.target.value)} autoComplete="new-password" />
              </label>
            ) : null}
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
            <div className="mt-8 flex flex-col gap-4">
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <h2 className="!mb-0 text-lg">该接口下的模型</h2>
                <p className="text-xs text-[var(--text)]">参数在创建对局时锁定，修改只影响新对局。</p>
              </div>
              {selected.models.map((model) => {
                const draft = drafts[model.id] ?? draftFromModel(model);
                return (
                  <article key={model.id} className="rounded-lg border border-[var(--border)] bg-[var(--bg)] p-4">
                    <ModelFields draft={draft} katago={isKatago(model.provider)} onChange={(key, value) => setModelField(model.id, key, value)} />
                    <div className="mt-4 flex flex-wrap gap-2 border-t border-[var(--border)] pt-4">
                      <button type="button" className={btnBase} disabled={busy} onClick={() => void saveModel(model)}>
                        {busyKey === `model-${model.id}` ? "保存中…" : savedKey === `model-${model.id}` ? "已保存" : "保存模型"}
                      </button>
                      {!isKatago(model.provider) ? (
                        <button type="button" className={`${btnBase} border border-[var(--border)]`} aria-label={`测试模型 ${model.name}`} disabled={busy} onClick={() => void testModel(model.id)}>
                          <PlugZap className="size-4" aria-hidden />
                          测试连接
                        </button>
                      ) : null}
                      <button type="button" className={`${btnBase} border border-red-300/50 text-red-700`} aria-label={`删除模型 ${model.name}`} disabled={busy} onClick={() => void removeModel(model)}>
                        <Trash2 className="size-4" aria-hidden />
                        删除
                      </button>
                    </div>
                  </article>
                );
              })}
              {katagoEndpoint ? (
                <p className="rounded-lg border border-dashed border-[var(--border)] bg-[var(--moss-bg)] px-4 py-3 text-sm">
                  KataGo 使用自动检测的本地引擎与权重，无需添加多个模型。
                </p>
              ) : (
                <article className="rounded-lg border border-dashed border-[var(--border)] bg-[var(--bg)] p-4">
                  <h3 className="!mb-4 text-sm font-semibold text-[var(--text-h)]">添加模型</h3>
                  <ModelFields draft={freshModel} katago={false} onChange={(key, value) => setFreshModel((prev) => ({ ...prev, [key]: value }))} />
                  <button type="button" className={`${btnBase} mt-4 bg-[var(--accent)] text-white`} disabled={busy || !freshModel.model_id.trim()} onClick={() => void addModel()}>
                    {busyKey === "add" ? <Loader2 className="size-4 animate-spin" /> : <Plus className="size-4" />}
                    {busyKey === "add" ? "添加中…" : "添加模型"}
                  </button>
                </article>
              )}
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
