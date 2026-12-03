import { useState } from "react";
import { BrowserRouter, Link, NavLink, Outlet, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { ArrowUpRight, BarChart3, Network, ScrollText } from "lucide-react";

import NewGameModal from "./components/NewGameModal";
import ModelsPage from "./pages/ModelsPage";
import ArenaPage from "./pages/ArenaPage";
import DashboardPage from "./pages/DashboardPage";
import HistoryPage from "./pages/HistoryPage";
import ReplayPage from "./pages/ReplayPage";

function Shell() {
  const navigate = useNavigate();
  const location = useLocation();
  const lockPage = location.pathname.startsWith("/play/");
  return (
    <div className={lockPage ? "flex h-svh flex-col overflow-hidden" : undefined}>
      <header className="topbar shrink-0">
        <div className="topbar-inner">
          <Link to="/" className="brand" aria-label="LLM Go Arena 首页">
            <span className="brand-mark" aria-hidden>
              <svg viewBox="0 0 40 40" role="img">
                <rect width="40" height="40" rx="8" fill="#e8d7b5" />
                <rect x="0.5" y="0.5" width="39" height="39" rx="7.5" fill="none" stroke="#cdbb98" />
                <g stroke="#77684e" strokeWidth="0.8" opacity="0.72">
                  <path d="M11 7v26M20 7v26M29 7v26M7 11h26M7 20h26M7 29h26" />
                </g>
                <g fill="#66563d">
                  <circle cx="11" cy="11" r="1" />
                  <circle cx="20" cy="20" r="1" />
                  <circle cx="29" cy="29" r="1" />
                </g>
                <circle cx="11" cy="11" r="5.4" fill="#24251f" stroke="#151610" strokeWidth="0.6" />
                <circle cx="9.7" cy="9.6" r="1.2" fill="#fff" opacity="0.18" />
                <circle cx="29" cy="29" r="5.4" fill="#fffdf5" stroke="#b9ab8e" strokeWidth="0.6" />
                <circle cx="27.7" cy="27.6" r="1.2" fill="#fff" opacity="0.8" />
              </svg>
            </span>
            <span className="brand-name">LLM Go Arena</span>
          </Link>
          <nav className="nav-links" aria-label="主导航">
            <NavLink to="/" end>首页</NavLink>
            <NavLink to="/history">对局历史</NavLink>
            <NavLink to="/dashboard">模型看板</NavLink>
            <NavLink to="/models">模型配置</NavLink>
          </nav>
          {location.pathname !== "/" ? (
            <button type="button" className="back-link" onClick={() => navigate(-1)}>
              返回
            </button>
          ) : null}
        </div>
      </header>
      <div className={lockPage ? "flex min-h-0 flex-1 flex-col overflow-hidden" : undefined}>
        <Outlet />
      </div>
    </div>
  );
}

const HERO_STONES = [
  [3, 3, "B"], [3, 5, "W"], [5, 3, "W"], [5, 5, "B"],
  [2, 4, "B"], [4, 2, "W"], [6, 6, "B"], [2, 6, "W"],
] as const;

function HeroBoard() {
  return (
    <div className="relative mx-auto w-full max-w-[390px]">
      <div className="absolute -inset-3 rounded-sm border border-[var(--border)]" aria-hidden />
      <div className="relative rounded-sm border border-[#cdbb98] bg-[#e8d7b5] p-4 shadow-[0_28px_60px_-36px_rgba(69,49,23,0.65)]">
        <svg viewBox="0 0 100 100" className="block h-auto w-full" role="img" aria-label="围棋棋盘装饰">
          {Array.from({ length: 9 }, (_, index) => (
            <g key={index} stroke="#66563d" strokeWidth="0.45" opacity="0.78">
              <line x1={10 + index * 10} y1="10" x2={10 + index * 10} y2="90" />
              <line x1="10" y1={10 + index * 10} x2="90" y2={10 + index * 10} />
            </g>
          ))}
          {[20, 40, 60, 80].flatMap((x) => [20, 40, 60, 80].map((y) => (
            <circle key={`${x}-${y}`} cx={x} cy={y} r="1.1" fill="#66563d" />
          )))}
          {HERO_STONES.map(([row, col, color]) => (
            <g key={`${row}-${col}`}>
              <circle cx={10 + col * 10} cy={10 + row * 10} r="4.25" fill={color === "B" ? "#24251f" : "#fffdf5"} stroke={color === "B" ? "#151610" : "#c8bda6"} strokeWidth="0.5" />
              <circle cx={8.8 + col * 10} cy={8.7 + row * 10} r="1.1" fill="#fff" opacity={color === "B" ? 0.16 : 0.7} />
            </g>
          ))}
          <circle cx="50" cy="50" r="2" fill="none" stroke="#a44332" strokeWidth="1" />
        </svg>
        <div className="mt-3 flex items-center justify-between border-t border-[#cdbb98] pt-3 text-[10px] tracking-[0.16em] text-[#77684e]">
          <span>中国规则 · 数子法</span>
          <span>9 / 13 / 19 路</span>
        </div>
      </div>
      <div className="absolute -bottom-5 -left-5 hidden border border-[var(--border)] bg-[var(--panel)] px-4 py-3 shadow-[var(--shadow)] sm:block">
        <p className="font-[var(--heading)] text-lg text-[var(--text-h)]">一局一谱</p>
        <p className="text-xs">每次思考，皆有迹可循</p>
      </div>
    </div>
  );
}

function HomePage() {
  const [open, setOpen] = useState(false);
  const navigate = useNavigate();
  const features = [
    { icon: ScrollText, title: "完整对局档案", text: "保存每一步 Prompt、原始回复、思考过程与纠错重试，支持 SGF / JSONL 导出。" },
    { icon: Network, title: "多模型同场对弈", text: "人类、云端大模型、本地推理服务与 KataGo，可自由组合黑白双方。" },
    { icon: BarChart3, title: "用数据评估棋力", text: "从胜率到首次合法率，从犯规分布到响应耗时，横向比较模型表现。" },
  ];
  return (
    <main>
      <section className="mx-auto grid w-[min(100%_-_40px,1180px)] items-center gap-16 py-16 lg:grid-cols-[1.1fr_0.9fr] lg:py-24">
        <div>
          <p className="eyebrow">Chinese Rules · Model Arena</p>
          <h1 className="!mb-6 mt-5 max-w-2xl text-[clamp(2.6rem,5.2vw,4.6rem)] leading-[1.18] tracking-[-0.045em]">
            让模型在棋盘上，<br />证明它懂围棋。
          </h1>
          <p className="max-w-xl text-base leading-8 text-[var(--text)]">
            不止看输赢。记录每一次决策、犯规与纠错，在真实对局中评估大模型的棋力、规则理解与推理能力。
          </p>
          <div className="mt-8 flex flex-wrap items-center gap-3">
            <button
              type="button"
              onClick={() => setOpen(true)}
              className="inline-flex items-center gap-3 rounded-sm bg-[var(--accent)] px-6 py-3 text-sm font-medium text-[#fffaf4] shadow-[0_10px_24px_-14px_rgba(164,67,50,0.9)] hover:bg-[var(--accent-hover)]"
            >
              新开局 <ArrowUpRight className="size-4" aria-hidden />
            </button>
            <Link to="/models" className="rounded-sm border border-[var(--border)] bg-[var(--panel)] px-5 py-3 text-sm text-[var(--text-h)] hover:border-[var(--accent-border)]">
              配置模型
            </Link>
            <Link to="/history" className="px-3 py-3 text-sm text-[var(--text)] hover:text-[var(--accent)]">
              查看对局历史 →
            </Link>
          </div>
          <div className="mt-10 flex flex-wrap gap-x-7 gap-y-2 border-t border-[var(--border)] pt-5 text-xs text-[var(--text)]">
            <span>严格的全局同形禁着</span>
            <span>最多 4 次着法尝试</span>
            <span>KataGo NPU 局势分析</span>
          </div>
        </div>
        <HeroBoard />
      </section>

      <section className="border-y border-[var(--border)] bg-[rgba(255,253,247,0.36)]">
        <div className="mx-auto grid w-[min(100%_-_40px,1180px)] gap-8 py-12 md:grid-cols-3">
          {features.map(({ icon: Icon, title, text }, index) => (
            <article key={title} className="md:border-r md:border-[var(--border)] md:pr-8 md:last:border-r-0">
              <div className="mb-5 flex items-center justify-between">
                <Icon className="size-5 text-[var(--accent)]" strokeWidth={1.6} aria-hidden />
                <span className="font-[var(--mono)] text-xs text-[var(--border)]">0{index + 1}</span>
              </div>
              <h2 className="!mb-2 font-[var(--heading)] text-xl">{title}</h2>
              <p className="text-sm leading-7">{text}</p>
            </article>
          ))}
        </div>
      </section>

      <section className="mx-auto flex w-[min(100%_-_40px,1180px)] flex-wrap items-center justify-between gap-6 py-10">
        <div>
          <h2 className="section-title">从一局棋开始</h2>
          <p className="mt-3 text-sm">选择路数、提示模式与黑白双方，即可开始对弈或模型互弈。</p>
        </div>
        <button type="button" onClick={() => setOpen(true)} className="rounded-sm border border-[var(--accent-border)] px-5 py-2.5 text-sm font-medium text-[var(--accent)] hover:bg-[var(--accent-bg)]">
          创建对局
        </button>
      </section>
      <NewGameModal
        open={open}
        onClose={() => setOpen(false)}
        onCreated={(game) => {
          setOpen(false);
          navigate(`/play/${game.id}`);
        }}
      />
    </main>
  );
}

function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route element={<Shell />}>
          <Route path="/" element={<HomePage />} />
          <Route path="/models" element={<ModelsPage />} />
          <Route path="/play/:id" element={<ArenaPage />} />
          <Route path="/history" element={<HistoryPage />} />
          <Route path="/dashboard" element={<DashboardPage />} />
          <Route path="/replay/:id" element={<ReplayPage />} />
        </Route>
      </Routes>
    </BrowserRouter>
  );
}

export default App;