#!/usr/bin/env python3
"""
批量：附件2 财务报告 PDF → 抽取「主要会计数据」页 → 硅基流动结构化 → 校验 → 写入 core_performance_indicators_sheet。

用法（在项目根目录）:
  PYTHONPATH=. python 问题一/scripts/batch_ingest_core_performance.py --limit 3
  PYTHONPATH=. python 问题一/scripts/batch_ingest_core_performance.py --dry-run --limit 1
  PYTHONPATH=. python 问题一/scripts/batch_ingest_core_performance.py --sse-only
"""
from __future__ import annotations

import argparse
import logging
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pymysql  # noqa: E402

from src import config as cfg  # noqa: E402
from src.config import DATA_DIR  # noqa: E402
from src.data_paths import resolve_attachment1_xlsx  # noqa: E402
from src.core_performance import (  # noqa: E402
    UPSERT_SQL,
    parse_json_object,
    row_from_llm,
    validate_core_performance,
)
from src.llm_client import chat_once  # noqa: E402
from src.metadata import (  # noqa: E402
    load_attachment1_maps,
    meta_for_ingest_pdf,
    parse_sse_filename,
    parse_szse_filename,
    resolve_supplement_csv_path,
)
from src.pdf_extract import extract_core_indicator_pages  # noqa: E402
from src.prompts import CORE_PERFORMANCE_SYSTEM, core_performance_user_payload  # noqa: E402


def _setup_log(verbose: bool) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%H:%M:%S",
    )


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


def _process_one(
    pdf_path: Path,
    exchange: str,
    code_to_abbr: dict[str, str],
    abbr_to_code: dict[str, str],
    max_text_chars: int,
) -> dict:
    name = pdf_path.name
    if exchange == "SSE":
        meta = parse_sse_filename(name, code_to_abbr)
    else:
        meta = parse_szse_filename(name, abbr_to_code)
    if not meta or not meta.stock_code:
        return {"ok": False, "file": name, "error": "无法解析文件名或附件1中缺少股票代码"}

    hits, blob = extract_core_indicator_pages(pdf_path)
    if not blob.strip():
        return {"ok": False, "file": name, "error": "未找到「主要会计数据/财务指标」相关页"}

    text = blob[:max_text_chars]
    user = core_performance_user_payload(text, meta.report_period, meta.report_year)
    raw_text = chat_once(CORE_PERFORMANCE_SYSTEM, user, temperature=0)
    try:
        raw = parse_json_object(raw_text)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "file": name, "error": f"JSON 解析失败: {e}", "raw": raw_text[:500]}

    row = row_from_llm(
        raw,
        stock_code=meta.stock_code,
        stock_abbr=meta.stock_abbr or code_to_abbr.get(meta.stock_code, ""),
        fallback_year=meta.report_year,
        fallback_period=meta.report_period,
    )
    warnings = validate_core_performance(row)
    return {"ok": True, "file": name, "row": row, "warnings": warnings, "pages": hits}


def main() -> None:
    ap = argparse.ArgumentParser(description="批量入库核心业绩指标表")
    ap.add_argument("--limit", type=int, default=0, help="仅处理前 N 个 PDF，0 表示全部")
    ap.add_argument("--sse-only", action="store_true")
    ap.add_argument("--szse-only", action="store_true")
    ap.add_argument(
        "--dry-run",
        action="store_true",
        help="调用模型解析，但**不写数据库**（便于先验收 JSON）",
    )
    ap.add_argument("--skip-llm", action="store_true", help="仅列出 PDF，不调用 API、不写库")
    ap.add_argument("--delay", type=float, default=0.35, help="每次 API 调用间隔秒数")
    ap.add_argument("--max-chars", type=int, default=14000, help="喂给模型的摘录最大字符数")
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
    sse_dir = reports / "reports-上交所"
    szse_dir = reports / "reports-深交所"

    supplement = resolve_supplement_csv_path(DATA_DIR)
    code_to_abbr, abbr_to_code = load_attachment1_maps(att1, supplement)
    pdfs = _iter_pdfs(sse_dir, szse_dir, args.sse_only, args.szse_only)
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

    ok_n = err_n = listed_n = 0
    try:
        for pdf_path, exch in pdfs:
            if args.skip_llm:
                logging.info("[列举] %s (%s)", pdf_path.name, exch)
                listed_n += 1
                continue

            result = None
            last_err = None
            for attempt in range(3):
                try:
                    result = _process_one(
                        pdf_path,
                        exch,
                        code_to_abbr,
                        abbr_to_code,
                        args.max_chars,
                    )
                    if result.get("ok"):
                        break
                    last_err = result.get("error")
                    if attempt < 2:
                        time.sleep(1.0)
                except Exception as e:  # noqa: BLE001
                    last_err = str(e)
                    logging.exception("处理异常 %s: %s", pdf_path.name, e)
                    time.sleep(1.0)
            if not result or not result.get("ok"):
                err_n += 1
                logging.error("失败 %s: %s", pdf_path.name, last_err or result)
                continue

            row = result["row"]
            w = result.get("warnings") or []
            if w:
                for x in w:
                    logging.warning("%s: %s", pdf_path.name, x)

            if args.dry_run:
                ok_n += 1
                logging.info("dry-run OK %s | %s %s", pdf_path.name, row.get("report_year"), row.get("report_period"))
                continue

            assert conn is not None
            with conn.cursor() as cur:
                cur.execute(UPSERT_SQL, row)
            ok_n += 1
            logging.info("入库 OK %s | %s %s", pdf_path.name, row.get("report_year"), row.get("report_period"))
            if args.delay > 0:
                time.sleep(args.delay)
    finally:
        if conn is not None:
            conn.close()

    logging.info(
        "完成：入库/验收成功 %s，失败 %s，仅列举 %s，本批 PDF 数 %s",
        ok_n,
        err_n,
        listed_n,
        len(pdfs),
    )


if __name__ == "__main__":
    main()

