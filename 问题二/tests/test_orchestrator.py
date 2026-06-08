from __future__ import annotations

import shutil
import sqlite3
import unittest
from pathlib import Path

from app.repositories.financial_repository import FinancialRepository
from app.services.llm_agent import AgentDecision
from app.services.analysis_writer import AnalysisWriter
from app.services.attribution import AttributionService
from app.services.chart_service import ChartService
from app.services.clarification import ClarificationService
from app.services.financial_query_service import FinancialQueryService
from app.services.intent_classifier import (
    IntentClassifier,
    extract_metric_anchors,
    rank_metric_candidates,
    recall_metric_candidates,
    rewrite_metric_phrases,
)
from app.services.orchestrator import FinanceAssistantOrchestrator
from app.services.research_retriever import ResearchRetriever
from app.services.result_exporter import ResultExporter
from app.services.session_store import SessionStore
from app.services.task_planner import TaskPlanner
from app.services.verifier import Verifier


class OrchestratorTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.workspace_tmp = Path(__file__).resolve().parents[1] / ".tmp_test" / self._testMethodName
        if self.workspace_tmp.exists():
            shutil.rmtree(self.workspace_tmp, ignore_errors=True)
        self.workspace_tmp.mkdir(parents=True, exist_ok=True)

        self.db_path = self.workspace_tmp / "financial.db"
        self.result_dir = self.workspace_tmp / "result"
        self.manifest_path = self.workspace_tmp / "research_manifest.jsonl"
        self.exporter = ResultExporter()

        schema_path = Path(__file__).resolve().parents[1] / "app" / "storage" / "schema.sql"
        schema_sql = schema_path.read_text(encoding="utf-8")

        with sqlite3.connect(self.db_path) as conn:
            conn.executescript(schema_sql)
            conn.executemany(
                """
                INSERT INTO companies (
                    stock_code, stock_abbr, company_name, exchange, industry
                ) VALUES (?, ?, ?, ?, ?)
                """,
                [
                    ("600080", "金花股份", "金花企业(集团)股份有限公司", "SSE", "医药制造业"),
                    ("000999", "华润三九", "华润三九医药股份有限公司", "SZSE", "医药制造业"),
                    ("000001", "示例药业", "示例药业股份有限公司", "SZSE", "医药制造业"),
                ],
            )
            conn.executemany(
                """
                INSERT INTO income_sheet (
                    stock_code, stock_abbr, company_name, exchange, report_date, report_period,
                    operating_revenue, total_profit, net_profit
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    ("600080", "金花股份", "金花股份", "SSE", "2023-12-31", "2023FY", 1000, -100, -120),
                    ("600080", "金花股份", "金花股份", "SSE", "2024-12-31", "2024FY", 1500, 200, 180),
                    ("600080", "金花股份", "金花股份", "SSE", "2025-09-30", "2025Q3", 1800, 3140, 3000),
                    ("000999", "华润三九", "华润三九", "SZSE", "2024-12-31", "2024FY", 3200, 1200, 1100),
                    ("000001", "示例药业", "示例药业", "SZSE", "2024-12-31", "2024FY", 2600, 800, 700),
                ],
            )
            conn.executemany(
                """
                INSERT INTO core_performance_indicators_sheet (
                    stock_code, stock_abbr, company_name, exchange, report_date, report_period,
                    operating_revenue, total_profit, net_profit
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    ("600080", "金花股份", "金花股份", "SSE", "2023-12-31", "2023FY", 1000, -100, -120),
                    ("600080", "金花股份", "金花股份", "SSE", "2024-12-31", "2024FY", 1500, 200, 180),
                    ("600080", "金花股份", "金花股份", "SSE", "2025-09-30", "2025Q3", 1800, 3140, 3000),
                ],
            )
            conn.commit()

        repository = FinancialRepository(self.db_path)
        self.orchestrator = FinanceAssistantOrchestrator(
            intent_classifier=IntentClassifier(repository.get_company_aliases()),
            clarification_service=ClarificationService(),
            task_planner=TaskPlanner(),
            financial_query_service=FinancialQueryService(repository),
            research_retriever=ResearchRetriever(self.manifest_path),
            chart_service=ChartService(self.result_dir),
            analysis_writer=AnalysisWriter(),
            verifier=Verifier(),
            attribution_service=AttributionService(),
            session_store=SessionStore(),
            exporter=self.exporter,
        )

    def tearDown(self) -> None:
        shutil.rmtree(self.workspace_tmp, ignore_errors=True)

    def test_single_query_returns_sql_and_payload(self) -> None:
        answer = self.orchestrator.answer(
            "B1000",
            ["金花股份2025年第三季度利润总额是多少"],
            session_id="single-query",
        )
        self.assertIsNotNone(answer.final_sql)
        self.assertIn("SELECT", answer.final_sql)
        self.assertEqual(answer.conversation_payload[0]["Q"], "金花股份2025年第三季度利润总额是多少")
        self.assertIn("3140", answer.conversation_payload[0]["A"]["content"])
        self.assertEqual(len(answer.suggested_questions), 3)

    def test_follow_up_clarification_reuses_previous_slots(self) -> None:
        answer = self.orchestrator.answer(
            "B1001",
            ["金花股份利润总额是多少", "2025年第三季度的"],
            session_id="clarification",
        )
        self.assertEqual(len(answer.conversation_payload), 2)
        self.assertIn("报告期", answer.conversation_payload[0]["A"]["content"])
        self.assertIn("3140", answer.conversation_payload[1]["A"]["content"])
        self.assertIn("report_period = :report_period", answer.final_sql or "")
        self.assertIn("已消费上轮澄清上下文", answer.trace)

    def test_suggested_follow_up_inherits_previous_company(self) -> None:
        self.orchestrator.answer(
            "B1008",
            ["金花股份2025年第三季度利润总额是多少"],
            session_id="suggestion-context",
        )

        answer = self.orchestrator.answer(
            "B1009",
            ["与2024年同期相比利润增长了多少？"],
            session_id="suggestion-context",
        )

        self.assertIsNotNone(answer.final_sql)
        self.assertNotIn("请先补充具体公司名称", answer.conversation_payload[0]["A"]["content"])
        self.assertIn("stock_abbr = :company", answer.final_sql or "")

    def test_llm_enabled_follow_up_uses_rule_sql_when_slots_are_complete(self) -> None:
        class ClarifyingLLM:
            def __init__(self) -> None:
                self.calls = 0

            def process_query(self, session_history, current_question):  # noqa: ANN001
                self.calls += 1
                return AgentDecision(intent="clarify", message="请补充年份和报告期", sql=None)

            def format_answer(self, question, db_result):  # noqa: ANN001
                raise AssertionError("resolved financial queries should bypass LLM formatting")

            def enhance_answer(self, question, draft_answer, decision, execution, evidence):  # noqa: ANN001
                return draft_answer

            def plan_subtasks(self, question):  # noqa: ANN001
                return []

            def suggest_questions(self, question, answer, final_sql, trace, warnings):  # noqa: ANN001
                return ["继续看趋势", "看看同比", "解释原因"]

        llm = ClarifyingLLM()
        self.orchestrator.llm_agent = llm  # type: ignore[assignment]

        answer = self.orchestrator.answer(
            "B1006",
            ["金花股份利润总额是多少", "2025年第三季度的"],
            session_id="llm-follow-up",
        )

        self.assertEqual(llm.calls, 1)
        self.assertIn("3140", answer.conversation_payload[1]["A"]["content"])
        self.assertIn("report_period = :report_period", answer.final_sql or "")

    def test_llm_enhances_rule_based_answer_without_generating_sql(self) -> None:
        class EnhancingLLM:
            def process_query(self, session_history, current_question):  # noqa: ANN001
                raise AssertionError("complete structured query should not ask LLM for SQL")

            def format_answer(self, question, db_result):  # noqa: ANN001
                raise AssertionError("complete structured query should not use LLM SQL formatter")

            def enhance_answer(self, question, draft_answer, decision, execution, evidence):  # noqa: ANN001
                return f"LLM增强：{draft_answer}"

            def plan_subtasks(self, question):  # noqa: ANN001
                return []

            def suggest_questions(self, question, answer, final_sql, trace, warnings):  # noqa: ANN001
                return ["金花股份利润总额趋势", "金花股份利润总额同比", "金花股份利润改善原因"]

        self.orchestrator.llm_agent = EnhancingLLM()  # type: ignore[assignment]

        answer = self.orchestrator.answer(
            "B1007",
            ["金花股份2025年第三季度利润总额是多少"],
            session_id="llm-enhance",
        )

        self.assertIn("LLM增强", answer.conversation_payload[0]["A"]["content"])
        self.assertIn("3140", answer.conversation_payload[0]["A"]["content"])
        self.assertIn("LLM 增强答案表述", answer.trace)
        self.assertEqual(answer.suggested_questions[0], "金花股份利润总额趋势？")

    def test_trend_query_generates_chart_with_required_name(self) -> None:
        answer = self.orchestrator.answer(
            "B1002",
            ["金花股份近几年的利润总额变化趋势是什么样的"],
            session_id="trend",
        )
        self.assertTrue(answer.chart_paths)
        self.assertEqual(answer.chart_paths[0], "./result/B1002_1.jpg")
        self.assertTrue((self.result_dir / "B1002_1.jpg").exists())
        self.assertIn("ORDER BY report_period", answer.final_sql or "")

    def test_ranking_query_returns_top_company_and_bar_chart(self) -> None:
        answer = self.orchestrator.answer(
            "B1003",
            ["2024年利润最高的top2企业是哪些"],
            session_id="ranking",
        )
        self.assertIn("LIMIT :top_n", answer.final_sql or "")
        self.assertIn("华润三九", answer.conversation_payload[0]["A"]["content"])
        self.assertEqual(answer.chart_paths[0], "./result/B1003_1.jpg")

    def test_company_distribution_pie_chart_does_not_require_company(self) -> None:
        answer = self.orchestrator.answer(
            "B1005",
            ["2024年各企业利润总额占比图"],
            session_id="distribution-pie",
        )

        self.assertIn("stock_abbr", answer.final_sql or "")
        self.assertNotIn("公司名称", answer.conversation_payload[0]["A"]["content"])
        self.assertEqual(answer.chart_types, ["pie"])
        self.assertEqual(answer.chart_paths[0], "./result/B1005_1.jpg")

    def test_comparison_query_falls_back_to_multi_period_data(self) -> None:
        answer = self.orchestrator.answer(
            "B1004",
            ["营业总收入同比是多少"],
            session_id="comparison-clarify",
        )
        self.assertIn("公司名称", answer.conversation_payload[0]["A"]["content"])

        answer = self.orchestrator.answer(
            "B1004",
            ["金花股份2025年第三季度营业总收入同比是多少"],
            session_id="comparison-with-period",
        )
        self.assertIn("operating_revenue", answer.final_sql or "")
        reply = answer.conversation_payload[0]["A"]["content"]
        self.assertTrue(
            ("支持同比分析" in reply) or ("多期" in reply and "趋势" in reply),
            msg=reply,
        )

    def test_exporter_outputs_submission_columns(self) -> None:
        answer = self.orchestrator.answer(
            "B1002",
            ["金花股份近几年的利润总额变化趋势是什么样的"],
            session_id="export",
        )
        row = self.exporter.build_task2_row(answer)
        self.assertEqual(
            list(row.keys()),
            ["编号", "问题", "SQL 查询语句", "图形格式", "回答"],
        )
        output_path = self.workspace_tmp / "result_2.xlsx"
        self.exporter.export_excel_rows([row], output_path)
        self.assertTrue(output_path.exists())

    def test_rnd_expense_metric_is_recognized(self) -> None:
        classifier = self.orchestrator.intent_classifier
        decision = classifier.classify("华润三九2023年第三季度的研究与开发的费用是多少", state=None)
        self.assertEqual(decision.slots.company, "华润三九")
        self.assertEqual(decision.slots.metric, "研发费用")
        self.assertEqual(decision.slots.report_period, "2023Q3")

    def test_extract_metric_anchors_prefers_complete_metric_phrase(self) -> None:
        anchors = extract_metric_anchors("华润三九2023年第三季度净利润是多少", context=None)
        self.assertEqual(anchors.company, "华润三九")
        self.assertEqual(anchors.report_period, "2023Q3")
        self.assertEqual(anchors.raw_period_text, "2023年第三季度")
        self.assertIn("净利润", anchors.metric_phrases)
        self.assertNotIn("利润", anchors.metric_phrases)

    def test_rewrite_metric_phrases_keeps_original_and_normalized_forms(self) -> None:
        rewrites = rewrite_metric_phrases(["研究与开发的费用", "归母净利润", "销售额", "净利润"])
        payload = [(item.original_phrase, item.normalized_phrase, item.changed) for item in rewrites]
        self.assertIn(("研究与开发的费用", "研发费用", True), payload)
        self.assertIn(("归母净利润", "净利润", True), payload)
        self.assertIn(("销售额", "主营业务收入", True), payload)
        self.assertIn(("净利润", "净利润", False), payload)

    def test_recall_metric_candidates_preserves_match_trace(self) -> None:
        rewrites = rewrite_metric_phrases(["归母净利润"])
        from app.repositories.financial_repository import FORMAL_METRICS

        candidates = recall_metric_candidates(rewrites, FORMAL_METRICS)
        target = next(item for item in candidates if item.canonical_name == "净利润")
        self.assertEqual(target.original_phrase, "归母净利润")
        self.assertEqual(target.normalized_phrase, "净利润")
        self.assertEqual(target.matched_alias, "净利润")

    def test_rank_metric_candidates_prefers_specific_metric_with_score_breakdown(self) -> None:
        from app.repositories.financial_repository import FORMAL_METRICS

        question = "华润三九2023年第三季度净利润是多少"
        rewrites = rewrite_metric_phrases(["净利润", "利润"])
        candidates = recall_metric_candidates(rewrites, FORMAL_METRICS)
        ranked = rank_metric_candidates(candidates, question)

        self.assertGreaterEqual(len(ranked), 2)
        self.assertEqual(ranked[0].canonical_name, "净利润")
        total_profit = next(item for item in ranked if item.canonical_name == "利润总额")
        self.assertGreater(ranked[0].score, total_profit.score)
        self.assertIn("topic_gate_score:+1", ranked[0].score_reasons)
        self.assertIn("intent_structure_bonus:+1", ranked[0].score_reasons)

    def test_net_profit_prefers_specific_metric_over_total_profit(self) -> None:
        classifier = self.orchestrator.intent_classifier
        decision = classifier.classify("华润三九2023年第三季度净利润是多少", state=None)
        self.assertEqual(decision.slots.metric, "净利润")

    def test_new_explicit_metric_does_not_inherit_previous_metric(self) -> None:
        classifier = self.orchestrator.intent_classifier
        state = SessionStore().get("demo")
        state.slots.company = "华润三九"
        state.slots.metric = "利润总额"
        state.slots.report_period = "2023Q3"
        decision = classifier.classify("华润三九2023年第三季度净利润是多少", state=state)
        self.assertEqual(decision.slots.metric, "净利润")

    def test_query_focus_outweighs_evidence_metric_noise(self) -> None:
        classifier = self.orchestrator.intent_classifier
        question = (
            "《公司信息更新报告:2025H1利润增长亮眼，创新管线布局带来成长空间》提到"
            "“随原材料成本下降等带来的利润改善”，请查询以岭药业2024-2025年第三季度的销售毛利率变化，并结合研报解释原因。"
        )

        decision = classifier.classify(question, state=None)

        self.assertGreater(decision.confidence, 0.0)
        self.assertEqual(decision.slots.metric, "毛利率")


    def test_extract_metric_anchors_preserves_year_range(self) -> None:
        anchors = extract_metric_anchors(
            "\u534e\u6da6\u4e09\u4e5d2024-2025\u5e74\u8425\u4e1a\u603b\u6536\u5165\u53d8\u5316\u8d8b\u52bf\u662f\u4ec0\u4e48\uff1f",
            context=None,
        )
        self.assertIsNone(anchors.report_period)
        self.assertEqual(anchors.period_range_start, 2024)
        self.assertEqual(anchors.period_range_end, 2025)
        self.assertEqual(anchors.raw_period_range_text, "2024-2025\u5e74")

    def test_llm_is_not_used_for_metric_only_clarification(self) -> None:
        class ClarifyingLLM:
            def __init__(self) -> None:
                self.calls = 0

            def process_query(self, session_history, current_question):  # noqa: ANN001
                self.calls += 1
                return AgentDecision(
                    intent="clarify",
                    message="\u8bf7\u660e\u786e\u5e74\u4efd\u548c\u62a5\u544a\u671f",
                    sql=None,
                )

            def format_answer(self, question, db_result):  # noqa: ANN001
                raise AssertionError("should not execute llm SQL path")

            def enhance_answer(self, question, draft_answer, decision, execution, evidence):  # noqa: ANN001
                return draft_answer

            def plan_subtasks(self, question):  # noqa: ANN001
                return []

            def suggest_questions(self, question, answer, final_sql, trace, warnings):  # noqa: ANN001
                return []

        llm = ClarifyingLLM()
        self.orchestrator.llm_agent = llm  # type: ignore[assignment]

        answer = self.orchestrator.answer(
            "B1010",
            ["\u534e\u6da6\u4e09\u4e5d2024-2025\u5e74\u6bdb\u5229\u7387\u8fd8\u662f\u8425\u4e1a\u6210\u672c\u53d8\u5316\u539f\u56e0\u662f\u4ec0\u4e48\uff1f"],
            session_id="metric-only-clarify",
        )

        self.assertEqual(llm.calls, 0)
        self.assertIn("\u6bdb\u5229\u7387", answer.conversation_payload[0]["A"]["content"])
        self.assertNotIn("\u5e74\u4efd", answer.conversation_payload[0]["A"]["content"])


if __name__ == "__main__":
    unittest.main()
