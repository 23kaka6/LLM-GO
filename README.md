# LLM Go Arena

本地网页应用：与中国规则围棋对弈，对手由大语言模型驱动。

API 密钥只保存在本地 SQLite 数据库 `backend/data/llmgo.db`（模型配置，以及开局时写入的对局快照）。接口只返回掩码，前端不保存密钥。

## 开发环境

先启动后端，再启动前端。

### 后端

在 `backend` 目录下：

```bash
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

### 前端

在 `frontend` 目录下：

```bash
npm run dev -- --host 127.0.0.1 --port 5173
```

打开 `http://127.0.0.1:5173/`。`/api` 请求会代理到 `http://127.0.0.1:8000`。
