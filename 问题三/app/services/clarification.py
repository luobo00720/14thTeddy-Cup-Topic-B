from __future__ import annotations

from app.models.contracts import IntentDecision, IntentType, SessionState


def _has_time_context(slots) -> bool:
    return bool(slots.report_period or (slots.period_range_start and slots.period_range_end))


class ClarificationService:
    def build_question(self, question: str, decision: IntentDecision, state: SessionState | None = None) -> str | None:
        if decision.intent is IntentType.CLARIFICATION:
            metric_reason = next(
                (reason for reason in decision.reasons if reason.startswith("metric_clarification:")),
                None,
            )
            if metric_reason:
                suggestion = metric_reason.split(":", 1)[1]
                if suggestion:
                    return suggestion
            return "你想查询哪家公司、哪个指标、哪个报告期？可以直接说成“公司 + 指标 + 期间”。"

        slots = decision.slots

        company_optional_chart = (
            decision.needs_chart
            and slots.report_period
            and slots.chart_preference in {"bar", "pie", "table"}
        )
        all_companies_scope = slots.company_scope == "all"
        if (
            decision.needs_structured_data
            and not slots.company
            and decision.intent is not IntentType.RANKING_ANALYSIS
            and not company_optional_chart
            and not all_companies_scope
        ):
            return "请先补充具体公司名称，我再帮你生成查询和分析结论。"

        if decision.intent in {IntentType.STRUCTURED_QUERY, IntentType.FOLLOW_UP} and not _has_time_context(slots) and slots.metric:
            return f"请问你查询 {slots.metric} 的哪个报告期？例如 2025 年第三季度或 2024 年年报。"

        if decision.intent is IntentType.RANKING_ANALYSIS and not slots.report_period:
            return "这类排序/同比问题通常需要明确报告期，请补充年份或季度。"

        if decision.intent is IntentType.COMPARISON_ANALYSIS and not slots.company:
            return "同比/环比分析需要先明确公司名称，请补充公司后我继续计算。"

        if decision.intent is IntentType.FOLLOW_UP and state and not state.pending_question:
            return None

        return None
