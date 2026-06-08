from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import load_settings
from app.repositories.financial_repository import FinancialRepository
from app.services.analysis_writer import AnalysisWriter
from app.services.attribution import AttributionService
from app.services.chart_service import ChartService
from app.services.clarification import ClarificationService
from app.services.financial_query_service import FinancialQueryService
from app.services.intent_classifier import IntentClassifier
from app.services.llm_agent import FinancialLLMAgent
from app.services.orchestrator import FinanceAssistantOrchestrator
from app.services.research_retriever import ResearchRetriever
from app.services.result_exporter import ResultExporter
from app.services.session_store import SessionStore
from app.services.task_planner import TaskPlanner
from app.services.verifier import Verifier


def _build_orchestrator():
    settings = load_settings()
    repository = FinancialRepository(settings.database)
    session_store = SessionStore()
    exporter = ResultExporter()
    llm_agent = None
    if settings.llm_backend.lower() != "mock" and settings.llm is not None:
        llm_agent = FinancialLLMAgent(settings)
    orchestrator = FinanceAssistantOrchestrator(
        intent_classifier=IntentClassifier(repository.get_company_aliases()),
        clarification_service=ClarificationService(),
        task_planner=TaskPlanner(),
        financial_query_service=FinancialQueryService(repository),
        research_retriever=ResearchRetriever(settings.research_manifest_path),
        chart_service=ChartService(settings.result_dir),
        analysis_writer=AnalysisWriter(),
        verifier=Verifier(),
        attribution_service=AttributionService(),
        session_store=session_store,
        exporter=exporter,
        llm_agent=llm_agent,
    )
    return orchestrator, exporter, settings


def _looks_like_json(value: Any) -> bool:
    if value is None:
        return False
    s = str(value).strip()
    if not s:
        return False
    if not (s.startswith("[") or s.startswith("{")):
        return False
    try:
        json.loads(s)
        return True
    except Exception:
        return False


def _find_turn_payload(row: tuple[Any, ...]) -> Any | None:
    """兼容不同附件版本：优先取第 3 列，否则在整行中查找 JSON 单元格。"""
    if len(row) >= 3 and _looks_like_json(row[2]):
        return row[2]
    for cell in row:
        if _looks_like_json(cell):
            return cell
    return None


def main() -> None:
    parser = argparse.ArgumentParser(description="Batch-run task 2 questions and export result_2.xlsx")
    parser.add_argument("--input", required=True, help="附件4问题汇总.xlsx 路径")
    parser.add_argument("--output", default=None, help="导出文件路径，默认使用配置中的 result/result_2.xlsx")
    parser.add_argument("--save-every", type=int, default=20, help="每处理 N 行就落盘一次，避免中途异常丢结果")
    args = parser.parse_args()

    try:
        from openpyxl import load_workbook
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("openpyxl 未安装，无法读取附件4。") from exc

    orchestrator, exporter, settings = _build_orchestrator()
    workbook = load_workbook(args.input, data_only=True)
    sheet = workbook[workbook.sheetnames[0]]

    rows: list[dict[str, str]] = []
    processed = 0
    for row in sheet.iter_rows(min_row=2, values_only=True):
        if not row or not row[0]:
            continue
        question_id = str(row[0]).strip()
        raw_payload = _find_turn_payload(row)
        if raw_payload is None:
            continue
        try:
            turn_payload = json.loads(str(raw_payload))
            turn_questions = [str(item.get("Q", "")).strip() for item in turn_payload if isinstance(item, dict) and item.get("Q")]
            answer = orchestrator.answer(question_id, turn_questions, session_id=question_id)
            rows.append(exporter.build_task2_row(answer))
        except Exception as exc:  # noqa: BLE001
            # 保底写入错误行，避免整批中断导致只导出前几行
            question_json = json.dumps([{"Q": str(raw_payload)}], ensure_ascii=False)
            answer_json = json.dumps(
                [{"Q": str(raw_payload), "A": {"content": f"批处理失败：{exc}"}}],
                ensure_ascii=False,
            )
            rows.append(
                {
                    "编号": question_id,
                    "问题": question_json,
                    "SQL 查询语句": "无",
                    "图形格式": "无",
                    "回答": answer_json,
                }
            )
        processed += 1
        if args.save_every > 0 and processed % args.save_every == 0:
            output_path = Path(args.output) if args.output else settings.task2_excel_path
            exporter.export_excel_rows(rows, output_path)

    output_path = Path(args.output) if args.output else settings.task2_excel_path
    exporter.export_excel_rows(rows, output_path)
    print(f"Exported {len(rows)} rows to {output_path}")


if __name__ == "__main__":
    main()
