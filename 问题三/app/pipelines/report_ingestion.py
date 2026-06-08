from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Iterable

from app.models.contracts import ParsedReport


class ReportIngestionPipeline:
    """
    任务一的骨架实现。

    当前版本先打通目录扫描、占位解析、校验、入库接口。
    等附件 2/3 到位后，把 PDF 表格抽取和字段映射逻辑补到 parse_report / normalize_tables 即可。
    """

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path

    def discover_reports(self, reports_dir: Path) -> list[Path]:
        if not reports_dir.exists():
            return []
        return sorted(path for path in reports_dir.rglob("*") if path.suffix.lower() in {".pdf", ".html", ".txt"})

    def parse_report(self, report_path: Path) -> ParsedReport:
        digest = hashlib.md5(str(report_path).encode("utf-8")).hexdigest()[:8]
        report = ParsedReport(
            source_file=str(report_path),
            tables={
                "report_documents": [
                    {
                        "document_id": digest,
                        "source_file": str(report_path),
                    }
                ]
            },
        )
        report.validation_messages.append("当前为占位解析结果，待补充真实 PDF/表格抽取。")
        return report

    def validate(self, parsed: ParsedReport) -> ParsedReport:
        if not parsed.report_period:
            parsed.validation_messages.append("未识别报告期，后续需补充文件名/正文解析规则。")
        return parsed

    def persist(self, parsed_reports: Iterable[ParsedReport]) -> None:
        if not self.db_path.exists():
            raise FileNotFoundError(f"数据库不存在，请先运行 init_db.py: {self.db_path}")

        with sqlite3.connect(self.db_path) as conn:
            for report in parsed_reports:
                payload = {
                    "document_id": hashlib.md5(report.source_file.encode("utf-8")).hexdigest()[:8],
                    "source_file": report.source_file,
                    "stock_code": report.stock_code,
                    "stock_abbr": report.stock_abbr,
                    "report_period": report.report_period,
                    "metadata_json": json.dumps({"validation_messages": report.validation_messages}, ensure_ascii=False),
                }
                conn.execute(
                    """
                    INSERT OR REPLACE INTO report_documents (
                        document_id, source_file, stock_code, stock_abbr, report_period, metadata_json
                    ) VALUES (
                        :document_id, :source_file, :stock_code, :stock_abbr, :report_period, :metadata_json
                    )
                    """,
                    payload,
                )
            conn.commit()

    def run(self, reports_dir: Path) -> list[ParsedReport]:
        parsed_reports: list[ParsedReport] = []
        for path in self.discover_reports(reports_dir):
            parsed = self.validate(self.parse_report(path))
            parsed_reports.append(parsed)
        if parsed_reports:
            self.persist(parsed_reports)
        return parsed_reports

