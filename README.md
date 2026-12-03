# LLM Go Arena

本地网页应用：按中国规则下围棋。黑白双方都可以是人类，也可以是 OpenAI 兼容的大模型，或本机 KataGo（Intel NPU / GPU / CPU）。每一步的提示词、原始回复、思考过程、犯规与重试都会记下来，供复盘和后续训练使用。

密钥只存在本地数据库里（默认 SQLite `backend/data/llmgo.db`，也可改用 MySQL）。接口只返回掩码，前端不保存密钥。

> KataGo 引擎、权重和预编译包不纳入版本库。克隆后按「部署 KataGo」放到 `third_party/katago/`。

## 界面预览

| 首页 | 实时对弈 |
| --- | --- |
| ![首页](docs/images/home.png) | ![19 路对弈](docs/images/arena.png) |

| 模型配置 | 多模型看板 |
| --- | --- |
| ![模型配置](docs/images/models.png) | ![多模型看板](docs/images/dashboard.png) |

| 对局历史 |
| --- |
| ![对局历史](docs/images/history.png) |

## 功能

- 9 / 13 / 19 路中国规则：提子、禁自杀、全局同形禁着。默认贴目 9 路 5.5、13 路与 19 路 7.5。双方连续停一手后进入点目，点击棋子标记整块死子，再按数子法结算。
- 终局结果显示胜负和子数差。点目为「白胜 3.25 子（6.5 目）」这种写法（子数 = 目数差 ÷ 2，白方目数含贴目）；认输为「黑中盘胜（白认输）」；三次纠错后仍非法则「白胜（黑违规判负）」。
- 黑白双方各自选择人类或模型，支持人机对弈和模型互弈。历史列表记录双方，可按任一方的模型筛选。
- OpenAI 兼容接口，可接云端模型或 vLLM、Ollama 等本地服务。一个接口下可以挂多个模型。请求默认走流式输出；若系统代理在 TLS 阶段断开，会自动改为直连并记住该主机。
- 每步最多 4 次尝试（首次 + 3 次纠错）。记录提示词、原始回复、思考过程、犯规类型和耗时。超时、断连、认证失败等接口错误单独记录，不计入犯规，也不占用重试次数。
- 对局进行中可以停一手、悔棋、认输。右侧「查看局势」用 KataGo 的 `kata-raw-nn` 估计胜率、领先目数和归属，并在棋盘上标出预计空点和可能被吃的棋子；面板在侧栏，不缩小棋盘。KataGo 不可用时退回为按当前棋子数子。
- 历史筛选、逐手复盘、SGF / JSONL 导出。看板汇总胜率、首次合法率、犯规分布、平均重试和耗时。
- 模型回复需在最后一行给出 `MOVE: <坐标|PASS|RESIGN>`。开局时锁定模型、地址和参数；若之后在页面更换了 API 密钥，进行中的对局会使用新密钥。

## 技术栈与项目结构

- 前端：React 19、TypeScript、Vite 8、Tailwind CSS 3、React Router 7、Recharts
- 后端：Python 3.12+、FastAPI、uvicorn、httpx、aiosqlite / aiomysql、Pydantic v2
- 规则引擎：纯 Python `backend/go_engine`，不依赖 Web 框架或数据库
- 存储：默认 SQLite；`DB_BACKEND=mysql` 时使用 MySQL 8。数据库文件和运行产物不入库
- 评测：pytest，以及基于真实对局错误的回归集与提示词优化 Agent（`backend/harness`）
- 围棋引擎：KataGo ONNX Runtime + OpenVINO，位于 `third_party/katago/`

