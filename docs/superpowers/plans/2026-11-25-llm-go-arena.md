# LLM Go Arena Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 做一个本地网页，让人与任意 OpenAI 兼容大模型下中国规则围棋，并记录守规错误、重试和多模型对比数据。

**Architecture:** 纯 Python 的 `go_engine` 负责规则、提示词和 SGF，不引用 FastAPI 或数据库。FastAPI 负责对局状态机、SQLite 和 SSE。React 只渲染棋盘、复盘和看板，规则判定全部走后端。

**Tech Stack:** Python 3.13、FastAPI、uvicorn、httpx、aiosqlite、pydantic v2、pytest；React 19、Vite、TypeScript、Tailwind CSS 3、React Router、Recharts、Vitest。

**Spec:** `docs/superpowers/specs/2026-11-25-llm-go-arena-design.md`

## Global Constraints

- 棋盘只允许 9、13、19。默认贴目：9 路 `5.5`，13 路 `7.5`，19 路 `7.5`。
- 坐标是 GTP：列 `A`–`T` 跳过 `I`，行 `1`–`N` 自下而上。特殊着法只有 `PASS` 和 `RESIGN`。
- 中国规则数子。先提对方气尽的棋块，再判己方是否自杀。位置全局同形（Positional Superko），落子后的盘面不得与历史上任一盘面相同，含开局空盘。
- 模型每步最多 4 次规则尝试：`attempt_index` 0 是首次，1–3 是三次重试。第四次仍为五类守规错误则 `termination = forfeit_illegal`，人类胜。
- 五类守规错误：`format_error`、`out_of_bounds`、`occupied`、`suicide`、`ko_violation`。`api_error` 不计入犯错、不占用上述次数、不判负。
- 必须出现可解析的 `MOVE:`（允许大小写、空白、反引号、`**粗体**`）。单独的 `Q16` 是 `format_error`。`<think>` 内的 `MOVE:` 忽略，取外面最后一个。
- `finish_reason = length` 且没有解析出 `MOVE:` 时是 `format_error`，`error_detail` 含「输出因达到 max_tokens 截断」。已经解析出合法 `MOVE:` 则照常落子。
- 默认 `max_tokens = 4096`，`temperature = 0.2`，`timeout_sec = 120`，`max_retries = 3`。
- 悔棋只把 `is_reverted` 标为真并设 `has_undo`，不删除行。统计只用 `is_reverted = false`。点目阶段退回人类的 `PASS` 不算悔棋。
- 看板默认 `include_undo=false`、`finished_only=true`。胜负只数已结束对局。守规指标按已结算的模型决策手做微平均。分组键是 `(model_config_id, model_id_snapshot)`。模型配置软删除。
- `go_engine` 不得 import `fastapi`、`aiosqlite` 或 `app`。界面文案用简体中文。
- 第一阶段不做登录、LLM 对 LLM、KataGo 和 RL 训练。

## Review Focus

- 倒扑必须先提子再判自杀；自杀被拒绝时棋盘和历史哈希都不变。
- 立即回提是 `ko_violation`；他处应劫后再回提，因全盘不同，必须允许。
- 某手已经犯规后发生 `api_error`，重试额度停在当前 `attempt_index`，不判负，已写入的犯规仍在统计里。
- `finish_reason=length` 有 `MOVE:` 就落子；没有则记 `format_error`，不能记成 `api_error`。
- GTP 第 1 行在棋盘底边，列字母跳过 `I`；19 路左下星位是 `D4`，点击映射不能上下颠倒。

---

## File Structure

- `backend/go_engine/coordinates.py` — GTP 与内部坐标。内部 `row 0` 是顶边，`col 0` 是 A。
- `backend/go_engine/board.py` — 落子、提子、劫、ASCII、中国规则点目。
- `backend/go_engine/sgf.py` — FF[4] SGF。
- `backend/go_engine/prompting.py` — 系统提示、两种盘面模式、纠错续写、回复解析。
- `backend/app/database.py` — SQLite 建表与连接。
- `backend/app/llm_client.py` — OpenAI 兼容 `chat/completions`。
- `backend/app/stats.py` — 单局与看板共用的微平均口径。
- `backend/app/game_service.py` — 对局状态机、重试、悔棋、点目、导出。
- `backend/app/schemas.py` — Pydantic 模型。
- `backend/app/routers/*.py` — HTTP 与 SSE，不含规则。
- `backend/tests/test_*.py` — 按上面模块拆分。
- `frontend/src/lib/boardGeometry.ts` — 星位、GTP 与像素互转、同色棋块。
- `frontend/src/components/GoBoard.tsx` — SVG 棋盘。
- `frontend/src/pages/*.tsx` — 对弈、历史、复盘、看板、模型。

依赖锁定在本计划：后端用 `httpx` 和 `aiosqlite`，不用 OpenAI SDK 和 SQLAlchemy。前端图表用 Recharts，图标用 `lucide-react`。

---

### Task 1: 仓库骨架

**Files:**
- Create: `backend/requirements.txt`, `backend/pytest.ini`, `backend/go_engine/__init__.py`, `backend/app/__init__.py`, `backend/tests/conftest.py`, `.gitignore`, `README.md`
- Create: `frontend/`（Vite React-TS 模板，加上 Tailwind 3 与 React Router）

