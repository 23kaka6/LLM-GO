import re

import aiosqlite

from app.config import MYSQL_TARGET, mysql_settings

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

MYSQL_SCHEMA = [
    """
    CREATE TABLE IF NOT EXISTS model_configs (
        id BIGINT AUTO_INCREMENT PRIMARY KEY,
        endpoint_id BIGINT NULL,
        name TEXT NOT NULL,
        provider TEXT NOT NULL,
        base_url TEXT NOT NULL,
        api_key TEXT NOT NULL,
        model_id TEXT NOT NULL,
        temperature DOUBLE NOT NULL DEFAULT 0.2,
        max_tokens INTEGER NOT NULL DEFAULT 4096,
        timeout_sec INTEGER NOT NULL DEFAULT 120,
        extra_params_json LONGTEXT NOT NULL,
        is_deleted TINYINT NOT NULL DEFAULT 0,
        created_at VARCHAR(35) NOT NULL,
        updated_at VARCHAR(35) NOT NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS api_endpoints (
        id BIGINT AUTO_INCREMENT PRIMARY KEY,
        name TEXT NOT NULL,
        provider TEXT NOT NULL,
        base_url TEXT NOT NULL,
        api_key TEXT NOT NULL,
        is_deleted TINYINT NOT NULL DEFAULT 0,
        created_at VARCHAR(35) NOT NULL,
        updated_at VARCHAR(35) NOT NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS games (
        id BIGINT AUTO_INCREMENT PRIMARY KEY,
        model_config_id BIGINT NOT NULL,
        model_name TEXT NULL,
        model_id_snapshot TEXT NULL,
        model_config_snapshot_json LONGTEXT NULL,
        board_size INTEGER NULL,
        komi DOUBLE NULL,
        human_color VARCHAR(1) NULL,
        prompt_mode VARCHAR(32) NULL,
        max_retries INTEGER NOT NULL DEFAULT 3,
        status VARCHAR(16) NULL,
        winner VARCHAR(5) NULL,
        termination VARCHAR(32) NULL,
        black_score DOUBLE NULL,
        white_score DOUBLE NULL,
        dead_stones_json LONGTEXT NULL,
        has_undo TINYINT NOT NULL DEFAULT 0,
        thinking_started_at VARCHAR(35) NULL,
        players_json LONGTEXT NULL,
        created_at VARCHAR(35) NULL,
        finished_at VARCHAR(35) NULL,
        FOREIGN KEY (model_config_id) REFERENCES model_configs(id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS moves (
        id BIGINT AUTO_INCREMENT PRIMARY KEY,
        game_id BIGINT NOT NULL,
        ply INTEGER NULL,
        actor VARCHAR(8) NULL,
        color VARCHAR(1) NULL,
        coord VARCHAR(16) NULL,
        captured_coords_json LONGTEXT NULL,
        board_hash TEXT NULL,
        is_reverted TINYINT NOT NULL DEFAULT 0,
        created_at VARCHAR(35) NULL,
        FOREIGN KEY (game_id) REFERENCES games(id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS llm_attempts (
        id BIGINT AUTO_INCREMENT PRIMARY KEY,
        game_id BIGINT NOT NULL,
        ply INTEGER NULL,
        attempt_index INTEGER NULL,
        prompt_messages_json LONGTEXT NULL,
        raw_content LONGTEXT NULL,
        reasoning_content LONGTEXT NULL,
        finish_reason VARCHAR(32) NULL,
        parsed_coord VARCHAR(16) NULL,
        is_valid TINYINT NULL,
        error_type VARCHAR(32) NULL,
        error_detail LONGTEXT NULL,
        latency_ms INTEGER NULL,
        prompt_tokens INTEGER NULL,
        completion_tokens INTEGER NULL,
        is_reverted TINYINT NOT NULL DEFAULT 0,
        created_at VARCHAR(35) NULL,
        FOREIGN KEY (game_id) REFERENCES games(id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
]


class Row(dict):
    def __init__(self, row, description):
        if isinstance(row, dict):
            super().__init__(row)
        else:
            super().__init__(zip((column[0] for column in description), row))

    def __getitem__(self, key):
        if isinstance(key, int):
            return list(self.values())[key]
        return super().__getitem__(key)


def _mysql_sql(sql: str) -> str:
    result: list[str] = []
    quote: str | None = None
    index = 0
    while index < len(sql):
        char = sql[index]
        if quote:
            result.append(char)
            if char == "\\" and index + 1 < len(sql):
                result.append(sql[index + 1])
                index += 2
                continue
            if char == quote:
                if index + 1 < len(sql) and sql[index + 1] == quote:
                    result.append(sql[index + 1])
                    index += 2
                    continue
                quote = None
        elif char in "'\"`":
            quote = char
            result.append(char)
        elif char == "?":
            result.append("%s")
        else:
            result.append(char)
        index += 1
    return "".join(result)


class _MysqlCursor:
    def __init__(self, cursor):
        self._cursor = cursor
        self._description = cursor.description
        self.lastrowid = cursor.lastrowid

    def _row(self, row):
        return None if row is None else Row(row, self._description)

    async def fetchone(self):
        row = self._row(await self._cursor.fetchone())
        await self._cursor.close()
        return row

    async def fetchall(self):
        rows = [self._row(row) for row in await self._cursor.fetchall()]
        await self._cursor.close()
        return rows


class _MysqlConnection:
    def __init__(self, conn):
        self._conn = conn

    async def execute(self, sql: str, args=()):
        cursor = await self._conn.cursor()
        cursor.execute(_mysql_sql(sql), args)
        if cursor.description is None:
            await cursor.close()
        return _MysqlCursor(cursor)

    async def commit(self):
        await self._conn.commit()

    async def rollback(self):
        await self._conn.rollback()

    async def close(self):
        await self._conn.ensure_closed()


async def _open_mysql():
    try:
        import aiomysql
    except ImportError as exc:
        raise RuntimeError("MySQL 支持需要安装 aiomysql") from exc
    settings = mysql_settings()
    if not settings["password"]:
        raise RuntimeError("使用 MySQL 时必须设置 MYSQL_PASSWORD 环境变量")
    return await aiomysql.connect(**settings, autocommit=False, charset="utf8mb4")


async def _ensure_mysql_database():
    try:
        import aiomysql
    except ImportError as exc:
        raise RuntimeError("MySQL 支持需要安装 aiomysql") from exc
    settings = mysql_settings()
    if not settings["password"]:
        raise RuntimeError("使用 MySQL 时必须设置 MYSQL_PASSWORD 环境变量")
    database = settings.pop("database")
    if not re.fullmatch(r"[A-Za-z0-9_]+", database):
        raise RuntimeError("MYSQL_DATABASE 只能包含字母、数字和下划线")
    conn = await aiomysql.connect(**settings, autocommit=True, charset="utf8mb4")
    try:
        async with conn.cursor() as cursor:
            await cursor.execute(f"CREATE DATABASE IF NOT EXISTS `{database}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci")
    finally:
        conn.close()


async def connect(path: str):
    if path != MYSQL_TARGET:
        conn = await aiosqlite.connect(path)
        await conn.execute("PRAGMA foreign_keys = ON")
        conn.row_factory = aiosqlite.Row
        return conn
    await _ensure_mysql_database()
    return _MysqlConnection(await _open_mysql())


async def init_db(path: str) -> None:
    conn = await connect(path)
    try:
        if path == MYSQL_TARGET:
            for statement in MYSQL_SCHEMA:
                await conn.execute(statement)
        else:
            await conn.executescript(SCHEMA)
        await _migrate(conn, path)
        await conn.commit()
    finally:
        await conn.close()


async def _columns(conn, table: str, backend: str) -> list[str]:
    if backend == MYSQL_TARGET:
        rows = await (
            await conn.execute(
                "SELECT COLUMN_NAME FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = ?",
                (table,),
            )
        ).fetchall()
    else:
        rows = await (await conn.execute(f"PRAGMA table_info({table})")).fetchall()
    return [row[1] for row in rows]


async def _migrate(conn: aiosqlite.Connection, backend: str) -> None:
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
    columns = await _columns(conn, "model_configs", backend)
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
    game_columns = await _columns(conn, "games", backend)
    if "thinking_started_at" not in game_columns:
        await conn.execute("ALTER TABLE games ADD COLUMN thinking_started_at TEXT")
    if "players_json" not in game_columns:
        await conn.execute("ALTER TABLE games ADD COLUMN players_json TEXT")