```text
llmgo/
├── README.md / LICENSE / .gitignore
├── backend/
│   ├── app/
│   │   ├── main.py              # FastAPI 入口、CORS、静态托管
│   │   ├── routers/             # models / endpoints / games / dashboard
│   │   ├── game_service.py      # 对局状态机、重试、悔棋、点目、SSE、导出
│   │   ├── llm_client.py        # OpenAI 兼容客户端（默认流式，代理失败可直连）
│   │   ├── katago_gtp.py        # 本地 KataGo GTP 进程与局势估计
│   │   ├── config.py            # SQLite / MySQL
│   │   └── database.py / model_service.py / schemas.py / stats.py
│   ├── go_engine/               # 中国规则、GTP 坐标、提示词、SGF
│   ├── harness/                 # 回归数据集、评测、提示词优化 Agent
│   ├── tests/                   # pytest
│   ├── requirements.txt
│   └── pytest.ini
├── frontend/
│   └── src/
│       ├── api/                 # REST 与 SSE
│       ├── components/          # 棋盘、着法、新开局
│       ├── lib/                 # 棋盘几何、复盘、胜负文案
│       └── pages/               # 首页、对弈、历史、复盘、看板、模型
├── docs/images/                 # README 截图
└── third_party/katago/          # 引擎、配置、权重与发布包（大文件不入库）
```

调用链：浏览器 → Vite `/api` 代理 → FastAPI → `game_service` → `go_engine` + SQLite/MySQL。模型落子走 `llm_client`，KataGo 落子和局势估计走 `katago_gtp`。存在 `frontend/dist` 时，后端直接托管页面。

## 快速开始

### 环境

- Python 3.12 或 3.13
- Node.js 20.19+
- 使用 KataGo NPU 时：Windows 11 x64、带 NPU 的 Intel Core Ultra，以及 Intel NPU 驱动

### 数据库

默认 SQLite，不用额外配置。改用 MySQL 8 时，在启动后端前设置：

```powershell
$env:DB_BACKEND = "mysql"
$env:MYSQL_HOST = "127.0.0.1"
$env:MYSQL_PORT = "3306"
$env:MYSQL_USER = "root"
$env:MYSQL_PASSWORD = "<只在本机环境中填写>"
$env:MYSQL_DATABASE = "llmgo"
```

后端会按需建库建表，不会把已有 SQLite 数据自动迁过去。密码只从环境变量读取。变量示例见 `backend/.env.example`。测试继续使用各自的临时 SQLite。

### 开发模式

后端不在 8000 端口时，先设置 `$env:API_PROXY_TARGET = "http://127.0.0.1:8001"`。

终端 1，后端：

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

终端 2，前端：

```powershell
cd frontend
npm install
npm run dev -- --host 127.0.0.1 --port 5173
```

打开 `http://127.0.0.1:5173/`。前端 `/api` 代理到 `http://127.0.0.1:8000`。

### 单进程

```powershell
cd frontend
npm install
npm run build
cd ..\backend
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

然后访问 `http://127.0.0.1:8000/`。

### 使用

1. **模型**：打开「模型配置」。KataGo 引擎和权重齐全时，启动后端会自动加入 `KataGo NPU`。KataGo 可设置设备（NPU / GPU / CPU）、搜索着数、思考时限、搜索线程和超时。其他模型先新建接口（供应商、Base URL、密钥），再在接口下添加模型。编辑时密钥留空表示不改。
2. **开局**：首页「新开局」。选择路数、贴目、提示模式（棋盘与历史 / 仅历史），以及黑白双方。
3. **对弈**：点击交叉点落子。可停一手、悔棋、认输，或在侧栏查看局势。连续停一手后进入点目；确认结算，或选择继续对弈。
4. **复盘**：「历史」筛选并导出 SGF / JSONL；「复盘」逐手查看提示词、思考和失败重试；「看板」按路数、提示模式、是否含悔棋、是否只看完赛对局对比模型。

## 部署 KataGo

使用 KataGo 的 Windows x64 预编译包（ONNX Runtime + OpenVINO）。引擎与配置放在 `third_party/katago/`，发布包放在 `packages/`，权重放在 `models/`。

### 1. 硬件与驱动

