import { BrowserRouter, Link, Route, Routes } from "react-router-dom";

import ModelsPage from "./pages/ModelsPage";

function HomePage() {
  return (
    <main className="min-h-screen flex flex-col items-center justify-center gap-4 p-6 text-center">
      <h1 className="text-2xl font-semibold text-gray-900 dark:text-gray-100">LLM Go Arena</h1>
      <p className="max-w-md text-gray-600 dark:text-gray-400">
        与中国规则围棋对弈，对手由大语言模型驱动。
      </p>
      <p className="text-sm text-gray-500">
        棋盘与对局界面将在后续任务中实现。
      </p>
      <Link
        to="/models"
        className="mt-2 rounded-lg border border-[var(--accent-border)] bg-[var(--accent-bg)] px-4 py-2 text-sm font-medium text-[var(--text-h)]"
      >
        模型配置
      </Link>
    </main>
  );
}

function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/" element={<HomePage />} />
        <Route path="/models" element={<ModelsPage />} />
      </Routes>
    </BrowserRouter>
  );
}

export default App;