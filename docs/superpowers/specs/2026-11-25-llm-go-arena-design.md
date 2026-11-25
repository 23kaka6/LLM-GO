# LLM Go Arena（大模型围棋对弈与评测平台）设计文档

> **日期**：2026-11-25  
> **范围等级**：完整项目（Project）  
> **选定架构**：方案 1 — Python (FastAPI) 后端 + React (Vite + TypeScript) 前端 + SQLite

---

## 1. 背景与目标（Intent & Why）

### 为什么做这个项目
本项目的核心研究目标是验证**大语言模型（LLM）是否真正理解围棋**——包括能否遵守围棋规则、理解盘面空间关系、与人类棋手乃至专业棋手完成高质量对弈，并为后续探索通过 **RL（如 SFT / GRPO / PPO / 自博弈）** 提升模型围棋能力提供底座。

### 第一阶段目标（Goals）
1. **专业可用的人机围棋网页对弈**：支持 9×9、13×13、19×19 三种路数，严格执行中国围棋规则（提子、禁自杀、全局同形打劫、终局点目与贴目），提供流畅直观的落子与终局标记死子交互。
2. **多模型灵活接入**：通过标准 OpenAI 兼容协议接入主流云端模型（GPT、DeepSeek、Qwen、OpenRouter 等）及本地推理服务（vLLM、Ollama、SGLang 等），支持在界面中管理多个模型配置并测试连通性。
3. **严格的守规评测与单步 3 次重试机制**：对模型每一步输出执行严格规则校验；单次犯错时向模型反馈具体违规原因并允许最多重试 3 次（共 4 次机会），第 3 次重试仍非法则判模型违规负；全程精确分类统计所有犯错情况。
4. **历史对局库与多模型横向对比看板**：自动持久化全部对局与每步尝试记录，支持按条件筛选历史对局、逐手复盘查看每步 Prompt/思考过程/重试历史，并提供多模型横向对比看板（胜率、首次合法率、犯错分布、平均重试次数、耗时）。
5. **面向后续 RL / 棋力研究的数据与模块解耦**：后端纯 Python 围棋引擎与 Prompt/解析协议与 Web 框架零耦合，后续训练脚本可直接 `import` 复用；支持一键导出标准 SGF 棋谱与结构化 JSONL 轨迹数据。

### 非目标（Non-Goals，第一阶段不做）
- 不实现 RL 训练流水线、奖励模型或分布式自博弈引擎（仅保证核心引擎与导出数据格式面向 RL 友好）。
- 不接入 KataGo / LeelaZero 等专业围棋 AI 做胜率曲线或吻合度分析（预留 SGF 与 GTP 坐标兼容，后续可扩展）。
- 不做多用户注册登录、权限系统或人类在线匹配（定位为本地/实验室单人研究评测工作台）。
- 不做模型对战模型（LLM vs LLM）的批量自动锦标赛界面。

### 反目标（Anti-Goals，做到这些即视为失败）
- **规则实现有漏洞**：19×19 下的打劫、倒扑、提子、禁自杀或中国规则数子出错，会直接导致高段/专业棋手无法信任评测结果。
- **统计口径被污染**：把网络超时、API 限流等传输错误混算进“模型犯规”，或重试成功后丢弃此前的犯错记录。
- **19 路棋盘交互糟糕**：坐标偏移、星位错误、落子无确认感、无法清晰看清上一手、终局点目繁琐。
- **引擎与 Web 强耦合**：围棋规则或 Prompt 解析依赖 FastAPI/数据库对象，导致后续 Python RL 脚本无法直接导入复用。

---

## 2. 架构方案对比（Approaches）

| 方案 | 做法 | 优势 | 代价 / 权衡 |
| :--- | :--- | :--- | :--- |
| **方案 1：Python (FastAPI) + React (Vite + TS) + SQLite（已选）** | 围棋规则引擎、Prompt/解析、LLM 重试状态机、SQLite 持久化用 Python；棋盘与看板用 React + TypeScript | 纯 Python 引擎可直接被 PyTorch / verl / OpenRLHF 等 RL 框架导入复用；React 能实现专业级 19 路交互与看板 | 前后端分目录维护，开发期需启动前后端两个进程（打包后可由 FastAPI 单进程托管） |
| 方案 2：全栈 TypeScript（Next.js + SQLite） | 前后端及围棋引擎全部 TypeScript，单进程运行 | 单一语言、部署最轻 | 后续做 Python RL 训练时需跨进程 HTTP 桥接或重写整套规则引擎 |
| 方案 3：纯 Python Web（Gradio / Streamlit） | 纯 Python 快速搭页面 | 开发最快、无前端工程 | 19 路棋盘悬停预览、终局点击标记死子、逐手复盘交互体验难以达到专业棋手要求 |

