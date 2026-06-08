#!/usr/bin/env python3
"""
问题一：二次计算补全 NULL（同比/环比/占比/比率；以及部分「每股指标」跨表补全）。

原则：
- 只在“目标字段为 NULL 且计算所需字段齐全”时更新；
- 分母为 0 或缺少上期数据时保持 NULL；
- 统一输出为百分数（例如 12.34 表示 12.34%），并按表字段精度四舍五入：
  - 金额字段：2 位小数（万元）
  - 比率/增速字段：4 位小数

用法：
  PYTHONPATH=. python 问题一/scripts/postprocess_impute.py
  PYTHONPATH=. python 问题一/scripts/postprocess_impute.py --dry-run
"""

from __future__ import annotations

import argparse
import csv
import json
import logging
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any

import pymysql

from src import config as cfg

PERIOD_ORDER = {"Q1": 1, "HY": 2, "Q3": 3, "FY": 4}
ORDER_PERIOD = {v: k for k, v in PERIOD_ORDER.items()}

# MySQL DECIMAL(10,4) 可表示范围（6 位整数 + 4 位小数；含符号位）
_PCT_MAX = Decimal("999999.9999")
_PCT_MIN = Decimal("-999999.9999")


def q4(x: Decimal) -> Decimal:
    return x.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def q2(x: Decimal) -> Decimal:
    return x.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def to_dec(v: Any) -> Decimal | None:
    if v is None:
        return None
    try:
        return Decimal(str(v))
    except Exception:
        return None


def clamp_pct(x: Decimal) -> Decimal:
    """将百分数限制在 DECIMAL(10,4) 范围内，避免入库时报 Out of range。"""
    if x > _PCT_MAX:
        return _PCT_MAX
    if x < _PCT_MIN:
        return _PCT_MIN
    return x


def yoy(cur: Decimal, prev: Decimal) -> Decimal | None:
    if prev == 0:
        return None
    return q4(clamp_pct((cur - prev) / abs(prev) * Decimal(100)))


def qoq(cur: Decimal, prev: Decimal) -> Decimal | None:
    if prev == 0:
        return None
    return q4(clamp_pct((cur - prev) / abs(prev) * Decimal(100)))


def ratio(numer: Decimal, denom: Decimal) -> Decimal | None:
    if denom == 0:
        return None
    return q4(clamp_pct(numer / denom * Decimal(100)))


def prev_period(year: int, period: str) -> tuple[int, str] | None:
    """季度环比：Q1<-FY(上年), HY<-Q1, Q3<-HY, FY<-Q3"""
    p = PERIOD_ORDER.get(period)
    if not p:
        return None
    if p == 1:
        return year - 1, "FY"
    return year, ORDER_PERIOD[p - 1]


def prev_year_fy(year: int) -> tuple[int, str]:
    """时点数（资产负债表）同比：本期(任意期别)对比上年FY期末。"""
    return year - 1, "FY"


def fetch_map(cur, table: str, value_col: str) -> dict[tuple[str, int, str], Decimal]:
    cur.execute(f"SELECT stock_code, report_year, report_period, {value_col} FROM {table} WHERE {value_col} IS NOT NULL")
    out: dict[tuple[str, int, str], Decimal] = {}
    for code, y, p, v in cur.fetchall():
        d = to_dec(v)
        if d is None:
            continue
        out[(str(code), int(y), str(p))] = d
    return out


def standalone_quarter_value(
    m: dict[tuple[str, int, str], Decimal],
    code: str,
    year: int,
    period: str,
) -> Decimal | None:
    """
    A 股常见披露口径：利润表/现金流/收入多为累计值(YTD)：
    - Q1: 1-3（可视为单季）
    - HY: 1-6（累计）
    - Q3: 1-9（累计）
    - FY: 1-12（累计）

    为计算“单季环比”，需先剥离：
    - Q1 单季 = Q1
    - HY 单季 = HY - Q1
    - Q3 单季 = Q3 - HY
    - FY 单季(Q4) = FY - Q3
    """
    cur = m.get((code, year, period))
    if cur is None:
        return None
    if period == "Q1":
        return cur
    if period == "HY":
        base = m.get((code, year, "Q1"))
        return (cur - base) if base is not None else None
    if period == "Q3":
        base = m.get((code, year, "HY"))
        return (cur - base) if base is not None else None
    if period == "FY":
        base = m.get((code, year, "Q3"))
        return (cur - base) if base is not None else None
    return None


