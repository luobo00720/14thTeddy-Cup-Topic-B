from __future__ import annotations

import re
from dataclasses import dataclass


_QUARTER_MAP = {
    "1": "Q1",
    "2": "Q2",
    "3": "Q3",
    "4": "Q4",
    "一": "Q1",
    "二": "Q2",
    "三": "Q3",
    "四": "Q4",
}


@dataclass(slots=True)
class PeriodParseResult:
    report_period: str | None = None
    raw_period_text: str | None = None
    period_range_start: int | None = None
    period_range_end: int | None = None
    raw_period_range_text: str | None = None


def parse_period_expression(text: str) -> PeriodParseResult:
    range_match = re.search(r"(20\d{2})\s*[-至到]\s*(20\d{2})年", text)
    if range_match:
        start_year = int(range_match.group(1))
        end_year = int(range_match.group(2))
        if start_year > end_year:
            start_year, end_year = end_year, start_year
        return PeriodParseResult(
            period_range_start=start_year,
            period_range_end=end_year,
            raw_period_range_text=range_match.group(0),
        )

    compact_range_match = re.search(r"(20\d{2})\s*[-/]\s*(20\d{2})", text)
    if compact_range_match:
        start_year = int(compact_range_match.group(1))
        end_year = int(compact_range_match.group(2))
        if abs(end_year - start_year) <= 5:
            if start_year > end_year:
                start_year, end_year = end_year, start_year
            return PeriodParseResult(
                period_range_start=start_year,
                period_range_end=end_year,
                raw_period_range_text=compact_range_match.group(0),
            )

    year_match = re.search(r"(20\d{2})年", text)
    if not year_match:
        return PeriodParseResult()

    year = year_match.group(1)
    raw = year_match.group(0)

    quarter_match = re.search(r"第?([一二三四1234])季度|Q([1-4])", text)
    if quarter_match:
        quarter = quarter_match.group(1) or quarter_match.group(2)
        normalized = f"{year}{_QUARTER_MAP[quarter]}"
        return PeriodParseResult(report_period=normalized, raw_period_text=raw + quarter_match.group(0))

    if any(token in text for token in ("年报", "全年", "FY")):
        return PeriodParseResult(report_period=f"{year}FY", raw_period_text=raw)

    if any(token in text for token in ("中报", "半年报", "上半年", "H1")):
        return PeriodParseResult(report_period=f"{year}H1", raw_period_text=raw)

    return PeriodParseResult(report_period=f"{year}FY", raw_period_text=raw)


def normalize_period_expression(text: str) -> tuple[str | None, str | None]:
    parsed = parse_period_expression(text)
    return parsed.report_period, parsed.raw_period_text