**选择理由**：兼顾第一阶段专业级网页对弈与多模型对比体验，以及第二阶段在 Python 生态中无缝复用同一套围棋引擎开展 RL 研究。

---

## 3. 已确定的核心需求与规则设计

> 说明：以下条目明确区分**用户已决定**与**设计提议（我的默认决策）**。

### 3.1 围棋规则与坐标系（提议默认，便于对接专业工具）
- **棋盘尺寸**：支持 `9`、`13`、`19` 三种路数。
- **坐标系**：统一采用标准 **GTP 坐标**——列为 `A`–`T`（**跳过字母 `I`**），行为 `1`–`N`（自下而上），如 `D4`、`Q16`；特殊指令为 `PASS`（停一手）和 `RESIGN`（认输）。
- **中国规则（数子法）**：
  - 默认贴目（Komi）：19 路 `7.5`、13 路 `7.5`、9 路 `5.5`（开局时允许用户手动修改）。
  - **落子与提子**：落子后先移除所有气为 0 的对方棋块；若提子后己方刚落子所在棋块的气仍为 0，则判定为**自杀禁着（`suicide`）**。
  - **打劫 / 全局同形禁着**：采用**位置全局同形禁着（Positional Superko）**，即落子（含提子）后的棋盘盘面不能与本局历史上任何出现过的盘面完全一致（覆盖单劫与三劫循环）。
  - **停一手与终局点目**：
    - 双方连续两手 `PASS` 后，对局自动进入 `scoring`（点目）状态。
    - 人类玩家在棋盘上点击任意棋子即可切换其所在**整块相连棋子**的“死/活”标记；前端实时调用后端按中国规则计算得分（己方活子数 + 完全由己方活子围住的交叉点数，白方加贴目），并可视化高亮双方领地归属。
    - 人类确认无误后点击「确认结算」完成对局；若认为棋局未结束，可点击「继续对弈」回到 `playing` 状态（取消点目）。
    - **点目阶段「继续对弈」轮次规则（我的提议）**：无论此前是「模型先 PASS → 人类后 PASS」还是「人类先 PASS → 模型后 PASS」，点击「继续对弈」后都应将落子权交还给人类以打破僵局：若最后一步是人类的 `PASS`，则自动撤销该手 `PASS`（属于正常点目争议继续，**不标记 `has_undo`**）；若最后一步是模型的 `PASS`，则保留两手 `PASS` 直接轮到人类落子。
  - **认输与悔棋**：
    - 人类可随时点击「认输」结束对局；模型输出 `RESIGN` 时同样直接结束对局（判人类胜）。
    - **悔棋（Undo）**：对局进行中允许人类悔棋，每次悔棋回退到**上一次轮到人类落子的局面**（通常回退 2 手：模型上一手 + 人类上一手；若当前模型回合存在未提交的失败尝试或 `api_error`，则同时撤销这些未提交尝试并回退人类刚下的 1 手）。
    - **悔棋与统计口径（我的提议）**：被悔棋的着法与尝试记录**不物理删除**，而是标记 `is_reverted = true`，同时该局标记 `has_undo = true`。无论是单局实时统计还是看板统计，均**仅统计未撤销的记录（`is_reverted = false`）**；看板默认仅统计未悔棋对局（`include_undo = false`），用户可通过界面开关切换为包含悔棋局，既保留完整原始研究数据（JSONL 导出仍含 `is_reverted` 字段），也不污染默认评测口径。