**Interfaces:**
- Consumes: 无
- Produces: 在 `backend/` 下执行 pytest 时能 import `go_engine` 和 `app`。前端 `npm run dev` 端口 5173，`npm run build` 可过。

- [ ] **Step 1: 写导入冒烟测试**

```python
def test_packages_import():
    import app
    import go_engine
    assert go_engine.__doc__ is not None
```

- [ ] **Step 2: 运行 `pytest tests/test_imports.py -v`，确认因包不存在失败**
- [ ] **Step 3: 创建包、依赖和前端骨架**

`backend/requirements.txt` 固定为：

```text
fastapi>=0.115
uvicorn>=0.32
httpx>=0.27
aiosqlite>=0.20
pydantic>=2.9
pytest>=8.3
pytest-asyncio>=0.24
```

`backend/pytest.ini`：`asyncio_mode = auto`，`testpaths = tests`。`conftest.py` 把 `backend/` 加入 `sys.path`。`.gitignore` 忽略 `.venv/`、`__pycache__/`、`backend/data/*.db`、`frontend/node_modules/`、`frontend/dist/`。若没有 `.git`，执行 `git init`。

前端使用 `npm create vite@latest frontend -- --template react-ts`，安装 `tailwindcss@3 postcss autoprefixer react-router-dom lucide-react recharts`，以及 `vitest jsdom @testing-library/react`。Vite 把 `/api` 代理到 `http://127.0.0.1:8000`。README 用中文写两个终端：后端 `uvicorn app.main:app --reload --port 8000`（工作目录 `backend`），前端 `npm run dev`。

- [ ] **Step 4: pytest 冒烟通过，`npm run build` 通过**
- [ ] **Step 5: Commit** `git add -A; git commit -m "chore: scaffold llm go arena"`

---

### Task 2: GTP 坐标

**Files:**
- Create: `backend/go_engine/coordinates.py`
- Test: `backend/tests/test_coordinates.py`

**Interfaces:**
- Consumes: 无
- Produces:
  - `COLUMNS = "ABCDEFGHJKLMNOPQRST"`
  - `gtp_to_point(coord: str, size: int) -> tuple[int, int]`，失败抛 `ValueError`
  - `point_to_gtp(row: int, col: int, size: int) -> str`
  - `classify_token(token: str, size: int) -> tuple[str, tuple[int, int] | None]`
  - 返回 `("point", (row, col))`、`("pass", None)`、`("resign", None)`、`("out_of_bounds", None)` 或 `("format", None)`

- [ ] **Step 1: 写失败测试**

```python
def test_gtp_origin_and_skip_i():
    assert gtp_to_point("A1", 19) == (18, 0)
    assert gtp_to_point("D4", 19) == (15, 3)
    assert gtp_to_point("T19", 19) == (0, 18)
    assert point_to_gtp(15, 3, 19) == "D4"
    assert classify_token("I10", 19)[0] == "out_of_bounds"
    assert classify_token("K10", 9)[0] == "out_of_bounds"
    assert classify_token("pass", 19) == ("pass", None)
    assert classify_token("你好", 19)[0] == "format"
```

- [ ] **Step 2: 运行该测试，确认失败**
- [ ] **Step 3: 实现坐标转换。** 行号 `R` 的内部行是 `size - R`。`I` 以及越界行列都是 `out_of_bounds`，不是 `format`。`PASS`/`RESIGN` 大小写不敏感。
- [ ] **Step 4: 测试通过**
- [ ] **Step 5: Commit** `feat: add GTP coordinates`

---

### Task 3: 落子、提子、自杀与劫

**Files:**
- Create: `backend/go_engine/board.py`
- Test: `backend/tests/test_board.py`

**Interfaces:**
- Consumes: `gtp_to_point`
- Produces:
  - `EMPTY, BLACK, WHITE = 0, 1, 2`
  - `class IllegalMove(Exception)`，属性 `error_type: str`、`detail: str`
  - `class Board`，方法 `play(self, color: int, row: int, col: int) -> list[tuple[int, int]]`、`position_hash(self) -> str`、`clone(self) -> Board`
  - `load_stones(size: int, stones: dict[str, int]) -> Board`：直接摆子，并把当前盘面哈希放入 `seen`
  - 中文 detail：`occupied`「该交叉点已有棋子」、`suicide`「禁入点（自杀）」、`ko_violation`「全局同形禁着（打劫）」

- [ ] **Step 1: 写失败测试，覆盖提子、倒扑、自杀不变、单劫和他处应劫**

