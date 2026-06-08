from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.models.contracts import ConversationTurn, Task2Answer


class ResultExporter:
    CHART_TYPE_LABELS = {
        "line": "折线图",
        "bar": "柱状图",
        "pie": "饼图",
        "table": "表格",
    }

    def turns_to_payload(self, turns: list[ConversationTurn]) -> list[dict[str, Any]]:
        return self.turns_to_task2_payload(turns)

    def turns_to_task2_payload(self, turns: list[ConversationTurn]) -> list[dict[str, Any]]:
        payload: list[dict[str, Any]] = []
        for turn in turns:
            item: dict[str, Any] = {
                "Q": turn.question,
                "A": {
                    "content": turn.content,
                },
            }
            if turn.images:
                item["A"]["image"] = turn.images
            payload.append(item)
        return payload

    def turns_to_task3_payload(self, turns: list[ConversationTurn]) -> list[dict[str, Any]]:
        payload: list[dict[str, Any]] = []
        for turn in turns:
            item: dict[str, Any] = {
                "Q": turn.question,
                "A": {
                    "content": turn.content,
                },
            }
            if turn.images:
                item["A"]["image"] = turn.images
            if turn.references:
                item["A"]["references"] = [
                    {
                        "paper_path": ref.paper_path,
                        "text": ref.text,
                        "paper_image": ref.paper_image or "",
                    }
                    for ref in turn.references
                ]
            payload.append(item)
        return payload

    def build_task2_row(self, answer: Task2Answer) -> dict[str, str]:
        graph_format = "无"
        if answer.chart_paths:
            chart_labels = [
                self.CHART_TYPE_LABELS.get(chart_type, chart_type)
                for chart_type in answer.chart_types
            ]
            if chart_labels:
                graph_format = "、".join(dict.fromkeys(chart_labels))
            else:
                graph_format = "图片图表" if len(answer.chart_paths) == 1 else "多图"

        question_json = json.dumps([{"Q": turn.question} for turn in answer.turns], ensure_ascii=False)
        answer_json = json.dumps(self.turns_to_task2_payload(answer.turns), ensure_ascii=False)
        return {
            "编号": answer.question_id,
            "问题": question_json,
            "SQL 查询语句": answer.final_sql or "无",
            "图形格式": graph_format,
            "回答": answer_json,
        }

    def build_task3_row(self, answer: Task2Answer) -> dict[str, str]:
        question_json = json.dumps([{"Q": turn.question} for turn in answer.turns], ensure_ascii=False)
        answer_json = json.dumps(self.turns_to_task3_payload(answer.turns), ensure_ascii=False)
        return {
            "编号": answer.question_id,
            "问题": question_json,
            "SQL 查询语法": answer.final_sql or "无",
            "回答": answer_json,
        }

    def export_excel_rows(self, rows: list[dict[str, str]], output_path: Path, headers: list[str] | None = None) -> None:
        try:
            from openpyxl import Workbook
        except ImportError as exc:  # pragma: no cover
            raise RuntimeError("openpyxl 未安装，无法导出 Excel。") from exc

        output_path.parent.mkdir(parents=True, exist_ok=True)
        workbook = Workbook()
        sheet = workbook.active
        headers = headers or (list(rows[0].keys()) if rows else ["编号", "问题", "SQL 查询语句", "图形格式", "回答"])
        sheet.append(headers)
        if rows:
            for row in rows:
                sheet.append([row.get(header, "") for header in headers])
        workbook.save(output_path)
