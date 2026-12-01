import json
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from app.database import connect


def mask_api_key(key: str) -> str:
    if len(key) >= 12:
        return f"{key[:3]}...{key[-4:]}"
    return "••••"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _to_public(row) -> dict:
    data = dict(row)
    secret = data.pop("api_key", None)
    if secret is not None:
        data["api_key_masked"] = mask_api_key(secret)
    raw = data.get("extra_params_json")
    if isinstance(raw, str):
        data["extra_params"] = json.loads(raw)
    return data


@asynccontextmanager
async def _connection(path: str):
    conn = await connect(path)
    try:
        yield conn
    finally:
        await conn.close()


async def create_model(
    path: str,
    *,
    name: str,
    provider: str,
    base_url: str,
    api_key: str,
    model_id: str,
    temperature: float = 0.2,
    max_tokens: int = 4096,
    timeout_sec: int = 120,
    extra_params: dict | None = None,
    endpoint_id: int | None = None,
) -> dict:
    payload = {} if extra_params is None else extra_params
    stamp = _now()
    async with _connection(path) as conn:
        if endpoint_id is None:
            cursor = await conn.execute(
                """
                INSERT INTO api_endpoints (
                    name, provider, base_url, api_key, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (name, provider, base_url, api_key, stamp, stamp),
            )
            endpoint_id = cursor.lastrowid
        else:
            endpoint = await (
                await conn.execute(
                    "SELECT * FROM api_endpoints WHERE id = ? AND is_deleted = 0",
                    (endpoint_id,),
                )
            ).fetchone()
            if endpoint is None:
                return None
            provider = endpoint["provider"]
            base_url = endpoint["base_url"]
            api_key = endpoint["api_key"]
        cursor = await conn.execute(
            """
            INSERT INTO model_configs (
                endpoint_id, name, provider, base_url, api_key, model_id,
                temperature, max_tokens, timeout_sec, extra_params_json,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                endpoint_id,
                name,
                provider,
                base_url,
                api_key,
                model_id.strip(),
                temperature,
                max_tokens,
                timeout_sec,
                json.dumps(payload, ensure_ascii=False),
                stamp,
                stamp,
            ),
        )
        await conn.commit()
        created_id = cursor.lastrowid
        row = await (
            await conn.execute("SELECT * FROM model_configs WHERE id = ?", (created_id,))
        ).fetchone()
    return _to_public(row)


async def list_models(path: str) -> list[dict]:
    async with _connection(path) as conn:
        rows = await (
            await conn.execute(
                "SELECT * FROM model_configs WHERE is_deleted = 0 ORDER BY id"
            )
        ).fetchall()
    return [_to_public(row) for row in rows]


async def get_model(path: str, model_config_id: int, include_deleted: bool = False) -> dict | None:
    sql = "SELECT * FROM model_configs WHERE id = ?"
    if not include_deleted:
        sql += " AND is_deleted = 0"
    async with _connection(path) as conn:
        row = await (await conn.execute(sql, (model_config_id,))).fetchone()
    if row is None:
        return None
    return _to_public(row)


async def update_model(
    path: str,
    model_config_id: int,
    *,
    name: str | None = None,
    provider: str | None = None,
    base_url: str | None = None,
    api_key: str | None = None,
    model_id: str | None = None,
    temperature: float | None = None,
    max_tokens: int | None = None,
    timeout_sec: int | None = None,
    extra_params: dict | None = None,
) -> dict | None:
    fields: dict[str, object] = {}
    if name is not None:
        fields["name"] = name
    if provider is not None:
        fields["provider"] = provider
    if base_url is not None:
        fields["base_url"] = base_url
    if api_key is not None:
        fields["api_key"] = api_key
    if model_id is not None:
        fields["model_id"] = model_id.strip()
    if temperature is not None:
        fields["temperature"] = temperature
    if max_tokens is not None:
        fields["max_tokens"] = max_tokens
    if timeout_sec is not None:
        fields["timeout_sec"] = timeout_sec
    if extra_params is not None:
        fields["extra_params_json"] = json.dumps(extra_params, ensure_ascii=False)

    async with _connection(path) as conn:
        existing = await (
            await conn.execute("SELECT id FROM model_configs WHERE id = ?", (model_config_id,))
        ).fetchone()
        if existing is None:
            return None
        if fields:
            fields["updated_at"] = _now()
            assignments = ", ".join(f"{column} = ?" for column in fields)
            await conn.execute(
                f"UPDATE model_configs SET {assignments} WHERE id = ?",
                (*fields.values(), model_config_id),
            )
            await conn.commit()
        row = await (
            await conn.execute("SELECT * FROM model_configs WHERE id = ?", (model_config_id,))
        ).fetchone()
    return _to_public(row)


