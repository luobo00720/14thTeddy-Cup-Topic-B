from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.core.config import DatabaseSettings
from app.models.contracts import ExecutionResult, MetricDefinition, SQLPlan


FORMAL_METRICS: dict[str, MetricDefinition] = {
    "利润总额": MetricDefinition(
        canonical_name="利润总额",
        table="income_sheet",
        value_column="total_profit",
        label="利润总额",
        aliases=("利润总额",),
    ),
    "营业总收入": MetricDefinition(
        canonical_name="营业总收入",
        table="core_performance_indicators_sheet",
        value_column="total_operating_revenue",
        label="营业总收入",
        yoy_column="operating_revenue_yoy_growth",
        qoq_column="operating_revenue_qoq_growth",
        aliases=("营业总收入", "营业收入", "收入"),
    ),
    "主营业务收入": MetricDefinition(
        canonical_name="主营业务收入",
        table="income_sheet",
        value_column="total_operating_revenue",
        label="主营业务收入",
        yoy_column="operating_revenue_yoy_growth",
        aliases=("主营业务收入", "销售额"),
    ),
    "净利润": MetricDefinition(
        canonical_name="净利润",
        table="income_sheet",
        value_column="net_profit",
        label="净利润",
        yoy_column="net_profit_yoy_growth",
        aliases=("净利润", "归母净利润"),
    ),
    "经营活动现金流净额": MetricDefinition(
        canonical_name="经营活动现金流净额",
        table="cash_flow_sheet",
        value_column="operating_cf_net_amount",
        label="经营活动现金流净额",
        aliases=("经营活动现金流", "经营现金流", "经营活动现金流净额"),
    ),
    "净现金流": MetricDefinition(
        canonical_name="净现金流",
        table="cash_flow_sheet",
        value_column="net_cash_flow",
        label="净现金流",
        yoy_column="net_cash_flow_yoy_growth",
        aliases=("净现金流", "现金流净额"),
    ),
    "总资产": MetricDefinition(
        canonical_name="总资产",
        table="balance_sheet",
        value_column="asset_total_assets",
        label="总资产",
        yoy_column="asset_total_assets_yoy_growth",
        aliases=("总资产", "资产总计"),
    ),
    "资产负债率": MetricDefinition(
        canonical_name="资产负债率",
        table="balance_sheet",
        value_column="asset_liability_ratio",
        label="资产负债率",
        aliases=("资产负债率",),
    ),
    "货币资金": MetricDefinition(
        canonical_name="货币资金",
        table="balance_sheet",
        value_column="asset_cash_and_cash_equivalents",
        label="货币资金",
        aliases=("货币资金", "现金及现金等价物"),
    ),
    "应收账款": MetricDefinition(
        canonical_name="应收账款",
        table="balance_sheet",
        value_column="asset_accounts_receivable",
        label="应收账款",
        aliases=("应收账款",),
    ),
    "存货": MetricDefinition(
        canonical_name="存货",
        table="balance_sheet",
        value_column="asset_inventory",
        label="存货",
        aliases=("存货",),
    ),
    "交易性金融资产": MetricDefinition(
        canonical_name="交易性金融资产",
        table="balance_sheet",
        value_column="asset_trading_financial_assets",
        label="交易性金融资产",
        aliases=("交易性金融资产",),
    ),
    "在建工程": MetricDefinition(
        canonical_name="在建工程",
        table="balance_sheet",
        value_column="asset_construction_in_progress",
        label="在建工程",
        aliases=("在建工程",),
    ),
    "总资产同比增长": MetricDefinition(
        canonical_name="总资产同比增长",
        table="balance_sheet",
        value_column="asset_total_assets_yoy_growth",
        label="总资产同比增长",
        aliases=("总资产同比增长", "资产总计同比增长"),
    ),
    "应付账款": MetricDefinition(
        canonical_name="应付账款",
        table="balance_sheet",
        value_column="liability_accounts_payable",
        label="应付账款",
        aliases=("应付账款",),
    ),
    "预收款项": MetricDefinition(
        canonical_name="预收款项",
        table="balance_sheet",
        value_column="liability_advance_from_customers",
        label="预收款项",
        aliases=("预收款项", "预收账款"),
    ),
    "总负债": MetricDefinition(
        canonical_name="总负债",
        table="balance_sheet",
        value_column="liability_total_liabilities",
        label="总负债",
        yoy_column="liability_total_liabilities_yoy_growth",
        aliases=("总负债", "负债合计"),
    ),
    "总负债同比增长": MetricDefinition(
        canonical_name="总负债同比增长",
        table="balance_sheet",
        value_column="liability_total_liabilities_yoy_growth",
        label="总负债同比增长",
        aliases=("总负债同比增长", "负债合计同比增长"),
    ),
    "合同负债": MetricDefinition(
        canonical_name="合同负债",
        table="balance_sheet",
        value_column="liability_contract_liabilities",
        label="合同负债",
        aliases=("合同负债",),
    ),
    "短期借款": MetricDefinition(
        canonical_name="短期借款",
        table="balance_sheet",
        value_column="liability_short_term_loans",
        label="短期借款",
        aliases=("短期借款",),
    ),
    "未分配利润": MetricDefinition(
        canonical_name="未分配利润",
        table="balance_sheet",
        value_column="equity_unappropriated_profit",
        label="未分配利润",
        aliases=("未分配利润",),
    ),
    "股东权益合计": MetricDefinition(
        canonical_name="股东权益合计",
        table="balance_sheet",
        value_column="equity_total_equity",
        label="股东权益合计",
        aliases=("股东权益合计", "总权益", "所有者权益合计"),
    ),
    "净现金流同比增长": MetricDefinition(
        canonical_name="净现金流同比增长",
        table="cash_flow_sheet",
        value_column="net_cash_flow_yoy_growth",
        label="净现金流同比增长",
        aliases=("净现金流同比增长",),
    ),
    "经营性现金流占净现金流比": MetricDefinition(
        canonical_name="经营性现金流占净现金流比",
        table="cash_flow_sheet",
        value_column="operating_cf_ratio_of_net_cf",
        label="经营性现金流占净现金流比",
        aliases=("经营性现金流占净现金流比", "经营性现金流占比"),
    ),
    "销售商品提供劳务收到的现金": MetricDefinition(
        canonical_name="销售商品提供劳务收到的现金",
        table="cash_flow_sheet",
        value_column="operating_cf_cash_from_sales",
        label="销售商品提供劳务收到的现金",
        aliases=("销售商品提供劳务收到的现金", "销售现金流入"),
    ),
    "投资性现金流净额": MetricDefinition(
        canonical_name="投资性现金流净额",
        table="cash_flow_sheet",
        value_column="investing_cf_net_amount",
        label="投资性现金流净额",
        aliases=("投资性现金流净额", "投资现金流净额"),
    ),
    "投资性现金流占净现金流比": MetricDefinition(
        canonical_name="投资性现金流占净现金流比",
        table="cash_flow_sheet",
        value_column="investing_cf_ratio_of_net_cf",
        label="投资性现金流占净现金流比",
        aliases=("投资性现金流占净现金流比", "投资性现金流占比"),
    ),
    "投资支付的现金": MetricDefinition(
        canonical_name="投资支付的现金",
        table="cash_flow_sheet",
        value_column="investing_cf_cash_for_investments",
        label="投资支付的现金",
        aliases=("投资支付的现金",),
    ),
    "收回投资收到的现金": MetricDefinition(
        canonical_name="收回投资收到的现金",
        table="cash_flow_sheet",
        value_column="investing_cf_cash_from_investment_recovery",
        label="收回投资收到的现金",
        aliases=("收回投资收到的现金",),
    ),
    "借款收到的现金": MetricDefinition(
        canonical_name="借款收到的现金",
        table="cash_flow_sheet",
        value_column="financing_cf_cash_from_borrowing",
        label="借款收到的现金",
        aliases=("借款收到的现金",),
    ),
    "偿还债务支付的现金": MetricDefinition(
        canonical_name="偿还债务支付的现金",
        table="cash_flow_sheet",
        value_column="financing_cf_cash_for_debt_repayment",
        label="偿还债务支付的现金",
        aliases=("偿还债务支付的现金",),
    ),
    "融资性现金流净额": MetricDefinition(
        canonical_name="融资性现金流净额",
        table="cash_flow_sheet",
        value_column="financing_cf_net_amount",
        label="融资性现金流净额",
        aliases=("融资性现金流净额", "融资现金流净额"),
    ),
    "融资性现金流占净现金流比": MetricDefinition(
        canonical_name="融资性现金流占净现金流比",
        table="cash_flow_sheet",
        value_column="financing_cf_ratio_of_net_cf",
        label="融资性现金流占净现金流比",
        aliases=("融资性现金流占净现金流比", "融资性现金流占比"),
    ),
    "其他收益": MetricDefinition(
        canonical_name="其他收益",
        table="income_sheet",
        value_column="other_income",
        label="其他收益",
        aliases=("其他收益",),
    ),
    "营业成本": MetricDefinition(
        canonical_name="营业成本",
        table="income_sheet",
        value_column="operating_expense_cost_of_sales",
        label="营业成本",
        aliases=("营业成本", "营业费用成本", "成本"),
    ),
    "销售费用": MetricDefinition(
        canonical_name="销售费用",
        table="income_sheet",
        value_column="operating_expense_selling_expenses",
        label="销售费用",
        aliases=("销售费用",),
    ),
    "管理费用": MetricDefinition(
        canonical_name="管理费用",
        table="income_sheet",
        value_column="operating_expense_administrative_expenses",
        label="管理费用",
        aliases=("管理费用",),
    ),
    "财务费用": MetricDefinition(
        canonical_name="财务费用",
        table="income_sheet",
        value_column="operating_expense_financial_expenses",
        label="财务费用",
        aliases=("财务费用",),
    ),
    "研发费用": MetricDefinition(
        canonical_name="研发费用",
        table="income_sheet",
        value_column="operating_expense_rnd_expenses",
        label="研发费用",
        aliases=("研发费用", "研究与开发费用", "研究开发费用", "研发支出", "研究与开发的费用"),
    ),
    "税金及附加": MetricDefinition(
        canonical_name="税金及附加",
        table="income_sheet",
        value_column="operating_expense_taxes_and_surcharges",
        label="税金及附加",
        aliases=("税金及附加",),
    ),
    "营业总费用": MetricDefinition(
        canonical_name="营业总费用",
        table="income_sheet",
        value_column="total_operating_expenses",
        label="营业总费用",
        aliases=("营业总费用", "总营业费用"),
    ),
    "营业利润": MetricDefinition(
        canonical_name="营业利润",
        table="income_sheet",
        value_column="operating_profit",
        label="营业利润",
        aliases=("营业利润",),
    ),
    "资产减值损失": MetricDefinition(
        canonical_name="资产减值损失",
        table="income_sheet",
        value_column="asset_impairment_loss",
        label="资产减值损失",
        aliases=("资产减值损失",),
    ),
    "信用减值损失": MetricDefinition(
        canonical_name="信用减值损失",
        table="income_sheet",
        value_column="credit_impairment_loss",
        label="信用减值损失",
        aliases=("信用减值损失",),
    ),
    "每股收益": MetricDefinition(
        canonical_name="每股收益",
        table="core_performance_indicators_sheet",
        value_column="eps",
        label="每股收益",
        aliases=("每股收益", "EPS"),
    ),
    "净利润(万元)": MetricDefinition(
        canonical_name="净利润(万元)",
        table="core_performance_indicators_sheet",
        value_column="net_profit_10k_yuan",
        label="净利润(万元)",
        yoy_column="net_profit_yoy_growth",
        qoq_column="net_profit_qoq_growth",
        aliases=("净利润(万元)", "净利润万元"),
    ),
    "净利润同比增长": MetricDefinition(
        canonical_name="净利润同比增长",
        table="core_performance_indicators_sheet",
        value_column="net_profit_yoy_growth",
        label="净利润同比增长",
        aliases=("净利润同比增长",),
    ),
    "净利润环比增长": MetricDefinition(
        canonical_name="净利润环比增长",
        table="core_performance_indicators_sheet",
        value_column="net_profit_qoq_growth",
        label="净利润环比增长",
        aliases=("净利润环比增长",),
    ),
    "每股净资产": MetricDefinition(
        canonical_name="每股净资产",
        table="core_performance_indicators_sheet",
        value_column="net_asset_per_share",
        label="每股净资产",
        aliases=("每股净资产",),
    ),
    "净资产收益率": MetricDefinition(
        canonical_name="净资产收益率",
        table="core_performance_indicators_sheet",
        value_column="roe",
        label="净资产收益率",
        aliases=("净资产收益率", "ROE"),
    ),
    "每股经营现金流": MetricDefinition(
        canonical_name="每股经营现金流",
        table="core_performance_indicators_sheet",
        value_column="operating_cf_per_share",
        label="每股经营现金流",
        aliases=("每股经营现金流", "每股经营性现金流"),
    ),
    "扣非净利润": MetricDefinition(
        canonical_name="扣非净利润",
        table="core_performance_indicators_sheet",
        value_column="net_profit_excl_non_recurring",
        label="扣非净利润",
        yoy_column="net_profit_excl_non_recurring_yoy",
        aliases=("扣非净利润", "非经常性损益扣除后净利润"),
    ),
    "扣非净利润同比增长": MetricDefinition(
        canonical_name="扣非净利润同比增长",
        table="core_performance_indicators_sheet",
        value_column="net_profit_excl_non_recurring_yoy",
        label="扣非净利润同比增长",
        aliases=("扣非净利润同比增长",),
    ),
    "毛利率": MetricDefinition(
        canonical_name="毛利率",
        table="core_performance_indicators_sheet",
        value_column="gross_profit_margin",
        label="毛利率",
        aliases=("毛利率", "销售毛利率"),
    ),
    "净利率": MetricDefinition(
        canonical_name="净利率",
        table="core_performance_indicators_sheet",
        value_column="net_profit_margin",
        label="净利率",
        aliases=("净利率", "净利润率"),
    ),
    "扣非加权净资产收益率": MetricDefinition(
        canonical_name="扣非加权净资产收益率",
        table="core_performance_indicators_sheet",
        value_column="roe_weighted_excl_non_recurring",
        label="扣非加权净资产收益率",
        aliases=("扣非加权净资产收益率", "扣非加权ROE"),
    ),
}

