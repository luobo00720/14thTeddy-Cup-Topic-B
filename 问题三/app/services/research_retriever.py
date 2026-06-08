from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Any

from app.models.contracts import ResearchEvidence


class ResearchRetriever:
    def __init__(self, manifest_path: Path) -> None:
        self.manifest_path = manifest_path
        self.sqlite_path = manifest_path.with_name("research_chunks.sqlite")

    def search(self, question: str, top_k: int = 3) -> list[ResearchEvidence]:
        if not self.manifest_path.exists() and not self.sqlite_path.exists():
            return []

        rewritten_queries = self._rewrite_queries(question)
        query_terms = set().union(*(self._query_terms(item) for item in rewritten_queries))
        anchors = self._extract_anchors(question)
        if not query_terms and not anchors:
            return []

        scored: list[tuple[float, ResearchEvidence, str]] = []
        for record in self._iter_records():
            haystack = self._normalize(
                " ".join(
                    [
                        str(record.get("title", "")),
                        str(record.get("summary", "")),
                        str(record.get("text", "")),
                        str(record.get("company_name", "")),
                        str(record.get("industry_name", "")),
                        str(record.get("keywords", "")),
                        str(record.get("anchors", "")),
                    ]
                )
            )
            score = self._score(query_terms, anchors, haystack, record)
            if score <= 0:
                continue
            evidence_text = self._best_excerpt(record, query_terms | anchors)
            scored.append(
                (
                    score,
                    ResearchEvidence(
                        paper_path=str(record.get("paper_path", "")),
                        text=evidence_text,
                        paper_image=record.get("paper_image") or None,
                        score=score,
                        company_name=record.get("company_name") or None,
                    ),
                    str(record.get("document_id") or record.get("paper_path") or ""),
                )
            )

        scored.sort(key=lambda item: item[0], reverse=True)
        return self._dedupe(scored, top_k)

    def _iter_records(self) -> list[dict[str, Any]]:
        if self.sqlite_path.exists():
            try:
                with sqlite3.connect(self.sqlite_path) as conn:
                    conn.row_factory = sqlite3.Row
                    rows = conn.execute(
                        """
                        SELECT global_chunk_id, document_id, chunk_id, paper_path, title,
                               summary, text, section_type, anchors, keywords, company_name,
                               stock_code, industry_name, publish_date, paper_image
                        FROM chunks
                        """
                    ).fetchall()
                return [self._decode_sqlite_record(dict(row)) for row in rows]
            except sqlite3.Error:
                pass

        if not self.manifest_path.exists():
            return []
        records: list[dict[str, Any]] = []
        with self.manifest_path.open("r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                records.append(json.loads(line))
        return records

    def _decode_sqlite_record(self, record: dict[str, Any]) -> dict[str, Any]:
        for key in ("anchors", "keywords"):
            value = record.get(key)
            if isinstance(value, str):
                try:
                    record[key] = json.loads(value)
                except json.JSONDecodeError:
                    record[key] = [value]
        return record

    def _dedupe(
        self,
        scored: list[tuple[float, ResearchEvidence, str]],
        top_k: int,
    ) -> list[ResearchEvidence]:
        if not scored:
            return []
        best_score = scored[0][0]
        min_score = max(8.0, best_score * 0.2)
        deduped: list[ResearchEvidence] = []
        seen: set[tuple[str, str]] = set()
        per_document: dict[str, int] = {}
        for score, evidence, document_id in scored:
            if score < min_score:
                continue
            key = (evidence.paper_path, evidence.text[:80])
            if key in seen:
                continue
            if per_document.get(document_id, 0) >= 2:
                continue
            seen.add(key)
            per_document[document_id] = per_document.get(document_id, 0) + 1
            deduped.append(evidence)
            if len(deduped) >= top_k:
                break
        return deduped

    def _rewrite_queries(self, question: str) -> list[str]:
        rewrites = [question]
        if any(token in question for token in ("原因", "为什么", "上升", "下降", "增长")):
            rewrites.extend(
                [
                    f"{question} 驱动因素 经营原因 行业变化",
                    f"{question} 收入 利润 产品 渠道 并购",
                ]
            )
        if any(token in question for token in ("医保目录", "新增", "中药产品")):
            rewrites.extend([f"{question} 国家医保局 中成药 独家品种", f"{question} 图表 产品清单"])
        if any(token in question for token in ("同比", "环比", "趋势", "变化")):
            rewrites.append(f"{question} 财务表现 增速 预测")

        unique: list[str] = []
        seen: set[str] = set()
        for item in rewrites:
            normalized = self._normalize(item)
            if normalized in seen:
                continue
            seen.add(normalized)
            unique.append(item)
        return unique[:5]

    def _query_terms(self, question: str) -> set[str]:
        normalized = self._normalize(question)
        terms = set(re.findall(r"[A-Za-z0-9]+|[\u4e00-\u9fa5]{2,12}", normalized))
        domain_terms = {
            token
            for token in ("医保目录", "中药", "产品", "收入", "利润", "同比", "增长", "上升", "原因", "行业", "研报")
            if token in normalized
        }
        terms.update(domain_terms)
        for length in (2, 3, 4):
            for index in range(0, max(len(normalized) - length + 1, 0)):
                token = normalized[index : index + length]
                if re.fullmatch(r"[\u4e00-\u9fa5]+", token):
                    terms.add(token)
        return {term for term in terms if term and term not in {"什么", "哪些", "情况", "进行", "可视化"}}

    def _extract_anchors(self, question: str) -> set[str]:
        anchors = set()
        for pattern in (
            r"[\u4e00-\u9fa5A-Za-z0-9]{2,16}(?:股份|集团|医药|科技|药业|控股)",
            r"(?:医保目录|中成药|创新药|主营业务收入|营业总收入|净利润|利润总额|销售额|同比|环比|增长|下降)",
            r"\d{6}",
        ):
            anchors.update(re.findall(pattern, question))
        return {self._normalize(anchor) for anchor in anchors if anchor}

    def _score(self, query_terms: set[str], anchors: set[str], haystack: str, record: dict) -> float:
        score = 0.0
        title = self._normalize(str(record.get("title", "")))
        company = self._normalize(str(record.get("company_name", "")))
        industry = self._normalize(str(record.get("industry_name", "")))
        section_type = str(record.get("section_type", "main"))
        record_anchors = {self._normalize(str(item)) for item in self._as_list(record.get("anchors"))}
        record_keywords = {self._normalize(str(item)) for item in self._as_list(record.get("keywords"))}
        for term in query_terms:
            if term in title:
                score += 5.0
            if company and term in company:
                score += 4.0
            if industry and term in industry:
                score += 3.0
            if term in record_keywords:
                score += 2.5
            if term in haystack:
                score += 1.0 if len(term) <= 2 else 2.0

        anchor_hits = sum(1 for anchor in anchors if anchor and (anchor in haystack or anchor in record_anchors))
        if anchors:
            score += anchor_hits * 4.0
            if anchor_hits == 0:
                score -= 3.0

        score += self._structure_bonus(section_type, haystack)
        return score

    def _structure_bonus(self, section_type: str, haystack: str) -> float:
        bonus = 0.0
        if section_type in {"figure", "financial", "analysis"}:
            bonus += 1.2
        if any(token in haystack for token in ("图表", "来源", "投资建议", "盈利预测")):
            bonus += 0.8
        if any(token in haystack for token in ("风险提示", "免责声明")):
            bonus -= 1.0
        return bonus

    def _best_excerpt(self, record: dict, query_terms: set[str]) -> str:
        text = str(record.get("text") or record.get("summary") or "")
        title = str(record.get("title") or "")
        sentences = [
            sentence.strip()
            for sentence in re.split(r"(?<=[。！？；])", text)
            if sentence.strip()
        ]
        if not sentences:
            sentences = [str(record.get("summary") or text).strip()]

        ranked: list[tuple[int, str]] = []
        for sentence in sentences:
            normalized = self._normalize(sentence)
            hits = sum(1 for term in query_terms if term in normalized)
            ranked.append((hits, sentence))
        ranked.sort(key=lambda item: (item[0], len(item[1])), reverse=True)
        excerpt = " ".join(sentence for hits, sentence in ranked[:2] if hits > 0)
        if not excerpt:
            excerpt = str(record.get("summary") or text[:260])
        prefix = f"【{title}】" if title else ""
        return (prefix + excerpt)[:420]

    def _as_list(self, value: Any) -> list[Any]:
        if value is None:
            return []
        if isinstance(value, list):
            return value
        if isinstance(value, tuple):
            return list(value)
        return [value]

    @staticmethod
    def _normalize(text: str) -> str:
        return (
            text.replace("，", "")
            .replace("。", "")
            .replace("？", "")
            .replace("：", "")
            .replace(" ", "")
            .lower()
        )