```python
def test_occupied_does_not_mutate():
    b = load_stones(9, {"D4": WHITE})
    before = [row[:] for row in b.grid]
    with pytest.raises(IllegalMove) as exc:
        b.play(BLACK, *gtp_to_point("D4", 9))
    assert exc.value.error_type == "occupied"
    assert b.grid == before

def test_single_capture():
    b = load_stones(9, {"C4": BLACK, "E4": BLACK, "D5": BLACK, "D4": WHITE})
    captured = b.play(BLACK, *gtp_to_point("D3", 9))
    assert captured == [gtp_to_point("D4", 9)]
    assert b.grid[gtp_to_point("D4", 9)[0]][gtp_to_point("D4", 9)[1]] == EMPTY

def test_suicide_does_not_mutate():
    b = load_stones(9, {"C4": WHITE, "E4": WHITE, "D5": WHITE, "D3": WHITE})
    before = [row[:] for row in b.grid]
    seen = set(b.seen)
    with pytest.raises(IllegalMove) as exc:
        b.play(BLACK, *gtp_to_point("D4", 9))
    assert exc.value.error_type == "suicide"
    assert b.grid == before and b.seen == seen

def test_snapback_captures_before_suicide_check():
    b = load_stones(9, {"A3": BLACK, "B2": BLACK, "B1": BLACK, "A2": WHITE})
    captured = b.play(BLACK, *gtp_to_point("A1", 9))
    assert captured == [gtp_to_point("A2", 9)]
    assert b.grid[gtp_to_point("A1", 9)[0]][gtp_to_point("A1", 9)[1]] == BLACK

def test_simple_ko_then_recapture_after_tenuki():
    # 黑 C4 只剩 D4 一口气。白下 D4 提子后，白子只剩 C4 一口气。
    b = load_stones(9, {
        "C5": WHITE, "C3": WHITE, "B4": WHITE, "C4": BLACK,
        "D5": BLACK, "D3": BLACK, "E4": BLACK,
    })
    b.play(WHITE, *gtp_to_point("D4", 9))
    with pytest.raises(IllegalMove) as exc:
        b.play(BLACK, *gtp_to_point("C4", 9))
    assert exc.value.error_type == "ko_violation"
    b.play(BLACK, *gtp_to_point("A1", 9))
    b.play(WHITE, *gtp_to_point("A2", 9))
    b.play(BLACK, *gtp_to_point("C4", 9))
```

- [ ] **Step 2: 运行 `pytest tests/test_board.py -v`，确认失败**
- [ ] **Step 3: 实现 `Board.play`。** 先拒绝占点。复制棋盘后放子，移除对方气为 0 的整块，再检查己方新子所在块的气；气为 0 则抛 `suicide`，原对象不变。成功后的 `position_hash()` 若已在 `seen` 中则抛 `ko_violation` 且不变。成功时把新哈希加入 `seen`，`seen` 在 `load_stones` 时已含当前盘面。哈希只含棋子，不含手数。
- [ ] **Step 4: 测试通过**
- [ ] **Step 5: Commit** `feat: enforce chinese go play rules`

---

### Task 4: 点目与 ASCII 棋盘

**Files:**
- Modify: `backend/go_engine/board.py`
- Test: `backend/tests/test_scoring.py`

**Interfaces:**
- Consumes: `Board`, `gtp_to_point`, `point_to_gtp`
- Produces:
  - `ScoreResult(black: float, white: float, winner: str, points: dict[str, str])`
  - `Board.score(self, dead: set[tuple[int, int]], komi: float) -> ScoreResult`
  - `Board.to_ascii(self, last_move: tuple[int, int] | None = None) -> str`
  - `points` 的值只允许 `live_b`、`live_w`、`territory_b`、`territory_w`、`dame`、`dead`

- [ ] **Step 1: 写失败测试**

```python
def test_empty_board_is_all_dame_and_komi_goes_to_white():
    score = Board(9).score(set(), 5.5)
    assert score.black == 0
    assert score.white == 5.5
    assert score.winner == "W"

def test_dead_stone_becomes_opponent_territory():
    stones = {c: BLACK for c in ["B2", "C2", "D2", "B3", "D3", "B4", "C4", "D4"]}
    stones["C3"] = WHITE
    b = load_stones(9, stones)
    score = b.score({gtp_to_point("C3", 9)}, 5.5)
    assert score.points["C3"] == "territory_b"
    assert score.black == 9
    assert score.white == 5.5

def test_dame_between_both_colors_scores_nothing():
    b = load_stones(9, {"A1": BLACK, "C1": WHITE})
    score = b.score(set(), 7.5)
    assert score.points["B1"] == "dame"
    assert score.black == 1
    assert score.white == 8.5

def test_ascii_labels_skip_i_and_put_rank_1_at_the_bottom():
    text = load_stones(19, {"D4": BLACK, "Q16": WHITE}).to_ascii(gtp_to_point("D4", 19))
    lines = text.splitlines()
    assert "I" not in lines[0].split()
    assert lines[-1].startswith(" 1 ")
    assert lines[0].split()[3] == "D"
```

- [ ] **Step 2: 运行测试，确认失败**
- [ ] **Step 3: 实现点目和 ASCII。** 先拿掉死子。活子各计 1 目。空点连通块只接触一种活子颜色时归该颜色；接触两种或完全没有棋子接触时为 `dame`。白方总分加 `komi`。平分 `winner` 为 `draw`。ASCII 用 `X` 表示黑、`O` 表示白、`.` 表示空，最后一手用括号包住该字符。列头跳过 `I`，最上数据行是最大行号。
- [ ] **Step 4: 测试通过**
- [ ] **Step 5: Commit** `feat: add chinese scoring and ascii board`

---

### Task 5: SGF

**Files:**
- Create: `backend/go_engine/sgf.py`
- Test: `backend/tests/test_sgf.py`

**Interfaces:**
- Consumes: `gtp_to_point`
- Produces: `moves_to_sgf(*, size: int, komi: float, black_name: str, white_name: str, result: str, date: str, moves: list[tuple[str, str]]) -> str`。`moves` 元素是 `("B"|"W", "D4"|"PASS")`。

- [ ] **Step 1: 写失败测试**

