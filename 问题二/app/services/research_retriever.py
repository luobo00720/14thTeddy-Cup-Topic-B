from __future__ import annotations

import json
import re
from pathlib import Path

from app.models.contracts import ResearchEvidence


class ResearchRetriever:
    def __init__(self, manifest_path: Path) -> None:
        self.manifest_path = manifest_path

    def search(self, question: str, top_k: int = 3) -> list[ResearchEvidence]:
        if not self.manifest_path.exists():
            return []

        query_terms = self._query_terms(question)
        if not query_terms:
            return []

        scored: list[tuple[float, ResearchEvidence]] = []
        with self.manifest_path.open("r", encoding="utf-8") as handle:
            for line in handle:
                record = json.loads(line)
                haystack = self._normalize(
                    " ".join(
                        [
                            str(record.get("title", "")),
                            str(record.get("summary", "")),
                            str(record.get("text", "")),
                            str(record.get("company_name", "")),
                            str(record.get("industry_name", "")),
                            str(record.get("keywords", "")),
                        ]
                    )
                )
                score = self._score(query_terms, haystack, record)
                if score <= 0:
                    continue
                evidence_text = self._best_excerpt(record, query_terms)
                scored.append(
                    (
                        score,
                        ResearchEvidence(
                            paper_path=record.get("paper_path", ""),
                            text=evidence_text,
                            paper_image=record.get("paper_image"),
                            score=score,
                            company_name=record.get("company_name") or None,
                        ),
                    )
                )

        scored.sort(key=lambda item: item[0], reverse=True)
        deduped: list[ResearchEvidence] = []
        seen: set[tuple[str, str]] = set()
        for _, evidence in scored:
            key = (evidence.paper_path, evidence.text[:80])
            if key in seen:
                continue
            seen.add(key)
            deduped.append(evidence)
            if len(deduped) >= top_k:
                break
        return deduped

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

    def _score(self, query_terms: set[str], haystack: str, record: dict) -> float:
        score = 0.0
        title = self._normalize(str(record.get("title", "")))
        company = self._normalize(str(record.get("company_name", "")))
        industry = self._normalize(str(record.get("industry_name", "")))
        for term in query_terms:
            if term in title:
                score += 5.0
            if company and term in company:
                score += 4.0
            if industry and term in industry:
                score += 3.0
            if term in haystack:
                score += 1.0 if len(term) <= 2 else 2.0
        return score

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
