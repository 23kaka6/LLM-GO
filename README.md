# LLM Go Arena

本地网页应用：与中国规则围棋对弈，对手由大语言模型驱动。

## 开发环境

### 后端

在 `backend` 目录下：

```bash
uvicorn app.main:app --reload --port 8000
```

`backend/app/main.py` 将在后续任务中创建，目前尚无法启动后端服务。

### 前端

在 `frontend` 目录下：

```bash
npm run dev
```

开发服务器默认端口为 5173；`/api` 请求会代理到 `http://127.0.0.1:8000`。