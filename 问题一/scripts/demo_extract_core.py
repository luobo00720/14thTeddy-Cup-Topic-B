#!/usr/bin/env python3
"""端到端示例：选取一份深交所 PDF → 抽取关键字页 → 硅基流动抽取核心业绩 JSON。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.config import DATA_DIR
from src.data_paths import resolve_attachment1_xlsx
from src.core_performance import parse_json_object
from src.llm_client import chat_once
from src.metadata import load_attachment1_maps, parse_szse_filename, resolve_supplement_csv_path
from src.pdf_extract import extract_pages_containing_keyword
from src.prompts import CORE_PERFORMANCE_SYSTEM, core_performance_user_payload


def main() -> None:
    att1 = resolve_attachment1_xlsx(DATA_DIR)
    supplement = resolve_supplement_csv_path(DATA_DIR)
    _, abbr_to_code = load_attachment1_maps(att1, supplement)

    pdf_name = "华润三九：2022年年度报告摘要.pdf"
    pdf_path = DATA_DIR / "附件2：财务报告" / "reports-深交所" / pdf_name

    meta = parse_szse_filename(pdf_name, abbr_to_code)
    if not meta:
        raise SystemExit("文件名解析失败")
    print("元数据:", meta)

    hits, blob = extract_pages_containing_keyword(pdf_path)
    print("命中页(0-based):", hits, "文本长度:", len(blob))
    if not blob.strip():
        raise SystemExit("未抽取到文本，请检查关键字或 PDF 结构")

    user = core_performance_user_payload(blob[:12000], meta.report_period, meta.report_year)
    raw = chat_once(CORE_PERFORMANCE_SYSTEM, user, temperature=0)
    data = parse_json_object(raw)
    print(json.dumps(data, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