LEGACY_COLUMN_FALLBACKS: dict[str, tuple[str, ...]] = {
    "total_operating_revenue": ("operating_revenue",),
    "operating_cf_net_amount": ("net_cash_from_operating_activities",),
    "net_cash_flow": ("net_increase_in_cash",),
    "asset_total_assets": ("total_assets",),
    "liability_total_liabilities": ("total_liabilities",),
    "equity_total_equity": ("shareholders_equity",),
    "asset_cash_and_cash_equivalents": ("cash_and_cash_equivalents",),
    "asset_accounts_receivable": ("accounts_receivable",),
    "asset_inventory": ("inventory",),
    "asset_liability_ratio": ("asset_liability_ratio",),
}


@dataclass(slots=True)
class TableCapabilities:
    table: str
    columns: set[str]


class FinancialRepository:
    def __init__(self, database: DatabaseSettings | Path) -> None:
        if isinstance(database, Path):
            self.database = DatabaseSettings(backend="sqlite", path=database)
        else:
            self.database = database
        self._capabilities: dict[str, TableCapabilities] | None = None

    def get_metric_definition(self, metric_name: str | None) -> MetricDefinition:
        if not metric_name:
            raise KeyError("metric_name is required")
        for definition in FORMAL_METRICS.values():
            if metric_name == definition.canonical_name or metric_name in definition.aliases:
                return definition
        raise KeyError(f"unknown metric: {metric_name}")

    def get_company_aliases(self) -> list[str]:
        table_candidates = []
        if self._table_exists("companies"):
            table_candidates.append(("companies", "stock_abbr"))
        for table_name in ("income_sheet", "core_performance_indicators_sheet", "balance_sheet", "cash_flow_sheet"):
            if self._table_exists(table_name):
                table_candidates.append((table_name, "stock_abbr"))

        if not table_candidates:
            return []

        statements = [
            f"SELECT DISTINCT {column} AS stock_abbr FROM {table} WHERE {column} IS NOT NULL"
            for table, column in table_candidates
        ]
        sql = " UNION ".join(statements)

        with self._connect() as conn:
            rows = self._fetchall(conn, sql, {})
        aliases: set[str] = set()
        for row in rows:
            if not row:
                continue
            if isinstance(row, dict):
                value = row.get("stock_abbr")
            else:
                value = row[0]
            if value:
                aliases.add(value)
        return sorted(aliases)

    def resolve_column(self, table: str, preferred_column: str) -> str:
        columns = self._table_columns(table)
        if not columns:
            return preferred_column
        if preferred_column in columns:
            return preferred_column

        for candidate in LEGACY_COLUMN_FALLBACKS.get(preferred_column, ()):
            if candidate in columns:
                return candidate

        raise KeyError(f"表 {table} 中不存在字段 {preferred_column}")

    def has_column(self, table: str, column: str) -> bool:
        return column in self._table_columns(table)

    def build_period_filter(self, table: str, normalized_period: str | None) -> tuple[str, dict[str, Any]]:
        if not normalized_period:
            return "1=1", {}

        if self.has_column(table, "report_year"):
            parsed = self._split_period(normalized_period)
            if parsed:
                report_year, period_token = parsed
                return "report_year = :report_year AND report_period = :report_period_token", {
                    "report_year": report_year,
                    "report_period_token": period_token,
                }

        return "report_period = :report_period", {"report_period": normalized_period}

    def build_period_range_filter(
        self,
        table: str,
        start_year: int | None,
        end_year: int | None,
        period_token: str | None = None,
    ) -> tuple[str, dict[str, Any]]:
        if start_year is None or end_year is None:
            return "1=1", {}

        if self.has_column(table, "report_year"):
            clause = "report_year BETWEEN :report_year_start AND :report_year_end"
            params: dict[str, Any] = {"report_year_start": start_year, "report_year_end": end_year}
            if period_token:
                clause += " AND report_period = :report_period_token"
                params["report_period_token"] = period_token
            return (
                clause,
                params,
            )

        if self.database.backend == "mysql":
            year_expr = "CAST(SUBSTRING(report_period, 1, 4) AS UNSIGNED)"
        else:
            year_expr = "CAST(SUBSTR(report_period, 1, 4) AS INTEGER)"
        clause = f"{year_expr} BETWEEN :report_year_start AND :report_year_end"
        params = {"report_year_start": start_year, "report_year_end": end_year}
        if period_token:
            clause += " AND report_period LIKE :report_period_token_like"
            params["report_period_token_like"] = f"%{period_token}"
        return (
            clause,
            params,
        )

    def build_period_projection(self, table: str) -> str:
        if self.has_column(table, "report_year"):
            if self.database.backend == "mysql":
                return "CONCAT(report_year, report_period)"
            return "CAST(report_year AS TEXT) || report_period"
        return "report_period"

    def build_period_order(self, table: str) -> str:
        if self.has_column(table, "report_year"):
            if self.database.backend == "mysql":
                return "report_year, FIELD(report_period, 'Q1', 'HY', 'Q3', 'FY')"
            return (
                "report_year, CASE report_period "
                "WHEN 'Q1' THEN 1 WHEN 'HY' THEN 2 WHEN 'Q3' THEN 3 WHEN 'FY' THEN 4 ELSE 9 END"
            )
        return "report_period"

    def execute(self, plan: SQLPlan) -> ExecutionResult:
        if not plan.sql:
            return ExecutionResult(error="SQL 尚未生成。")

        if self.database.backend == "sqlite" and not self.database.path.exists():
            return ExecutionResult(error=f"结构化数据库不存在: {self.database.path}")

        try:
            with self._connect() as conn:
                rows = self._fetchall(conn, plan.sql, plan.params)
        except Exception as exc:
            return ExecutionResult(error=f"SQL 执行失败: {exc}")

        payload = [self._row_to_dict(row) for row in rows]
        columns = list(payload[0].keys()) if payload else list(plan.display_columns)
        summary = self._build_summary(payload, plan.metric_label)
        return ExecutionResult(
            rows=payload,
            columns=columns,
            summary=summary,
            chart_ready=bool(payload and (len(columns) >= 2 or plan.chart_type == "table")),
        )

    def _connect(self):
        if self.database.backend == "mysql":
            try:
                import pymysql
            except ImportError as exc:  # pragma: no cover
                raise RuntimeError("未安装 PyMySQL，请先执行 `python -m pip install -e .`。") from exc

            return pymysql.connect(
                host=self.database.host,
                port=self.database.port or 3306,
                user=self.database.user,
                password=self.database.password,
                database=self.database.name,
                charset=self.database.charset,
                cursorclass=pymysql.cursors.DictCursor,
            )

        conn = sqlite3.connect(self.database.path)
        conn.row_factory = sqlite3.Row
        return conn

    def _fetchall(self, conn, sql: str, params: dict[str, Any]):
        statement, bind_params = self._prepare_sql(sql, params)
        cursor = conn.cursor()
        cursor.execute(statement, bind_params)
        return cursor.fetchall()

    def _prepare_sql(self, sql: str, params: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        if self.database.backend == "mysql":
            statement = re.sub(r":([A-Za-z_][A-Za-z0-9_]*)", r"%(\1)s", sql)
            return statement, params
        return sql, params

    def _row_to_dict(self, row: Any) -> dict[str, Any]:
        if isinstance(row, dict):
            return row
        return dict(row)

    def _build_summary(self, rows: list[dict[str, object]], metric_label: str | None) -> dict[str, object]:
        if not rows:
            return {}

        summary: dict[str, object] = {"row_count": len(rows)}
        first = rows[0]
        if "stock_abbr" in first and len(rows) > 1:
            summary["top_company"] = first.get("stock_abbr")
        if "report_period" in first:
            summary["periods"] = [row.get("report_period") for row in rows]
        value_key = None
        for key in first:
            if key not in {"stock_abbr", "report_period"}:
                value_key = key
                break
        if value_key:
            numeric_values = [self._coerce_float(row.get(value_key)) for row in rows]
            numeric_values = [value for value in numeric_values if value is not None]
            if numeric_values:
                summary["metric"] = metric_label or value_key
                summary["min"] = min(numeric_values)
                summary["max"] = max(numeric_values)
                summary["latest"] = numeric_values[-1]
        return summary

    def _table_exists(self, table: str) -> bool:
        if self._capabilities is None:
            self._capabilities = self._load_capabilities()
        return table in self._capabilities

    def _table_columns(self, table: str) -> set[str]:
        if self._capabilities is None:
            self._capabilities = self._load_capabilities()
        return self._capabilities.get(table, TableCapabilities(table, set())).columns

    def _load_capabilities(self) -> dict[str, TableCapabilities]:
        tables: dict[str, TableCapabilities] = {}
        try:
            with self._connect() as conn:
                if self.database.backend == "mysql":
                    rows = self._fetchall(conn, "SHOW TABLES", {})
                    for row in rows:
                        table_name = next(iter(row.values()))
                        column_rows = self._fetchall(conn, f"SHOW COLUMNS FROM {table_name}", {})
                        columns = {column_row["Field"] for column_row in column_rows}
                        tables[table_name] = TableCapabilities(table=table_name, columns=columns)
                else:
                    rows = self._fetchall(
                        conn,
                        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'",
                        {},
                    )
                    for row in rows:
                        table_name = row["name"] if isinstance(row, dict) else row[0]
                        pragma_rows = self._fetchall(conn, f"PRAGMA table_info({table_name})", {})
                        columns = {pragma_row["name"] if isinstance(pragma_row, dict) else pragma_row[1] for pragma_row in pragma_rows}
                        tables[table_name] = TableCapabilities(table=table_name, columns=columns)
        except Exception:
            return {}
        return tables

    @staticmethod
    def _coerce_float(value: object) -> float | None:
        try:
            return float(value) if value is not None else None
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _split_period(normalized_period: str) -> tuple[int, str] | None:
        match = re.fullmatch(r"(20\d{2})(Q1|Q2|Q3|Q4|H1|HY|FY)", normalized_period)
        if not match:
            return None
        year = int(match.group(1))
        token = match.group(2)
        if token == "H1":
            token = "HY"
        return year, token
