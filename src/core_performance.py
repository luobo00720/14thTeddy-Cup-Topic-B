from __future__ import annotations

import json
import re
from decimal import Decimal
from typing import Any

from src.decimalutil import to_decimal as _to_decimal

# 与表 core_performance_indicators_sheet 中业务字段一致（不含 serial_number）
DB_FLOAT_FIELDS = (
    "eps",
    "total_operating_revenue",
    "operating_revenue_yoy_growth",
    "operating_revenue_qoq_growth",
    "net_profit_10k_yuan",
    "net_profit_yoy_growth",
    "net_profit_qoq_growth",
    "net_asset_per_share",
    "roe",
    "operating_cf_per_share",
    "net_profit_excl_non_recurring",
    "net_profit_excl_non_recurring_yoy",
    "gross_profit_margin",
    "net_profit_margin",
    "roe_weighted_excl_non_recurring",
)


def parse_json_object(text: str) -> dict[str, Any]:
    text = text.strip()
    m = re.search(r"\{[\s\S]*\}", text)
    if not m:
        raise ValueError("未找到 JSON 对象")
    return json.loads(m.group(0))


def normalize_report_period(v: Any, fallback: str) -> str:
    if v is None:
        return fallback
    s = str(v).strip().upper()
    if s in ("FY", "Q1", "HY", "Q3"):
        return s
    for a, b in (
        ("年报", "FY"),
        ("FULL", "FY"),
        ("一季度", "Q1"),
        ("第一季度", "Q1"),
        ("半年度", "HY"),
        ("半年报", "HY"),
        ("三季度", "Q3"),
        ("第三季度", "Q3"),
    ):
        if a in str(v):
            return b
    return fallback


def row_from_llm(
    raw: dict[str, Any],
    stock_code: str,
    stock_abbr: str,
    fallback_year: int,
    fallback_period: str,
) -> dict[str, Any]:
    """合并 LLM 输出与文件元数据；金额字段转为 Decimal 或 None。"""
    rp = normalize_report_period(raw.get("report_period"), fallback_period)
    ry = raw.get("report_year")
    if isinstance(ry, float):
        ry = int(ry)
    elif isinstance(ry, str) and ry.isdigit():
        ry = int(ry)
    elif isinstance(ry, int):
        pass
    else:
        ry = fallback_year
    out: dict[str, Any] = {
        "stock_code": stock_code[:20],
        "stock_abbr": (stock_abbr or "")[:50],
        "report_period": str(rp)[:20],
        "report_year": int(ry),
    }
    for f in DB_FLOAT_FIELDS:
        raw_v = raw.get(f)
        places = "0.01" if f in ("total_operating_revenue", "net_profit_10k_yuan", "net_profit_excl_non_recurring") else "0.0001"
        out[f] = _to_decimal(raw_v, places)
    return out


def validate_core_performance(row: dict[str, Any]) -> list[str]:
    """返回告警信息列表（非致命）。"""
    warnings: list[str] = []
    rev = row.get("total_operating_revenue")
    npv = row.get("net_profit_10k_yuan")
    if rev is not None and rev < 0:
        warnings.append("营业总收入为负，请人工核对。")
    if rev is not None and abs(rev) > Decimal("100000000"):
        warnings.append("营业总收入绝对值异常大(>1e8万元)，请核对单位是否为万元。")
    if npv is not None and rev is not None and rev != 0:
        implied_nm = (npv / rev) * Decimal(100)
        npm = row.get("net_profit_margin")
        if npm is not None:
            diff = abs(implied_nm - npm)
            if diff > Decimal("2"):
                warnings.append(f"销售净利率({npm})与 净利润/收入 推算({implied_nm:.2f}%) 差异>2%。")
    rp = row.get("report_period")
    if rp and str(rp) not in ("FY", "Q1", "HY", "Q3"):
        warnings.append(f"report_period 非标准值: {rp}")
    return warnings


UPSERT_SQL = """
INSERT INTO core_performance_indicators_sheet (
  stock_code, stock_abbr,
  eps, total_operating_revenue,
  operating_revenue_yoy_growth, operating_revenue_qoq_growth,
  net_profit_10k_yuan, net_profit_yoy_growth, net_profit_qoq_growth,
  net_asset_per_share, roe, operating_cf_per_share,
  net_profit_excl_non_recurring, net_profit_excl_non_recurring_yoy,
  gross_profit_margin, net_profit_margin, roe_weighted_excl_non_recurring,
  report_period, report_year
) VALUES (
  %(stock_code)s, %(stock_abbr)s,
  %(eps)s, %(total_operating_revenue)s,
  %(operating_revenue_yoy_growth)s, %(operating_revenue_qoq_growth)s,
  %(net_profit_10k_yuan)s, %(net_profit_yoy_growth)s, %(net_profit_qoq_growth)s,
  %(net_asset_per_share)s, %(roe)s, %(operating_cf_per_share)s,
  %(net_profit_excl_non_recurring)s, %(net_profit_excl_non_recurring_yoy)s,
  %(gross_profit_margin)s, %(net_profit_margin)s, %(roe_weighted_excl_non_recurring)s,
  %(report_period)s, %(report_year)s
) AS new
ON DUPLICATE KEY UPDATE
  stock_abbr = new.stock_abbr,
  eps = COALESCE(new.eps, core_performance_indicators_sheet.eps),
  total_operating_revenue = COALESCE(new.total_operating_revenue, core_performance_indicators_sheet.total_operating_revenue),
  operating_revenue_yoy_growth = COALESCE(new.operating_revenue_yoy_growth, core_performance_indicators_sheet.operating_revenue_yoy_growth),
  operating_revenue_qoq_growth = COALESCE(new.operating_revenue_qoq_growth, core_performance_indicators_sheet.operating_revenue_qoq_growth),
  net_profit_10k_yuan = COALESCE(new.net_profit_10k_yuan, core_performance_indicators_sheet.net_profit_10k_yuan),
  net_profit_yoy_growth = COALESCE(new.net_profit_yoy_growth, core_performance_indicators_sheet.net_profit_yoy_growth),
  net_profit_qoq_growth = COALESCE(new.net_profit_qoq_growth, core_performance_indicators_sheet.net_profit_qoq_growth),
  net_asset_per_share = COALESCE(new.net_asset_per_share, core_performance_indicators_sheet.net_asset_per_share),
  roe = COALESCE(new.roe, core_performance_indicators_sheet.roe),
  operating_cf_per_share = COALESCE(new.operating_cf_per_share, core_performance_indicators_sheet.operating_cf_per_share),
  net_profit_excl_non_recurring = COALESCE(new.net_profit_excl_non_recurring, core_performance_indicators_sheet.net_profit_excl_non_recurring),
  net_profit_excl_non_recurring_yoy = COALESCE(new.net_profit_excl_non_recurring_yoy, core_performance_indicators_sheet.net_profit_excl_non_recurring_yoy),
  gross_profit_margin = COALESCE(new.gross_profit_margin, core_performance_indicators_sheet.gross_profit_margin),
  net_profit_margin = COALESCE(new.net_profit_margin, core_performance_indicators_sheet.net_profit_margin),
  roe_weighted_excl_non_recurring = COALESCE(new.roe_weighted_excl_non_recurring, core_performance_indicators_sheet.roe_weighted_excl_non_recurring),
  report_period = new.report_period,
  report_year = new.report_year
"""
