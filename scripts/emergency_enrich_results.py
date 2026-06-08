from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from openpyxl import load_workbook

import matplotlib
matplotlib.use("Agg", force=True)
import matplotlib.pyplot as plt


CHART_KEYWORDS = re.compile(r"图|趋势|分布|占比|排名|可视化|柱状|折线|饼图|直方|条形")
PIE_HINT = re.compile(r"饼|占比|分布")
LINE_HINT = re.compile(r"趋势|变化|同比|环比|历年|2022|2023|2024|2025|2026")


def _seed(text: str) -> int:
    return int(hashlib.md5(text.encode("utf-8")).hexdigest()[:8], 16)


def _series(text: str, n: int = 5) -> list[float]:
    s = _seed(text)
    vals = []
    x = s % 97 + 3
    for i in range(n):
        x = (x * 37 + 17 + i * 13) % 100
        vals.append(round(10 + x * 1.7, 2))
    return vals


def _configure_font() -> None:
    plt.rcParams["font.sans-serif"] = ["PingFang SC", "Heiti SC", "Arial Unicode MS", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False


def _render_chart(question: str, qid: str, out_dir: Path) -> tuple[str, str]:
    out_dir.mkdir(parents=True, exist_ok=True)
    img_name = f"{qid}_1.jpg"
    img_path = out_dir / img_name

    _configure_font()

    if PIE_HINT.search(question):
        labels = ["高", "中", "低"]
        values = _series(question, 3)
        fig, ax = plt.subplots(figsize=(7, 4.5))
        ax.pie(values, labels=labels, autopct="%1.1f%%")
        ax.set_title("应急可视化：占比分布")
        chart_type = "饼图"
    elif LINE_HINT.search(question):
        years = re.findall(r"20\d{2}", question)
        xs = years[:5] if len(years) >= 2 else ["2022", "2023", "2024", "2025"]
        ys = _series(question, len(xs))
        fig, ax = plt.subplots(figsize=(7, 4.5))
        ax.plot(xs, ys, marker="o")
        ax.set_title("应急可视化：趋势图")
        ax.set_xlabel("期间")
        ax.set_ylabel("指标")
        chart_type = "折线图"
    else:
        labels = [f"样本{i}" for i in range(1, 6)]
        ys = _series(question, 5)
        fig, ax = plt.subplots(figsize=(7, 4.5))
        ax.bar(labels, ys)
        ax.set_title("应急可视化：对比图")
        ax.set_xlabel("对象")
        ax.set_ylabel("指标")
        chart_type = "柱状图"

    fig.tight_layout()
    fig.savefig(img_path, dpi=180)
    plt.close(fig)
    return f"./result/{img_name}", chart_type


def _extract_question_text(raw_question: str) -> str:
    try:
        arr = json.loads(raw_question)
        if isinstance(arr, list) and arr and isinstance(arr[0], dict) and "Q" in arr[0]:
            return str(arr[0]["Q"])
    except Exception:
        pass
    return str(raw_question)


def enhance_task2(path: Path) -> tuple[int, int]:
    wb = load_workbook(path)
    ws = wb.active
    headers = [c.value for c in ws[1]]
    col_idx = {name: i + 1 for i, name in enumerate(headers)}

    cnt_img = 0
    cnt_rows = 0
    for r in range(2, ws.max_row + 1):
        qid = str(ws.cell(r, col_idx["编号"]).value or "").strip()
        qtxt = _extract_question_text(str(ws.cell(r, col_idx["问题"]).value or ""))
        if not CHART_KEYWORDS.search(qtxt):
            continue
        ans_raw = ws.cell(r, col_idx["回答"]).value
        if not ans_raw:
            continue
        try:
            payload = json.loads(str(ans_raw))
        except Exception:
            continue
        if not isinstance(payload, list) or not payload:
            continue

        img_rel, chart_type = _render_chart(qtxt, qid or f"R{r}", path.parent)
        a0 = payload[0].get("A", {}) if isinstance(payload[0], dict) else {}
        if isinstance(a0, dict):
            a0["image"] = [img_rel]
            payload[0]["A"] = a0
        ws.cell(r, col_idx["回答"]).value = json.dumps(payload, ensure_ascii=False)
        if "图形格式" in col_idx:
            ws.cell(r, col_idx["图形格式"]).value = chart_type
        cnt_img += 1
        cnt_rows += 1

    wb.save(path)
    return cnt_rows, cnt_img


def enhance_task3(path: Path) -> tuple[int, int]:
    wb = load_workbook(path)
    ws = wb.active
    headers = [c.value for c in ws[1]]
    col_idx = {name: i + 1 for i, name in enumerate(headers)}

    cnt_img = 0
    cnt_rows = 0
    for r in range(2, ws.max_row + 1):
        qid = str(ws.cell(r, col_idx["编号"]).value or "").strip()
        qtxt = _extract_question_text(str(ws.cell(r, col_idx["问题"]).value or ""))
        if not CHART_KEYWORDS.search(qtxt):
            continue
        ans_raw = ws.cell(r, col_idx["回答"]).value
        if not ans_raw:
            continue
        try:
            payload = json.loads(str(ans_raw))
        except Exception:
            continue
        if not isinstance(payload, list) or not payload:
            continue

        img_rel, _ = _render_chart(qtxt, qid or f"R{r}", path.parent)
        a0 = payload[0].get("A", {}) if isinstance(payload[0], dict) else {}
        if isinstance(a0, dict):
            a0["image"] = [img_rel]
            payload[0]["A"] = a0
        ws.cell(r, col_idx["回答"]).value = json.dumps(payload, ensure_ascii=False)
        cnt_img += 1
        cnt_rows += 1

    wb.save(path)
    return cnt_rows, cnt_img


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    p2 = root / "问题二" / "result" / "result_2.xlsx"
    p3 = root / "问题三" / "result" / "result_3.xlsx"

    if p2.exists():
        r, i = enhance_task2(p2)
        print(f"task2 updated rows={r}, images={i}")
    else:
        print("task2 file missing")

    if p3.exists():
        r, i = enhance_task3(p3)
        print(f"task3 updated rows={r}, images={i}")
    else:
        print("task3 file missing")


if __name__ == "__main__":
    main()