### 3.2 模型犯错判定、提醒重试与统计口径（用户决定 + 细节补全）
- **错误分类（固定枚举，计入守规统计）**：
  1. `format_error`：回复中无法按协议解析出合法的坐标 / `PASS` / `RESIGN`。
  2. `out_of_bounds`：解析出的坐标超出当前路数范围（如 9 路下 `K10`，或使用非法列字母 `I`）。
  3. `occupied`：目标交叉点已有棋子。
  4. `suicide`：违反禁自杀规则。
  5. `ko_violation`：违反打劫 / 全局同形规则。
- **单步重试状态机（用户决定：单次犯错提醒并重试 3 次）**：
  - 模型每轮落子最多有 **4 次尝试**：初始尝试 `attempt_index = 0`，若犯错则最多重试 3 次（`attempt_index = 1, 2, 3`）。
  - 每次犯错时，后端立即记录该次尝试的完整 Prompt、模型原始回复、思考过程、解析结果、错误类型与具体原因，并将**模型刚给出的错误回复 + 明确指出违规原因的纠错提示**追加进本步对话上下文，发起下一次重试。
  - 若 `attempt_index = 3`（第 3 次重试）仍触发上述 5 类错误之一，则本局立即结束，结果记为 `termination = 'forfeit_illegal'`（模型违规判负，人类胜）。
- **传输/接口异常与断点续接（我的提议，与模型守规严格隔离）**：
  - 网络超时、HTTP 4xx/5xx、限流、认证失败等记为 `api_error`，**不计入模型守规犯错次数，不消耗 3 次重试额度，也不判负**。
  - **重试中途 `api_error` 与页面刷新/断连恢复**：每次模型尝试结果即时写入 SQLite。若某手 `attempt_index = 0` 犯规入库后，在 `attempt_index = 1` 发生 `api_error` 或前端刷新/SSE 断连，后端检测到客户端断开时中止当前在途请求（并通过单局并发锁防止重复触发）；用户再次点击「重试/继续模型落子」时，后端从数据库读取当前待落子 `ply` 已有的未撤销犯错尝试，**自动重建纠错上下文并从当前剩余重试次数续接**（如继续 `attempt_index = 1`，保留剩余额度），不会重头归零或丢弃已记录犯错。`GET /api/games/{id}` 也会返回当前待落子 `ply` 的未提交尝试列表，确保页面刷新后界面完整还原。
  - **`max_tokens` 截断处理（我的提议）**：模型配置默认 `max_tokens = 4096`（可按模型自由调整以适配深度推理模型）。若返回 `finish_reason = "length"` 且未能解析出 `MOVE:`，归类为 `format_error`（计入犯错并消耗一次重试），在 `error_detail` 中明确标注「输出因达到 `max_tokens` 截断」并在纠错提示中要求模型精简思考过程、尽快输出 `MOVE: <坐标>`；同时前端在尝试详情中展示该截断提示，方便研究者判断是否需要调大该模型的 `max_tokens`。
- **核心统计指标与聚合口径（我的提议）**：
  - **单局实时统计**（基于本局 `is_reverted = false` 的模型决策手）：总犯错次数、各类型犯错计数、模型决策总手数、**首次合法率**（`首次尝试即合法的手数 / 模型总决策手数`）、平均单步重试次数（`总犯错重试次数 / 模型总决策手数`）、平均单次尝试耗时（`非 api_error 尝试总耗时 / 非 api_error 尝试总次数`）。
  - **多模型看板汇总**：
    - **分组主键**：按 `(model_config_id, model_id_snapshot)` 分组展示（模型配置采用软删除 `is_deleted = true`，确保删除配置不丢失历史归属；同一配置若后续修改了 `model_id`，旧局与新局自动分开统计，不混淆不同模型；复制配置测不同温度/参数时则自然分列对比）。
    - **筛选与口径**：支持按路数 `9/13/19`、Prompt 模式、是否包含悔棋局（默认 `include_undo = false`）筛选。**胜/负/违规判负与胜率**仅统计 `status = 'finished'` 的完赛对局；**守规与耗时指标**（首次合法率、总犯错数、5 类犯错分布、平均重试次数、平均单次尝试耗时）默认按符合条件的所有未撤销模型决策手**池化计算（微平均，Micro-average）**，并可切换「仅统计完赛对局」（默认开启，防止中途弃局扭曲对比）。

