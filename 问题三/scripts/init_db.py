from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import load_settings


def main() -> None:
    settings = load_settings()
    schema_path = Path(__file__).resolve().parents[1] / "app" / "storage" / "schema.sql"
    schema_sql = schema_path.read_text(encoding="utf-8")

    if settings.database.backend == "mysql":
        print(
            "当前配置为 MySQL。仓库内置的 schema.sql 主要用于 SQLite 开发骨架，"
            "你现在已经有现成 MySQL 数据库时，不需要再运行 init_db.py 建表。"
        )
        return

    settings.database_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(settings.database_path) as conn:
        conn.executescript(schema_sql)
        conn.commit()

    print(f"数据库已初始化: {settings.database_path}")


if __name__ == "__main__":
    main()
