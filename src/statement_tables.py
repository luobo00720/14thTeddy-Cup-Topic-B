from __future__ import annotations

from typing import Any

from src.core_performance import normalize_report_period
from src.decimalutil import to_decimal

# ---------- balance_sheet ----------
BALANCE_FIELDS: tuple[str, ...] = (
    "asset_cash_and_cash_equivalents",
    "asset_accounts_receivable",
    "asset_inventory",
    "asset_trading_financial_assets",
    "asset_construction_in_progress",
    "asset_total_assets",
    "asset_total_assets_yoy_growth",
    "liability_accounts_payable",
    "liability_advance_from_customers",
    "liability_total_liabilities",
    "liability_total_liabilities_yoy_growth",
    "liability_contract_liabilities",
    "liability_short_term_loans",
    "asset_liability_ratio",
    "equity_unappropriated_profit",
    "equity_total_equity",
)

BALANCE_PCT = frozenset(
    {
        "asset_total_assets_yoy_growth",
        "liability_total_liabilities_yoy_growth",
        "asset_liability_ratio",
    }
)


def row_balance_from_llm(
    raw: dict[str, Any],
    stock_code: str,
    stock_abbr: str,
    fallback_year: int,
    fallback_period: str,
) -> dict[str, Any]:
    rp = normalize_report_period(raw.get("report_period"), fallback_period)
    ry = _parse_year(raw.get("report_year"), fallback_year)
    out: dict[str, Any] = {
        "stock_code": stock_code[:20],
        "stock_abbr": (stock_abbr or "")[:50],
        "report_period": str(rp)[:20],
        "report_year": ry,
    }
    for f in BALANCE_FIELDS:
        places = "0.0001" if f in BALANCE_PCT else "0.01"
        out[f] = to_decimal(raw.get(f), places)
    return out


UPSERT_BALANCE_SQL = """
INSERT INTO balance_sheet (
  stock_code, stock_abbr,
  asset_cash_and_cash_equivalents, asset_accounts_receivable, asset_inventory,
  asset_trading_financial_assets, asset_construction_in_progress, asset_total_assets,
  asset_total_assets_yoy_growth,
  liability_accounts_payable, liability_advance_from_customers, liability_total_liabilities,
  liability_total_liabilities_yoy_growth, liability_contract_liabilities, liability_short_term_loans,
  asset_liability_ratio, equity_unappropriated_profit, equity_total_equity,
  report_period, report_year
) VALUES (
  %(stock_code)s, %(stock_abbr)s,
  %(asset_cash_and_cash_equivalents)s, %(asset_accounts_receivable)s, %(asset_inventory)s,
  %(asset_trading_financial_assets)s, %(asset_construction_in_progress)s, %(asset_total_assets)s,
  %(asset_total_assets_yoy_growth)s,
  %(liability_accounts_payable)s, %(liability_advance_from_customers)s, %(liability_total_liabilities)s,
  %(liability_total_liabilities_yoy_growth)s, %(liability_contract_liabilities)s, %(liability_short_term_loans)s,
  %(asset_liability_ratio)s, %(equity_unappropriated_profit)s, %(equity_total_equity)s,
  %(report_period)s, %(report_year)s
) AS new
ON DUPLICATE KEY UPDATE
  stock_abbr = new.stock_abbr,
  asset_cash_and_cash_equivalents = new.asset_cash_and_cash_equivalents,
  asset_accounts_receivable = new.asset_accounts_receivable,
  asset_inventory = new.asset_inventory,
  asset_trading_financial_assets = new.asset_trading_financial_assets,
  asset_construction_in_progress = new.asset_construction_in_progress,
  asset_total_assets = new.asset_total_assets,
  asset_total_assets_yoy_growth = new.asset_total_assets_yoy_growth,
  liability_accounts_payable = new.liability_accounts_payable,
  liability_advance_from_customers = new.liability_advance_from_customers,
  liability_total_liabilities = new.liability_total_liabilities,
  liability_total_liabilities_yoy_growth = new.liability_total_liabilities_yoy_growth,
  liability_contract_liabilities = new.liability_contract_liabilities,
  liability_short_term_loans = new.liability_short_term_loans,
  asset_liability_ratio = new.asset_liability_ratio,
  equity_unappropriated_profit = new.equity_unappropriated_profit,
  equity_total_equity = new.equity_total_equity,
  report_period = new.report_period,
  report_year = new.report_year
"""


