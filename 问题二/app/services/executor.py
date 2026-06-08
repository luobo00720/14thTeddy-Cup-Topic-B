from __future__ import annotations

import sqlite3
from pathlib import Path

from app.models.contracts import ExecutionResult, SQLPlan


class StructuredExecutor:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path

    def execute(self, plan: SQLPlan) -> ExecutionResult:
        if not plan.sql:
            return ExecutionResult(error="SQL 尚未生成。")

        if not self.db_path.exists():
            return ExecutionResult(error=f"结构化数据库不存在: {self.db_path}")

        try:
            with sqlite3.connect(self.db_path) as conn:
                conn.row_factory = sqlite3.Row
                rows = conn.execute(plan.sql, plan.params).fetchall()
        except sqlite3.Error as exc:
            return ExecutionResult(error=f"SQL 执行失败: {exc}")

        payload = [dict(row) for row in rows]
        columns = list(payload[0].keys()) if payload else []
        return ExecutionResult(rows=payload, columns=columns)

