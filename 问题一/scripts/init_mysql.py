#!/usr/bin/env python3
"""执行 sql/init_schema.sql，在本地 MySQL 中建库建表。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pymysql  # noqa: E402

from src import config as cfg  # noqa: E402


def main() -> None:
    sql_path = ROOT / "sql" / "init_schema.sql"
    sql_text = sql_path.read_text(encoding="utf-8")

    def strip_sql_comments(block: str) -> str:
        lines: list[str] = []
        for line in block.splitlines():
            stripped = line.strip()
            if stripped.startswith("--"):
                continue
            lines.append(line)
        return "\n".join(lines).strip()

    conn = pymysql.connect(
        host=cfg.MYSQL_HOST,
        port=cfg.MYSQL_PORT,
        user=cfg.MYSQL_USER,
        password=cfg.MYSQL_PASSWORD,
        charset="utf8mb4",
        autocommit=True,
    )
    try:
        with conn.cursor() as cur:
            for stmt in sql_text.split(";"):
                s = strip_sql_comments(stmt)
                if not s:
                    continue
                cur.execute(s)
        print("OK: 已执行 init_schema.sql（数据库 teddy_finance + 四张表）。")
    finally:
        conn.close()


if __name__ == "__main__":
    main()