```python
def test_sgf_header_pass_and_gtp_d4():
    text = moves_to_sgf(size=19, komi=7.5, black_name="Human", white_name="Demo",
                        result="B+F", date="2026-11-25", moves=[("B", "D4"), ("W", "PASS")])
    assert text.startswith("(;GM[1]FF[4]CA[UTF-8]SZ[19]KM[7.5]RU[Chinese]")
    assert "PB[Human]PW[Demo]RE[B+F]DT[2026-11-25]" in text
    assert ";B[dp]" in text
    assert ";W[]" in text
```

- [ ] **Step 2: 运行测试，确认失败**
- [ ] **Step 3: 实现 SGF。** GTP 列直接映射到从 `a` 起的列。SGF 行从顶边 `a` 起，所以用 `gtp_to_point` 的内部行。`PASS` 写成 `B[]` 或 `W[]`。不写 `RESIGN` 着法。
- [ ] **Step 4: 测试通过**
- [ ] **Step 5: Commit** `feat: export FF4 sgf`

---

### Task 6: 提示词与回复解析

**Files:**
- Create: `backend/go_engine/prompting.py`
- Test: `backend/tests/test_prompting.py`

**Interfaces:**
- Consumes: `classify_token`, `Board.to_ascii`
- Produces:
  - `ParsedReply(coord: str | None, error_type: str | None, error_detail: str | None)`
  - `parse_reply(text: str, size: int) -> ParsedReply`
  - `initial_messages(*, size: int, komi: float, to_play: str, mode: str, ascii_board: str, history: list[tuple[str, str]]) -> list[dict]`
  - `append_correction(messages: list[dict], assistant_text: str, error_detail: str, truncated: bool) -> list[dict]`
  - `history` 元素是 `("B"|"W", coord)`

- [ ] **Step 1: 写失败测试**

```python
def test_parse_move_markers_and_reject_bare_coord():
    assert parse_reply("分析\n**MOVE: q16**", 19).coord == "Q16"
    assert parse_reply("`MOVE: pass`", 19).coord == "PASS"
    bare = parse_reply("Q16", 19)
    assert bare.error_type == "format_error"
    assert parse_reply("MOVE: I10", 19).error_type == "out_of_bounds"
    think = parse_reply("<think>MOVE: A1</think>\n最后\nMOVE: D4", 19)
    assert think.coord == "D4"
    assert parse_reply("<think>MOVE: A1</think>", 19).error_type == "format_error"

def test_prompt_modes_and_correction_text():
    ascii_msgs = initial_messages(size=9, komi=5.5, to_play="B", mode="ascii_and_history",
                                  ascii_board="  A B\n9 . .\n", history=[("B", "D4")])
    history_msgs = initial_messages(size=9, komi=5.5, to_play="W", mode="history_only",
                                    ascii_board="SHOULD NOT APPEAR", history=[("B", "D4")])
    assert "SHOULD NOT APPEAR" not in history_msgs[-1]["content"]
    assert "1. B D4" in ascii_msgs[-1]["content"]
    assert "MOVE:" in ascii_msgs[0]["content"]
    retried = append_correction(ascii_msgs, "MOVE: D4", "该交叉点已有棋子", truncated=True)
    assert retried[-2]["content"] == "MOVE: D4"
    assert "max_tokens" in retried[-1]["content"]
```

- [ ] **Step 2: 运行测试，确认失败**
- [ ] **Step 3: 实现解析和提示词。** 先删除 `<think>...</think>`，再取最后一个 `MOVE:`。系统提示用中文，写明列跳过 `I`、禁自杀、打劫、只能在最后给出 `MOVE: <坐标|PASS|RESIGN>`。`ascii_and_history` 同时包含 ASCII 和 `1. B D4` 这种历史；`history_only` 只有尺寸、贴目、轮谁下和历史。纠错消息引用模型原文和 `error_detail`；`truncated=True` 时要求缩短推理并尽快输出 `MOVE:`，且包含「输出因达到 max_tokens 截断」。
- [ ] **Step 4: 测试通过**
- [ ] **Step 5: Commit** `feat: add go prompts and move parser`

---

### Task 7: 数据库与模型配置

**Files:**
- Create: `backend/app/database.py`, `backend/app/model_service.py`
- Test: `backend/tests/test_models.py`

**Interfaces:**
- Consumes: 无
- Produces:
  - `init_db(path: str) -> None`
  - `connect(path: str) -> aiosqlite.Connection`
  - `mask_api_key(key: str) -> str`
  - `create_model/list_models/update_model/soft_delete_model`
  - 表：`model_configs`、`games`、`moves`、`llm_attempts`，字段与设计文档第 5 节一致，另加 `model_configs.is_deleted INTEGER NOT NULL DEFAULT 0`
  - `games.model_config_id` 外键 `ON DELETE RESTRICT`。不给 `(game_id, ply, attempt_index)` 加唯一约束。

- [ ] **Step 1: 写失败测试**

```python
async def test_model_key_is_masked_and_delete_is_soft(tmp_path):
    db = str(tmp_path / "t.db")
    await init_db(db)
    created = await create_model(db, name="DeepSeek", provider="deepseek",
                                 base_url="http://127.0.0.1:8001/v1", api_key="sk-test-12345678",
                                 model_id="deepseek-chat", temperature=0.2, max_tokens=4096,
                                 timeout_sec=120, extra_params={})
    listed = await list_models(db)
    assert listed[0]["api_key_masked"].startswith("sk-")
    assert "12345678" not in listed[0]["api_key_masked"]
    await soft_delete_model(db, created["id"])
    assert await list_models(db) == []
    assert await get_model(db, created["id"], include_deleted=True) is not None
```

