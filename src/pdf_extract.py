from __future__ import annotations

from pathlib import Path

import pdfplumber


# 章节定位：只用“标题级”关键词，避免把行标题（如“每股净资产”）误当成章节起点
SECTION_KEYWORDS: tuple[str, ...] = (
    "主要会计数据",
    "主要财务指标",
    "主要财务数据",
    "主要会计数据和财务指标",
    "主要会计数据及财务指标",
)

# 兼容旧接口：整页关键词扫描时，同时允许命中章节标题 + 常见行标题（用于兜底）
DEFAULT_KEYWORDS: tuple[str, ...] = SECTION_KEYWORDS + (
    "每股净资产",
    "每股经营活动产生的现金流量净额",
    "扣除非经常性损益后的加权平均净资产收益率",
    "加权平均净资产收益率（扣非）",
)


def extract_pages_containing_keyword(
    pdf_path: Path | str,
    keywords: tuple[str, ...] = DEFAULT_KEYWORDS,
    max_pages: int = 300,
) -> tuple[list[int], str]:
    """返回（命中页码列表从下标0开始, 拼接后的文本）。"""
    path = Path(pdf_path)
    hits: list[int] = []
    chunks: list[str] = []
    with pdfplumber.open(path) as pdf:
        n = min(len(pdf.pages), max_pages)
        for i in range(n):
            text = pdf.pages[i].extract_text() or ""
            if any(k in text for k in keywords):
                # 命中页通常是表格首页；顺带带上下一页，避免跨页导致漏列
                for j in (i, i + 1):
                    if j < n and j not in hits:
                        t2 = pdf.pages[j].extract_text() or ""
                        hits.append(j)
                        chunks.append(f"<!-- page_index={j} -->\n{t2}")
    return hits, "\n\n".join(chunks)


CORE_ROW_KEYWORDS: tuple[str, ...] = (
    "每股净资产",
    "每股收益",
    "稀释每股收益",
    "基本每股收益",
    "扣除非经常性损益后的加权平均净资产收益率",
    "加权平均净资产收益率（扣非）",
)

# 全文扫描：用于捕获“主要指标表附近没有行标题，但在股份变动/附注披露”等情况
FULLTEXT_HIT_KEYWORDS: tuple[str, ...] = (
    "每股净资产",
    "归属于上市公司股东的每股净资产",
    "每股经营活动产生的现金流量净额",
    "每股经营活动现金流量净额",
    "每股经营活动的现金流量",
    "扣除非经常性损益后的加权平均净资产收益率",
    "加权平均净资产收益率（扣非）",
    # 常见于年报末尾「补充资料」：用短标题命中，避免长句在 PDF 文本里被拆行导致匹配失败
    "净资产收益率及每股收益",
    "扣除非经常性损益后归属于公司普通股股东的净利润",
)


def extract_core_indicator_pages(
    pdf_path: Path | str,
    max_pages: int = 260,
    window_pages: int = 9,
    extra_hit_window_pages: int = 3,
    max_extra_hit_starts: int = 6,
) -> tuple[list[int], str]:
    """
    针对「主要会计数据/主要财务数据/主要财务指标」页的更强抽取：
    - 先尝试从表格单元格中查找行标题（避免整页文本抽取漏列/漏表）；
    - 命中后返回以命中页为起点的页窗文本。
    """
    path = Path(pdf_path)
    hits: list[int] = []
    chunks: list[str] = []
    with pdfplumber.open(path) as pdf:
        n = min(len(pdf.pages), max_pages)

        def page_text(i: int) -> str:
            return pdf.pages[i].extract_text() or ""

        def append_window(start: int, width: int) -> None:
            for j in range(start, min(n, start + width)):
                if j in hits:
                    continue
                hits.append(j)
                chunks.append(f"<!-- page_index={j} -->\n{page_text(j)}")

        # 1) 找到「主要会计数据/主要财务指标」章节起始页（尽量靠前）
        section_start: int | None = None
        for i in range(n):
            t = page_text(i)
            if any(k in t for k in SECTION_KEYWORDS):
                section_start = i
                break

        # 2) 表格单元格命中（优先）：命中后从该页开始取窗口
        if section_start is not None:
            for i in range(section_start, min(n, section_start + 25)):
                page = pdf.pages[i]
                tables = page.extract_tables() or []
                found = False
                for tbl in tables:
                    for row in tbl or []:
                        for cell in row or []:
                            if not cell:
                                continue
                            s = str(cell)
                            if any(k in s for k in CORE_ROW_KEYWORDS):
                                found = True
                                break
                        if found:
                            break
                    if found:
                        break
                if found:
                    append_window(i, window_pages)
                    break

        # 3) 若仍未命中表格，但找到了章节起始页：直接取一个更宽的窗口（覆盖跨页/换行）
        if not hits and section_start is not None:
            append_window(section_start, window_pages)

        # 4) 回退：整页关键词命中（旧策略）
        if not hits:
            for i in range(n):
                t = page_text(i)
                if any(k in t for k in DEFAULT_KEYWORDS):
                    append_window(i, window_pages)
                    break

        # 5) 全文补充命中：很多报告把“每股净资产/扣非加权ROE”写在股份变动说明、附注或后续表格页
        base_pages = set(hits)
        extra_starts: list[int] = []
        for i in range(n):
            t = page_text(i)
            compact = "".join(t.split())
            if any(k in compact for k in FULLTEXT_HIT_KEYWORDS):
                extra_starts.append(i)

        # 去重 + 限制数量：优先靠前的命中页（通常更贴近主表/说明）
        seen: set[int] = set()
        picked: list[int] = []
        for i in sorted(extra_starts):
            if i in seen:
                continue
            seen.add(i)
            picked.append(i)
            if len(picked) >= max_extra_hit_starts:
                break

        for i in picked:
            # 若该页已经被章节窗口覆盖，则跳过，控制上下文长度
            if any((j in base_pages) for j in range(i, min(n, i + extra_hit_window_pages))):
                continue
            append_window(i, extra_hit_window_pages)

    return hits, "\n\n".join(chunks)
