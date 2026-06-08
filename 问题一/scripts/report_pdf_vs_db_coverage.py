#!/usr/bin/env python3
"""
对比「附件2 PDF 可解析出的公司」与「MySQL 四表已入库公司」，列出缺口。

依赖：
- 根目录 `.env` 中 MySQL 配置
- `src.config.DATA_DIR`（建议设置 `TAIDI_DATA_DIR` 指向 `TaidiCup/正式数据`）

用法（在 TaidiCup 根目录）:
  PYTHONPATH=. python 问题一/scripts/report_pdf_vs_db_coverage.py
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pymysql  # noqa: E402

from src.config import DATA_DIR  # noqa: E402
from src.data_paths import resolve_attachment1_xlsx  # noqa: E402
from src.metadata import (  # noqa: E402
    load_attachment1_maps,
    parse_sse_filename,
    parse_szse_filename,
    resolve_supplement_csv_path,
)

_SSE_NAME_RE = re.compile(r"^(?P<code>\d{6})_(?P<ymd>\d{8})_.*\.pdf$", re.IGNORECASE)


def _db_stock_codes() -> set[str]:
    conn = pymysql.connect(
        host=os.environ["MYSQL_HOST"],
        port=int(os.environ.get("MYSQL_PORT", 3306)),
        user=os.environ["MYSQL_USER"],
        password=os.environ["MYSQL_PASSWORD"],
        database=os.environ["MYSQL_DATABASE"],
        charset="utf8mb4",
        cursorclass=pymysql.cursors.DictCursor,
    )
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT DISTINCT stock_code FROM (
                  SELECT stock_code FROM income_sheet
                  UNION SELECT stock_code FROM balance_sheet
                  UNION SELECT stock_code FROM cash_flow_sheet
                  UNION SELECT stock_code FROM core_performance_indicators_sheet
                ) t
                """
            )
            return {r["stock_code"] for r in cur.fetchall()}
    finally:
        conn.close()


def main() -> None:
    att1 = resolve_attachment1_xlsx(DATA_DIR)
    reports = DATA_DIR / "附件2：财务报告"
    sse_dir = reports / "reports-上交所"
    szse_dir = reports / "reports-深交所"

    if not att1.is_file():
        raise SystemExit(f"找不到附件1: {att1}（请检查 TAIDI_DATA_DIR）")
    if not sse_dir.is_dir() or not szse_dir.is_dir():
        raise SystemExit(f"找不到附件2目录: {reports}（请检查 TAIDI_DATA_DIR）")

    supplement = resolve_supplement_csv_path(DATA_DIR)
    code_to_abbr, abbr_to_code = load_attachment1_maps(att1, supplement)
    if supplement:
        print(f"已加载补充映射: {supplement}")
    else:
        print("未使用补充映射（可放置 附件1补充映射.csv 或设置 TAIDI_EXTRA_ABBR_TO_CODE_CSV）")

    sse_codes: set[str] = set()
    sse_bad: list[str] = []
    for p in sorted(sse_dir.glob("*.pdf")):
        if p.name.startswith("~$"):
            continue
        if not _SSE_NAME_RE.match(p.name):
            sse_bad.append(p.name)
            continue
        meta = parse_sse_filename(p.name, code_to_abbr)
        if meta and meta.stock_code:
            sse_codes.add(meta.stock_code)

    szse_mapped: set[str] = set()
    szse_unmapped: dict[str, str] = {}
    for p in sorted(szse_dir.glob("*.pdf")):
        if p.name.startswith("~$"):
            continue
        meta = parse_szse_filename(p.name, abbr_to_code)
        if not meta:
            continue
        if meta.stock_code:
            szse_mapped.add(meta.stock_code)
        else:
            ab = meta.stock_abbr
            if ab not in szse_unmapped:
                szse_unmapped[ab] = p.name

    db_codes = _db_stock_codes()
    att_codes = set(code_to_abbr.keys())

    print("DATA_DIR:", DATA_DIR)
    print("映射表（附件1 ∪ 补充 CSV）公司数:", len(att_codes))
    print("上交所 PDF 可解析 distinct 代码数:", len(sse_codes), "异常文件名数:", len(sse_bad))
    print("深交所 PDF 可映射 distinct 代码数:", len(szse_mapped))
    print("深交所 文件名简称无法映射到代码（缺附件1/补充映射）:", len(szse_unmapped))
    print("MySQL 四表并集 distinct stock_code:", len(db_codes))

    missing_sse = sorted(sse_codes - db_codes)
    missing_szse_mapped = sorted(szse_mapped - db_codes)
    att_not_db = sorted(att_codes - db_codes)

    print("\n--- 映射表有代码但库中无任何表记录（待入库或入库失败） ---")
    print(len(att_not_db), att_not_db[:50], ("..." if len(att_not_db) > 50 else ""))

    print("\n--- 上交所：PDF 能解析出代码但库中无该公司 ---")
    print(len(missing_sse), missing_sse[:80])

    print("\n--- 深交所：已能映射代码但库中无该公司 ---")
    print(len(missing_szse_mapped), missing_szse_mapped[:80])

    print("\n--- 深交所：无法从映射表得到股票代码（需补附件1或 附件1补充映射.csv）---")
    for ab in sorted(szse_unmapped):
        print(f"  {ab}  <- {szse_unmapped[ab]}")


if __name__ == "__main__":
    main()
