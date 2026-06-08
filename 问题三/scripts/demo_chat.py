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


def main() -> None:
    parser = argparse.ArgumentParser(description="Demo finance assistant pipeline")
    parser.add_argument("--question", required=True, help="自然语言问题")
    parser.add_argument("--question-id", default="B0001", help="问题编号")
    args = parser.parse_args()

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

    answer = orchestrator.answer(args.question_id, [args.question], session_id="demo")

    print(json.dumps(
        {
            "answer": {
                "conversation_payload": answer.conversation_payload,
                "sql": answer.final_sql,
                "images": answer.chart_paths,
                "warnings": answer.warnings,
                "trace": answer.trace,
            },
            "task2_payload": answer.conversation_payload,
        },
        ensure_ascii=False,
        indent=2,
    ))


if __name__ == "__main__":
    main()
