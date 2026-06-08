from __future__ import annotations

import inspect
from dataclasses import asdict
from typing import Any

from app.models.contracts import ConversationTurn, ExecutionResult, IntentType, SQLPlan, Task2Answer, TaskStep
from app.services.analysis_writer import AnalysisWriter
from app.services.attribution import AttributionService
from app.services.chart_service import ChartService
from app.services.clarification import ClarificationService
from app.services.financial_query_service import FinancialQueryService
from app.services.intent_classifier import IntentClassifier
from app.services.llm_agent import FinancialLLMAgent
from app.services.research_retriever import ResearchRetriever
from app.services.result_exporter import ResultExporter
from app.services.semantic_normalizer import SemanticNormalizer
from app.services.session_store import SessionStore
from app.services.task_planner import TaskPlanner
from app.services.verifier import Verifier


class FinanceAssistantOrchestrator:
    def __init__(
        self,
        intent_classifier: IntentClassifier,
        clarification_service: ClarificationService,
        task_planner: TaskPlanner,
        financial_query_service: FinancialQueryService,
        research_retriever: ResearchRetriever,
        chart_service: ChartService,
        analysis_writer: AnalysisWriter,
        verifier: Verifier,
        attribution_service: AttributionService,
        session_store: SessionStore,
        exporter: ResultExporter,
        llm_agent: FinancialLLMAgent | None = None,
        semantic_normalizer: SemanticNormalizer | None = None,
    ) -> None:
        self.intent_classifier = intent_classifier
        self.clarification_service = clarification_service
        self.task_planner = task_planner
        self.financial_query_service = financial_query_service
        self.research_retriever = research_retriever
        self.chart_service = chart_service
        self.analysis_writer = analysis_writer
        self.verifier = verifier
        self.attribution_service = attribution_service
        self.session_store = session_store
        self.exporter = exporter
        self.llm_agent = llm_agent
        self.semantic_normalizer = semantic_normalizer

    def answer(
        self,
        question_id: str,
        turn_questions: list[str],
        session_id: str,
        debug_events: list[dict[str, Any]] | None = None,
    ) -> Task2Answer:
        def record(stage: str, **payload: Any) -> None:
            if debug_events is None:
                return
            debug_events.append({"stage": stage, "payload": payload})

        state = self.session_store.get(session_id)
        turns: list[ConversationTurn] = []
        warnings: list[str] = []
        trace: list[str] = []
        final_sql: str | None = None
        chart_paths: list[str] = []
        chart_types: list[str] = []
        record(
            "session_loaded",
            session_id=session_id,
            pending_question=state.pending_question,
            last_sql=state.last_sql,
            last_result_summary=state.last_result_summary,
        )

        for index, raw_question in enumerate(turn_questions, start=1):
            question = raw_question
            effective_question = question
            if state.pending_question:
                effective_question = f"{state.pending_question} {raw_question}".strip()
            record(
                "turn_started",
                turn_index=index,
                raw_question=raw_question,
                effective_question=effective_question,
            )

            semantic = self.semantic_normalizer.normalize(question, state) if self.semantic_normalizer is not None else None
            record(
                "semantic_normalized",
                turn_index=index,
                semantic=asdict(semantic) if semantic is not None else None,
            )
            metric_debug: dict[str, Any] = {}
            decision = self.intent_classifier.classify(question, state, debug_info=metric_debug, semantic=semantic)
            state.slots = decision.slots
            clarification = self.clarification_service.build_question(question, decision, state)

            # LLM 只作为规则链路无法稳定解析时的兜底。结构化财报查询优先走本地规则，
            # 避免模型臆断数据是否公布，或把可解析问题误判为澄清。
            if self.llm_agent is not None:
                if clarification is None:
                    record("llm_bypassed_by_rule_resolution", turn_index=index)
                elif semantic is not None and semantic.applies:
                    record(
                        "llm_bypassed_after_semantic_normalization",
                        turn_index=index,
                        clarification=clarification,
                    )
                elif _should_keep_rule_clarification(decision):
                    record(
                        "llm_bypassed_by_rule_clarification",
                        turn_index=index,
                        clarification=clarification,
                        reasons=decision.reasons,
                    )
                else:
                    record("llm_rule_precheck", turn_index=index, decision=asdict(decision), clarification=clarification)
                    record("llm_agent_enabled", turn_index=index)
                    decision = _call_llm_process_query(self.llm_agent, question, decision.slots, clarification)
                    record("llm_agent_decision", turn_index=index, decision=asdict(decision))

                    if _llm_clarification_conflicts_with_time(decision.message, state.slots):
                        rule_decision = self.intent_classifier.classify(question, state, semantic=semantic)
                        record(
                            "llm_clarification_rejected",
                            turn_index=index,
                            llm_message=decision.message,
                            fallback_clarification=clarification,
                        )
                        state.pending_question = question
                        state.pending_decision = rule_decision
                        turns.append(ConversationTurn(question=raw_question, content=clarification))
                        trace.append("触发澄清追问")
                        record("clarification_requested", turn_index=index, clarification=clarification)
                        continue

                    if decision.intent == "clarify":
                        state.pending_question = question
                        turns.append(ConversationTurn(question=raw_question, content=decision.message or "请补充信息。"))
                        trace.append("LLM 触发澄清追问")
                        record("clarification_requested", turn_index=index, clarification=decision.message)
                        continue

                    # intent == sql
                    sql = decision.sql or ""
                    record("llm_sql_generated", turn_index=index, sql=sql)
                    with self.financial_query_service.repository._connect() as conn:  # noqa: SLF001
                        rows = self.financial_query_service.repository._fetchall(conn, sql, {})  # noqa: SLF001
                    payload = [self.financial_query_service.repository._row_to_dict(row) for row in rows]  # noqa: SLF001
                    content = self.llm_agent.format_answer(question, payload)

                    turn = ConversationTurn(question=raw_question, content=content, images=[], references=[])
                    turns.append(turn)
                    final_sql = sql
                    state.last_sql = sql
                    state.sql_history.append(sql)
                    state.last_result_summary = {"row_count": len(payload)}
                    state.pending_question = None
                    state.pending_decision = None
                    trace.append("LLM SQL 查询完成")
                    record("turn_completed", turn_index=index, turn=asdict(turn), trace=["LLM SQL 查询完成"])
                    continue

            # 规则链路
            record("metric_pipeline", turn_index=index, **metric_debug)
            record("intent_classified", turn_index=index, decision=asdict(decision))

            if clarification:
                state.pending_question = question
                state.pending_decision = decision
                turns.append(ConversationTurn(question=raw_question, content=clarification))
                trace.append("触发澄清追问")
                record(
                    "clarification_requested",
                    turn_index=index,
                    clarification=clarification,
                )
                continue

            steps = self.task_planner.build(decision, question)
            llm_planned_subtasks: list[str] = []
            if self.llm_agent is not None and _needs_llm_planning(question):
                try:
                    llm_planned_subtasks = self.llm_agent.plan_subtasks(question)
                    if llm_planned_subtasks:
                        steps.append(
                            TaskStep(
                                name="llm_decompose_complex_question",
                                description="；".join(
                                    f"子任务{index}: {task}"
                                    for index, task in enumerate(llm_planned_subtasks, start=1)
                                ),
                                tool="llm_agent",
                                depends_on=["understand_query"],
                            )
                        )
                    record("llm_task_decomposition", turn_index=index, subtasks=llm_planned_subtasks)
                except Exception as exc:  # pragma: no cover - depends on remote LLM availability
                    warnings.append(f"LLM 任务拆解失败，已回退到规则计划：{exc}")
                    record("llm_task_decomposition_failed", turn_index=index, error=str(exc))
            record(
                "task_plan_built",
                turn_index=index,
                steps=[asdict(step) for step in steps],
            )
            if not decision.needs_structured_data:
                sql_plan = SQLPlan(sql=None, rationale=["当前意图不需要结构化 SQL 查询"])
                execution = ExecutionResult()
            elif not (decision.slots.metric or "").strip():
                sql_plan = SQLPlan(
                    sql=None,
                    rationale=["需要结构化查询但未解析到指标名称，无法生成 SQL。"],
                )
                execution = ExecutionResult(error="未解析到指标名称")
            else:
                try:
                    sql_plan = self.financial_query_service.build_plan(question, decision)
                    execution = self.financial_query_service.execute_plan(sql_plan)
                except KeyError as exc:
                    sql_plan = SQLPlan(sql=None, rationale=[f"无法解析指标：{exc}"])
                    execution = ExecutionResult(error=str(exc))
            record(
                "sql_plan_built",
                turn_index=index,
                sql_plan=asdict(sql_plan),
            )
            record(
                "query_executed",
                turn_index=index,
                execution={
                    "columns": execution.columns,
                    "row_count": len(execution.rows),
                    "summary": execution.summary,
                    "error": execution.error,
                    "sample_rows": execution.rows[:3],
                },
            )
            research_query = " ".join(
                item
                for item in [
                    decision.slots.company,
                    decision.slots.metric,
                    decision.slots.raw_period_text,
                    decision.slots.raw_period_range_text,
                    question,
                ]
                if item
            )
            evidence = self.research_retriever.search(research_query) if decision.needs_research else []
            evidence = _filter_company_evidence(evidence, decision.slots.company)
            record(
                "research_retrieved",
                turn_index=index,
                evidence_count=len(evidence),
                evidence_preview=[asdict(item) for item in evidence[:2]],
            )

            new_chart_paths = []
            if decision.needs_chart and execution.chart_ready:
                charts = self.chart_service.maybe_render(
                    question_id=question_id,
                    rows=execution.rows,
                    chart_needed=True,
                    chart_type_hint=sql_plan.chart_type,
                    sequence=len(chart_paths) + 1,
                )
                new_chart_paths = [chart.relative_path for chart in charts]
                new_chart_types = [chart.chart_type for chart in charts]
                chart_paths.extend(new_chart_paths)
                chart_types.extend(new_chart_types)
                record(
                    "chart_rendered",
                    turn_index=index,
                    chart_paths=new_chart_paths,
                    chart_types=new_chart_types,
                )

            content = self.analysis_writer.compose(question, decision, execution, evidence)
            llm_answer_enhanced = False
            if self.llm_agent is not None and (execution.rows or evidence):
                try:
                    enhanced_content = self.llm_agent.enhance_answer(question, content, decision, execution, evidence)
                    if enhanced_content:
                        content = enhanced_content
                        llm_answer_enhanced = True
                    record("llm_answer_enhanced", turn_index=index, enhanced=llm_answer_enhanced)
                except Exception as exc:  # pragma: no cover - depends on remote LLM availability
                    warnings.append(f"LLM 答案增强失败，已回退到规则答案：{exc}")
                    record("llm_answer_enhance_failed", turn_index=index, error=str(exc))
            verification = self.verifier.verify(decision, execution, len(new_chart_paths), len(evidence))
            warnings.extend(verification.warnings)
            record(
                "answer_composed",
                turn_index=index,
                content=content,
                verification=asdict(verification),
            )

            turn = ConversationTurn(
                question=raw_question,
                content=content,
                images=new_chart_paths,
                references=evidence,
            )
            turns.append(turn)

            final_sql = sql_plan.sql or final_sql
            if sql_plan.sql:
                state.last_sql = sql_plan.sql
                state.sql_history.append(sql_plan.sql)
            state.last_result_summary = execution.summary
            state.last_question_id = question_id
            state.pending_question = None
            state.pending_decision = None

            turn_trace = self.attribution_service.build_trace(sql_plan.sql, sql_plan.rationale, evidence)
            turn_trace.extend(f"任务步骤: {step.name}" for step in steps)
            if llm_answer_enhanced:
                turn_trace.append("LLM 增强答案表述")
            trace.extend(turn_trace)
            record(
                "turn_completed",
                turn_index=index,
                turn=asdict(turn),
                trace=turn_trace,
            )

            if decision.intent is IntentType.FOLLOW_UP and index == len(turn_questions):
                trace.append("已消费上轮澄清上下文")
                record(
                    "follow_up_consumed",
                    turn_index=index,
                )

        self.session_store.save(state)
        payload = self.exporter.turns_to_payload(turns)
        suggested_questions = _build_rule_suggestions(turns[-1].question if turns else "", state.slots)
        if self.llm_agent is not None and turns:
            try:
                llm_suggestions = self.llm_agent.suggest_questions(
                    question=turns[-1].question,
                    answer=turns[-1].content,
                    final_sql=final_sql,
                    trace=trace,
                    warnings=warnings,
                )
                llm_suggestions = _contextualize_suggestions(llm_suggestions, state.slots)
                suggested_questions = _merge_suggestions(llm_suggestions, suggested_questions)
                record("suggested_questions_generated", source="llm", questions=suggested_questions)
            except Exception as exc:  # pragma: no cover - depends on remote LLM availability
                record("suggested_questions_generated", source="rule_fallback", questions=suggested_questions, error=str(exc))
        else:
            record("suggested_questions_generated", source="rule_fallback", questions=suggested_questions)
        record(
            "session_saved",
            session_id=session_id,
            sql_history=state.sql_history,
            pending_question=state.pending_question,
        )
        return Task2Answer(
            question_id=question_id,
            turns=turns,
            conversation_payload=payload,
            final_sql=final_sql,
            sql_history=list(state.sql_history),
            chart_paths=chart_paths,
            chart_types=chart_types,
            warnings=list(dict.fromkeys(warnings)),
            trace=trace,
            suggested_questions=suggested_questions,
        )


