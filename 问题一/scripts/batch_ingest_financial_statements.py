#!/usr/bin/env python3
"""
批量入库：资产负债表 balance_sheet、利润表 income_sheet、现金流量表 cash_flow_sheet。

从 PDF 中定位「合并」报表优先，截取连续若干页喂给模型；利润表若无正文则回退到「主要会计数据/财务数据」页。

用法:
  PYTHONPATH=. python 问题一/scripts/batch_ingest_financial_statements.py --limit 2
  PYTHONPATH=. python 问题一/scripts/batch_ingest_financial_statements.py --dry-run --limit 1
"""
from __future__ import annotations

import argparse
import logging
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pymysql  # noqa: E402

from src import config as cfg  # noqa: E402
from src.config import DATA_DIR  # noqa: E402
from src.data_paths import resolve_attachment1_xlsx  # noqa: E402
from src.core_performance import parse_json_object  # noqa: E402
from src.llm_client import chat_once  # noqa: E402
from src.metadata import (  # noqa: E402
    load_attachment1_maps,
    meta_for_ingest_pdf,
    parse_sse_filename,
    parse_szse_filename,
    resolve_supplement_csv_path,
)
from src.pdf_extract import extract_pages_containing_keyword  # noqa: E402
from src.prompts_statements import (  # noqa: E402
    BALANCE_SHEET_SYSTEM,
    CASH_FLOW_SHEET_SYSTEM,
    INCOME_SHEET_SYSTEM,
    statement_user_payload,
)
from src.statement_pdf import (  # noqa: E402
    extract_window_text,
    find_balance_sheet_start,
    find_cash_flow_start,
    find_income_statement_start,
)
from src.statement_tables import (  # noqa: E402
    UPSERT_BALANCE_SQL,
    UPSERT_CASH_SQL,
    UPSERT_INCOME_SQL,
    row_balance_from_llm,
    row_cash_from_llm,
    row_income_from_llm,
)

MIN_CHARS = 40


def _parse_only_stock_codes(raw: str) -> set[str] | None:
    raw = raw.strip()
    if not raw:
        return None
    out: set[str] = set()
    for part in raw.split(","):
        digits = "".join(ch for ch in part if ch.isdigit())
        if len(digits) >= 6:
            out.add(digits.zfill(6)[:6])
    return out or None


def _setup_log(verbose: bool) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(level=level, format="%(asctime)s [%(levelname)s] %(message)s", datefmt="%H:%M:%S")


def _iter_pdfs(sse_dir: Path, szse_dir: Path, sse_only: bool, szse_only: bool) -> list[tuple[Path, str]]:
    out: list[tuple[Path, str]] = []
    if not szse_only:
        for p in sorted(sse_dir.glob("*.pdf")):
            if p.name.startswith("~$"):
                continue
            if p.suffix.lower() != ".pdf":
                continue
            out.append((p, "SSE"))
    if not sse_only:
        for p in sorted(szse_dir.glob("*.pdf")):
            if p.name.startswith("~$"):
                continue
            if p.suffix.lower() != ".pdf":
                continue
            out.append((p, "SZSE"))
    return out


def _ingest_one_table(
    system: str,
    user: str,
    row_fn,
    upsert_sql: str,
    conn: pymysql.connections.Connection | None,
    dry_run: bool,
    max_attempts: int = 3,
) -> tuple[bool, str | None]:
    """单表一次 LLM 抽取；网络超时等可重试（与 batch_ingest_core_performance 行为对齐）。"""
    last_err: str | None = None
    for attempt in range(max_attempts):
        try:
            raw_text = chat_once(system, user, temperature=0)
            try:
                raw = parse_json_object(raw_text)
            except Exception as e:  # noqa: BLE001
                last_err = f"JSON: {e}"
                if attempt < max_attempts - 1:
                    logging.warning("JSON 解析失败，将重试 (%s/%s): %s", attempt + 1, max_attempts, last_err)
                    time.sleep(1.0 + attempt * 0.5)
                continue
            row = row_fn(raw)
            if dry_run or conn is None:
                return True, None
            with conn.cursor() as cur:
                cur.execute(upsert_sql, row)
            return True, None
        except Exception as e:  # noqa: BLE001 — 含 APITimeoutError / ConnectTimeout
            last_err = str(e)
            if attempt < max_attempts - 1:
                logging.warning(
                    "LLM/入库异常，将重试 (%s/%s): %s",
                    attempt + 1,
                    max_attempts,
                    last_err,
                )
                time.sleep(1.0 + attempt * 0.5)
            continue
    return False, last_err


