from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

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
from app.services.semantic_normalizer import SemanticNormalizer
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
        semantic_normalizer=SemanticNormalizer(llm_agent),
    )
    return orchestrator, exporter, settings


def main() -> None:
    parser = argparse.ArgumentParser(description="Batch-run task 2 questions and export result_2.xlsx")
    parser.add_argument("--input", required=True, help="附件4问题汇总.xlsx 路径")
    parser.add_argument("--output", default=None, help="导出文件路径，默认使用配置中的 result/result_2.xlsx")
    args = parser.parse_args()

    try:
        from openpyxl import load_workbook
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("openpyxl 未安装，无法读取附件4。") from exc

    orchestrator, exporter, settings = _build_orchestrator()
    workbook = load_workbook(args.input, data_only=True)
    sheet = workbook[workbook.sheetnames[0]]

    rows: list[dict[str, str]] = []
    for row in sheet.iter_rows(min_row=2, values_only=True):
        if not row or not row[0] or not row[2]:
            continue
        question_id = str(row[0]).strip()
        turn_payload = json.loads(str(row[2]))
        turn_questions = [str(item.get("Q", "")).strip() for item in turn_payload if item.get("Q")]
        answer = orchestrator.answer(question_id, turn_questions, session_id=question_id)
        rows.append(exporter.build_task2_row(answer))

    output_path = Path(args.output) if args.output else settings.task2_excel_path
    exporter.export_excel_rows(rows, output_path)
    print(f"Exported {len(rows)} rows to {output_path}")


if __name__ == "__main__":
    main()
