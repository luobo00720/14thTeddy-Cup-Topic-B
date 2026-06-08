from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Any


class ResearchKnowledgeBaseBuilder:
    """Build a lightweight, offline research manifest for task 3."""

    CHUNK_SIZE = 650
    CHUNK_OVERLAP = 90

    def build_manifest(self, research_dir: Path, output_path: Path) -> int:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        metadata = self._load_metadata(research_dir)
        records: list[dict[str, Any]] = []
        count = 0
        with output_path.open("w", encoding="utf-8") as handle:
            for path in sorted(research_dir.rglob("*")):
                if path.suffix.lower() not in {".pdf", ".txt", ".md"}:
                    continue
                doc_meta = metadata.get(path.stem, {})
                text = self._extract_text(path)
                chunks = self._split_chunks(text) or [self._fallback_summary(path, doc_meta)]
                for chunk_index, chunk in enumerate(chunks, start=1):
                    summary = self._summarize(chunk)
                    record = {
                        "document_id": path.stem,
                        "chunk_id": chunk_index,
                        "global_chunk_id": count + 1,
                        "paper_path": self._normalize_path(path, research_dir),
                        "absolute_path": str(path),
                        "title": doc_meta.get("title") or path.stem,
                        "summary": summary,
                        "text": chunk,
                        "section_type": self._section_type(chunk),
                        "anchors": self._anchors(path, doc_meta, chunk),
                        "company_name": doc_meta.get("stockName", ""),
                        "stock_code": doc_meta.get("stockCode", ""),
                        "industry_name": doc_meta.get("industryName") or doc_meta.get("indvInduName", ""),
                        "org_name": doc_meta.get("orgSName") or doc_meta.get("orgName", ""),
                        "publish_date": doc_meta.get("publishDate", ""),
                        "rating": doc_meta.get("emRatingName") or doc_meta.get("sRatingName", ""),
                        "keywords": self._keywords(path, doc_meta, chunk),
                        "paper_image": self._guess_paper_image(chunk),
                    }
                    handle.write(json.dumps(record, ensure_ascii=False) + "\n")
                    records.append(record)
                    count += 1
        self._write_sqlite_index(records, output_path.with_name("research_chunks.sqlite"))
        return count

    def _load_metadata(self, research_dir: Path) -> dict[str, dict[str, str]]:
        metadata: dict[str, dict[str, str]] = {}
        for filename in ("个股_研报信息.xlsx", "行业_研报信息.xlsx"):
            path = research_dir / filename
            if not path.exists():
                continue
            try:
                from openpyxl import load_workbook
            except ImportError:
                continue
            workbook = load_workbook(path, data_only=True)
            sheet = workbook[workbook.sheetnames[0]]
            rows = list(sheet.iter_rows(values_only=True))
            if not rows:
                continue
            headers = [str(item or "").strip() for item in rows[0]]
            for row in rows[1:]:
                record = {
                    headers[index]: self._cell_to_text(value)
                    for index, value in enumerate(row)
                    if index < len(headers) and headers[index]
                }
                title = record.get("title", "").strip()
                if title:
                    metadata[title] = record
        return metadata

    def _extract_text(self, path: Path) -> str:
        suffix = path.suffix.lower()
        if suffix in {".txt", ".md"}:
            return path.read_text(encoding="utf-8", errors="ignore")
        if suffix == ".pdf":
            try:
                from pypdf import PdfReader
            except ImportError:
                return ""
            try:
                reader = PdfReader(str(path))
                return "\n".join(page.extract_text() or "" for page in reader.pages)
            except Exception:
                return ""
        return ""

    def _split_chunks(self, text: str) -> list[str]:
        clean = self._clean_text(text)
        if not clean:
            return []
        sections = self._split_sections(clean)
        chunks: list[str] = []
        for section in sections:
            start = 0
            while start < len(section):
                end = min(start + self.CHUNK_SIZE, len(section))
                chunks.append(section[start:end].strip())
                if end == len(section):
                    break
                start = max(end - self.CHUNK_OVERLAP, start + 1)
        return [chunk for chunk in chunks if chunk]

    def _split_sections(self, text: str) -> list[str]:
        # Borrowed from the reference RAG design: split by local structure first,
        # then chunk inside each section to avoid mixing unrelated evidence.
        section_markers = re.compile(r"(?=(?:#{1,4}\s+|[一二三四五六七八九十]+[、.．]|图表\s*\d+[：:]))")
        raw_sections = [item.strip() for item in section_markers.split(text) if item.strip()]
        if len(raw_sections) <= 1:
            raw_sections = [item.strip() for item in re.split(r"(?<=[。！？；])\s+", text) if item.strip()]

        sections: list[str] = []
        buffer = ""
        for item in raw_sections:
            if len(buffer) + len(item) < self.CHUNK_SIZE:
                buffer = f"{buffer} {item}".strip()
            else:
                if buffer:
                    sections.append(buffer)
                buffer = item
        if buffer:
            sections.append(buffer)
        return sections or [text]

    def _fallback_summary(self, path: Path, metadata: dict[str, str]) -> str:
        pieces = [
            metadata.get("title") or path.stem,
            metadata.get("stockName", ""),
            metadata.get("industryName") or metadata.get("indvInduName", ""),
            metadata.get("orgSName") or metadata.get("orgName", ""),
            metadata.get("emRatingName") or metadata.get("sRatingName", ""),
        ]
        return "；".join(item for item in pieces if item)

    def _summarize(self, text: str) -> str:
        sentences = re.split(r"(?<=[。！？；])", text)
        selected = "".join(sentence for sentence in sentences[:3]).strip()
        if not selected:
            selected = text[:220]
        return selected[:320]

    def _keywords(self, path: Path, metadata: dict[str, str], text: str) -> list[str]:
        tokens = {
            path.stem,
            metadata.get("title", ""),
            metadata.get("stockName", ""),
            metadata.get("stockCode", ""),
            metadata.get("industryName", ""),
            metadata.get("indvInduName", ""),
            metadata.get("orgSName", ""),
            metadata.get("emRatingName", ""),
            metadata.get("sRatingName", ""),
        }
        for phrase in re.findall(r"[\u4e00-\u9fa5A-Za-z0-9]{2,12}", text[:1200]):
            if phrase in {"证券研究报告", "请务必阅读正文之后的"}:
                continue
            if any(marker in phrase for marker in ("医保", "中药", "收入", "利润", "增长", "产品", "创新药")):
                tokens.add(phrase)
        return sorted(token for token in tokens if token)

    def _anchors(self, path: Path, metadata: dict[str, str], text: str) -> list[str]:
        anchors = {
            metadata.get("stockName", ""),
            metadata.get("stockCode", ""),
            metadata.get("industryName", ""),
            metadata.get("indvInduName", ""),
            path.stem,
        }
        for pattern in (
            r"[\u4e00-\u9fa5A-Za-z0-9]{2,16}(?:股份|集团|医药|科技|药业|控股)",
            r"(?:医保目录|中成药|创新药|主营业务收入|营业总收入|净利润|利润总额|销售额|同比|环比|增长|下降)",
        ):
            anchors.update(re.findall(pattern, text[:1600]))
        return sorted(item for item in anchors if item)

    def _section_type(self, text: str) -> str:
        if re.search(r"图表\s*\d+[：:]", text):
            return "figure"
        if any(token in text for token in ("投资建议", "盈利预测", "风险提示", "评级")):
            return "analysis"
        if any(token in text for token in ("收入", "利润", "同比", "环比", "增长", "下降")):
            return "financial"
        return "main"

    def _guess_paper_image(self, text: str) -> str | None:
        match = re.search(r"(图表\s*\d+[：:][^\n。；]{4,60})", text)
        return match.group(1).strip() if match else None

    @staticmethod
    def _clean_text(text: str) -> str:
        text = re.sub(r"\s+", " ", text)
        text = re.sub(r"请务必阅读正文之后的.*?声明", "", text)
        return text.strip()

    @staticmethod
    def _cell_to_text(value: Any) -> str:
        if value is None:
            return ""
        return str(value).strip()

    @staticmethod
    def _normalize_path(path: Path, research_dir: Path) -> str:
        try:
            return "./" + path.relative_to(research_dir.parent).as_posix()
        except ValueError:
            return str(path)

    def _write_sqlite_index(self, records: list[dict[str, Any]], sqlite_path: Path) -> None:
        sqlite_path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(sqlite_path) as conn:
            conn.execute("DROP TABLE IF EXISTS chunks")
            conn.execute(
                """
                CREATE TABLE chunks (
                    global_chunk_id INTEGER PRIMARY KEY,
                    document_id TEXT NOT NULL,
                    chunk_id INTEGER NOT NULL,
                    paper_path TEXT NOT NULL,
                    title TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    text TEXT NOT NULL,
                    section_type TEXT NOT NULL,
                    anchors TEXT NOT NULL,
                    keywords TEXT NOT NULL,
                    company_name TEXT,
                    stock_code TEXT,
                    industry_name TEXT,
                    publish_date TEXT,
                    paper_image TEXT
                )
                """
            )
            conn.executemany(
                """
                INSERT INTO chunks (
                    global_chunk_id, document_id, chunk_id, paper_path, title, summary,
                    text, section_type, anchors, keywords, company_name, stock_code,
                    industry_name, publish_date, paper_image
                ) VALUES (
                    :global_chunk_id, :document_id, :chunk_id, :paper_path, :title, :summary,
                    :text, :section_type, :anchors_json, :keywords_json, :company_name,
                    :stock_code, :industry_name, :publish_date, :paper_image
                )
                """,
                [
                    {
                        **record,
                        "anchors_json": json.dumps(record.get("anchors", []), ensure_ascii=False),
                        "keywords_json": json.dumps(record.get("keywords", []), ensure_ascii=False),
                    }
                    for record in records
                ],
            )
            conn.execute("CREATE INDEX idx_chunks_document ON chunks(document_id)")
            conn.execute("CREATE INDEX idx_chunks_company ON chunks(company_name)")
            conn.execute("CREATE INDEX idx_chunks_industry ON chunks(industry_name)")
            conn.commit()
