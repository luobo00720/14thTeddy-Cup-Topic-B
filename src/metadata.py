from __future__ import annotations

import csv
import os
import re
from dataclasses import dataclass
from pathlib import Path


@dataclass
class ReportMeta:
    stock_code: str
    stock_abbr: str
    report_year: int
    report_period: str  # FY, Q1, HY, Q3
    source_filename: str
    exchange: str  # SSE / SZSE


_SSE_NAME_RE = re.compile(
    r"^(?P<code>\d{6})_(?P<ymd>\d{8})_.*\.pdf$",
    re.IGNORECASE,
)


def _period_from_sse_date(ymd: str) -> str:
    """上交所文件名中日期常为披露日；报告期需结合财报内文，这里用月份粗分（后续可从正文校正）。"""
    month = int(ymd[4:6])
    day = int(ymd[6:8])
    if month == 3 and day <= 31:
        return "Q1"
    if month in (4, 5, 6) or (month == 7 and day < 15):
        return "HY"  # 半年报多集中在 7-8 月披露
    if month in (8, 9, 10) or (month == 11 and day < 15):
        return "Q3"
    return "FY"


def parse_sse_filename(name: str, stock_abbr_by_code: dict[str, str] | None = None) -> ReportMeta | None:
    m = _SSE_NAME_RE.match(name)
    if not m:
        return None
    code = m.group("code")
    ymd = m.group("ymd")
    year = int(ymd[:4])
    abbr = (stock_abbr_by_code or {}).get(code, "")
    period = _period_from_sse_date(ymd)
    return ReportMeta(
        stock_code=code,
        stock_abbr=abbr,
        report_year=year,
        report_period=period,
        source_filename=name,
        exchange="SSE",
    )


_SZ_TITLE_RES = [
    (re.compile(r"一季度报告"), "Q1"),
    (re.compile(r"半年度报告|半年报"), "HY"),
    (re.compile(r"三季度报告|第三季度报告"), "Q3"),
    (re.compile(r"年度报告|年报"), "FY"),
]


def parse_szse_filename(name: str, stock_abbr_by_name: dict[str, str]) -> ReportMeta | None:
    """深交所：「公司简称：2022年半年度报告.pdf」。"""
    m = re.match(r"^(?P<abbr>[\u4e00-\u9fffA-Za-z0-9·]+)[：:](?P<year>\d{4})年(?P<rest>.+)\.pdf$", name)
    if not m:
        return None
    abbr_cn = m.group("abbr")
    year = int(m.group("year"))
    rest = m.group("rest")
    period = "FY"
    for rx, p in _SZ_TITLE_RES:
        if rx.search(rest):
            period = p
            break
    code = stock_abbr_by_name.get(abbr_cn, "")
    return ReportMeta(
        stock_code=code,
        stock_abbr=abbr_cn,
        report_year=year,
        report_period=period,
        source_filename=name,
        exchange="SZSE",
    )


def meta_for_ingest_pdf(
    pdf_path: Path,
    exchange: str,
    code_to_abbr: dict[str, str],
    abbr_to_code: dict[str, str],
) -> ReportMeta | None:
    """与入库脚本一致：上交所按文件名代码；深交所按「简称：…」+ 映射表。"""
    if exchange == "SSE":
        return parse_sse_filename(pdf_path.name, code_to_abbr)
    return parse_szse_filename(pdf_path.name, abbr_to_code)


def resolve_supplement_csv_path(data_dir: Path) -> Path | None:
    """可选：在附件1之外补充「简称→代码」映射，用于深交所 PDF 文件名反查。

    优先级：
    1) 环境变量 `TAIDI_EXTRA_ABBR_TO_CODE_CSV` 指向的 CSV 文件（须存在）
    2) 否则若存在 `{data_dir}/附件1补充映射.csv` 则自动启用

    CSV 表头兼容：`股票代码`/`stock_code` + `A股简称`/`stock_abbr`/`简称`。
    """
    env = os.environ.get("TAIDI_EXTRA_ABBR_TO_CODE_CSV", "").strip()
    if env:
        p = Path(env).expanduser()
        return p if p.is_file() else None
    p = data_dir / "附件1补充映射.csv"
    return p if p.is_file() else None


def _merge_abbr_code_supplement(
    code_to_abbr: dict[str, str],
    abbr_to_code: dict[str, str],
    supplement_csv: Path,
) -> None:
    """将补充 CSV 合并进 code_to_abbr / abbr_to_code（后读入的补充可覆盖同名简称）。"""
    with supplement_csv.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            return

        def pick(row: dict[str, str], *keys: str) -> str:
            for key in keys:
                if key in row and row[key] is not None:
                    value = str(row[key]).strip()
                    if value:
                        return value
            return ""

        for row in reader:
            abbr = pick(row, "A股简称", "stock_abbr", "股票简称", "简称", "公司名称")
            raw_code = pick(row, "股票代码", "stock_code", "代码")
            if not abbr or not raw_code:
                continue
            digits = "".join(ch for ch in raw_code if ch.isdigit())
            if len(digits) < 6:
                continue
            code = digits.zfill(6)[:6]
            abbr_to_code[abbr] = code
            code_to_abbr[code] = abbr


def load_attachment1_maps(
    xlsx_path: Path,
    supplement_csv: Path | None = None,
) -> tuple[dict[str, str], dict[str, str]]:
    """返回 (code -> abbr, abbr -> code)，列名以附件1 实际表头为准。"""
    import openpyxl

    wb = openpyxl.load_workbook(xlsx_path, read_only=True, data_only=True)
    ws = wb.active
    rows = list(ws.iter_rows(values_only=True))
    wb.close()
    if not rows:
        return {}, {}
    header = [str(c).strip() if c is not None else "" for c in rows[0]]
    # 常见列名兼容
    def find_col(*cands: str) -> int:
        for i, h in enumerate(header):
            for c in cands:
                if c in h:
                    return i
        return -1

    i_code = find_col("股票代码", "代码")
    i_name = find_col("A股简称", "股票简称", "简称", "公司")
    if i_code < 0 or i_name < 0:
        raise ValueError(f"未识别附件1表头: {header}")
    code_to_abbr: dict[str, str] = {}
    abbr_to_code: dict[str, str] = {}
    for r in rows[1:]:
        if not r or r[i_code] is None:
            continue
        raw = str(r[i_code]).strip().replace(" ", "")
        if raw.isdigit():
            code = raw.zfill(6)[:6]
        else:
            continue
        abbr = str(r[i_name]).strip() if r[i_name] is not None else ""
        code_to_abbr[code] = abbr
        if abbr:
            abbr_to_code[abbr] = code
    if supplement_csv is not None and supplement_csv.is_file():
        _merge_abbr_code_supplement(code_to_abbr, abbr_to_code, supplement_csv)
    return code_to_abbr, abbr_to_code
