from __future__ import annotations

import unittest
from types import SimpleNamespace

from app.models.contracts import IntentDecision, IntentType, QuerySlots
from app.services.financial_query_service import FinancialQueryService
from app.services.intent_classifier import IntentClassifier


class FakeRepository:
    def get_metric_definition(self, metric):
        return SimpleNamespace(
            canonical_name=metric or "利润总额",
            table="income_sheet",
            value_column="total_profit",
            label=metric or "利润总额",
            yoy_column=None,
            qoq_column=None,
        )

    def resolve_column(self, table, column):
        return column

    def build_period_projection(self, table):
        return "report_period"

    def build_period_order(self, table):
        return "report_period"

    def build_period_filter(self, table, report_period):
        return "report_period = :report_period", {"report_period": report_period or "2024FY"}


class VisualizationRulesTestCase(unittest.TestCase):
    def test_classifier_detects_pie_and_table_preferences(self) -> None:
        classifier = IntentClassifier()

        pie_decision = classifier.classify("2024年各企业利润总额占比图")
        self.assertTrue(pie_decision.needs_chart)
        self.assertEqual(pie_decision.slots.chart_preference, "pie")

        table_decision = classifier.classify("列出2024年利润总额明细表格")
        self.assertTrue(table_decision.needs_chart)
        self.assertEqual(table_decision.slots.chart_preference, "table")

    def test_pie_preference_builds_company_distribution_plan(self) -> None:
        service = FinancialQueryService(FakeRepository())
        decision = IntentDecision(
            intent=IntentType.STRUCTURED_QUERY,
            confidence=0.9,
            needs_structured_data=True,
            needs_research=False,
            needs_chart=True,
            slots=QuerySlots(metric="利润总额", report_period="2024FY", chart_preference="pie"),
        )

        plan = service.build_plan("2024年各企业利润总额占比图", decision)

        self.assertEqual(plan.chart_type, "pie")
        self.assertEqual(plan.display_columns, ["stock_abbr", "metric_value"])
        self.assertIn("stock_abbr", plan.sql or "")

    def test_table_preference_builds_table_plan(self) -> None:
        service = FinancialQueryService(FakeRepository())
        decision = IntentDecision(
            intent=IntentType.STRUCTURED_QUERY,
            confidence=0.9,
            needs_structured_data=True,
            needs_research=False,
            needs_chart=True,
            slots=QuerySlots(
                company="金花股份",
                metric="利润总额",
                report_period="2024FY",
                chart_preference="table",
            ),
        )

        plan = service.build_plan("金花股份2024年利润总额明细表格", decision)

        self.assertEqual(plan.chart_type, "table")
        self.assertEqual(plan.display_columns, ["metric_value"])
        self.assertIn("stock_abbr = :company", plan.sql or "")


if __name__ == "__main__":
    unittest.main()
