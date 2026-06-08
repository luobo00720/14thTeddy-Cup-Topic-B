from __future__ import annotations

import re

from app.models.contracts import IntentDecision, IntentType, SQLPlan


METRIC_TO_COLUMN = {
    "利润总额": ("income_sheet", "total_profit"),
    "营业收入": ("income_sheet", "operating_revenue"),
    "主营业务收入": ("income_sheet", "operating_revenue"),
    "净利润": ("income_sheet", "net_profit"),
    "经营活动现金流": ("cash_flow_sheet", "net_cash_from_operating_activities"),
    "总资产": ("balance_sheet", "total_assets"),
    "资产负债率": ("core_performance_indicators_sheet", "asset_liability_ratio"),
}


class SQLGenerator:
    def generate(self, question: str, decision: IntentDecision) -> SQLPlan:
        slots = decision.slots
        metric = slots.metric or "利润总额"
        table, column = METRIC_TO_COLUMN.get(metric, ("core_performance_indicators_sheet", "metric_value"))

        rationale = [
            f"识别指标为: {metric}",
            f"默认查询表: {table}",
        ]

        if decision.intent in {IntentType.TREND_ANALYSIS, IntentType.HYBRID_ANALYSIS} or "近" in question:
            sql = (
                f"SELECT report_period, {column} "
                f"FROM {table} "
                "WHERE stock_abbr = :company "
                "ORDER BY report_period;"
            )
            return SQLPlan(
                sql=sql,
                params={"company": slots.company},
                target_tables=[table],
                rationale=rationale + ["趋势查询按报告期排序返回"],
            )

        if decision.intent is IntentType.RANKING_ANALYSIS and slots.top_n:
            sql = (
                f"SELECT stock_abbr, {column} "
                f"FROM {table} "
                "WHERE report_period = :report_period "
                f"ORDER BY {column} DESC LIMIT :top_n;"
            )
            return SQLPlan(
                sql=sql,
                params={"report_period": slots.report_period, "top_n": slots.top_n},
                target_tables=[table],
                rationale=rationale + ["多意图问题先做 TOP-N 排序"],
            )

        if re.search(r"同比|环比", question):
            sql = (
                f"SELECT report_period, {column} "
                f"FROM {table} "
                "WHERE stock_abbr = :company "
                "ORDER BY report_period;"
            )
            return SQLPlan(
                sql=sql,
                params={"company": slots.company},
                target_tables=[table],
                rationale=rationale + ["同比/环比需要先拉取多个期间数据"],
            )

        sql = (
            f"SELECT {column} "
            f"FROM {table} "
            "WHERE stock_abbr = :company AND report_period = :report_period;"
        )
        return SQLPlan(
            sql=sql,
            params={"company": slots.company, "report_period": slots.report_period},
            target_tables=[table],
            rationale=rationale + ["单轮查询按公司+报告期取单值"],
        )