def qoq_ytd(
    m: dict[tuple[str, int, str], Decimal],
    code: str,
    year: int,
    period: str,
) -> Decimal | None:
    """对累计值字段的 QoQ：用剥离后的单季值计算环比。"""
    cur_q = standalone_quarter_value(m, code, year, period)
    pp = prev_period(year, period)
    if pp is None:
        return None
    prev_q = standalone_quarter_value(m, code, pp[0], pp[1])
    if cur_q is None or prev_q is None:
        return None
    return qoq(cur_q, prev_q)


@dataclass
class DQRow:
    table: str
    field: str
    null_before: int
    null_after: int

    @property
    def filled(self) -> int:
        return max(0, self.null_before - self.null_after)

    @property
    def fill_rate(self) -> float:
        if self.null_before <= 0:
            return 0.0
        return self.filled / self.null_before


def count_nulls(cur, table: str, field: str) -> int:
    cur.execute(f"SELECT COUNT(*) FROM {table} WHERE {field} IS NULL")
    return int(cur.fetchone()[0])


def ensure_dirs(root: Path) -> tuple[Path, Path]:
    logs = root / "问题一" / "logs"
    reports = root / "问题一" / "reports"
    logs.mkdir(parents=True, exist_ok=True)
    reports.mkdir(parents=True, exist_ok=True)
    return logs, reports