- Intel Core Ultra（Meteor Lake / Lunar Lake / Arrow Lake）内置 NPU，Windows 11 x64。
- 安装 [Intel NPU 驱动](https://www.intel.com/content/www/us/en/download/794734/intel-npu-driver-windows.html)，并在「任务管理器 → 性能 → NPU」确认设备正常。
- 没有 NPU 时，在模型配置里把设备改成 GPU 或 CPU。

### 2. 安装引擎与权重

```text
third_party/katago/
├── katago.exe
├── default_gtp.cfg
├── onnxruntime.dll / openvino.dll / openvino_*_plugin.dll / 其他随包 DLL
├── packages/katago-v1.18.1-onnx-openvino2026.2.1-windows-x64.zip
├── models/kata1-tf3-b11c768-s12382M-d6533M.bin.gz
└── katago_ov_cache/          # 首次运行后生成，不入库
```

- 把 `packages/` 里的 zip 解压到 `third_party/katago/`，让 `katago.exe`、配置和全部 DLL 留在同一目录。
- 权重从 [KataGo 分布式训练站](https://katagotraining.org/) 下载到 `models/`。本仓库默认使用 `kata1-tf3-b11c768-s12382M-d6533M`。
- 自行下载预编译包时，选择文件名含 `onnx-openvino` 的 Windows x64 版本（[KataGo Releases](https://github.com/lightvector/KataGo/releases) 或 [OpenVINO 构建](https://github.com/Looong01/KataGo-Multi-backends/releases)）。引擎必须和随包 DLL 配套。

### 3. 验证

在项目根目录：

```powershell
cd third_party\katago
.\katago.exe version
.\katago.exe benchmark -model models\kata1-tf3-b11c768-s12382M-d6533M.bin.gz -config default_gtp.cfg -override-config "onnxProvider=openvino,onnxOpenVINODeviceType=NPU,onnxOpenVINOCacheDir=katago_ov_cache"
```

首次运行会把网络编译到 NPU，`katago_ov_cache` 会缓存结果。若出现卡死或 `ZE_RESULT_ERROR_DEVICE_LOST`，先更新驱动并重启，再用固定线程重试（例如 `-threads 1`）。不要把 `nnMaxBatchSize` 设为 `1`，v1.18.1 的配置说明指出这会给出错误的 NPU 结果。

### 4. 本项目如何调用

`backend/app/katago_gtp.py` 在 `katago.exe`、权重和 `default_gtp.cfg` 都存在时启动常驻 GTP 进程。NPU、GPU、CPU 各用一个进程：

```text
katago.exe gtp
  -model <项目根目录>\third_party\katago\models\kata1-tf3-b11c768-s12382M-d6533M.bin.gz
  -config <项目根目录>\third_party\katago\default_gtp.cfg
  -override-config "onnxProvider=openvino,onnxOpenVINODeviceType=NPU,onnxOpenVINOCacheDir=katago_ov_cache,logSearchInfo=false"
```

- 默认每步 `maxVisits 100`、`maxTime 15`、`numSearchThreads 1`，规则为中国规则。这些值保存在模型的 `extra_params` 里，开局时写入对局快照，只影响新对局。
- 「查看局势」重放当前棋谱后发送 `kata-raw-nn 0`，不做搜索。返回值从白方视角换算成黑方胜率、黑方领先目数和每个点的归属。
- 更换引擎或权重的路径时，改 `katago_gtp.py` 顶部的路径常量。

CPU 设备使用 `onnxProvider=cpu`。核显与 NPU 混用可参考 `third_party/katago/default_gtp.cfg` 的 ONNX 章节（`numNNServerThreadsPerModel` 与按线程指定设备）。从源码构建可参考 [KataGo Compiling.md](https://github.com/lightvector/KataGo/blob/master/Compiling.md) 的 ONNX 部分，以及 [Intel NPU/GPU 支持 PR #1171](https://github.com/lightvector/KataGo/pull/1171)。

## 回归评测与提示词优化

Harness 复用现有 pytest、OpenAI 兼容客户端和真实对局，不另起服务。

1. 从未悔棋的犯规着法还原落子前棋盘，保存原始提示词、错误类型，以及后来的合法着法。
2. 调用被测模型，用规则引擎判断合法性，统计首次合法率、参考着法命中率、规则错误、接口错误、延迟和 Token。
3. Agent 按错误聚类生成候选提示词，在训练集排序、验证集复核。结果写到 `harness-data/optimization/`，不会自动改线上提示词。

在 `backend/` 下：

```powershell
python -m harness.cli build --output harness-data/regression.jsonl --limit 500

$env:HARNESS_BASE_URL = "http://127.0.0.1:8000/v1"
$env:HARNESS_MODEL = "<model-id>"
$env:HARNESS_API_KEY = "<api-key>"
python -m harness.cli run --dataset harness-data/regression.jsonl --output harness-data/baseline.json

python -m harness.agent --dataset harness-data/regression.jsonl --output harness-data/optimization
```

`pytest -m live` 只有设置 `HARNESS_LIVE=1` 才会访问真实模型。确认 `best-prompt.json` 后再手工把 `system_prompt` 合入 `backend/go_engine/prompting.py`。

## 数据与隐私

- 密钥、接口、模型、对局和每步尝试都在本地 SQLite 或所配置的 MySQL 中。数据库文件与 Harness 产物不入库。
- 列表和详情接口只返回掩码密钥。
- 进行中的对局使用开局时的模型、地址和参数；API 密钥按当前模型配置实时读取。
- 模型请求默认 `stream: true`。系统代理导致连接失败时，同一请求会直连重试一次。
- `api_error` 不计入守规犯规，也不消耗 3 次纠错额度。失败提示里的耗时是这次请求的实际用时。

## 接口

基础路径 `/api`，除 SSE 和导出外均为 JSON。

### 模型

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/models` | 未删除的模型，密钥已掩码 |
| POST | `/api/models` | 新建。必填 `name`、`provider`、`base_url`、`api_key`、`model_id`；可选 `temperature`、`max_tokens`、`timeout_sec`、`extra_params` |
| PUT | `/api/models/{id}` | 部分更新。省略 `api_key` 表示不修改 |
| DELETE | `/api/models/{id}` | 软删除，204 |
| POST | `/api/models/{id}/test` | 连通性。`{ latency_ms, error }` |

### 接口配置

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/endpoints` | 接口及其模型 |
| POST | `/api/endpoints` | 新建。`name`、`provider`、`base_url`、`api_key` |
| PUT | `/api/endpoints/{id}` | 部分更新 |
| DELETE | `/api/endpoints/{id}` | 软删除，204 |
| POST | `/api/endpoints/{id}/models` | 在接口下添加模型 |

### 对局

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/games` | 创建。`board_size` 为 9/13/19，`prompt_mode` 为 `ascii_and_history` 或 `history_only`。可选 `komi`、`black` / `white`（`{ kind: "human" \| "model", model_config_id? }`） |
| GET | `/api/games` | 分页。可选 `model_id`、`board_size`、`prompt_mode`、`status`、`termination`、`include_undo`（默认 true）、`limit`（1–200）、`offset`。`model_id` 匹配任一方 |
| GET | `/api/games/{id}` | 详情：棋盘、着法、尝试、统计 |
| DELETE | `/api/games/{id}` | 删除，204 |
| POST | `/api/games/{id}/human-move` | `{ "coord": "D4" \| "PASS" }` |
| POST | `/api/games/{id}/ai-move` | SSE：`attempt_start`、`attempt_failed`、`move_committed`、`game_over`、`api_error` |
| POST | `/api/games/{id}/undo` | 悔棋回到上一次人类回合 |
| POST | `/api/games/{id}/resign` | 认输 |
| POST | `/api/games/{id}/enter-scoring` | 进入点目 |
| POST | `/api/games/{id}/score-preview` | `{ "dead": ["D4"] }`，不结束对局 |
| POST | `/api/games/{id}/score-confirm` | 确认死子并结算 |
| POST | `/api/games/{id}/resume` | 从点目返回对弈 |
| GET | `/api/games/{id}/situation` | `move_number`、`to_play`、`black_area`、`white_area`、`source`（`katago` 或 `count`）、`black_win_rate`、`black_lead`、`ownership`、`note` |
| GET | `/api/games/{id}/export?format=sgf\|jsonl` | 下载棋谱或训练轨迹 |

### 看板

`GET /api/dashboard`。可选 `board_size`、`prompt_mode`、`include_undo`（默认 false）、`finished_only`（默认 true）。返回各模型的对局数、胜/负/违规负、胜率、首次合法率、犯规分布、平均重试和平均耗时。

## 参与贡献

欢迎用 Issue 反馈规则边界、模型兼容性和文档问题。提交 PR 前请运行 `pytest` 与 `npm run build`。`backend/go_engine` 不要依赖 FastAPI、数据库或前端。

## 许可证

[MIT License](LICENSE)。
