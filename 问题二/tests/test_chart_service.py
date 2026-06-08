from __future__ import annotations

import shutil
import unittest
from pathlib import Path

from app.services.chart_service import ChartService


class ChartServiceTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.workspace_tmp = Path(__file__).resolve().parents[1] / ".tmp_test" / self._testMethodName
        if self.workspace_tmp.exists():
            shutil.rmtree(self.workspace_tmp, ignore_errors=True)
        self.result_dir = self.workspace_tmp / "result"
        self.service = ChartService(self.result_dir)

    def tearDown(self) -> None:
        shutil.rmtree(self.workspace_tmp, ignore_errors=True)

    def test_pie_chart_is_saved_with_required_name(self) -> None:
        charts = self.service.maybe_render(
            "B002",
            [{"类别": "研发", "金额": 40}, {"类别": "销售", "金额": 60}],
            chart_needed=True,
            chart_type_hint="pie",
        )

        self.assertEqual(charts[0].chart_type, "pie")
        self.assertEqual(charts[0].relative_path, "./result/B002_1.jpg")
        self.assertTrue((self.result_dir / "B002_1.jpg").exists())

    def test_table_chart_is_saved_with_required_name(self) -> None:
        charts = self.service.maybe_render(
            "B003",
            [{"公司": "A公司", "指标": "利润总额", "金额": 1200}],
            chart_needed=True,
            chart_type_hint="table",
        )

        self.assertEqual(charts[0].chart_type, "table")
        self.assertEqual(charts[0].relative_path, "./result/B003_1.jpg")
        self.assertTrue((self.result_dir / "B003_1.jpg").exists())

    def test_single_column_visualization_falls_back_to_table(self) -> None:
        charts = self.service.maybe_render(
            "B004",
            [{"metric_value": 3140}],
            chart_needed=True,
            chart_type_hint="pie",
        )

        self.assertEqual(charts[0].chart_type, "table")
        self.assertEqual(charts[0].relative_path, "./result/B004_1.jpg")
        self.assertTrue((self.result_dir / "B004_1.jpg").exists())

    def test_line_chart_skips_missing_values_instead_of_falling_back_to_table(self) -> None:
        charts = self.service.maybe_render(
            "B005",
            [
                {"report_period": "2023FY", "metric_value": "120"},
                {"report_period": "2024HY", "metric_value": None},
                {"report_period": "2024FY", "metric_value": "240"},
            ],
            chart_needed=True,
            chart_type_hint="line",
        )

        self.assertEqual(charts[0].chart_type, "line")
        self.assertEqual(charts[0].relative_path, "./result/B005_1.jpg")
        self.assertTrue((self.result_dir / "B005_1.jpg").exists())


if __name__ == "__main__":
    unittest.main()
