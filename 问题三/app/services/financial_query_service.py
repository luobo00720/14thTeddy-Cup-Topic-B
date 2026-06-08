from __future__ import annotations

from app.models.contracts import IntentDecision, IntentType, SQLPlan
from app.repositories.financial_repository import FinancialRepository


def _chart_or_default(decision: IntentDecision, default: str) -> str:
    preference = decision.slots.chart_preference
    if preference in {"line", "bar", "pie", "table"}:
        return preference
    return default


def _build_value_filter(decision: IntentDecision, value_column: str) -> tuple[str | None, dict]:
    operator = decision.slots.value_operator
    threshold = decision.slots.value_threshold
    if operator not in {"<", ">", "<=", ">=", "="} or threshold is None:
        return None, {}
    return f"{value_column} {operator} :value_threshold", {"value_threshold": threshold}


class FinancialQueryService:
    def __init__(self, repository: FinancialRepository) -> None:
        self.repository = repository

    def _build_time_filter(self, table: str, decision: IntentDecision) -> tuple[str, dict]:
        if decision.slots.report_period:
            return self.repository.build_period_filter(table, decision.slots.report_period)
        return self.repository.build_period_range_filter(
            table,
            decision.slots.period_range_start,
            decision.slots.period_range_end,
            decision.slots.period_range_report_period,
        )

    def build_plan(self, question: str, decision: IntentDecision) -> SQLPlan:
        metric = self.repository.get_metric_definition(decision.slots.metric)
        table = metric.table
        value_column = self.repository.resolve_column(table, metric.value_column)
        period_projection = self.repository.build_period_projection(table)
        period_order = self.repository.build_period_order(table)

        rationale = [
            f"指标按正式契约解析为: {metric.canonical_name}",
            f"查询表: {table}",
            f"查询字段: {value_column}",
        ]
        time_filter, time_params = self._build_time_filter(table, decision)
        value_filter, value_params = _build_value_filter(decision, value_column)
        if decision.slots.period_range_start and decision.slots.period_range_end and not decision.slots.report_period:
            range_label = f"{decision.slots.period_range_start}-{decision.slots.period_range_end}"
            if decision.slots.period_range_report_period:
                range_label += decision.slots.period_range_report_period
            rationale.append(f"按年份区间过滤: {range_label}")
        if value_filter:
            rationale.append(
                f"按数值条件过滤: {metric.canonical_name} {decision.slots.value_operator} {decision.slots.value_threshold}"
            )

        if decision.intent is IntentType.RANKING_ANALYSIS:
            period_filter, period_params = self.repository.build_period_filter(table, decision.slots.report_period)
            sql = (
                f"SELECT stock_abbr, {value_column} AS metric_value "
                f"FROM {table} "
                f"WHERE {period_filter} AND {value_column} IS NOT NULL "
                f"ORDER BY {value_column} DESC LIMIT :top_n;"
            )
            return SQLPlan(
                sql=sql,
                params={**period_params, "top_n": decision.slots.top_n or 10},
                target_tables=[table],
                rationale=rationale + ["按报告期进行 TopN 排名"],
                display_columns=["stock_abbr", "metric_value"],
                chart_type=_chart_or_default(decision, "bar"),
                metric_label=metric.label,
            )

        if decision.intent is IntentType.COMPARISON_ANALYSIS:
            growth_column = metric.yoy_column if decision.slots.comparison == "同比" else metric.qoq_column
            if growth_column:
                try:
                    resolved_growth_column = self.repository.resolve_column(table, growth_column)
                    sql = (
                        f"SELECT {period_projection} AS report_period, {value_column} AS metric_value, "
                        f"{resolved_growth_column} AS growth_value "
                        f"FROM {table} "
                        f"WHERE stock_abbr = :company AND {time_filter} "
                        f"ORDER BY {period_order};"
                    )
                    return SQLPlan(
                        sql=sql,
                        params={"company": decision.slots.company, **time_params},
                        target_tables=[table],
                        rationale=rationale + [f"优先使用正式增长字段: {resolved_growth_column}"],
                        display_columns=["report_period", "metric_value", "growth_value"],
                        chart_type=_chart_or_default(decision, "line"),
                        metric_label=metric.label,
                    )
                except KeyError:
                    rationale.append("正式增长字段不存在，回退到多期数据计算")

            sql = (
                f"SELECT {period_projection} AS report_period, {value_column} AS metric_value "
                f"FROM {table} "
                f"WHERE stock_abbr = :company AND {time_filter} "
                f"ORDER BY {period_order};"
            )
            return SQLPlan(
                sql=sql,
                params={"company": decision.slots.company, **time_params},
                target_tables=[table],
                rationale=rationale + ["通过多期数据回算同比/环比"],
                display_columns=["report_period", "metric_value"],
                chart_type=_chart_or_default(decision, "line"),
                metric_label=metric.label,
            )

        if decision.intent is IntentType.TREND_ANALYSIS or "近" in question:
            sql = (
                f"SELECT {period_projection} AS report_period, {value_column} AS metric_value "
                f"FROM {table} "
                f"WHERE stock_abbr = :company AND {time_filter} "
                f"ORDER BY {period_order};"
            )
            return SQLPlan(
                sql=sql,
                params={"company": decision.slots.company, **time_params},
                target_tables=[table],
                rationale=rationale + ["按报告期返回多期结果用于趋势分析"],
                display_columns=["report_period", "metric_value"],
                chart_type=_chart_or_default(decision, "line"),
                metric_label=metric.label,
            )

        period_filter, period_params = time_filter, time_params
        if decision.slots.company_scope == "all" and value_filter:
            where_clause = f"{period_filter} AND {value_filter} AND {value_column} IS NOT NULL"
            order_direction = "ASC" if decision.slots.value_operator in {"<", "<="} else "DESC"
            sql = (
                f"SELECT stock_abbr, {value_column} AS metric_value "
                f"FROM {table} "
                f"WHERE {where_clause} "
                f"ORDER BY {value_column} {order_direction}, stock_abbr ASC;"
            )
            return SQLPlan(
                sql=sql,
                params={**period_params, **value_params},
                target_tables=[table],
                rationale=rationale + ["按报告期返回满足条件的企业清单"],
                display_columns=["stock_abbr", "metric_value"],
                chart_type=decision.slots.chart_preference if decision.needs_chart else None,
                metric_label=metric.label,
            )

        if decision.needs_chart and decision.slots.chart_preference in {"pie", "table"}:
            if decision.slots.company:
                if decision.slots.report_period:
                    sql = (
                        f"SELECT {value_column} AS metric_value "
                        f"FROM {table} "
                        f"WHERE stock_abbr = :company AND {period_filter};"
                    )
                    return SQLPlan(
                        sql=sql,
                        params={"company": decision.slots.company, **period_params},
                        target_tables=[table],
                        rationale=rationale + ["按公司和报告期返回表格可视化数据"],
                        display_columns=["metric_value"],
                        chart_type=decision.slots.chart_preference,
                        metric_label=metric.label,
                    )

                sql = (
                    f"SELECT {period_projection} AS report_period, {value_column} AS metric_value "
                    f"FROM {table} "
                    f"WHERE stock_abbr = :company AND {period_filter} "
                    f"ORDER BY {period_order};"
                )
                return SQLPlan(
                    sql=sql,
                    params={"company": decision.slots.company, **period_params},
                    target_tables=[table],
                    rationale=rationale + ["按公司返回多期数据用于可视化"],
                    display_columns=["report_period", "metric_value"],
                    chart_type=decision.slots.chart_preference,
                    metric_label=metric.label,
                )

            sql = (
                f"SELECT stock_abbr, {value_column} AS metric_value "
                f"FROM {table} "
                f"WHERE {period_filter} AND {value_column} IS NOT NULL "
                f"ORDER BY {value_column} DESC LIMIT :top_n;"
            )
            return SQLPlan(
                sql=sql,
                params={**period_params, "top_n": decision.slots.top_n or 10},
                target_tables=[table],
                rationale=rationale + ["按报告期返回公司分布数据用于可视化"],
                display_columns=["stock_abbr", "metric_value"],
                chart_type=decision.slots.chart_preference,
                metric_label=metric.label,
            )

        sql = (
            f"SELECT {value_column} AS metric_value "
            f"FROM {table} "
            f"WHERE stock_abbr = :company AND {period_filter};"
        )
        return SQLPlan(
            sql=sql,
            params={"company": decision.slots.company, **period_params},
            target_tables=[table],
            rationale=rationale + ["按公司和报告期进行单值查询"],
            display_columns=["metric_value"],
            chart_type=decision.slots.chart_preference if decision.needs_chart else None,
            metric_label=metric.label,
        )

    def execute_plan(self, plan: SQLPlan):
        return self.repository.execute(plan)
