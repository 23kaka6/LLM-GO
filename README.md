# LLM Go Arena

本地网页应用：与中国规则围棋对弈，对手可以是 OpenAI 兼容的大模型，也可以是本机部署的 **KataGo Intel NPU 版**。同时记录模型每一步的守规情况、纠错重试过程，并提供多模型横向对比看板。

API 密钥只保存在本地数据库（默认 SQLite `backend/data/llmgo.db`，也可切换 MySQL）中，包括接口配置、模型配置与对局快照。接口只返回掩码，前端不保存密钥。

> 为控制仓库体积，KataGo 引擎、神经网络权重和预编译发布包不纳入版本库；克隆后请按「部署 KataGo Intel NPU 版」把它们放到 `third_party/katago/`。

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

- 9 / 13 / 19 路中国规则对弈：提子、禁自杀、全局同形禁着、双方连续停一手进入点目、点击棋子标记死子后按中国规则数子结算。
- 黑白双方都可以选择「人类」或已配置的模型，支持人机对弈和模型互弈。
- OpenAI 兼容协议接入云端模型或本地推理服务（vLLM、Ollama 等），支持一个接口挂多个模型。
- 每步最多 4 次尝试（初始 + 3 次纠错重试），逐条记录 Prompt、原始回复、思考过程、违规类型和耗时；网络/接口错误不计入犯规。
- 历史对局筛选、逐手复盘、SGF / JSONL 导出；看板汇总胜率、首次合法率、犯错分布、平均重试与耗时。
- 内置本地 KataGo NPU 对手，提供局势估计（胜率、目差、归属图）；KataGo 不可用时自动回退为简单数子。

## 技术栈与项目结构

- 前端：React 19 + TypeScript + Vite 8 + Tailwind CSS 3 + React Router + Recharts
- 后端：Python 3.12+ + FastAPI + uvicorn + httpx + aiosqlite / aiomysql + Pydantic v2
- 规则引擎：纯 Python `backend/go_engine`，不依赖 Web 框架或数据库，便于后续 RL 训练脚本直接复用
- 数据存储：默认 SQLite `backend/data/llmgo.db`；设置 `DB_BACKEND=mysql` 时使用 MySQL 8（本地文件与运行时数据均不入库）
- 评测：pytest + OpenAI 兼容接口，支持真实错误回归集与提示词优化 Agent
- 围棋引擎：KataGo ONNX Runtime + OpenVINO（Intel NPU），位于 `third_party/katago/`

```text
llmgo/
├── README.md / LICENSE / .gitignore
├── backend/
│   ├── app/
│   │   ├── main.py            # FastAPI 入口、CORS、静态托管
│   │   ├── routers/           # models / endpoints / games / dashboard 路由
│   │   ├── game_service.py    # 对局状态机、重试、悔棋、点目、SSE、导出
│   │   ├── llm_client.py      # OpenAI 兼容异步客户端
│   │   ├── katago_gtp.py      # 本地 KataGo GTP 进程与局势估计
│   │   ├── config.py           # SQLite / MySQL 运行时配置
│   │   ├── database.py / model_service.py / schemas.py / stats.py
│   │   └── ...
│   ├── go_engine/             # 中国规则、GTP 坐标、Prompt、SGF
│   ├── harness/               # 回归数据集、评测 Runner、提示词优化 Agent
│   ├── tests/                 # pytest：规则、重试、API、KataGo、Harness
│   ├── harness-data/          # 运行时回归集与优化报告（不入库）
│   ├── data/                  # 运行时 SQLite（不入库）
│   ├── requirements.txt
│   └── pytest.ini
├── frontend/
│   ├── public/
│   ├── src/
│   │   ├── api/               # REST 与 SSE 客户端
│   │   ├── components/        # 棋盘、着法流、新开局弹窗
│   │   ├── lib/               # 棋盘几何、复盘、看板排序
│   │   ├── pages/             # 首页、对弈、历史、复盘、看板、模型
│   │   └── assets/            # 静态图片
│   └── index.html / package.json / vite.config.ts / tsconfig*.json
├── docs/
│   └── images/                # README 截图
└── third_party/
    └── katago/
        ├── katago.exe / *.dll / *.cfg
        ├── models/            # 神经网络权重（按本文下载，不入库）
        ├── packages/          # 预编译发布包（按本文下载，不入库）
        └── katago_ov_cache/   # 运行时生成（不入库）
```