- [ ] **Step 2: 运行测试，确认失败**
- [ ] **Step 3: 实现建表和 CRUD。** 密钥原文只留在库内。长度至少 12 时掩码保留前 3 位和后 4 位，否则返回 `••••`。`update_model` 的 `api_key is None` 表示不改密钥。列表默认不含 `is_deleted = 1`。打开连接时执行 `PRAGMA foreign_keys = ON`。
- [ ] **Step 4: 测试通过**
- [ ] **Step 5: Commit** `feat: store model configs in sqlite`

---

### Task 8: LLM 客户端

**Files:**
- Create: `backend/app/llm_client.py`
- Test: `backend/tests/test_llm_client.py`

**Interfaces:**
- Consumes: 无
- Produces:
  - `LLMResult(content: str, reasoning: str | None, finish_reason: str | None, prompt_tokens: int | None, completion_tokens: int | None, latency_ms: int)`
  - `class LLMError(Exception)`
  - `chat(client, *, base_url: str, api_key: str, model: str, messages: list[dict], temperature: float, max_tokens: int, timeout_sec: int, extra_params: dict) -> LLMResult`
  - `base_url` 去掉末尾斜杠后拼接 `/chat/completions`

- [ ] **Step 1: 用 `httpx.MockTransport` 写失败测试：成功时读出 `reasoning_content`、`finish_reason` 和 usage；`extra_params` 进入 JSON 顶层；HTTP 500 和超时抛 `LLMError`；`http://host/v1/` 只拼出一个 `/chat/completions`。**
- [ ] **Step 2: 运行测试，确认失败**
- [ ] **Step 3: 实现客户端。** 有密钥才发送 `Authorization: Bearer`。响应正文缺失时 `content` 用空字符串。不在客户端里判断守规。
- [ ] **Step 4: 测试通过**
- [ ] **Step 5: Commit** `feat: add openai-compatible llm client`

---

### Task 9: 对局主状态机

**Files:**
- Create: `backend/app/game_service.py`, `backend/app/stats.py`
- Test: `backend/tests/test_game_flow.py`

**Interfaces:**
- Consumes: `Board`, `load_stones`, `initial_messages`, `moves_to_sgf`, `init_db`
- Produces:
  - `create_game(db, *, model_config_id: int, board_size: int, komi: float | None, human_color: str, prompt_mode: str) -> dict`
  - `get_game(db, game_id: int) -> dict`
  - `list_games(db, *, model_config_id: int | None, board_size: int | None, prompt_mode: str | None, status: str | None, termination: str | None, include_undo: bool, limit: int, offset: int) -> dict`
  - `commit_move(db, game_id: int, *, actor: str, coord: str, attempts: list[dict] | None = None) -> dict`
  - `human_move(db, game_id: int, coord: str) -> dict`
  - `undo(db, game_id: int) -> dict`
  - `resign(db, game_id: int) -> dict`
  - `score_preview(db, game_id: int, dead: list[str]) -> dict`
  - `score_confirm(db, game_id: int, dead: list[str]) -> dict`
  - `resume(db, game_id: int) -> dict`
  - `replay_board(moves: list[dict], size: int) -> Board`，只重放 `is_reverted = false` 且 `coord` 不是 `RESIGN` 的着法
  - 返回的 game dict 含 `stones`、`to_move`（`human`/`llm`/对局结束时 `None`）、`moves`、`pending_attempts`、`stats`

- [ ] **Step 1: 写失败测试**

```python
async def test_two_passes_enter_scoring_and_resume_does_not_count_as_undo(tmp_path):
    db, game = await start_game(tmp_path, human_color="B")
    await human_move(db, game["id"], "PASS")
    state = await commit_move(db, game["id"], actor="llm", coord="PASS")
    assert state["status"] == "scoring"
    resumed = await resume(db, game["id"])
    assert resumed["status"] == "playing"
    assert resumed["to_move"] == "human"
    assert resumed["has_undo"] is False

async def test_undo_marks_rows_reverted(tmp_path):
    db, game = await start_game(tmp_path, human_color="B")
    await human_move(db, game["id"], "D4")
    await commit_move(db, game["id"], actor="llm", coord="Q16")
    state = await undo(db, game["id"])
    assert state["stones"] == []
    assert state["has_undo"] is True
    assert await count_rows(db, "moves") == 2
    assert all(row["is_reverted"] for row in await all_moves(db, game["id"]))
```

`commit_move` 是人类落子和模型落子共用的入库函数。另写：人类在非己方回合返回冲突；占点返回 `occupied` 且不写 `moves`；`score_confirm` 用 Task 4 的死子局面得到黑 9、白 7.5；最后一手是模型 `PASS` 时 `resume` 保留两手 `PASS`。`list_games` 按 `limit` 返回 `{items, total}`。

