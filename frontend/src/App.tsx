import { useState } from "react";
import { BrowserRouter, Link, NavLink, Outlet, Route, Routes, useLocation, useNavigate } from "react-router-dom";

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
        <Link to="/" className="brand">
          <strong>棋坪</strong>
          <span>LLM Go</span>
        </Link>
        <nav className="nav-links">
          <NavLink to="/" end>首页</NavLink>
          <NavLink to="/history">历史</NavLink>
          <NavLink to="/dashboard">看板</NavLink>
          <NavLink to="/models">模型</NavLink>
        </nav>
        {location.pathname !== "/" ? (
          <button type="button" className="back-link" onClick={() => navigate(-1)}>
            返回
          </button>
        ) : null}
      </header>
      <div className={lockPage ? "flex min-h-0 flex-1 flex-col overflow-hidden" : undefined}>
        <Outlet />
      </div>
    </div>
  );
}

function HomePage() {
  const [open, setOpen] = useState(false);
  const navigate = useNavigate();
  return (
    <main className="mx-auto flex min-h-[calc(100svh-72px)] max-w-5xl flex-col justify-center gap-8 px-6 py-16">
      <p className="text-xs tracking-[0.28em] text-[var(--accent)]">CHINESE RULES · MODEL ARENA</p>
      <h1 className="!m-0 max-w-xl text-5xl leading-tight">让模型在棋盘上证明它懂围棋。</h1>
      <p className="max-w-lg text-base leading-7">
        中国规则人机对弈，记录每一次犯规与重试，并横向比较不同模型的棋力与守规能力。
      </p>
      <div className="flex flex-wrap gap-3">
        <button
          type="button"
          onClick={() => setOpen(true)}
          className="rounded-full bg-[var(--accent)] px-5 py-2.5 text-sm font-medium text-[#fffaf4]"
        >
          新开局
        </button>
        <Link to="/models" className="rounded-full border border-[var(--border)] bg-[var(--panel)] px-5 py-2.5 text-sm text-[var(--text-h)]">
          模型配置
        </Link>
        <Link to="/history" className="rounded-full border border-[var(--border)] bg-[var(--panel)] px-5 py-2.5 text-sm text-[var(--text-h)]">
          对局历史
        </Link>
        <Link to="/dashboard" className="rounded-full border border-[var(--border)] bg-[var(--panel)] px-5 py-2.5 text-sm text-[var(--text-h)]">
          多模型看板
        </Link>
      </div>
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