def _needs_llm_planning(question: str) -> bool:
    if len(question) < 18:
        return False
    return any(
        token in question
        for token in (
            "同时",
            "以及",
            "并",
            "这些企业",
            "原因",
            "为什么",
            "同比",
            "环比",
            "结合",
            "研报",
        )
    )


def _call_llm_process_query(llm_agent: FinancialLLMAgent, question: str, slots: Any, clarification: str):
    signature = inspect.signature(llm_agent.process_query)
    accepts_rule_slots = "rule_slots" in signature.parameters or any(
        parameter.kind is inspect.Parameter.VAR_KEYWORD for parameter in signature.parameters.values()
    )
    if accepts_rule_slots:
        return llm_agent.process_query([], question, rule_slots=slots, rule_clarification=clarification)
    return llm_agent.process_query([], question)


def _should_keep_rule_clarification(decision: Any) -> bool:
    return any(str(reason).startswith("metric_clarification:") for reason in getattr(decision, "reasons", []))


def _llm_clarification_conflicts_with_time(message: str | None, slots: Any) -> bool:
    if not message or not _has_time_context(slots):
        return False
    return any(token in message for token in ("年份", "报告期", "季度", "Q1", "Q2", "Q3", "Q4", "H1", "FY"))


def _filter_company_evidence(evidence: list[Any], company: str | None) -> list[Any]:
    if not company:
        return evidence
    filtered = []
    for item in evidence:
        evidence_company = getattr(item, "company_name", None)
        if not evidence_company or evidence_company == company or company in getattr(item, "text", ""):
            filtered.append(item)
    return filtered