- [ ] **Step 2: 运行测试，确认失败**
- [ ] **Step 3: 实现 `commit_move`、人类回合、连续 PASS 进入 `scoring`、认输、悔棋和点目。** `human_move` 校验通过后调用 `commit_move`。创建对局时把模型配置（含密钥）写入 `model_config_snapshot_json`。`komi is None` 时按路数取默认值。悔棋回到人类可落子的上一局面：有未落子的模型尝试时，撤销这些尝试和人类上一手；否则撤销模型上一手加人类上一手。点目 `resume` 只在最后一手是人类 `PASS` 时撤销该手，且不设置 `has_undo`。死子坐标若是空点，预览和确认都拒绝。
- [ ] **Step 4: 测试通过**
- [ ] **Step 5: Commit** `feat: add human game flow`

---

### Task 10: 模型落子、三次重试与断点

**Files:**
- Modify: `backend/app/game_service.py`
- Test: `backend/tests/test_ai_move.py`

**Interfaces:**
- Consumes: `parse_reply`, `append_correction`, `commit_move`, `LLMResult`, `LLMError`
- Produces:
  - `run_ai_move(db, game_id: int, llm, is_disconnected) -> AsyncIterator[dict]`
  - 事件名只允许 `attempt_start`、`attempt_failed`、`move_committed`、`game_over`、`api_error`
  - `ScriptedLLM(script: list[LLMResult | Exception])`，放在测试文件里

`next_rule_index` 等于当前 ply 上未撤销、且 `error_type != api_error` 的尝试条数。`api_error` 写入同一 `attempt_index` 后停止本轮，不增加这个条数。

- [ ] **Step 1: 写失败测试**

```python
async def test_third_retry_forfeits_and_keeps_earlier_errors(tmp_path):
    db, game = await start_game(tmp_path, human_color="W")
    llm = ScriptedLLM([reply("没有坐标")] * 4)
    events = [event async for event in run_ai_move(db, game["id"], llm, lambda: False)]
    assert events[-1]["event"] == "game_over"
    assert events[-1]["data"]["termination"] == "forfeit_illegal"
    assert events[-1]["data"]["winner"] == "W"
    state = await get_game(db, game["id"])
    assert len(state["pending_attempts"]) == 4
    assert state["stats"]["violation_count"] == 4
    assert state["stats"]["first_legal_rate"] == 0

async def test_api_error_does_not_consume_retry_slot(tmp_path):
    db, game = await start_game(tmp_path, human_color="W")
    first = ScriptedLLM([reply("MOVE: Z9"), LLMError("timeout")])
    events = [event async for event in run_ai_move(db, game["id"], first, lambda: False)]
    assert events[-1]["event"] == "api_error"
    state = await get_game(db, game["id"])
    assert state["status"] == "playing"
    assert [a["attempt_index"] for a in state["pending_attempts"]] == [0, 1]
    second = ScriptedLLM([reply("MOVE: D4")])
    done = [event async for event in run_ai_move(db, game["id"], second, lambda: False)]
    assert done[-1]["event"] == "move_committed"
    state = await get_game(db, game["id"])
    assert state["stats"]["violation_count"] == 1
    assert state["stats"]["violations_by_type"]["out_of_bounds"] == 1
    assert "api_error" not in state["stats"]["violations_by_type"]

async def test_length_with_move_is_legal_and_without_move_is_format_error(tmp_path):
    db, game = await start_game(tmp_path, human_color="W")
    llm = ScriptedLLM([
        reply("", finish_reason="length"),
        reply("MOVE: D4", finish_reason="length"),
    ])
    events = [event async for event in run_ai_move(db, game["id"], llm, lambda: False)]
    assert events[1]["data"]["error_type"] == "format_error"
    assert "max_tokens" in events[1]["data"]["error_detail"]
    assert events[-1]["event"] == "move_committed"
```

再写：`is_disconnected()` 在第二次请求前返回真时，对局仍是 `playing`，且没有新的判负；同一局锁被占用时第二次调用得到一个 `api_error` 事件且 `retryable` 为真，不并发改同一 ply。

- [ ] **Step 2: 运行测试，确认失败**
- [ ] **Step 3: 实现重试循环。** 合法着法、`PASS` 和 `RESIGN` 都调用 `commit_move`。每收到模型结果先入库再发事件。五类错误追加纠错消息并继续，直到 `attempt_index` 3 仍失败才判负。`LLMError` 记 `api_error` 后结束生成器。`RESIGN` 记人类胜、`termination = resign_llm`。每局一把 `asyncio.Lock`，锁占用时不启动第二次推理。
- [ ] **Step 4: 测试通过**
- [ ] **Step 5: Commit** `feat: retry illegal model moves three times`

---

### Task 11: 统计、看板与导出

**Files:**
- Modify: `backend/app/stats.py`, `backend/app/game_service.py`
- Test: `backend/tests/test_stats.py`

**Interfaces:**
- Consumes: Task 9–10 写入的行
- Produces: `dashboard(db, *, board_size: int | None, prompt_mode: str | None, include_undo: bool = False, finished_only: bool = True) -> list[dict]`；`export_sgf(db, game_id: int) -> str`；`export_jsonl(db, game_id: int) -> str`

已结算决策手：未撤销的模型着法，加上违规判负那一手未落子的 ply。未完成的正在重试手不计入决策手数和平均重试，但它的五类错误立刻计入 `violation_count`。平均重试等于各已结算手成功尝试的 `attempt_index`（判负手按 3）之和除以决策手数。平均耗时只平均 `error_type` 不是 `api_error` 的尝试。

