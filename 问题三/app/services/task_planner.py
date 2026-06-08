from __future__ import annotations

import re

from app.models.contracts import IntentDecision, IntentType, TaskStep


class TaskPlanner:
    def build(self, decision: IntentDecision, question: str | None = None) -> list[TaskStep]:
        steps = [
            TaskStep(
                name="understand_query",
                description="抽取实体、期间、指标和查询目标",
                tool="intent_classifier",
            )
        ]

        subtasks = self._split_intents(question or "")
        if len(subtasks) > 1:
            steps.append(
                TaskStep(
                    name="decompose_multi_intent",
                    description="；".join(f"子任务{index}: {task}" for index, task in enumerate(subtasks, start=1)),
                    tool="task_planner",
                    depends_on=["understand_query"],
                )
            )

        if decision.intent in {IntentType.RANKING_ANALYSIS, IntentType.COMPARISON_ANALYSIS}:
            steps.append(
                TaskStep(
                    name="decompose_tasks",
                    description="将排序或比较问题拆解为可执行统计子任务",
                    tool="task_planner",
                    depends_on=["understand_query"],
                )
            )

        if decision.needs_structured_data:
            steps.append(
                TaskStep(
                    name="query_financial_db",
                    description="生成 SQL 并查询结构化财报数据库",
                    tool="sql_generator/executor",
                    depends_on=["understand_query"],
                )
            )

        if decision.needs_research:
            steps.append(
                TaskStep(
                    name="retrieve_research",
                    description="检索个股/行业研报并提取证据摘要",
                    tool="research_retriever",
                    depends_on=["understand_query"],
                )
            )

        if decision.needs_chart:
            steps.append(
                TaskStep(
                    name="render_chart",
                    description="根据查询结果自动选择图表类型并输出图片",
                    tool="chart_service",
                    depends_on=["query_financial_db"],
                )
            )

        steps.append(
            TaskStep(
                name="verify_and_trace",
                description="校验答案可靠性并给出来源链路",
                tool="verifier/attribution",
                depends_on=[step.name for step in steps if step.name != "verify_and_trace"],
            )
        )
        return steps

    def _split_intents(self, question: str) -> list[str]:
        if not question:
            return []
        raw_parts = re.split(r"[？?；;。]|，并|，且|，这些|这些企业的|以及|同时", question)
        parts = [part.strip(" ，,") for part in raw_parts if part.strip(" ，,")]
        meaningful = [
            part
            for part in parts
            if any(token in part for token in ("top", "前", "利润", "收入", "同比", "原因", "为什么", "绘图", "可视化", "上涨"))
        ]
        return meaningful or parts