### 3.3 提示词构造与响应解析协议（我的提议）
- **两种可选盘面表达（开局可切换并入库记录）**：
  1. `ascii_and_history`（默认）：同时提供带 GTP 行列标注的 ASCII 棋盘（`●`/`X` 表示黑、`○`/`O` 表示白、`.` 表示空点，并标出上一手位置）以及完整着法序列（如 `1. B D4, 2. W Q16, ...`）。
  2. `history_only`：仅提供棋盘尺寸、贴目和完整 GTP 着法序列，不附 ASCII 盘面，便于消融测试模型“读图/读网格能力”与“纯序列空间推演能力”的差异。
- **输出格式要求**：
  - 提示词允许模型先做简短局面分析，但必须在最后一行输出标准格式：`MOVE: <坐标 | PASS | RESIGN>`（例如 `MOVE: Q16`）。
  - 兼容推理模型：同时采集 API 返回的 `reasoning_content` 字段，以及正文中 `<think>...</think>` 区块内容作为思考过程存储；解析 `MOVE:` 时自动剔除 `<think>...</think>` 内部文本，取正文最后一个 `MOVE:` 标记，避免把思考过程中的候选变化误判为最终落子。
  - 若正文不含 `MOVE:` 标记但整段去空白后恰好是单个合法格式 token（如模型直接输出 `Q16`），**严格模式下仍记为 `format_error` 还是宽容解析？**——我的提议：**严格要求匹配 `MOVE:`（允许大小写与前后空白/反引号/粗体，如 `**MOVE: Q16**`）**，以确保能真实测出指令遵循能力；如果只输出 `Q16` 也会在纠错提醒中告知正确格式，模型下一次重试即可纠正。

---

## 4. 系统架构与模块边界

```
e:\projects\llmgo\
├── backend/
│   ├── go_engine/              # 纯 Python 围棋核心（零 FastAPI / DB 依赖，可直接供 RL 复用）
│   │   ├── board.py            # 棋盘、提子、气、禁自杀、Superko、中国规则点目、ASCII 渲染
│   │   ├── coordinates.py      # GTP 坐标 <-> (row, col) 转换与校验
│   │   ├── sgf.py              # 标准 FF[4] SGF 序列化
│   │   └── prompting.py        # Prompt 构造（两种模式）、纠错提示构造、回复解析与思考提取
│   ├── app/
│   │   ├── main.py             # FastAPI 入口、CORS、生命周期初始化、（可选）托管前端静态产物
│   │   ├── config.py           # 配置与数据库路径（默认 backend/data/llmgo.db）
│   │   ├── database.py         # SQLite 初始化与连接管理
│   │   ├── schemas.py          # Pydantic 请求/响应模型
│   │   ├── llm_client.py       # OpenAI 兼容异步调用客户端（含连通性测试）
│   │   ├── game_service.py     # 对局状态机、SSE 推送流、3次重试编排、悔棋、点目、导出
│   │   └── routers/
│   │       ├── models.py       # /api/models 模型配置 CRUD 与连通性测试
│   │       ├── games.py        # /api/games 对局 CRUD、落子、AI落子(SSE)、点目、悔棋、导出
│   │       └── dashboard.py    # /api/dashboard 多模型汇总对比指标
│   ├── tests/                  # pytest 自动化测试（重点覆盖围棋规则边界与重试状态机）
│   └── requirements.txt
└── frontend/                   # React + Vite + TypeScript + Tailwind CSS
    ├── src/
    │   ├── api/                # REST 与 SSE 客户端封装
    │   ├── types/              # TypeScript 类型定义
    │   ├── components/
    │   │   ├── GoBoard.tsx     # 交互式 SVG 棋盘（9/13/19路、星位、坐标、悬停预览、死子与领地渲染）
    │   │   ├── MoveLog.tsx     # 着法流 + 可展开思考过程/原始回复/犯错重试详情
    │   │   └── NewGameModal.tsx
    │   └── pages/
    │       ├── ArenaPage.tsx       # 人机实时对弈主界面
    │       ├── HistoryPage.tsx     # 历史对局列表（筛选、搜索、导出）
    │       ├── ReplayPage.tsx      # 逐手复盘与每步 Prompt/思考/犯错审计
    │       ├── DashboardPage.tsx   # 多模型横向对比看板（图表 + 对比表）
    │       └── ModelsPage.tsx      # 模型配置管理与连接测试
    └── package.json
```

