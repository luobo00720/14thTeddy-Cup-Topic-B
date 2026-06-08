from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class IntentType(str, Enum):
    STRUCTURED_QUERY = "structured_query"
    TREND_ANALYSIS = "trend_analysis"
    RANKING_ANALYSIS = "ranking_analysis"
    COMPARISON_ANALYSIS = "comparison_analysis"
    FOLLOW_UP = "follow_up"
    RESEARCH_ONLY = "research_only"
    HYBRID_ANALYSIS = "hybrid_analysis"
    CLARIFICATION = "clarification"


@dataclass(slots=True)
class QuerySlots:
    company: str | None = None
    metric: str | None = None
    report_period: str | None = None
    period_range_start: int | None = None
    period_range_end: int | None = None
    period_range_report_period: str | None = None
    company_scope: str | None = None
    top_n: int | None = None
    comparison: str | None = None
    chart_preference: str | None = None
    value_operator: str | None = None
    value_threshold: float | None = None
    raw_period_text: str | None = None
    raw_period_range_text: str | None = None


@dataclass(slots=True)
class IntentDecision:
    intent: IntentType
    confidence: float
    needs_structured_data: bool
    needs_research: bool
    needs_chart: bool
    reasons: list[str] = field(default_factory=list)
    slots: QuerySlots = field(default_factory=QuerySlots)


@dataclass(slots=True)
class TaskStep:
    name: str
    description: str
    tool: str
    depends_on: list[str] = field(default_factory=list)


@dataclass(slots=True)
class MetricDefinition:
    canonical_name: str
    table: str
    value_column: str
    label: str
    yoy_column: str | None = None
    qoq_column: str | None = None
    aliases: tuple[str, ...] = ()


@dataclass(slots=True)
class SQLPlan:
    sql: str | None
    params: dict[str, Any] = field(default_factory=dict)
    target_tables: list[str] = field(default_factory=list)
    rationale: list[str] = field(default_factory=list)
    display_columns: list[str] = field(default_factory=list)
    chart_type: str | None = None
    metric_label: str | None = None
    safe: bool = True


@dataclass(slots=True)
class ExecutionResult:
    rows: list[dict[str, Any]] = field(default_factory=list)
    columns: list[str] = field(default_factory=list)
    summary: dict[str, Any] = field(default_factory=dict)
    chart_ready: bool = False
    error: str | None = None


@dataclass(slots=True)
class ResearchEvidence:
    paper_path: str
    text: str
    paper_image: str | None = None
    score: float = 0.0
    company_name: str | None = None


@dataclass(slots=True)
class ChartArtifact:
    chart_type: str
    relative_path: str
    title: str


@dataclass(slots=True)
class VerificationResult:
    passed: bool
    warnings: list[str] = field(default_factory=list)
    checks: list[str] = field(default_factory=list)


@dataclass(slots=True)
class ConversationTurn:
    question: str
    content: str
    images: list[str] = field(default_factory=list)
    references: list[ResearchEvidence] = field(default_factory=list)


@dataclass(slots=True)
class SessionState:
    session_id: str
    slots: QuerySlots = field(default_factory=QuerySlots)
    pending_question: str | None = None
    pending_decision: IntentDecision | None = None
    last_sql: str | None = None
    sql_history: list[str] = field(default_factory=list)
    last_result_summary: dict[str, Any] = field(default_factory=dict)
    last_question_id: str | None = None


@dataclass(slots=True)
class Task2Answer:
    question_id: str
    turns: list[ConversationTurn] = field(default_factory=list)
    conversation_payload: list[dict[str, Any]] = field(default_factory=list)
    final_sql: str | None = None
    sql_history: list[str] = field(default_factory=list)
    chart_paths: list[str] = field(default_factory=list)
    chart_types: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    trace: list[str] = field(default_factory=list)
    suggested_questions: list[str] = field(default_factory=list)


@dataclass(slots=True)
class ParsedReport:
    source_file: str
    stock_code: str | None = None
    stock_abbr: str | None = None
    report_period: str | None = None
    tables: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    validation_messages: list[str] = field(default_factory=list)