# ---------- income_sheet ----------
INCOME_FIELDS: tuple[str, ...] = (
    "net_profit",
    "net_profit_yoy_growth",
    "other_income",
    "total_operating_revenue",
    "operating_revenue_yoy_growth",
    "operating_expense_cost_of_sales",
    "operating_expense_selling_expenses",
    "operating_expense_administrative_expenses",
    "operating_expense_financial_expenses",
    "operating_expense_rnd_expenses",
    "operating_expense_taxes_and_surcharges",
    "total_operating_expenses",
    "operating_profit",
    "total_profit",
    "asset_impairment_loss",
    "credit_impairment_loss",
)

INCOME_PCT = frozenset({"net_profit_yoy_growth", "operating_revenue_yoy_growth"})


def row_income_from_llm(
    raw: dict[str, Any],
    stock_code: str,
    stock_abbr: str,
    fallback_year: int,
    fallback_period: str,
) -> dict[str, Any]:
    rp = normalize_report_period(raw.get("report_period"), fallback_period)
    ry = _parse_year(raw.get("report_year"), fallback_year)
    out: dict[str, Any] = {
        "stock_code": stock_code[:20],
        "stock_abbr": (stock_abbr or "")[:50],
        "report_period": str(rp)[:20],
        "report_year": ry,
    }
    for f in INCOME_FIELDS:
        places = "0.0001" if f in INCOME_PCT else "0.01"
        out[f] = to_decimal(raw.get(f), places)
    return out


UPSERT_INCOME_SQL = """
INSERT INTO income_sheet (
  stock_code, stock_abbr,
  net_profit, net_profit_yoy_growth, other_income, total_operating_revenue, operating_revenue_yoy_growth,
  operating_expense_cost_of_sales, operating_expense_selling_expenses, operating_expense_administrative_expenses,
  operating_expense_financial_expenses, operating_expense_rnd_expenses, operating_expense_taxes_and_surcharges,
  total_operating_expenses, operating_profit, total_profit, asset_impairment_loss, credit_impairment_loss,
  report_period, report_year
) VALUES (
  %(stock_code)s, %(stock_abbr)s,
  %(net_profit)s, %(net_profit_yoy_growth)s, %(other_income)s, %(total_operating_revenue)s, %(operating_revenue_yoy_growth)s,
  %(operating_expense_cost_of_sales)s, %(operating_expense_selling_expenses)s, %(operating_expense_administrative_expenses)s,
  %(operating_expense_financial_expenses)s, %(operating_expense_rnd_expenses)s, %(operating_expense_taxes_and_surcharges)s,
  %(total_operating_expenses)s, %(operating_profit)s, %(total_profit)s, %(asset_impairment_loss)s, %(credit_impairment_loss)s,
  %(report_period)s, %(report_year)s
) AS new
ON DUPLICATE KEY UPDATE
  stock_abbr = new.stock_abbr,
  net_profit = new.net_profit,
  net_profit_yoy_growth = new.net_profit_yoy_growth,
  other_income = new.other_income,
  total_operating_revenue = new.total_operating_revenue,
  operating_revenue_yoy_growth = new.operating_revenue_yoy_growth,
  operating_expense_cost_of_sales = new.operating_expense_cost_of_sales,
  operating_expense_selling_expenses = new.operating_expense_selling_expenses,
  operating_expense_administrative_expenses = new.operating_expense_administrative_expenses,
  operating_expense_financial_expenses = new.operating_expense_financial_expenses,
  operating_expense_rnd_expenses = new.operating_expense_rnd_expenses,
  operating_expense_taxes_and_surcharges = new.operating_expense_taxes_and_surcharges,
  total_operating_expenses = new.total_operating_expenses,
  operating_profit = new.operating_profit,
  total_profit = new.total_profit,
  asset_impairment_loss = new.asset_impairment_loss,
  credit_impairment_loss = new.credit_impairment_loss,
  report_period = new.report_period,
  report_year = new.report_year
"""


