from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(slots=True)
class SemanticNormalization:
    applies: bool = False
    metric: str | None = None
    company_scope: str | None = None
    value_operator: str | None = None
    value_threshold: float | None = None
    normalized_question: str | None = None
    rationale: str | None = None
    source: str = "llm"
    confidence: float = 0.0


class SemanticNormalizer:
    def __init__(self, llm_agent: Any | None = None) -> None:
        self.llm_agent = llm_agent

    def normalize(self, question: str, state: Any | None = None) -> SemanticNormalization | None:
        if self.llm_agent is None:
            return None

        try:
            normalized = self.llm_agent.normalize_semantics(question, state)
        except Exception:
            return None

        if not normalized or not normalized.applies:
            return None
        return normalized
