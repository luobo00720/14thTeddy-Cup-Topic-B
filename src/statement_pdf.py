from __future__ import annotations

from typing import Any

import pdfplumber


def extract_window_text(pdf: Any, start_idx: int | None, num_pages: int = 4) -> str:
    if start_idx is None:
        return ""
    n = len(pdf.pages)
    end = min(n, start_idx + num_pages)
    parts: list[str] = []
    for i in range(start_idx, end):
        t = pdf.pages[i].extract_text() or ""
        parts.append(f"<!-- page_index={i} -->\n{t}")
    return "\n\n".join(parts)


def find_balance_sheet_start(pdf: Any) -> int | None:
    """优先合并资产负债表，其次含流动资产/货币资金的资产负债表正文页。"""
    for i, page in enumerate(pdf.pages):
        t = page.extract_text() or ""
        if "合并资产负债表" in t:
            return i
    for i, page in enumerate(pdf.pages):
        t = page.extract_text() or ""
        if "资产负债表" in t and ("流动资产" in t or "货币资金" in t):
            return i
    return None


def find_income_statement_start(pdf: Any) -> int | None:
    for i, page in enumerate(pdf.pages):
        t = page.extract_text() or ""
        if "合并利润表" in t:
            return i
    for i, page in enumerate(pdf.pages):
        t = page.extract_text() or ""
        if "利润表" not in t:
            continue
        if ("营业总收入" in t or "营业收入" in t) and (
            "营业成本" in t or "减：营业成本" in t or "减:营业成本" in t
        ):
            return i
    return None


def find_cash_flow_start(pdf: Any) -> int | None:
    for i, page in enumerate(pdf.pages):
        t = page.extract_text() or ""
        if "合并现金流量表" in t:
            return i
    for i, page in enumerate(pdf.pages):
        t = page.extract_text() or ""
        if "现金流量表" in t and "经营活动产生的现金流量" in t:
            return i
    return None
