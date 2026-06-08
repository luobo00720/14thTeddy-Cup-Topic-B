from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any


class ResearchKnowledgeBaseBuilder:
    """Build a lightweight, offline research manifest for task 3."""

    CHUNK_SIZE = 650
    CHUNK_OVERLAP = 90

    def build_manifest(self, research_dir: Path, output_path: Path) -> int:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        metadata = self._load_metadata(research_dir)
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
                        "paper_path": self._normalize_path(path, research_dir),
                        "absolute_path": str(path),
                        "title": doc_meta.get("title") or path.stem,
                        "summary": summary,
                        "text": chunk,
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
                    count += 1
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
        chunks: list[str] = []
        start = 0
        while start < len(clean):
            end = min(start + self.CHUNK_SIZE, len(clean))
            chunks.append(clean[start:end].strip())
            if end == len(clean):
                break
            start = max(end - self.CHUNK_OVERLAP, start + 1)
        return [chunk for chunk in chunks if chunk]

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