async def soft_delete_model(path: str, model_config_id: int) -> None:
    async with _connection(path) as conn:
        await conn.execute(
            "UPDATE model_configs SET is_deleted = 1, updated_at = ? WHERE id = ?",
            (_now(), model_config_id),
        )
        await conn.commit()


async def list_endpoints(path: str) -> list[dict]:
    async with _connection(path) as conn:
        endpoints = await (
            await conn.execute(
                "SELECT * FROM api_endpoints WHERE is_deleted = 0 ORDER BY id"
            )
        ).fetchall()
        models = await (
            await conn.execute(
                "SELECT * FROM model_configs WHERE is_deleted = 0 ORDER BY id"
            )
        ).fetchall()
    grouped: dict[int, list[dict]] = {}
    for model in models:
        grouped.setdefault(model["endpoint_id"], []).append(_to_public(model))
    result = []
    for endpoint in endpoints:
        public = _to_public(endpoint)
        public["models"] = grouped.get(endpoint["id"], [])
        result.append(public)
    return result


async def create_endpoint(
    path: str, *, name: str, provider: str, base_url: str, api_key: str
) -> dict:
    stamp = _now()
    async with _connection(path) as conn:
        cursor = await conn.execute(
            """
            INSERT INTO api_endpoints (
                name, provider, base_url, api_key, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (name, provider, base_url.strip(), api_key, stamp, stamp),
        )
        await conn.commit()
        row = await (
            await conn.execute("SELECT * FROM api_endpoints WHERE id = ?", (cursor.lastrowid,))
        ).fetchone()
    public = _to_public(row)
    public["models"] = []
    return public


async def update_endpoint(
    path: str,
    endpoint_id: int,
    *,
    name: str | None = None,
    provider: str | None = None,
    base_url: str | None = None,
    api_key: str | None = None,
) -> dict | None:
    async with _connection(path) as conn:
        current = await (
            await conn.execute(
                "SELECT * FROM api_endpoints WHERE id = ? AND is_deleted = 0",
                (endpoint_id,),
            )
        ).fetchone()
        if current is None:
            return None
        stamp = _now()
        updated = {
            "name": current["name"] if name is None else name,
            "provider": current["provider"] if provider is None else provider,
            "base_url": current["base_url"] if base_url is None else base_url.strip(),
            "api_key": current["api_key"] if api_key is None else api_key,
        }
        await conn.execute(
            """
            UPDATE api_endpoints
            SET name = ?, provider = ?, base_url = ?, api_key = ?, updated_at = ?
            WHERE id = ?
            """,
            (*updated.values(), stamp, endpoint_id),
        )
        await conn.execute(
            """
            UPDATE model_configs
            SET provider = ?, base_url = ?, api_key = ?, updated_at = ?
            WHERE endpoint_id = ? AND is_deleted = 0
            """,
            (updated["provider"], updated["base_url"], updated["api_key"], stamp, endpoint_id),
        )
        await conn.commit()
    listed = await list_endpoints(path)
    return next((item for item in listed if item["id"] == endpoint_id), None)


async def soft_delete_endpoint(path: str, endpoint_id: int) -> None:
    stamp = _now()
    async with _connection(path) as conn:
        await conn.execute(
            "UPDATE api_endpoints SET is_deleted = 1, updated_at = ? WHERE id = ?",
            (stamp, endpoint_id),
        )
        await conn.execute(
            """
            UPDATE model_configs SET is_deleted = 1, updated_at = ?
            WHERE endpoint_id = ?
            """,
            (stamp, endpoint_id),
        )
        await conn.commit()