调用链：`浏览器 → Vite /api 代理 → FastAPI 路由 → game_service（状态机/重试/统计）→ go_engine（规则/Prompt/SGF）+ SQLite/MySQL`，模型落子走 `llm_client`（OpenAI 兼容接口）或 `katago_gtp`（本地 GTP/NPU）。生产构建时后端直接托管 `frontend/dist`。

## 快速开始

### 环境要求

- Python 3.12+（建议 3.12 / 3.13）
- Node.js 20.19+
- 仅使用 KataGo NPU 对手时：Windows 11 x64 + 带 NPU 的 Intel Core Ultra 平台 + Intel NPU 驱动（见下文）

### 数据库配置

默认使用 SQLite，无需额外配置。需要 MySQL 8 时，在启动后端前设置环境变量：

```powershell
$env:DB_BACKEND = "mysql"
$env:MYSQL_HOST = "127.0.0.1"
$env:MYSQL_PORT = "3306"
$env:MYSQL_USER = "root"
$env:MYSQL_PASSWORD = "<在本机环境中填写>"
$env:MYSQL_DATABASE = "llmgo"
```

后端会按需创建数据库与表，现有对局数据不会自动从 SQLite 迁移。密码只从环境变量读取，不要写入源码、`.env.example` 或版本库。完整变量示例见 `backend/.env.example`；测试默认继续使用隔离的 SQLite 数据库。

### 开发模式启动

先启动后端，再启动前端。若后端不使用 8000 端口，可在前端启动前设置 `API_PROXY_TARGET`，例如 `$env:API_PROXY_TARGET = "http://127.0.0.1:8001"`。

终端 1 — 后端：

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

终端 2 — 前端：

```powershell
cd frontend
npm install
npm run dev -- --host 127.0.0.1 --port 5173
```

打开 `http://127.0.0.1:5173/`。前端 `/api` 请求会代理到 `http://127.0.0.1:8000`。

### 单进程运行

```powershell
cd frontend
npm install
npm run build
cd ..\backend
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

后端发现 `frontend/dist` 存在时会直接托管静态页面，此时访问 `http://127.0.0.1:8000/`。

### 使用流程

1. **配置模型**：进入「模型配置」。若 `third_party/katago/` 及其中 `models/` 的权重齐全，启动后端时会自动创建名为 `KataGo NPU` 的接口与模型。KataGo 使用专属配置区，可设置推理设备、搜索着数、思考时限、搜索线程和请求超时。接入其他模型时，先「新建接口」（供应商、Base URL、密钥），再在该接口下添加模型；LLM 数值参数会直接标注 `temperature`、`max_tokens`、`timeout_sec` 及范围说明。编辑时密钥留空表示不修改。
2. **新开局**：首页点击「新开局」，选择路数、贴目、提示模式（棋盘与历史 / 仅历史）以及黑白双方的人类或模型。开局后本局锁定所选模型。
3. **对弈**：点击棋盘交叉点落子；可停一手、悔棋、认输、查看局势。双方连续停一手后进入点目阶段，点击棋子切换整块死活，确认后结算；也可选择「继续对弈」。
4. **复盘与分析**：「历史」页筛选对局并导出 SGF / JSONL；「复盘」页逐手查看当时的 Prompt、思考过程与失败重试；「看板」页按路数、提示模式、是否含悔棋局、是否仅完赛对局筛选，查看各模型对比指标。

## 部署 KataGo Intel NPU 版

本项目使用的是 **KataGo ONNX Runtime + OpenVINO 执行提供程序（OpenVINO EP）** 的 Windows x64 预编译版本，通过 OpenVINO 的 `NPU` 设备调用 Intel Core Ultra 内置 NPU。相关资源统一放在 `third_party/katago/`：引擎与配置在根目录，发布包在 `packages/`，权重在 `models/`；这些大文件均不入库。

### 1. 准备硬件与驱动