def _has_time_context(slots: Any) -> bool:
    return bool(
        getattr(slots, "report_period", None)
        or (
            getattr(slots, "period_range_start", None) is not None
            and getattr(slots, "period_range_end", None) is not None
        )
    )


def _build_rule_suggestions(question: str, slots: Any) -> list[str]:
    company = getattr(slots, "company", None) or "该公司"
    metric = getattr(slots, "metric", None) or "这个指标"
    period = _period_label(slots)
    suggestions = [
        f"{company}近几年的{metric}变化趋势是什么？",
        f"{company}{period}的{metric}同比是多少？",
        f"{company}{period}{metric}变化的原因是什么？",
    ]
    if any(token in question for token in ("原因", "为什么", "研报")):
        suggestions = [
            f"{company}近几年的{metric}变化趋势是什么？",
            f"{company}{period}还有哪些相关研报观点？",
            f"同一时期哪些企业的{metric}表现更好？",
        ]
    if any(token in question for token in ("趋势", "变化", "画图", "可视化")):
        suggestions = [
            f"{company}{period}的{metric}是多少？",
            f"{company}{metric}变化的原因是什么？",
            f"2024年{metric}最高的top10企业是哪些？",
        ]
    return _merge_suggestions(suggestions, [])


def _merge_suggestions(primary: list[str], fallback: list[str]) -> list[str]:
    merged: list[str] = []
    seen: set[str] = set()
    for item in [*primary, *fallback]:
        question = str(item).strip(" ？?")
        normalized = "".join(question.split())
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        merged.append(question + "？")
        if len(merged) == 3:
            break
    return merged


def _contextualize_suggestions(suggestions: list[str], slots: Any) -> list[str]:
    company = getattr(slots, "company", None)
    metric = getattr(slots, "metric", None)
    period = _period_label(slots, default=None)
    if not company:
        return suggestions

    contextualized: list[str] = []
    vague_starters = ("与", "相比", "同比", "环比", "该", "这个", "其", "同期")
    for item in suggestions:
        question = str(item).strip()
        if company in question:
            contextualized.append(question)
            continue
        if question.startswith(vague_starters):
            prefix = company
            if period and all(token not in question for token in ("20", "Q", "季度", "年")):
                prefix += period
            if metric and metric not in question:
                prefix += metric
            contextualized.append(prefix + question)
            continue
        contextualized.append(question)
    return contextualized


def _period_label(slots: Any, default: str | None = "同一报告期") -> str | None:
    report_period = getattr(slots, "report_period", None)
    if report_period:
        return report_period
    raw_range = getattr(slots, "raw_period_range_text", None)
    if raw_range:
        return raw_range
    start = getattr(slots, "period_range_start", None)
    end = getattr(slots, "period_range_end", None)
    if start is not None and end is not None:
        return f"{start}-{end}年"
    return default