def write_dq_reports(reports_dir: Path, dq_rows: list[DQRow], csv_path: Path) -> None:
    json_path = reports_dir / "data_quality_report.json"
    md_path = reports_dir / "data_quality_report.md"

    payload = {
        "generated_from": str(csv_path.as_posix()),
        "rows": [
            {
                "table": r.table,
                "field": r.field,
                "null_before": r.null_before,
                "null_after": r.null_after,
                "filled": r.filled,
                "fill_rate": f"{r.fill_rate:.2%}",
            }
            for r in dq_rows
        ],
    }
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    lines: list[str] = []
    lines.append("### 数据质量（补全前后 NULL 统计）\n")
    lines.append(f"- **来源**：`{csv_path.as_posix()}`\n")
    lines.append("\n")
    lines.append("| table | field | null_before | null_after | filled | fill_rate |\n")
    lines.append("|---|---|---:|---:|---:|---|\n")
    for r in dq_rows:
        lines.append(
            f"| `{r.table}` | `{r.field}` | {r.null_before} | {r.null_after} | {r.filled} | {r.fill_rate:.2%} |\n"
        )
    md_path.write_text("".join(lines), encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    root = Path(__file__).resolve().parents[2]
    logs_dir, reports_dir = ensure_dirs(root)
    log_path = logs_dir / "impute_report.log"
    csv_path = reports_dir / "data_quality_report.csv"

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%H:%M:%S",
        handlers=[logging.FileHandler(log_path, encoding="utf-8"), logging.StreamHandler()],
    )

    conn = pymysql.connect(
        host=cfg.MYSQL_HOST,
        port=cfg.MYSQL_PORT,
        user=cfg.MYSQL_USER,
        password=cfg.MYSQL_PASSWORD,
        database=cfg.MYSQL_DATABASE,
        charset="utf8mb4",
        autocommit=not args.dry_run,
    )
    updated = 0
    dq_rows: list[DQRow] = []
    try:
        with conn.cursor() as cur:
            # DQ 统计的字段列表（只统计我们会尝试补全的字段）
            dq_targets: list[tuple[str, str]] = [
                ("core_performance_indicators_sheet", "operating_revenue_yoy_growth"),
                ("core_performance_indicators_sheet", "operating_revenue_qoq_growth"),
                ("core_performance_indicators_sheet", "net_profit_yoy_growth"),
                ("core_performance_indicators_sheet", "net_profit_qoq_growth"),
                ("core_performance_indicators_sheet", "net_profit_margin"),
                ("core_performance_indicators_sheet", "net_asset_per_share"),
                ("core_performance_indicators_sheet", "operating_cf_per_share"),
                ("balance_sheet", "asset_total_assets_yoy_growth"),
                ("balance_sheet", "liability_total_liabilities_yoy_growth"),
                ("balance_sheet", "asset_liability_ratio"),
                ("income_sheet", "operating_revenue_yoy_growth"),
                ("income_sheet", "net_profit_yoy_growth"),
                ("cash_flow_sheet", "net_cash_flow_yoy_growth"),
                ("cash_flow_sheet", "operating_cf_ratio_of_net_cf"),
                ("cash_flow_sheet", "investing_cf_ratio_of_net_cf"),
                ("cash_flow_sheet", "financing_cf_ratio_of_net_cf"),
            ]

            # 注意：必须在任何 UPDATE 之前快照，否则二次运行会把 null_before 统计成“已补全后”的值
            null_before_snapshot = {(t, f): count_nulls(cur, t, f) for t, f in dq_targets}

            # -------- core_performance_indicators_sheet --------
            rev_map = fetch_map(cur, "core_performance_indicators_sheet", "total_operating_revenue")
            np_map = fetch_map(cur, "core_performance_indicators_sheet", "net_profit_10k_yuan")

            # 补：营业总收入同比/环比、净利润同比/环比、净利率
            cur.execute(
                "SELECT stock_code, report_year, report_period, "
                "total_operating_revenue, operating_revenue_yoy_growth, operating_revenue_qoq_growth, "
                "net_profit_10k_yuan, net_profit_yoy_growth, net_profit_qoq_growth, net_profit_margin "
                "FROM core_performance_indicators_sheet"
            )
            for code, y, p, rev, rev_yoy, rev_qoq, npv, np_yoy, np_qoq, npm in cur.fetchall():
                code = str(code)
                y = int(y)
                p = str(p)
                rev_d = to_dec(rev)
                np_d = to_dec(npv)

                updates: dict[str, Decimal] = {}

                if rev_d is not None and rev_yoy is None:
                    prev = rev_map.get((code, y - 1, p))
                    if prev is not None:
                        v = yoy(rev_d, prev)
                        if v is not None:
                            updates["operating_revenue_yoy_growth"] = v

                if rev_d is not None and rev_qoq is None:
                    # 注意：收入在 HY/Q3/FY 多为累计值(YTD)，QoQ 需先剥离单季再比较
                    v = qoq_ytd(rev_map, code, y, p)
                    if v is not None:
                        updates["operating_revenue_qoq_growth"] = v

                if np_d is not None and np_yoy is None:
                    prev = np_map.get((code, y - 1, p))
                    if prev is not None:
                        v = yoy(np_d, prev)
                        if v is not None:
                            updates["net_profit_yoy_growth"] = v

                if np_d is not None and np_qoq is None:
                    v = qoq_ytd(np_map, code, y, p)
                    if v is not None:
                        updates["net_profit_qoq_growth"] = v

                if npm is None and rev_d is not None and np_d is not None:
                    v = ratio(np_d, rev_d)
                    if v is not None:
                        updates["net_profit_margin"] = v

                if updates:
                    updated += len(updates)
                    if not args.dry_run:
                        sets = ", ".join([f"{k}=%s" for k in updates.keys()])
                        params = list(updates.values()) + [code, y, p]
                        cur.execute(
                            f"UPDATE core_performance_indicators_sheet SET {sets} WHERE stock_code=%s AND report_year=%s AND report_period=%s",
                            params,
                        )

            # -------- core：每股净资产 / 每股经营现金流（跨表推算）--------
            # 说明：
            # - 部分 PDF 在「主要会计数据」表里不披露每股经营现金流，甚至每股净资产只在股份变动说明出现；
            # - 但三张表字段往往已齐全，可用稳定公式补全：
            #   加权股本(股) ≈ (净利润(元) / EPS(元/股))，其中净利润(元)=net_profit_10k_yuan*10000
            #   每股净资产(元) = equity_total_equity(万元)*10000 / 加权股本(股)
            #   每股经营现金流(元) = operating_cf_net_amount(万元)*10000 / 加权股本(股)
            equity_map = fetch_map(cur, "balance_sheet", "equity_total_equity")
            ocf_map = fetch_map(cur, "cash_flow_sheet", "operating_cf_net_amount")

            cur.execute(
                "SELECT stock_code, report_year, report_period, "
                "eps, net_profit_10k_yuan, net_asset_per_share, operating_cf_per_share "
                "FROM core_performance_indicators_sheet"
            )
            for code, y, p, eps, np_10k, naps, ocfps in cur.fetchall():
                code = str(code)
                y = int(y)
                p = str(p)
                eps_d = to_dec(eps)
                np_10k_d = to_dec(np_10k)
                naps_d = to_dec(naps)
                ocfps_d = to_dec(ocfps)

                if eps_d is None or eps_d == 0 or np_10k_d is None:
                    continue

                shares = (np_10k_d * Decimal(10000)) / eps_d
                if shares <= 0:
                    continue

                updates2: dict[str, Decimal] = {}

                if naps_d is None:
                    eq = equity_map.get((code, y, p))
                    if eq is not None:
                        v = (eq * Decimal(10000)) / shares
                        updates2["net_asset_per_share"] = q4(v)

                if ocfps_d is None:
                    ocf = ocf_map.get((code, y, p))
                    if ocf is not None:
                        v = (ocf * Decimal(10000)) / shares
                        updates2["operating_cf_per_share"] = q4(v)

                if updates2:
                    updated += len(updates2)
                    if not args.dry_run:
                        sets = ", ".join([f"{k}=%s" for k in updates2.keys()])
                        params = list(updates2.values()) + [code, y, p]
                        cur.execute(
                            f"UPDATE core_performance_indicators_sheet SET {sets} WHERE stock_code=%s AND report_year=%s AND report_period=%s",
                            params,
                        )

            # -------- balance_sheet --------
            assets_map = fetch_map(cur, "balance_sheet", "asset_total_assets")
            liab_map = fetch_map(cur, "balance_sheet", "liability_total_liabilities")

            cur.execute(
                "SELECT stock_code, report_year, report_period, "
                "asset_total_assets, asset_total_assets_yoy_growth, "
                "liability_total_liabilities, liability_total_liabilities_yoy_growth, "
                "asset_liability_ratio "
                "FROM balance_sheet"
            )
            for code, y, p, assets, assets_yoy, liab, liab_yoy, alr in cur.fetchall():
                code = str(code)
                y = int(y)
                p = str(p)
                a = to_dec(assets)
                l = to_dec(liab)
                updates: dict[str, Decimal] = {}

                if a is not None and assets_yoy is None:
                    py, pp = prev_year_fy(y)
                    prev = assets_map.get((code, py, pp))
                    if prev is not None:
                        v = yoy(a, prev)
                        if v is not None:
                            updates["asset_total_assets_yoy_growth"] = v

                if l is not None and liab_yoy is None:
                    py, pp = prev_year_fy(y)
                    prev = liab_map.get((code, py, pp))
                    if prev is not None:
                        v = yoy(l, prev)
                        if v is not None:
                            updates["liability_total_liabilities_yoy_growth"] = v

                if alr is None and a is not None and l is not None:
                    v = ratio(l, a)
                    if v is not None:
                        updates["asset_liability_ratio"] = v

                if updates:
                    updated += len(updates)
                    if not args.dry_run:
                        sets = ", ".join([f"{k}=%s" for k in updates.keys()])
                        params = list(updates.values()) + [code, y, p]
                        cur.execute(
                            f"UPDATE balance_sheet SET {sets} WHERE stock_code=%s AND report_year=%s AND report_period=%s",
                            params,
                        )

            # -------- income_sheet --------
            inc_rev_map = fetch_map(cur, "income_sheet", "total_operating_revenue")
            inc_np_map = fetch_map(cur, "income_sheet", "net_profit")
            inc_cogs_map = fetch_map(cur, "income_sheet", "operating_expense_cost_of_sales")

            cur.execute(
                "SELECT stock_code, report_year, report_period, "
                "total_operating_revenue, operating_revenue_yoy_growth, "
                "net_profit, net_profit_yoy_growth, "
                "total_operating_expenses "
                "FROM income_sheet"
            )
            for code, y, p, rev, rev_yoy, npv, np_yoy, tot_exp in cur.fetchall():
                code = str(code)
                y = int(y)
                p = str(p)
                rev_d = to_dec(rev)
                np_d = to_dec(npv)
                updates: dict[str, Decimal] = {}

                if rev_d is not None and rev_yoy is None:
                    prev = inc_rev_map.get((code, y - 1, p))
                    if prev is not None:
                        v = yoy(rev_d, prev)
                        if v is not None:
                            updates["operating_revenue_yoy_growth"] = v

                if np_d is not None and np_yoy is None:
                    prev = inc_np_map.get((code, y - 1, p))
                    if prev is not None:
                        v = yoy(np_d, prev)
                        if v is not None:
                            updates["net_profit_yoy_growth"] = v

                # total_operating_expenses 可按需扩展由各费用项求和；此处先不强行推算（避免口径不一致）
                if updates:
                    updated += len(updates)
                    if not args.dry_run:
                        sets = ", ".join([f"{k}=%s" for k in updates.keys()])
                        params = list(updates.values()) + [code, y, p]
                        cur.execute(
                            f"UPDATE income_sheet SET {sets} WHERE stock_code=%s AND report_year=%s AND report_period=%s",
                            params,
                        )

            # -------- gross_profit_margin（跨表：income -> core）--------
            # 用利润表的 营业总收入/营业成本 计算毛利率，回填到 core_performance_indicators_sheet
            cur.execute("SELECT stock_code, report_year, report_period, gross_profit_margin FROM core_performance_indicators_sheet")
            for code, y, p, gpm in cur.fetchall():
                if gpm is not None:
                    continue
                code = str(code)
                y = int(y)
                p = str(p)
                rev = inc_rev_map.get((code, y, p))
                cogs = inc_cogs_map.get((code, y, p))
                if rev is None or cogs is None:
                    continue
                if rev == 0:
                    continue
                margin = ratio(rev - cogs, rev)
                if margin is None:
                    continue
                updated += 1
                if not args.dry_run:
                    cur.execute(
                        "UPDATE core_performance_indicators_sheet SET gross_profit_margin=%s "
                        "WHERE stock_code=%s AND report_year=%s AND report_period=%s",
                        (margin, code, y, p),
                    )

            # -------- cash_flow_sheet --------
            netcf_map = fetch_map(cur, "cash_flow_sheet", "net_cash_flow")

            cur.execute(
                "SELECT stock_code, report_year, report_period, "
                "net_cash_flow, net_cash_flow_yoy_growth, "
                "operating_cf_net_amount, operating_cf_ratio_of_net_cf, "
                "investing_cf_net_amount, investing_cf_ratio_of_net_cf, "
                "financing_cf_net_amount, financing_cf_ratio_of_net_cf "
                "FROM cash_flow_sheet"
            )
            for code, y, p, netcf, netcf_yoy, ocf, ocf_ratio, icf, icf_ratio, fcf, fcf_ratio in cur.fetchall():
                code = str(code)
                y = int(y)
                p = str(p)
                net_d = to_dec(netcf)
                ocf_d = to_dec(ocf)
                icf_d = to_dec(icf)
                fcf_d = to_dec(fcf)

                updates: dict[str, Decimal] = {}

                if net_d is not None and netcf_yoy is None:
                    prev = netcf_map.get((code, y - 1, p))
                    if prev is not None:
                        v = yoy(net_d, prev)
                        if v is not None:
                            updates["net_cash_flow_yoy_growth"] = v

                if net_d is not None:
                    if ocf_ratio is None and ocf_d is not None:
                        v = ratio(ocf_d, net_d)
                        if v is not None:
                            updates["operating_cf_ratio_of_net_cf"] = v
                    if icf_ratio is None and icf_d is not None:
                        v = ratio(icf_d, net_d)
                        if v is not None:
                            updates["investing_cf_ratio_of_net_cf"] = v
                    if fcf_ratio is None and fcf_d is not None:
                        v = ratio(fcf_d, net_d)
                        if v is not None:
                            updates["financing_cf_ratio_of_net_cf"] = v

                if updates:
                    updated += len(updates)
                    if not args.dry_run:
                        sets = ", ".join([f"{k}=%s" for k in updates.keys()])
                        params = list(updates.values()) + [code, y, p]
                        cur.execute(
                            f"UPDATE cash_flow_sheet SET {sets} WHERE stock_code=%s AND report_year=%s AND report_period=%s",
                            params,
                        )

        if args.dry_run:
            print(f"DRY-RUN: 将会更新字段数（逐字段计数）≈ {updated}")
        else:
            print(f"OK: 已更新字段数（逐字段计数）= {updated}")

        # DQ 统计：补全后 NULL 数（与 null_before_snapshot 对齐）
        with conn.cursor() as cur2:
            null_after = {(t, f): count_nulls(cur2, t, f) for t, f in null_before_snapshot.keys()}
        for (t, f), nb in null_before_snapshot.items():
            na = null_after[(t, f)]
            dq_rows.append(DQRow(table=t, field=f, null_before=nb, null_after=na))

        # 写 CSV
        with csv_path.open("w", encoding="utf-8", newline="") as fp:
            w = csv.writer(fp)
            w.writerow(["table", "field", "null_before", "null_after", "filled", "fill_rate"])
            for r in dq_rows:
                w.writerow([r.table, r.field, r.null_before, r.null_after, r.filled, f"{r.fill_rate:.2%}"])

        logging.info("DQ Report 已生成：%s", csv_path)
        write_dq_reports(reports_dir, dq_rows, csv_path)
        logging.info("DQ Report 已同步生成：%s / %s", reports_dir / "data_quality_report.json", reports_dir / "data_quality_report.md")
        for r in dq_rows:
            logging.info(
                "DQ %s.%s | NULL: %s -> %s | filled=%s | rate=%.2f%%",
                r.table,
                r.field,
                r.null_before,
                r.null_after,
                r.filled,
                r.fill_rate * 100,
            )
    finally:
        conn.close()


if __name__ == "__main__":
    main()