---

## 5. 数据库设计（SQLite）

1. **`model_configs`**：模型接入配置
   - `id`, `name`（展示名）, `provider`（标签，如 OpenAI / DeepSeek / vLLM）, `base_url`, `api_key`（本地存储，GET 接口仅返回脱敏值如 `sk-...1234`）, `model_id`, `temperature`（默认 `0.2`）, `max_tokens`（默认 `4096`）, `timeout_sec`（默认 `120`）, `extra_params_json`（透传自定义字段如 `reasoning_effort`）, `is_deleted` (bool，软删除标记，保留历史对局外键归属), `created_at`, `updated_at`
2. **`games`**：对局主表
   - `id`, `model_config_id`, `model_name`, `model_id_snapshot`, `model_config_snapshot_json`（快照，防止后续修改/删除模型配置影响历史统计）, `board_size`, `komi`, `human_color` (`B`/`W`), `prompt_mode` (`ascii_and_history`/`history_only`), `max_retries` (默认 `3`), `status` (`playing`/`scoring`/`finished`), `winner` (`B`/`W`/`draw`/NULL), `termination` (`score`/`resign_human`/`resign_llm`/`forfeit_illegal`/NULL), `black_score`, `white_score`, `dead_stones_json`（终局确认的死子列表）, `has_undo` (bool), `created_at`, `finished_at`
3. **`moves`**：落子记录表
   - `id`, `game_id`, `ply`（有效对局手数，从 1 递增）, `actor` (`human`/`llm`), `color` (`B`/`W`), `coord`（GTP 坐标 / `PASS` / `RESIGN`）, `captured_coords_json`, `board_hash`, `is_reverted` (bool), `created_at`
4. **`llm_attempts`**：模型每一次尝试明细（含初始尝试与所有重试）
   - `id`, `game_id`, `ply`（目标落子手数）, `attempt_index` (`0..3`), `prompt_messages_json`, `raw_content`, `reasoning_content`, `finish_reason`, `parsed_coord`, `is_valid` (bool), `error_type` (NULL 或 5 类违规之一或 `api_error`), `error_detail`, `latency_ms`, `prompt_tokens`, `completion_tokens`, `is_reverted` (bool), `created_at`

---

## 6. 核心接口契约

- **模型管理**：
  - `GET /api/models` / `POST /api/models` / `PUT /api/models/{id}` / `DELETE /api/models/{id}`
  - `POST /api/models/{id}/test`：发送轻量测试请求验证 `base_url`、`api_key` 和 `model_id` 是否可用并返回耗时与错误信息。
- **对局流程**：
  - `POST /api/games`：创建对局（指定 `model_config_id`、`board_size`、`komi`、`human_color`、`prompt_mode`）。
  - `GET /api/games`：分页与条件筛选历史对局（支持 `model_id`、`board_size`、`prompt_mode`、`status`、`include_undo`），附带该局守规汇总指标。
  - `GET /api/games/{id}`：获取对局详情、当前棋盘状态、全部有效着法及每步对应的 `llm_attempts` 明细（含当前待落子 `ply` 的未提交失败尝试，便于刷新/断连恢复）、本局统计汇总。
  - `POST /api/games/{id}/human-move`：人类落子（`coord` 支持坐标或 `PASS`），校验合法性并推进状态；若连续两手 `PASS` 则进入 `scoring`。
  - `POST /api/games/{id}/ai-move`：**SSE 流式响应**。逐次执行模型推理与规则校验，实时推送事件：
    - `attempt_start`：`{ ply, attempt_index }`
    - `attempt_failed`：`{ ply, attempt_index, error_type, error_detail, raw_content, reasoning_content, latency_ms }`
    - `move_committed`：`{ move, attempt, game_state, stats }`
    - `game_over`：`{ winner, termination, game_state, stats }`
    - `api_error`：`{ message, retryable: true }`
  - `POST /api/games/{id}/undo`：悔棋到上一次人类回合。
  - `POST /api/games/{id}/resign`：人类认输。
  - `POST /api/games/{id}/score-preview`：传入当前标记的死子坐标集合，返回中国规则实时点目结果与领地归属图（不结束对局）。
  - `POST /api/games/{id}/score-confirm`：确认死子并结算终局。
  - `POST /api/games/{id}/resume`：从 `scoring` 退回 `playing` 继续对弈。
  - `GET /api/games/{id}/export?format=sgf|jsonl`：下载 `.sgf` 或 `.jsonl` 文件。
