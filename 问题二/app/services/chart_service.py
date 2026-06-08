from __future__ import annotations

from pathlib import Path
from typing import Any

from app.models.contracts import ChartArtifact


class ChartService:
    def __init__(self, result_dir: Path) -> None:
        self.result_dir = result_dir
        self.result_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _safe_number(value: Any) -> float | None:
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _format_cell(value: Any, max_length: int = 24) -> str:
        if value is None:
            text = ""
        elif isinstance(value, float):
            text = f"{value:.4g}"
        else:
            text = str(value)
        return text if len(text) <= max_length else f"{text[: max_length - 1]}..."

    @staticmethod
    def _select_chart_type(chart_type_hint: str | None, keys: list[str]) -> str:
        if chart_type_hint in {"line", "bar", "pie", "table"}:
            return chart_type_hint
        if len(keys) < 2:
            return "table"
        x_key = keys[0].lower()
        if "period" in x_key or "date" in x_key or "时间" in keys[0] or "期间" in keys[0]:
            return "line"
        return "bar"

    @staticmethod
    def _configure_chinese_font(plt: Any) -> None:
        from matplotlib import font_manager

        font_files = [
            ("Microsoft YaHei", Path("C:/Windows/Fonts/msyh.ttc")),
            ("Microsoft YaHei", Path("C:/Windows/Fonts/msyh.ttf")),
            ("SimHei", Path("C:/Windows/Fonts/simhei.ttf")),
            ("SimSun", Path("C:/Windows/Fonts/simsun.ttc")),
        ]
        for font_name, font_path in font_files:
            if font_path.exists():
                font_manager.fontManager.addfont(str(font_path))
                plt.rcParams["font.sans-serif"] = [font_name]
                plt.rcParams["axes.unicode_minus"] = False
                return

        candidates = [
            "Microsoft YaHei",
            "SimHei",
            "SimSun",
            "Noto Sans CJK SC",
            "Source Han Sans SC",
            "WenQuanYi Micro Hei",
            "PingFang SC",
            "Heiti SC",
            "Arial Unicode MS",
        ]
        available_fonts = {font.name for font in font_manager.fontManager.ttflist}
        for font_name in candidates:
            if font_name in available_fonts:
                plt.rcParams["font.sans-serif"] = [font_name]
                break
        plt.rcParams["axes.unicode_minus"] = False

    def maybe_render(
        self,
        question_id: str,
        rows: list[dict[str, Any]],
        chart_needed: bool,
        chart_type_hint: str | None = None,
        sequence: int = 1,
    ) -> list[ChartArtifact]:
        if not chart_needed or not rows:
            return []

        try:
            import matplotlib
            matplotlib.use("Agg", force=True)
            import matplotlib.pyplot as plt
        except ImportError:
            return []
        self._configure_chinese_font(plt)

        keys = list(rows[0].keys())
        if not keys:
            return []

        chart_type = self._select_chart_type(chart_type_hint, keys)
        output_path = self.result_dir / f"{question_id}_{sequence}.jpg"

        if chart_type == "table" or len(keys) < 2:
            chart_type = "table"
            fig, ax = self._render_table(plt, rows, keys)
        else:
            x_key, y_key = keys[0], keys[1]
            x_values = [row.get(x_key) for row in rows]
            y_values = [row.get(y_key) for row in rows]
            numeric_y = [self._safe_number(value) for value in y_values]

            fig, ax = plt.subplots(figsize=(8, 4.5))
            if chart_type == "pie":
                pie_items = [
                    (label, value)
                    for label, value in zip(x_values, numeric_y, strict=False)
                    if value is not None and value >= 0
                ]
                if not pie_items or sum(value for _, value in pie_items) <= 0:
                    plt.close(fig)
                    chart_type = "table"
                    fig, ax = self._render_table(plt, rows, keys)
                else:
                    labels, values = zip(*pie_items, strict=False)
                    ax.pie(values, labels=labels, autopct="%1.1f%%")
                    ax.set_title(f"{y_key} 占比")
            else:
                chart_items = [
                    (label, value)
                    for label, value in zip(x_values, numeric_y, strict=False)
                    if value is not None
                ]
                if not chart_items:
                    plt.close(fig)
                    chart_type = "table"
                    fig, ax = self._render_table(plt, rows, keys)
                else:
                    labels, values = zip(*chart_items, strict=False)
                    if chart_type == "line":
                        ax.plot(labels, values, marker="o")
                    else:
                        chart_type = "bar"
                        ax.bar(labels, values)

            if chart_type != "pie" and chart_type != "table":
                ax.set_title(f"{y_key} 可视化结果")
                ax.set_xlabel(x_key)
                ax.set_ylabel(y_key)
                ax.tick_params(axis="x", rotation=25)
        fig.tight_layout()
        fig.savefig(output_path, dpi=200)
        plt.close(fig)

        return [
            ChartArtifact(
                chart_type=chart_type,
                relative_path=f"./result/{output_path.name}",
                title="查询结果表格" if chart_type == "table" else f"{keys[1]} 可视化结果",
            )
        ]

    def _render_table(self, plt: Any, rows: list[dict[str, Any]], keys: list[str]):
        display_rows = rows[:30]
        cell_text = [[self._format_cell(row.get(key)) for key in keys] for row in display_rows]
        if len(rows) > len(display_rows):
            cell_text.append(["..." for _ in keys])

        fig_width = min(max(2.2 * max(len(keys), 1), 7), 18)
        fig_height = min(max(1.8 + 0.35 * max(len(cell_text), 1), 2.8), 14)
        fig, ax = plt.subplots(figsize=(fig_width, fig_height))
        ax.axis("off")
        ax.set_title("查询结果表格", pad=12)

        table = ax.table(
            cellText=cell_text,
            colLabels=keys,
            loc="center",
            cellLoc="center",
            colLoc="center",
        )
        table.auto_set_font_size(False)
        table.set_fontsize(9)
        table.scale(1, 1.25)
        return fig, ax
