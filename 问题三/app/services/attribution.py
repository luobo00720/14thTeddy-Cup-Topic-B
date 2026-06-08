from __future__ import annotations

from app.models.contracts import ResearchEvidence


class AttributionService:
    def build_trace(self, sql: str | None, rationale: list[str], evidence: list[ResearchEvidence]) -> list[str]:
        trace = []
        trace.extend(rationale)
        if sql:
            trace.append("已生成结构化 SQL 查询")
        if evidence:
            trace.append(f"已引入 {len(evidence)} 条研报证据")
            for index, item in enumerate(evidence[:3], start=1):
                snippet = item.text.replace("\n", " ")[:120]
                trace.append(f"研报证据{index}: {item.paper_path}；score={item.score:.1f}；{snippet}")
        return trace
