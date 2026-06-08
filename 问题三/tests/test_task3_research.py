from __future__ import annotations

import json
import shutil
import sqlite3
import unittest
from pathlib import Path

from app.pipelines.knowledge_base import ResearchKnowledgeBaseBuilder
from app.repositories.financial_repository import FinancialRepository
from app.services.analysis_writer import AnalysisWriter
from app.services.attribution import AttributionService
from app.services.chart_service import ChartService
from app.services.clarification import ClarificationService
from app.services.financial_query_service import FinancialQueryService
from app.services.intent_classifier import IntentClassifier, IntentType
from app.services.orchestrator import FinanceAssistantOrchestrator
from app.services.research_retriever import ResearchRetriever
from app.services.result_exporter import ResultExporter
from app.services.session_store import SessionStore
from app.services.task_planner import TaskPlanner
from app.services.verifier import Verifier


class Task3ResearchTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.workspace_tmp = Path(__file__).resolve().parents[1] / ".tmp_test" / self._testMethodName
        if self.workspace_tmp.exists():
            shutil.rmtree(self.workspace_tmp, ignore_errors=True)
        self.workspace_tmp.mkdir(parents=True, exist_ok=True)
        self.db_path = self.workspace_tmp / "financial.db"
        self.manifest_path = self.workspace_tmp / "research_manifest.jsonl"
        self.result_dir = self.workspace_tmp / "result"

        schema_path = Path(__file__).resolve().parents[1] / "app" / "storage" / "schema.sql"
        with sqlite3.connect(self.db_path) as conn:
            conn.executescript(schema_path.read_text(encoding="utf-8"))
            conn.executemany(
                """
                INSERT INTO companies (
                    stock_code, stock_abbr, company_name, exchange, industry
                ) VALUES (?, ?, ?, ?, ?)
                """,
                [("000999", "华润三九", "华润三九医药股份有限公司", "SZSE", "中药")],
            )
            conn.executemany(
                """
                INSERT INTO income_sheet (
                    stock_code, stock_abbr, company_name, exchange, report_date, report_period,
                    operating_revenue, total_profit, net_profit
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    ("000999", "华润三九", "华润三九", "SZSE", "2022-12-31", "2022FY", 1800, 700, 650),
                    ("000999", "华润三九", "华润三九", "SZSE", "2023-12-31", "2023FY", 2300, 850, 790),
                    ("000999", "华润三九", "华润三九", "SZSE", "2024-12-31", "2024FY", 3200, 1200, 1100),
                ],
            )
            conn.commit()

        self._write_manifest(
            [
                {
                    "paper_path": "./附件5：研报数据/个股研报/华润三九经营稳健.pdf",
                    "title": "业绩表现稳健，彰显强经营韧性与品牌力",
                    "summary": "华润三九主营业务收入增长来自品牌 OTC、处方药协同和渠道效率提升。",
                    "text": "华润三九主营业务收入持续上升，主要受品牌 OTC 产品放量、处方药业务协同、渠道效率提升和并购整合贡献推动。",
                    "company_name": "华润三九",
                    "industry_name": "中药",
                    "keywords": ["华润三九", "主营业务收入", "增长", "原因"],
                    "paper_image": "图表 3：华润三九收入拆分",
                },
                {
                    "paper_path": "./附件5：研报数据/行业研报/医保谈判行业风向.pdf",
                    "title": "医药健康行业研究：从2025医保谈判看行业风向",
                    "summary": "2025 年国家医保目录新增 7 种中成药，均为独家品种。",
                    "text": "根据国家医保局公告，2025 年国家医保目录新增 7 种中成药，涵盖呼吸、神经、五官科等领域，创新导向持续强化。",
                    "company_name": "",
                    "industry_name": "中药",
                    "keywords": ["医保目录", "新增", "中药", "产品"],
                    "paper_image": "图表 8：2025 年国家医保目录新增 7 个中药产品",
                },
            ]
        )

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
            exporter=ResultExporter(),
        )

    def tearDown(self) -> None:
        shutil.rmtree(self.workspace_tmp, ignore_errors=True)

    def test_builder_splits_text_research_into_manifest_records(self) -> None:
        research_dir = self.workspace_tmp / "附件5：研报数据"
        paper_dir = research_dir / "行业研报"
        paper_dir.mkdir(parents=True)
        (paper_dir / "医保谈判行业风向.txt").write_text(
            "2025 年国家医保目录新增 7 种中成药。创新药占比较高，行业风向更重视临床价值。",
            encoding="utf-8",
        )
        output_path = self.workspace_tmp / "built_manifest.jsonl"

        count = ResearchKnowledgeBaseBuilder().build_manifest(research_dir, output_path)

        self.assertGreaterEqual(count, 1)
        record = json.loads(output_path.read_text(encoding="utf-8").splitlines()[0])
        self.assertIn("医保", record["summary"])
        self.assertIn("section_type", record)
        self.assertIn("anchors", record)
        self.assertEqual(record["paper_path"], "./附件5：研报数据/行业研报/医保谈判行业风向.txt")
        sqlite_path = output_path.with_name("research_chunks.sqlite")
        self.assertTrue(sqlite_path.exists())
        with sqlite3.connect(sqlite_path) as conn:
            row_count = conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
        self.assertEqual(row_count, count)

    def test_retriever_reranks_and_limits_same_document_evidence(self) -> None:
        records = []
        for index in range(3):
            records.append(
                {
                    "document_id": "same-doc",
                    "paper_path": "./附件5：研报数据/行业研报/医保谈判行业风向.pdf",
                    "title": "医药健康行业研究：医保谈判",
                    "summary": f"医保目录新增中药产品片段 {index}",
                    "text": f"片段 {index} 显示 2025 年医保目录新增中药产品，创新药和中成药表现突出。",
                    "section_type": "figure",
                    "anchors": ["医保目录", "中成药"],
                    "company_name": "",
                    "industry_name": "中药",
                    "keywords": ["医保目录", "新增", "中药产品"],
                    "paper_image": "图表 8：新增产品",
                }
            )
        records.append(
            {
                "document_id": "other-doc",
                "paper_path": "./附件5：研报数据/行业研报/中药创新药跟踪.pdf",
                "title": "中药创新药跟踪",
                "summary": "医保目录新增中药产品推动行业关注度提升。",
                "text": "医保目录新增中药产品后，中药创新药的放量逻辑和支付环境改善。",
                "section_type": "analysis",
                "anchors": ["医保目录", "中药"],
                "company_name": "",
                "industry_name": "中药",
                "keywords": ["医保目录", "新增", "中药产品"],
                "paper_image": None,
            }
        )
        self._write_manifest(records)

        evidence = ResearchRetriever(self.manifest_path).search("国家医保目录新增的中药产品有哪些", top_k=3)

        self.assertEqual(len(evidence), 3)
        self.assertLessEqual(
            sum(1 for item in evidence if item.paper_path.endswith("医保谈判行业风向.pdf")),
            2,
        )
        self.assertTrue(any(item.paper_path.endswith("中药创新药跟踪.pdf") for item in evidence))

    def test_research_only_question_returns_references(self) -> None:
        answer = self.orchestrator.answer(
            "B2002",
            ["国家医保目录新增的中药产品有哪些"],
            session_id="task3-research-only",
        )

        self.assertEqual(answer.final_sql, None)
        self.assertTrue(answer.turns[0].references)
        self.assertIn("新增 7 种中成药", answer.conversation_payload[0]["A"]["content"])
        self.assertIn("references", answer.conversation_payload[0]["A"])

    def test_follow_up_reason_uses_previous_company_and_research_trace(self) -> None:
        answer = self.orchestrator.answer(
            "B2003",
            ["华润三九近三年的主营业务收入情况做可视化绘图", "主营业务收入上升的原因是什么"],
            session_id="task3-attribution",
        )

        self.assertTrue(answer.chart_paths)
        self.assertTrue(answer.turns[1].references)
        self.assertIn("品牌 OTC", answer.turns[1].content)
        self.assertTrue(any("研报证据" in item for item in answer.trace))

    def test_reason_question_is_classified_as_hybrid_with_context(self) -> None:
        store = SessionStore()
        state = store.get("ctx")
        state.slots.company = "华润三九"
        state.slots.metric = "主营业务收入"
        decision = self.orchestrator.intent_classifier.classify("主营业务收入上升的原因是什么", state=state)

        self.assertEqual(decision.intent, IntentType.HYBRID_ANALYSIS)
        self.assertEqual(decision.slots.company, "华润三九")
        self.assertTrue(decision.needs_research)

    def _write_manifest(self, records: list[dict[str, object]]) -> None:
        with self.manifest_path.open("w", encoding="utf-8") as handle:
            for record in records:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    unittest.main()
