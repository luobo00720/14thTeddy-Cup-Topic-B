from __future__ import annotations

from typing import Any

from app.models.contracts import ExecutionResult, IntentDecision, IntentType, ResearchEvidence


def _safe_number(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


class AnalysisWriter:
    def compose(
        self,
        question: str,
        decision: IntentDecision,
        execution: ExecutionResult,
        evidence: list[ResearchEvidence],
    ) -> str:
        if execution.error and not evidence:
            return (
                "结构化查询未能成功执行。"
                f"错误信息：{execution.error}"
            )

        if execution.rows:
            first_row = execution.rows[0]
            keys = list(first_row.keys())

            if len(keys) == 1 and "metric_value" in first_row:
                value = first_row["metric_value"]
                return (
                    f"{decision.slots.company or '目标公司'}在{decision.slots.report_period or '所选期间'}的"
                    f"{decision.slots.metric or '目标指标'}为 {value}。"
                )

            if decision.intent is IntentType.RANKING_ANALYSIS and "stock_abbr" in first_row:
                top_company = first_row.get("stock_abbr", "未知公司")
                top_value = first_row.get("metric_value")
                return (
                    f"已返回 {decision.slots.report_period or '目标报告期'} 的 Top{len(execution.rows)} 排名结果，"
                    f"当前位列第一的是 {top_company}，对应{decision.slots.metric or '指标'}为 {top_value}。"
                )

            if "report_period" in first_row:
                values = [_safe_number(row.get("metric_value")) for row in execution.rows]
                numeric_values = [value for value in values if value is not None]
                if len(numeric_values) >= 2:
                    trend = "整体上升" if numeric_values[-1] >= numeric_values[0] else "整体下降"
                    if decision.intent is IntentType.COMPARISON_ANALYSIS:
                        return (
                            f"{decision.slots.company or '该公司'}的{decision.slots.metric or '目标指标'}"
                            f"已返回多期数据，并据此支持{decision.slots.comparison or '增长率'}分析；"
                            f"从当前结果看整体呈{trend}趋势。"
                        )
                    return (
                        f"{decision.slots.company or '该公司'}的{decision.slots.metric or '目标指标'}"
                        f"在所查询期间呈{trend}趋势，可结合图表进一步观察阶段性波动。"
                    )
                return f"已返回 {decision.slots.metric or '目标指标'} 的多期结果，可用于趋势分析。"

        if evidence:
            return self._compose_research_answer(question, decision, execution, evidence)

        if decision.needs_structured_data:
            company = decision.slots.company
            period = decision.slots.report_period
            metric = decision.slots.metric
            parts = []
            if company:
                parts.append(f"公司={company}")
            if period:
                parts.append(f"报告期={period}")
            if metric:
                parts.append(f"指标={metric}")
            hint = f"（{ '，'.join(parts) }）" if parts else ""
            return f"未查询到匹配记录{hint}。"

        return f"已完成问题解析：{question}"

    def _compose_research_answer(
        self,
        question: str,
        decision: IntentDecision,
        execution: ExecutionResult,
        evidence: list[ResearchEvidence],
    ) -> str:
        lead = "根据已检索到的研报证据"
        if decision.intent is IntentType.HYBRID_ANALYSIS:
            lead = "结合结构化财务结果与研报证据"

        evidence_points = []
        for item in evidence[:3]:
            text = item.text.strip()
            if text:
                evidence_points.append(text)

        if any(token in question for token in ("原因", "为什么", "上升", "下降")):
            subject = decision.slots.company or "相关公司"
            metric = decision.slots.metric or "该指标"
            body = "；".join(evidence_points) if evidence_points else "当前知识库未给出足够直接的原因描述"
            structured_hint = ""
            if execution.summary:
                structured_hint = f"结构化查询摘要为：{execution.summary}。"
            return (
                f"{lead}，{subject}{metric}变化的主要解释可以归纳为：{body}。"
                f"{structured_hint}该结论已保留 references，可回溯到对应研报原文片段。"
            )

        body = "；".join(evidence_points) if evidence_points else "已命中研报，但摘要内容不足。"
        return f"{lead}，可回答为：{body}。"