- [ ] **Step 1: 写失败测试。** 一局 1 手判负、另一局同一模型下出 2 手且都是首次合法：微平均首次合法率是 `2/3`，不是两局平均值 `0.5`。`api_error` 的耗时不进入平均。`include_undo=false` 时整局 `has_undo` 的对局不出现。同一配置先下完一局再把 `model_id` 改成别的模型并再下一局，看板得到两行。SGF 不含已撤销手。JSONL 每行有 `attempts`、`is_reverted`、`board_ascii_before` 和 `move_history_before`。
- [ ] **Step 2: 运行测试，确认失败**
- [ ] **Step 3: 实现 `stats.py` 与两个导出。** 胜率分母是已结束对局数，分子是模型颜色获胜的局数；`forfeit_illegal` 单独计数，同时算负。SGF 结果：点目 `B+3.5` 这种差值，认输 `B+R`/`W+R`，违规 `B+F`/`W+F`。JSONL 的盘面按该决策发生前的未撤销主线重建，`prompt_messages` 原样保留。
- [ ] **Step 4: 测试通过**
- [ ] **Step 5: Commit** `feat: aggregate model comparison stats`

---

### Task 12: HTTP API

**Files:**
- Create: `backend/app/main.py`, `backend/app/schemas.py`, `backend/app/routers/models.py`, `backend/app/routers/games.py`, `backend/app/routers/dashboard.py`
- Test: `backend/tests/test_api.py`

**Interfaces:**
- Consumes: Task 7–11 的服务函数
- Produces: 设计文档第 6 节的全部路径。`POST /api/games/{id}/ai-move` 返回 `text/event-stream`。数据库路径默认 `backend/data/llmgo.db`，测试用依赖覆盖。

- [ ] **Step 1: 用 `fastapi.testclient` 和 `ScriptedLLM` 依赖覆盖写失败测试：创建模型、`POST /api/models/{id}/test` 在假 LLM 上返回耗时、创建对局、人类落子、SSE 中出现 `move_committed`、`GET /api/games?limit=1` 返回 `total`、看板查询、导出 `format=sgf` 的响应头含 `filename`。**
- [ ] **Step 2: 运行测试，确认失败**
- [ ] **Step 3: 实现路由。** 路由只做参数校验和状态码：规则错误 400，回合冲突或状态冲突 409，找不到 404。CORS 允许 `http://127.0.0.1:5173` 和 `http://localhost:5173`。若 `frontend/dist` 存在则托管静态文件。SSE 在客户端断开时取消生成器。
- [ ] **Step 4: 测试通过**
- [ ] **Step 5: Commit** `feat: expose game and dashboard api`

---

### Task 13: 棋盘几何与 SVG 棋盘

**Files:**
- Create: `frontend/src/lib/boardGeometry.ts`, `frontend/src/components/GoBoard.tsx`
- Test: `frontend/src/lib/boardGeometry.test.ts`

**Interfaces:**
- Consumes: 后端 GTP 规则，不调用后端
- Produces:
  - `starPoints(size: 9 | 13 | 19): Array<[row: number, col: number]>`，`row 0` 为顶边
  - `pointToGtp(row: number, col: number, size: number): string`
  - `nearestIntersection(x: number, y: number, size: number, origin: number, cell: number): string | null`
  - `groupCoords(stones: Array<{coord: string; color: "B" | "W"}>, coord: string): string[]`

- [ ] **Step 1: 写失败测试**

```ts
it("keeps GTP rank 1 at the bottom and skips I", () => {
  expect(pointToGtp(18, 0, 19)).toBe("A1");
  expect(pointToGtp(15, 3, 19)).toBe("D4");
  expect(starPoints(19)).toContainEqual([15, 3]);
  expect(nearestIntersection(0, 0, 19, 0, 10)).toBe("A19");
});
```

再断言 9 路星位含 `[2, 2]`、`[4, 4]`、`[6, 6]`，13 路含 `[3, 3]`、`[6, 6]`、`[9, 9]`。同色四连只返回这一块。

- [ ] **Step 2: 运行 `npx vitest run src/lib/boardGeometry.test.ts`，确认失败**
- [ ] **Step 3: 实现几何和 `GoBoard`。** 木色底 `#e6d2ad`，线 `#3f2f22`，黑子 `#171717`，白子 `#f8f5ef`。绘制坐标、星位、最后一手方环、悬停半透明预落子。`mode="score"` 时点击交给 `onToggleDead`，不预落子。死子打叉，领地用低透明度色块。
- [ ] **Step 4: Vitest 通过**
- [ ] **Step 5: Commit** `feat: add interactive go board`

---

### Task 14: 模型配置页

**Files:**
- Create: `frontend/src/api/client.ts`, `frontend/src/types.ts`, `frontend/src/pages/ModelsPage.tsx`
- Modify: `frontend/src/App.tsx`

**Interfaces:**
- Consumes: `/api/models` 与 `/api/models/{id}/test`
- Produces: `api.models.list/create/update/remove/test`。页面路由 `/models`。