- 平台：Intel Core Ultra（Meteor Lake / Lunar Lake / Arrow Lake 等）内置 NPU，Windows 11 x64。
- 安装或更新 [Intel NPU 驱动](https://www.intel.com/content/www/us/en/download/794734/intel-npu-driver-windows.html)；可在「任务管理器 → 性能 → NPU」确认驱动版本与设备状态。写本文档时官方最新版为 `32.0.100.5600`，KataGo NPU 支持分支的测试环境使用过 `32.0.100.4841`。
- 没有 NPU 时仍可运行：把设备改成 GPU（核显）或改用 CPU，见下文「设备切换」。

### 2. 安装引擎与模型

```text
third_party/katago/
├── katago.exe                              # 引擎
├── default_gtp.cfg                         # GTP 配置
├── onnxruntime.dll / openvino.dll / openvino_*_plugin.dll / *.dll
├── packages/
│   └── katago-v1.18.1-onnx-openvino2026.2.1-windows-x64.zip
├── models/
│   └── kata1-tf3-b11c768-s12382M-d6533M.bin.gz   # 神经网络权重
└── katago_ov_cache/                        # 首次运行后自动生成，OpenVINO 编译缓存
```

- 把 `third_party/katago/packages/` 下的 `katago-v1.18.1-onnx-openvino2026.2.1-windows-x64.zip` 解压到 `third_party/katago/`，确保 `katago.exe`、`.cfg` 和所有 DLL 位于同一级目录，不要单独移动 DLL。
- 权重文件从 [KataGo 分布式训练站](https://katagotraining.org/) 的 Networks 页面下载，放到 `third_party/katago/models/`。本项目使用的 `kata1-tf3-b11c768-s12382M-d6533M` 是该站标注的「最强可信评级网络」。
- 需要从零获取预编译包时，请选择文件名含 `onnx-openvino` 的 Windows x64 版本（KataGo 官方 Releases 或 [Intel NPU 支持分支的构建发布](https://github.com/Looong01/KataGo-Multi-backends/releases)）；引擎版本与随包 DLL 必须配套。

### 3. 验证 NPU 可用

在项目根目录执行：

```powershell
cd third_party\katago
.\katago.exe version
.\katago.exe benchmark -model models\kata1-tf3-b11c768-s12382M-d6533M.bin.gz -config default_gtp.cfg -override-config "onnxProvider=openvino,onnxOpenVINODeviceType=NPU,onnxOpenVINOCacheDir=katago_ov_cache"
```

- 首次启动会把网络编译到 NPU，耗时较长；`katago_ov_cache` 会缓存编译结果，后续启动明显加快。
- `benchmark` 会输出推荐的搜索线程数；若 NPU 上出现卡死或 `ZE_RESULT_ERROR_DEVICE_LOST`，先更新 NPU 驱动并重启，再用固定线程数重试（例如追加 `-threads 1`），不要手动把 `nnMaxBatchSize` 设为 `1`——本仓库 v1.18.1 的配置注释明确说明这会产生错误的 NPU 输出，自动批处理不受影响。
- 想生成独立的 GTP 配置可运行：

```powershell
.\katago.exe genconfig -model models\kata1-tf3-b11c768-s12382M-d6533M.bin.gz -output gtp_npu.cfg
```

之后用 `-config gtp_npu.cfg` 并保留上面的 `-override-config` 设备参数。

### 4. 本项目如何调用 KataGo

`backend/app/katago_gtp.py` 在检测到 `third_party/katago/katago.exe`、`third_party/katago/models/` 下的权重和 `third_party/katago/default_gtp.cfg` 都存在时，会启动一个常驻 GTP 进程：

```text
katago.exe gtp
  -model <项目根目录>\third_party\katago\models\kata1-tf3-b11c768-s12382M-d6533M.bin.gz
  -config <项目根目录>\third_party\katago\default_gtp.cfg
  -override-config "onnxProvider=openvino,onnxOpenVINODeviceType=NPU,onnxOpenVINOCacheDir=katago_ov_cache,logSearchInfo=false"
```

- 默认每步限制 `maxVisits 100`、`maxTime 15`、`numSearchThreads 1`，规则使用中国规则；「查看局势」通过 `kata-raw-nn` 获取胜率、目差和归属图。
- 「模型配置」中的 KataGo 专属参数保存在模型 `extra_params`，创建对局时随快照锁定：`device`（NPU/GPU/CPU）、`max_visits`、`max_time`、`num_search_threads`、`timeout_sec`。切换设备会使用对应的常驻 GTP 进程；修改参数只影响新对局。
- 启动后端时会自动创建名为 `KataGo NPU` 的模型配置；在「新开局」中把它选为黑方或白方即可对弈。
- 如果修改了引擎或权重的文件名/位置，需要同步修改 `backend/app/katago_gtp.py` 顶部的路径常量。

### 5. 设备切换与可选源码构建

在 `-override-config` 中替换设备参数即可：

```text
# Intel NPU（本项目默认）
onnxProvider=openvino,onnxOpenVINODeviceType=NPU,onnxOpenVINOCacheDir=katago_ov_cache

# Intel 核显 / 独显
onnxProvider=openvino,onnxOpenVINODeviceType=GPU,onnxOpenVINOCacheDir=katago_ov_cache

# 无 NPU/GPU 时退化到 CPU（较慢）
onnxProvider=cpu
```

核显 + NPU 混合模式可在配置中设置 `numNNServerThreadsPerModel = 2`，并用 `onnxOpenVINODeviceTypeThread0 = NPU`、`onnxOpenVINODeviceTypeThread1 = GPU` 分别指定设备；细节见 `third_party/katago/default_gtp.cfg` 的 ONNX 章节。

预编译包已包含所需运行时，一般无需编译。如需从源码构建 ONNX/OpenVINO 版本，请参考 [KataGo Compiling.md](https://github.com/lightvector/KataGo/blob/master/Compiling.md) 的 ONNX backend 部分，以及 [Intel NPU/GPU 支持 PR #1171](https://github.com/lightvector/KataGo/pull/1171)：需要 ONNX Runtime + OpenVINO EP 的 Windows x64 运行时，通过 `ONNXRUNTIME_ROOT` 或 `cpp/external/onnxruntime-win-x64-openvino` 提供，构建时启用 `USE_BACKEND=ONNX`。

### 参考教程

- [KataGo 官方仓库](https://github.com/lightvector/KataGo) / [Compiling.md](https://github.com/lightvector/KataGo/blob/master/Compiling.md)
- [Intel NPU/GPU 支持 PR #1171（含驱动、构建、配置与 benchmark 实例）](https://github.com/lightvector/KataGo/pull/1171)
- [ONNX Runtime OpenVINO 执行提供程序文档](https://onnxruntime.ai/docs/execution-providers/OpenVINO-ExecutionProvider.html)
- [Intel NPU 驱动下载页](https://www.intel.com/content/www/us/en/download/794734/intel-npu-driver-windows.html)
- [KataGo 网络权重下载站](https://katagotraining.org/) / [KataGo Releases](https://github.com/lightvector/KataGo/releases)

## 围棋回归 Harness 与提示词优化 Agent

Harness 直接使用项目已有的 pytest、OpenAI 兼容客户端和真实对局记录，不引入新的在线服务。

1. **提取回归集**：从未悔棋的规则错误着法重建落子前棋盘，保存原始 Prompt、错误类型，以及后续纠错或实际落子作为参考。
2. **运行评测**：调用配置的模型，使用真实规则引擎判断合法性，统计首次合法率、参考着法命中率、五类规则错误、API 错误率、延迟分位数和 Token 用量。
3. **优化提示词**：Agent 根据错误聚类与基线指标生成候选，在训练集排序、验证集复核；结果写入 `harness-data/optimization/`，不会自动修改线上 Prompt。

在 `backend/` 目录执行：

```powershell
# 从当前数据库提取真实错误案例
python -m harness.cli build --output harness-data/regression.jsonl --limit 500

# 配置被测 OpenAI 兼容服务；这些调用会消耗 API 额度
$env:HARNESS_BASE_URL = "http://127.0.0.1:8000/v1"
$env:HARNESS_MODEL = "<model-id>"
$env:HARNESS_API_KEY = "<api-key>"
python -m harness.cli run --dataset harness-data/regression.jsonl --output harness-data/baseline.json

# 可选：运行提示词优化 Agent，默认 2 轮
python -m harness.agent --dataset harness-data/regression.jsonl --output harness-data/optimization
```

`pytest -m live` 属于显式启用的真实模型测试，只有设置 `HARNESS_LIVE=1` 才会运行。优化报告中的 `auto_applied` 始终为 `false`；确认候选效果后，再人工把 `best-prompt.json` 的 `system_prompt` 合入 `backend/go_engine/prompting.py`。

## 数据与隐私

- 密钥、接口配置、模型配置、对局与每步尝试存放在本地 SQLite 或所配置的 MySQL 数据库中；数据库文件与 Harness 运行产物均不入库。
- `GET /api/models` 等接口只返回脱敏密钥；前端只拿到掩码，不接触原文密钥。
- `api_error`（超时、限流、认证失败等）单独记录，不计入守规犯规，也不消耗 3 次重试额度。

## 接口文档

基础路径为 `/api`。除特别说明外，请求/响应均为 JSON。

### 模型配置

| 接口 | 功能 | 入参 | 出参 |
| --- | --- | --- | --- |
| `GET /api/models` | 列出未删除的模型配置 | 无 | 模型对象数组（密钥已掩码） |
| `POST /api/models` | 新建模型配置 | `name`、`provider`、`base_url`、`api_key`、`model_id`；可选 `temperature`、`max_tokens`、`timeout_sec`、`extra_params` | 新建的模型对象 |
| `PUT /api/models/{id}` | 修改模型配置 | 路径 `id`；上述字段均可部分提供，`api_key` 省略表示不修改 | 更新后的模型对象 |
| `DELETE /api/models/{id}` | 软删除模型配置 | 路径 `id` | 204 |
| `POST /api/models/{id}/test` | 测试模型连通性 | 路径 `id` | `{ latency_ms, error }` |

### 接口管理

| 接口 | 功能 | 入参 | 出参 |
| --- | --- | --- | --- |
| `GET /api/endpoints` | 列出接口及其模型 | 无 | 接口对象数组 |
| `POST /api/endpoints` | 新建接口 | `name`、`provider`、`base_url`、`api_key` | 新建的接口对象 |
| `PUT /api/endpoints/{id}` | 修改接口 | 路径 `id`；字段可部分提供 | 更新后的接口对象 |
| `DELETE /api/endpoints/{id}` | 软删除接口 | 路径 `id` | 204 |
| `POST /api/endpoints/{id}/models` | 在接口下添加模型 | 路径 `id`；`name`、`model_id`；可选 `temperature`、`max_tokens`、`timeout_sec`、`extra_params` | 新建的模型对象 |

### 对局

| 接口 | 功能 | 入参 | 出参 |
| --- | --- | --- | --- |
| `POST /api/games` | 创建对局 | `board_size`(9/13/19)、`prompt_mode`(`ascii_and_history`/`history_only`)；可选 `komi`、`model_config_id`、`black`/`white`（`{ kind: "human" \| "model", model_config_id? }`）、`human_color` | 对局状态对象 |
| `GET /api/games` | 分页查询历史对局 | 可选 `model_id`、`board_size`、`prompt_mode`、`status`、`termination`、`include_undo`(默认 true)、`limit`(1-200)、`offset` | `{ items, total }` |
| `GET /api/games/{id}` | 获取对局详情 | 路径 `id` | 对局状态对象（含棋盘、着法、每步尝试与统计） |
| `DELETE /api/games/{id}` | 删除对局 | 路径 `id` | 204 |
| `POST /api/games/{id}/human-move` | 人类落子 | 路径 `id`；`{ "coord": "D4"\|"PASS" }` | 对局状态对象 |
| `POST /api/games/{id}/ai-move` | 触发模型/KataGo 落子 | 路径 `id` | SSE 流，事件：`attempt_start`、`attempt_failed`、`move_committed`、`game_over`、`api_error` |
| `POST /api/games/{id}/enter-scoring` | 进入点目阶段 | 路径 `id` | 对局状态对象 |
| `POST /api/games/{id}/undo` | 悔棋到上一次人类回合 | 路径 `id` | 对局状态对象 |
| `POST /api/games/{id}/resign` | 认输 | 路径 `id` | 对局状态对象 |
| `POST /api/games/{id}/resume` | 从点目返回继续对弈 | 路径 `id` | 对局状态对象 |
| `POST /api/games/{id}/score-preview` | 预览点目，不结束对局 | 路径 `id`；`{ "dead": ["D4", ...] }` | 点数结果与领地标记 |
| `POST /api/games/{id}/score-confirm` | 确认死子并结算 | 路径 `id`；`{ "dead": ["D4", ...] }` | 对局状态对象 |
| `GET /api/games/{id}/situation` | 查看当前局势 | 路径 `id` | `move_number`、`to_play`、`black_area`、`white_area`、`source`、`black_win_rate`、`black_lead`、`ownership`、`note` |
| `GET /api/games/{id}/export?format=sgf\|jsonl` | 导出棋谱或训练轨迹 | 路径 `id`；查询参数 `format` | 文件下载（`.sgf` / `.jsonl`） |

### 看板

| 接口 | 功能 | 入参 | 出参 |
| --- | --- | --- | --- |
| `GET /api/dashboard` | 按模型汇总对局与守规指标 | 可选 `board_size`、`prompt_mode`、`include_undo`(默认 false)、`finished_only`(默认 true) | 指标对象数组：对局数、胜/负/违规负、胜率、首次合法率、犯错分布、平均重试、平均耗时 |

## 参与贡献

欢迎通过 Issue 反馈围棋规则边界、模型兼容性与文档问题；提交 PR 前请先运行 `pytest` 与 `npm run build`，并保持 `backend/go_engine` 不依赖 FastAPI、数据库或前端代码。

## 许可证

本项目采用 [MIT License](LICENSE)。