- **多模型对比看板**：
  - `GET /api/dashboard?board_size=&prompt_mode=&include_undo=false&finished_only=true`：返回各模型（按 `(model_config_id, model_id_snapshot)` 分组）聚合指标（对局数、胜/负/违规负、胜率、微平均首次合法率、总犯错数、5 类犯错分布、微平均重试次数、平均单次尝试耗时）。

---

## 7. 关键页面与交互要点

1. **实时对弈页（Arena）**：
   - 左侧为主棋盘区：高质量木纹 SVG 棋盘，准确绘制 9/13/19 路网格、标准星位与 GTP 坐标；支持鼠标悬停半透明预落子、高亮最后一手、切换显示手数、显示双方提子数；在点目阶段点击棋子切换整块死活并叠加黑白领地标记。
   - 右侧为评测信息区：当前对弈模型与切换/新开局入口、**实时守规统计卡片**（首次合法率、总犯错数及分类胶囊标签）、**着法与尝试流**（若某手经过重试，醒目展示黄色重试提示，点击可展开查看模型思考过程、原始回复及给模型的纠错提示）。
   - 若人类执白，开局后自动触发黑方（模型）第一手 SSE 请求；若某手发生 `api_error`，展示错误横幅并提供「重试模型请求」按钮。
2. **历史棋谱与复盘页（History & Replay）**：
   - 列表页支持按模型、路数、Prompt 模式、胜负原因筛选，并提供一键导出 SGF / JSONL。
   - 复盘页支持首手 / 上一手 / 下一手 / 末手及键盘左右方向键浏览，每停在一手都能查看当时给模型的完整 Prompt、模型思考过程以及所有失败重试记录。
3. **多模型对比看板（Dashboard）**：
   - 顶部支持按路数（全部 / 9×9 / 13×13 / 19×19）、Prompt 模式、是否包含悔棋局筛选。
   - 展示核心指标汇总表（支持排序）与可视化对比图表（如各模型首次合法率对比柱状图、5 类犯错构成堆叠图、平均耗时对比）。
4. **模型配置页（Models）**：
   - 管理多个 OpenAI 兼容模型配置，支持编辑、删除、复制配置与一键「测试连接」。

---

## 8. 导出数据规范（面向 RL / 评测分析）

- **SGF（`.sgf`）**：标准 FF[4] 格式，包含 `GM[1]FF[4]CA[UTF-8]SZ[...]KM[...]RU[Chinese]PB[...]PW[...]RE[...]DT[...]`，仅包含未撤销的有效主线着法（`PASS` 按 SGF 规范输出空坐标 `B[]`/`W[]`）。
- **JSONL（`.jsonl`）**：每行对应模型的一步决策（按 `ply` 顺序，含完整 `attempts` 数组），字段包括：
  - `game_id`, `model_id`, `board_size`, `komi`, `prompt_mode`, `ply`, `color`
  - `board_ascii_before`, `move_history_before`
  - `attempts`: 每条含 `attempt_index`, `prompt_messages`, `raw_content`, `reasoning_content`, `parsed_coord`, `is_valid`, `error_type`, `error_detail`, `latency_ms`, `prompt_tokens`, `completion_tokens`
  - `final_coord`, `succeeded`, `is_reverted`, `game_winner`, `game_termination`

---

## 9. 明确留给实现阶段（Builder）自主决定的事项

- 具体 Python 依赖选择（如 `sqlite3` / `aiosqlite` / `SQLAlchemy`、`openai` SDK / `httpx`）。
- 前端图表库（如 `recharts` 或轻量自定义 SVG 图表）、图标库（如 `lucide-react`）与视觉配色细节。
- 一键启动脚本形式（如根目录提供 PowerShell/Bash 启动说明或 `dev` 脚本）。
- 测试用例组织方式与数据库迁移/初始化脚本细节（但必须保证围棋核心规则——提子、倒扑、单劫、全局同形、禁自杀、中国规则点目——以及 3 次重试状态机具备完整单元测试覆盖）。
