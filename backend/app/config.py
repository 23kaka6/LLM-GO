import os
from pathlib import Path

DEFAULT_DATABASE = Path(__file__).resolve().parents[1] / "data" / "llmgo.db"
MYSQL_TARGET = "mysql"


def database_target() -> str:
    if os.getenv("DB_BACKEND", "sqlite").lower() == "mysql":
        return MYSQL_TARGET
    return str(DEFAULT_DATABASE)


def mysql_settings() -> dict:
    return {
        "host": os.getenv("MYSQL_HOST", "127.0.0.1"),
        "port": int(os.getenv("MYSQL_PORT", "3306")),
        "user": os.getenv("MYSQL_USER", "root"),
        "password": os.getenv("MYSQL_PASSWORD", ""),
        "database": os.getenv("MYSQL_DATABASE", "llmgo"),
    }