def process_pdf(
    pdf_path: Path,
    exchange: str,
    code_to_abbr: dict[str, str],
    abbr_to_code: dict[str, str],
    max_chars: int,
    conn: pymysql.connections.Connection | None,
    dry_run: bool,
    delay: float,
) -> dict[str, Any]:
    name = pdf_path.name
    if exchange == "SSE":
        meta = parse_sse_filename(name, code_to_abbr)
    else:
        meta = parse_szse_filename(name, abbr_to_code)
    if not meta or not meta.stock_code:
        return {"ok": False, "error": "无法解析文件名或缺少股票代码"}

    abbr = meta.stock_abbr or code_to_abbr.get(meta.stock_code, "")

    def mk_row(fn, raw: dict) -> dict:
        return fn(
            raw,
            meta.stock_code,
            abbr,
            meta.report_year,
            meta.report_period,
        )

    stats: dict[str, Any] = {"file": name, "balance": "skip", "income": "skip", "cash": "skip"}

    import pdfplumber

    with pdfplumber.open(pdf_path) as pdf:
        bs = find_balance_sheet_start(pdf)
        balance_text = extract_window_text(pdf, bs, 4)
        ins = find_income_statement_start(pdf)
        if ins is not None:
            income_text = extract_window_text(pdf, ins, 4)
        else:
            _, blob = extract_pages_containing_keyword(pdf_path)
            income_text = blob[:max_chars] if blob else ""
        cfs = find_cash_flow_start(pdf)
        cash_text = extract_window_text(pdf, cfs, 4)

    # 资产负债表
    if len(balance_text.strip()) >= MIN_CHARS:
        user = statement_user_payload(
            balance_text[:max_chars],
            meta.report_period,
            meta.report_year,
            "合并资产负债表",
        )
        ok, err = _ingest_one_table(
            BALANCE_SHEET_SYSTEM,
            user,
            lambda r: mk_row(row_balance_from_llm, r),
            UPSERT_BALANCE_SQL,
            conn,
            dry_run,
        )
        stats["balance"] = "ok" if ok else f"fail:{err}"
        if delay > 0:
            time.sleep(delay)
    else:
        stats["balance"] = "skip:无合并/正文资产负债表页"

    # 利润表
    if len(income_text.strip()) >= MIN_CHARS:
        user = statement_user_payload(
            income_text[:max_chars],
            meta.report_period,
            meta.report_year,
            "合并利润表或主要财务数据",
        )
        ok, err = _ingest_one_table(
            INCOME_SHEET_SYSTEM,
            user,
            lambda r: mk_row(row_income_from_llm, r),
            UPSERT_INCOME_SQL,
            conn,
            dry_run,
        )
        stats["income"] = "ok" if ok else f"fail:{err}"
        if delay > 0:
            time.sleep(delay)
    else:
        stats["income"] = "skip:无利润表/主要财务摘录"

    # 现金流量表
    if len(cash_text.strip()) >= MIN_CHARS:
        user = statement_user_payload(
            cash_text[:max_chars],
            meta.report_period,
            meta.report_year,
            "合并现金流量表",
        )
        ok, err = _ingest_one_table(
            CASH_FLOW_SHEET_SYSTEM,
            user,
            lambda r: mk_row(row_cash_from_llm, r),
            UPSERT_CASH_SQL,
            conn,
            dry_run,
        )
        stats["cash"] = "ok" if ok else f"fail:{err}"
    else:
        stats["cash"] = "skip:无现金流量表页"

    stats["ok"] = any(
        str(stats.get(k, "")).startswith("ok") for k in ("balance", "income", "cash")
    )
    return stats


def main() -> None:
    ap = argparse.ArgumentParser(description="批量入库三大财务报表")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--sse-only", action="store_true")
    ap.add_argument("--szse-only", action="store_true")
    ap.add_argument("--dry-run", action="store_true", help="调模型但不写库")
    ap.add_argument("--skip-llm", action="store_true", help="仅列举 PDF")
    ap.add_argument("--delay", type=float, default=0.35)
    ap.add_argument("--max-chars", type=int, default=16000)
    ap.add_argument(
        "--only-stock-codes",
        default="",
        help="仅处理指定股票代码的 PDF，逗号分隔 6 位代码，例如 300147,002424",
    )
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()
    _setup_log(args.verbose)

    att1 = resolve_attachment1_xlsx(DATA_DIR)
    reports = DATA_DIR / "附件2：财务报告"
    supplement = resolve_supplement_csv_path(DATA_DIR)
    code_to_abbr, abbr_to_code = load_attachment1_maps(att1, supplement)
    pdfs = _iter_pdfs(reports / "reports-上交所", reports / "reports-深交所", args.sse_only, args.szse_only)
    only_codes = _parse_only_stock_codes(args.only_stock_codes)
    if only_codes:
        before = len(pdfs)
        pdfs = [
            (pdf_path, exch)
            for pdf_path, exch in pdfs
            if (meta := meta_for_ingest_pdf(pdf_path, exch, code_to_abbr, abbr_to_code))
            and meta.stock_code
            and meta.stock_code in only_codes
        ]
        logging.info("按 --only-stock-codes 过滤：%s -> %s 个 PDF", before, len(pdfs))
    if args.limit and args.limit > 0:
        pdfs = pdfs[: args.limit]

    conn = None
    if not args.dry_run and not args.skip_llm:
        conn = pymysql.connect(
            host=cfg.MYSQL_HOST,
            port=cfg.MYSQL_PORT,
            user=cfg.MYSQL_USER,
            password=cfg.MYSQL_PASSWORD,
            database=cfg.MYSQL_DATABASE,
            charset="utf8mb4",
            autocommit=True,
        )

    n_ok = n_fail = 0
    try:
        for pdf_path, exch in pdfs:
            if args.skip_llm:
                logging.info("[列举] %s", pdf_path.name)
                continue
            try:
                st = process_pdf(
                    pdf_path,
                    exch,
                    code_to_abbr,
                    abbr_to_code,
                    args.max_chars,
                    conn,
                    args.dry_run,
                    args.delay,
                )
            except Exception as e:  # noqa: BLE001
                logging.exception("%s 异常: %s", pdf_path.name, e)
                n_fail += 1
                continue
            if st.get("ok"):
                n_ok += 1
            else:
                n_fail += 1
            logging.info(
                "%s | balance=%s income=%s cash=%s",
                st.get("file"),
                st.get("balance"),
                st.get("income"),
                st.get("cash"),
            )
    finally:
        if conn:
            conn.close()

    logging.info("完成：至少一表成功 %s 个文件，失败/无表 %s，本批 %s PDF", n_ok, n_fail, len(pdfs))


if __name__ == "__main__":
    main()