- [ ] **Step 1: 写 client 的 URL 拼接单测：`test` 请求发到 `/api/models/3/test`，更新时 `api_key` 省略则 JSON 不含该字段。**
- [ ] **Step 2: 运行该单测，确认失败**
- [ ] **Step 3: 实现页面。** 字段为名称、供应商标签、Base URL、密钥、模型 ID、temperature、max_tokens、timeout、额外 JSON。支持保存、复制为新配置、软删除和测试连接。密钥只显示掩码，编辑时留空表示不修改。
- [ ] **Step 4: 单测和 `npm run build` 通过**
- [ ] **Step 5: Commit** `feat: add model configuration page`

---

### Task 15: 实时对弈页

**Files:**
- Create: `frontend/src/pages/ArenaPage.tsx`, `frontend/src/components/NewGameModal.tsx`, `frontend/src/components/MoveLog.tsx`
- Modify: `frontend/src/api/client.ts`

**Interfaces:**
- Consumes: `GoBoard`，`POST /api/games`，`/human-move`，`/ai-move` SSE，`/undo`，`/resign`，`/score-preview`，`/score-confirm`，`/resume`
- Produces: 路由 `/play/:id`。SSE 客户端按事件名回调。

- [ ] **Step 1: 写 SSE 解析单测：两段分片拼出 `event: attempt_failed` 和多行 `data:`，得到一个对象；`api_error` 不会被当成落子。**
- [ ] **Step 2: 运行单测，确认失败**
- [ ] **Step 3: 实现开局弹窗和对弈页。** 可选路数、执色、贴目、提示模式和模型。人类执白进入页面后自动请求模型第一手。右侧显示首次合法率、总犯错、五类计数和双方提子数，并可切换手数。失败尝试用琥珀色展开原文、思考和纠错原因。`api_error` 显示横幅和「重试模型请求」。点目时点击棋子切换整块死活并调用预览，按钮为「确认结算」和「继续对弈」。进行中的按钮是「停一手」「悔棋」「认输」。
- [ ] **Step 4: 单测和 `npm run build` 通过**
- [ ] **Step 5: Commit** `feat: add live arena page`

---

### Task 16: 历史与复盘

**Files:**
- Create: `frontend/src/pages/HistoryPage.tsx`, `frontend/src/pages/ReplayPage.tsx`

**Interfaces:**
- Consumes: `GET /api/games`、`GET /api/games/{id}`、导出 URL
- Produces: 路由 `/history` 与 `/replay/:id`

- [ ] **Step 1: 写纯函数测试 `visiblePrefix(moves, cursor)`：光标 2 时只保留前两手未撤销主线，并给出当时的最后一手。**
- [ ] **Step 2: 运行测试，确认失败**
- [ ] **Step 3: 实现列表和复盘。** 筛选模型、路数、提示模式、结束原因和是否包含悔棋局，并用 `limit`/`offset` 翻页。每行可导出 SGF 与 JSONL。复盘用首手、上一手、下一手、末手和左右方向键；选中模型手时显示该手全部尝试、提示词和思考。
- [ ] **Step 4: 测试和 `npm run build` 通过**
- [ ] **Step 5: Commit** `feat: add history and replay`

---

### Task 17: 多模型看板

**Files:**
- Create: `frontend/src/pages/DashboardPage.tsx`

**Interfaces:**
- Consumes: `GET /api/dashboard`
- Produces: 路由 `/dashboard`

- [ ] **Step 1: 写排序纯函数测试：按首次合法率降序时 `null` 放在最后。**
- [ ] **Step 2: 运行测试，确认失败**
- [ ] **Step 3: 实现看板。** 筛选路数、提示模式、包含悔棋局、仅完赛对局，默认后两项为关、开。表格可按胜率、首次合法率、犯错数和耗时排序。Recharts 画首次合法率柱状图、五类错误堆叠图和平均耗时柱状图。没有对局时显示说明，不画空坐标轴。
- [ ] **Step 4: 测试和 `npm run build` 通过**
- [ ] **Step 5: Commit** `feat: add model comparison dashboard`

---

### Task 18: 端到端核对

**Files:**
- Modify: `README.md`
- Test: 已有前后端测试

**Interfaces:**
- Consumes: 全部路由和页面
- Produces: README 中的启动步骤与真实页面一致

- [ ] **Step 1: 运行 `pytest -v` 和 `npm run build`，记录失败用例**
- [ ] **Step 2: 修复失败，不放宽前面任务里的断言**
- [ ] **Step 3: 启动前后端。** 另起一个只实现 `/v1/chat/completions` 的本地假模型：第一次返回 `MOVE: Z9`，之后返回 `MOVE: D4`。走通一局 9 路，确认非法坐标留在着法流里且看板能看到这次犯错。再用浏览器核对 19 路 `D4` 落在左下星位附近、点目切换整块、历史复盘能打开该手提示词。
- [ ] **Step 4: 把实际启动命令和「密钥只保存在本地 SQLite」写进 README**
- [ ] **Step 5: Commit** `docs: describe arena setup`

---

## Self-Review

- 设计文档第 3–8 节分别落在 Task 2–6（规则、提示、SGF）、Task 7–8（模型接入）、Task 9–12（重试、悔棋、点目、接口）、Task 13–17（四种页面）、Task 11（JSONL/SGF 和看板口径）。
- Review Focus 的五项分别由 Task 3、Task 3、Task 10、Task 10、Task 2 加 Task 13 的测试钉住。
- `attempt_index` 的续接定义只在 Task 10，统计公式只在 Task 11，两边的「已结算决策手」用同一句话。
- 计划没有写 RL、KataGo、登录和模型互弈。
