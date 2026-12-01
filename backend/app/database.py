import aiosqlite

SCHEMA = """
CREATE TABLE IF NOT EXISTS model_configs (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    provider TEXT NOT NULL,
    base_url TEXT NOT NULL,
    api_key TEXT NOT NULL,
    model_id TEXT NOT NULL,
    temperature REAL NOT NULL DEFAULT 0.2,
    max_tokens INTEGER NOT NULL DEFAULT 4096,
    timeout_sec INTEGER NOT NULL DEFAULT 120,
    extra_params_json TEXT NOT NULL DEFAULT '{}',
    is_deleted INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS games (
    id INTEGER PRIMARY KEY,
    model_config_id INTEGER NOT NULL REFERENCES model_configs(id) ON DELETE RESTRICT,
    model_name TEXT,
    model_id_snapshot TEXT,
    model_config_snapshot_json TEXT,
    board_size INTEGER,
    komi REAL,
    human_color TEXT,
    prompt_mode TEXT,
    max_retries INTEGER NOT NULL DEFAULT 3,
    status TEXT,
    winner TEXT,
    termination TEXT,
    black_score REAL,
    white_score REAL,
    dead_stones_json TEXT,
    has_undo INTEGER NOT NULL DEFAULT 0,
    thinking_started_at TEXT,
    players_json TEXT,
    created_at TEXT,
    finished_at TEXT
);

CREATE TABLE IF NOT EXISTS moves (
    id INTEGER PRIMARY KEY,
    game_id INTEGER NOT NULL REFERENCES games(id),
    ply INTEGER,
    actor TEXT,
    color TEXT,
    coord TEXT,
    captured_coords_json TEXT,
    board_hash TEXT,
    is_reverted INTEGER NOT NULL DEFAULT 0,
    created_at TEXT
);

CREATE TABLE IF NOT EXISTS llm_attempts (
    id INTEGER PRIMARY KEY,
    game_id INTEGER NOT NULL REFERENCES games(id),
    ply INTEGER,
    attempt_index INTEGER,
    prompt_messages_json TEXT,
    raw_content TEXT,
    reasoning_content TEXT,
    finish_reason TEXT,
    parsed_coord TEXT,
    is_valid INTEGER,
    error_type TEXT,
    error_detail TEXT,
    latency_ms INTEGER,
    prompt_tokens INTEGER,
    completion_tokens INTEGER,
    is_reverted INTEGER NOT NULL DEFAULT 0,
    created_at TEXT
);
"""


async def connect(path: str) -> aiosqlite.Connection:
    conn = await aiosqlite.connect(path)
    await conn.execute("PRAGMA foreign_keys = ON")
    conn.row_factory = aiosqlite.Row
    return conn


async def init_db(path: str) -> None:
    conn = await connect(path)
    try:
        await conn.executescript(SCHEMA)
        await _migrate(conn)
        await conn.commit()
    finally:
        await conn.close()


async def _migrate(conn: aiosqlite.Connection) -> None:
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS api_endpoints (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            provider TEXT NOT NULL,
            base_url TEXT NOT NULL,
            api_key TEXT NOT NULL,
            is_deleted INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    columns = [
        row[1]
        for row in await (await conn.execute("PRAGMA table_info(model_configs)")).fetchall()
    ]
    if "endpoint_id" not in columns:
        await conn.execute("ALTER TABLE model_configs ADD COLUMN endpoint_id INTEGER")
    orphans = await (
        await conn.execute("SELECT * FROM model_configs WHERE endpoint_id IS NULL")
    ).fetchall()
    for row in orphans:
        cursor = await conn.execute(
            """
            INSERT INTO api_endpoints (
                name, provider, base_url, api_key, is_deleted, created_at, updated_at
            ) VALUES (?, ?, ?, ?, 0, ?, ?)
            """,
            (
                row["name"],
                row["provider"],
                row["base_url"],
                row["api_key"],
                row["created_at"],
                row["updated_at"],
            ),
        )
        await conn.execute(
            "UPDATE model_configs SET endpoint_id = ? WHERE id = ?",
            (cursor.lastrowid, row["id"]),
        )
    game_columns = [
        row[1]
        for row in await (await conn.execute("PRAGMA table_info(games)")).fetchall()
    ]
    if "thinking_started_at" not in game_columns:
        await conn.execute("ALTER TABLE games ADD COLUMN thinking_started_at TEXT")
    if "players_json" not in game_columns:
        await conn.execute("ALTER TABLE games ADD COLUMN players_json TEXT")
