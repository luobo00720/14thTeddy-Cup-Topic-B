from __future__ import annotations

from dataclasses import asdict, is_dataclass
from pathlib import Path

from app.core.config import load_settings
from app.repositories.financial_repository import FinancialRepository
from app.services.analysis_writer import AnalysisWriter
from app.services.attribution import AttributionService
from app.services.chart_service import ChartService
from app.services.clarification import ClarificationService
from app.services.debug_logger import DebugLogger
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

try:
    from fastapi import FastAPI
    from fastapi.responses import FileResponse
    from fastapi.staticfiles import StaticFiles
    from pydantic import BaseModel
except ImportError as exc:  # pragma: no cover - runtime dependency guard
    raise RuntimeError("请先安装 FastAPI 相关依赖后再启动 API。") from exc


settings = load_settings()
session_store = SessionStore()
exporter = ResultExporter()
repository = FinancialRepository(settings.database)
debug_logger = DebugLogger(settings.project_root.parent / "logs" / settings.project_root.name / "frontend_debug")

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

app = FastAPI(title="Taidi B Finance Assistant")
frontend_dir = Path(__file__).resolve().parent / "static"
frontend_dir.mkdir(parents=True, exist_ok=True)
settings.result_dir.mkdir(parents=True, exist_ok=True)

app.mount("/static", StaticFiles(directory=frontend_dir), name="static")
app.mount("/result", StaticFiles(directory=settings.result_dir), name="result")


class AskRequest(BaseModel):
    question_id: str = "B0001"
    session_id: str = "default"
    question: str


def _serialize(value):
    if is_dataclass(value):
        return asdict(value)
    return value


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/")
def chat_page() -> FileResponse:
    return FileResponse(frontend_dir / "index.html")


@app.post("/ask")
def ask(request: AskRequest) -> dict:
    debug_session = debug_logger.start(request.question_id, request.session_id, request.question)
    debug_events: list[dict] = []
    debug_session.step(
        "request_received",
        question_id=request.question_id,
        session_id=request.session_id,
        question=request.question,
    )
    try:
        answer = orchestrator.answer(
            request.question_id,
            [request.question],
            session_id=request.session_id,
            debug_events=debug_events,
        )
        for event in debug_events:
            debug_session.step(event["stage"], **event["payload"])
        debug_session.success(
            {
                "question_id": request.question_id,
                "task3_payload": answer.conversation_payload,
                "final_sql": answer.final_sql,
                "chart_paths": answer.chart_paths,
                "chart_types": answer.chart_types,
                "warnings": answer.warnings,
                "trace": answer.trace,
                "suggested_questions": answer.suggested_questions,
            }
        )
    except Exception as exc:
        for event in debug_events:
            debug_session.step(event["stage"], **event["payload"])
        debug_session.failure(exc)
        raise

    return {
        "question_id": request.question_id,
        "answer": _serialize(answer),
        "task3_payload": answer.conversation_payload,
        "task2_payload": answer.conversation_payload,
        "suggested_questions": answer.suggested_questions,
        "debug_log_path": str(debug_session.log_path),
    }
