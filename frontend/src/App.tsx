import { useState } from "react";
import { BrowserRouter, Link, Route, Routes, useNavigate } from "react-router-dom";

import NewGameModal from "./components/NewGameModal";
import ModelsPage from "./pages/ModelsPage";
import ArenaPage from "./pages/ArenaPage";
import DashboardPage from "./pages/DashboardPage";
import HistoryPage from "./pages/HistoryPage";
import ReplayPage from "./pages/ReplayPage";

function HomePage() {
  const [open, setOpen] = useState(false);
  const navigate = useNavigate();
  return (
    <main className="min-h-screen flex flex-col items-center justify-center gap-4 p-6 text-center">
      <h1 className="text-2xl font-semibold text-gray-900 dark:text-gray-100">LLM Go Arena</h1>
      <p className="max-w-md text-gray-600 dark:text-gray-400">
        与中国规则围棋对弈，对手由大语言模型驱动。
      </p>
      <div className="mt-2 flex flex-wrap items-center justify-center gap-3">
        <button
          type="button"
          onClick={() => setOpen(true)}
          className="rounded-lg border border-[var(--accent-border)] bg-[var(--accent)] px-4 py-2 text-sm font-medium text-white"
        >
          新开局
        </button>
        <Link
          to="/models"
          className="rounded-lg border border-[var(--accent-border)] bg-[var(--accent-bg)] px-4 py-2 text-sm font-medium text-[var(--text-h)]"
        >
          模型配置
        </Link>
        <Link
          to="/history"
          className="rounded-lg border border-[var(--accent-border)] bg-[var(--accent-bg)] px-4 py-2 text-sm font-medium text-[var(--text-h)]"
        >
          对局历史
        </Link>
        <Link
          to="/dashboard"
          className="rounded-lg border border-[var(--accent-border)] bg-[var(--accent-bg)] px-4 py-2 text-sm font-medium text-[var(--text-h)]"
        >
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
        <Route path="/" element={<HomePage />} />
        <Route path="/models" element={<ModelsPage />} />
        <Route path="/play/:id" element={<ArenaPage />} />
        <Route path="/history" element={<HistoryPage />} />
        <Route path="/dashboard" element={<DashboardPage />} />
        <Route path="/replay/:id" element={<ReplayPage />} />
      </Routes>
    </BrowserRouter>
  );
}

export default App;