# ---------- cash_flow_sheet ----------
CASH_FIELDS: tuple[str, ...] = (
    "net_cash_flow",
    "net_cash_flow_yoy_growth",
    "operating_cf_net_amount",
    "operating_cf_ratio_of_net_cf",
    "operating_cf_cash_from_sales",
    "investing_cf_net_amount",
    "investing_cf_ratio_of_net_cf",
    "investing_cf_cash_for_investments",
    "investing_cf_cash_from_investment_recovery",
    "financing_cf_cash_from_borrowing",
    "financing_cf_cash_for_debt_repayment",
    "financing_cf_net_amount",
    "financing_cf_ratio_of_net_cf",
)

CASH_PCT = frozenset(
    {
        "net_cash_flow_yoy_growth",
        "operating_cf_ratio_of_net_cf",
        "investing_cf_ratio_of_net_cf",
        "financing_cf_ratio_of_net_cf",
    }
)


def row_cash_from_llm(
    raw: dict[str, Any],
    stock_code: str,
    stock_abbr: str,
    fallback_year: int,
    fallback_period: str,
) -> dict[str, Any]:
    rp = normalize_report_period(raw.get("report_period"), fallback_period)
    ry = _parse_year(raw.get("report_year"), fallback_year)
    out: dict[str, Any] = {
        "stock_code": stock_code[:20],
        "stock_abbr": (stock_abbr or "")[:50],
        "report_period": str(rp)[:20],
        "report_year": ry,
    }
    for f in CASH_FIELDS:
        places = "0.0001" if f in CASH_PCT else "0.01"
        out[f] = to_decimal(raw.get(f), places)
    return out


UPSERT_CASH_SQL = """
INSERT INTO cash_flow_sheet (
  stock_code, stock_abbr,
  net_cash_flow, net_cash_flow_yoy_growth,
  operating_cf_net_amount, operating_cf_ratio_of_net_cf, operating_cf_cash_from_sales,
  investing_cf_net_amount, investing_cf_ratio_of_net_cf, investing_cf_cash_for_investments,
  investing_cf_cash_from_investment_recovery,
  financing_cf_cash_from_borrowing, financing_cf_cash_for_debt_repayment,
  financing_cf_net_amount, financing_cf_ratio_of_net_cf,
  report_period, report_year
) VALUES (
  %(stock_code)s, %(stock_abbr)s,
  %(net_cash_flow)s, %(net_cash_flow_yoy_growth)s,
  %(operating_cf_net_amount)s, %(operating_cf_ratio_of_net_cf)s, %(operating_cf_cash_from_sales)s,
  %(investing_cf_net_amount)s, %(investing_cf_ratio_of_net_cf)s, %(investing_cf_cash_for_investments)s,
  %(investing_cf_cash_from_investment_recovery)s,
  %(financing_cf_cash_from_borrowing)s, %(financing_cf_cash_for_debt_repayment)s,
  %(financing_cf_net_amount)s, %(financing_cf_ratio_of_net_cf)s,
  %(report_period)s, %(report_year)s
) AS new
ON DUPLICATE KEY UPDATE
  stock_abbr = new.stock_abbr,
  net_cash_flow = new.net_cash_flow,
  net_cash_flow_yoy_growth = new.net_cash_flow_yoy_growth,
  operating_cf_net_amount = new.operating_cf_net_amount,
  operating_cf_ratio_of_net_cf = new.operating_cf_ratio_of_net_cf,
  operating_cf_cash_from_sales = new.operating_cf_cash_from_sales,
  investing_cf_net_amount = new.investing_cf_net_amount,
  investing_cf_ratio_of_net_cf = new.investing_cf_ratio_of_net_cf,
  investing_cf_cash_for_investments = new.investing_cf_cash_for_investments,
  investing_cf_cash_from_investment_recovery = new.investing_cf_cash_from_investment_recovery,
  financing_cf_cash_from_borrowing = new.financing_cf_cash_from_borrowing,
  financing_cf_cash_for_debt_repayment = new.financing_cf_cash_for_debt_repayment,
  financing_cf_net_amount = new.financing_cf_net_amount,
  financing_cf_ratio_of_net_cf = new.financing_cf_ratio_of_net_cf,
  report_period = new.report_period,
  report_year = new.report_year
"""


def _parse_year(ry: Any, fallback: int) -> int:
    if isinstance(ry, float):
        return int(ry)
    if isinstance(ry, str) and ry.strip().isdigit():
        return int(ry.strip())
    if isinstance(ry, int):
        return ry
    return fallback
