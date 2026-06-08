from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable

from app.models.contracts import IntentDecision, IntentType, QuerySlots, SessionState
from app.repositories.financial_repository import FORMAL_METRICS
from app.services.semantic_normalizer import SemanticNormalization
from app.utils.periods import parse_period_expression


COMPANY_PATTERN = re.compile(r"([\u4e00-\u9fa5A-Za-z0-9]{2,16}(?:股份|集团|银行|医药|科技|能源|电子|证券|保险|汽车|控股))")
FOLLOW_UP_HINTS = (
    "它",
    "这个",
    "上述",
    "刚才",
    "前面",
    "那个",
    "第三季度的",
    "这个季度",
    "那家",
    "原因",
    "为什么",
    "上升",
    "下降",
    "增长",
    "减少",
    "同期",
    "相比",
    "对比",
    "这些企业",
)
METRIC_REWRITE_RULES: tuple[tuple[str, str], ...] = (
    ("研究与开发的费用", "研发费用"),
    ("研究与开发费用", "研发费用"),
    ("研究开发费用", "研发费用"),
    ("研发支出", "研发费用"),
    ("归母净利润", "净利润"),
    ("销售额", "主营业务收入"),
    ("营业收入", "营业总收入"),
)
GENERIC_METRIC_TOKENS = ("利润", "收入", "费用", "现金流", "资产", "负债", "收益", "毛利率", "净利率")
GENERIC_METRIC_FALLBACKS: tuple[tuple[str, str], ...] = (
    ("净利润", "净利润"),
    ("利润总额", "利润总额"),
    ("利润", "利润总额"),
    ("毛利率", "毛利率"),
    ("主营业务收入", "主营业务收入"),
    ("营业总收入", "营业总收入"),
    ("收入", "营业总收入"),
    ("研发费用", "研发费用"),
    ("费用", "研发费用"),
    ("经营活动现金流", "经营活动现金流净额"),
    ("现金流", "净现金流"),
    ("总资产", "总资产"),
    ("资产", "总资产"),
    ("总负债", "总负债"),
    ("负债", "总负债"),
)
QUERY_MAIN_HINTS = (
    "请查询",
    "查询",
    "请查",
    "查一下",
    "查下",
    "查看",
    "统计",
    "列出",
    "展示",
    "给出",
    "帮我看",
    "看看",
)
QUERY_FOCUS_TAIL_HINTS = (
    "并结合",
    "并参考",
    "并说明",
    "并解释",
    "结合研报",
    "参考研报",
    "研报解释",
)
_METRIC_CONTEXT_TRIM = " ，。；：,:;!?？！\"'“”‘’()（）"


@dataclass(slots=True)
class MetricAnchorBundle:
    company: str | None
    report_period: str | None
    raw_period_text: str | None
    period_range_start: int | None
    period_range_end: int | None
    period_range_report_period: str | None
    raw_period_range_text: str | None
    primary_metric_phrases: list[str]
    evidence_metric_phrases: list[str]
    metric_phrases: list[str]
    explicit_metric: bool


@dataclass(slots=True)
class MetricCandidate:
    canonical_name: str
    original_phrase: str
    normalized_phrase: str
    matched_alias: str
    base_score: int
    topic_gate_score: int
    intent_structure_bonus: int
    query_focus_bonus: int
    evidence_penalty: int
    conflict_penalty: int
    score: int
    match_type: str
    score_reasons: list[str]


@dataclass(slots=True)
class MetricPhraseRewrite:
    original_phrase: str
    normalized_phrase: str
    changed: bool


def extract_metric_anchors(question: str, context: SessionState | None) -> MetricAnchorBundle:
    period = parse_period_expression(question)
    primary_text, evidence_segments = _extract_metric_regions(question)
    primary_metric_phrases = _collect_metric_phrases(primary_text)
    evidence_metric_phrases: list[str] = []
    for segment in evidence_segments:
        for phrase in _collect_metric_phrases(segment):
            if phrase not in evidence_metric_phrases:
                evidence_metric_phrases.append(phrase)

    metric_phrases = list(primary_metric_phrases)
    for phrase in evidence_metric_phrases:
        if phrase not in metric_phrases:
            metric_phrases.append(phrase)

    company = _extract_company_anchor(question, period.raw_period_text or period.raw_period_range_text, metric_phrases, context)
    explicit_metric = bool(metric_phrases)
    return MetricAnchorBundle(
        company=company,
        report_period=period.report_period,
        raw_period_text=period.raw_period_text,
        period_range_start=period.period_range_start,
        period_range_end=period.period_range_end,
        period_range_report_period=period.period_range_report_period,
        raw_period_range_text=period.raw_period_range_text,
        primary_metric_phrases=primary_metric_phrases,
        evidence_metric_phrases=evidence_metric_phrases,
        metric_phrases=metric_phrases,
        explicit_metric=explicit_metric,
    )


def rewrite_metric_phrases(metric_phrases: list[str]) -> list[MetricPhraseRewrite]:
    rewritten: list[MetricPhraseRewrite] = []
    seen_pairs: set[tuple[str, str]] = set()
    for phrase in metric_phrases:
        normalized = phrase
        for source, target in METRIC_REWRITE_RULES:
            if source == normalized:
                normalized = target
                break
        pair = (phrase, normalized)
        if pair in seen_pairs:
            continue
        seen_pairs.add(pair)
        rewritten.append(
            MetricPhraseRewrite(
                original_phrase=phrase,
                normalized_phrase=normalized,
                changed=phrase != normalized,
            )
        )
    return rewritten


def recall_metric_candidates(
    metric_phrases: list[MetricPhraseRewrite],
    metric_dict: dict[str, object],
) -> list[MetricCandidate]:
    candidates: list[MetricCandidate] = []
    for definition in metric_dict.values():
        phrases = [definition.canonical_name, *definition.aliases]
        for rewrite in metric_phrases:
            candidate_phrase = rewrite.normalized_phrase
            for alias in phrases:
                if not alias:
                    continue
                if candidate_phrase == alias:
                    score = 5 if candidate_phrase == definition.canonical_name else 4
                    match_type = "exact_phrase"
                elif candidate_phrase in alias or alias in candidate_phrase:
                    score = 3
                    match_type = "long_alias"
                elif alias in GENERIC_METRIC_TOKENS and alias in candidate_phrase:
                    score = 1
                    match_type = "generic_substring"
                else:
                    continue

                candidates.append(
                    MetricCandidate(
                        canonical_name=definition.canonical_name,
                        original_phrase=rewrite.original_phrase,
                        normalized_phrase=rewrite.normalized_phrase,
                        matched_alias=alias,
                        base_score=score,
                        topic_gate_score=0,
                        intent_structure_bonus=0,
                        query_focus_bonus=0,
                        evidence_penalty=0,
                        conflict_penalty=0,
                        score=score,
                        match_type=match_type,
                        score_reasons=[_match_type_reason(match_type, alias)],
                    )
                )
    return candidates


def rank_metric_candidates(
    candidates: list[MetricCandidate],
    question: str,
    primary_metric_phrases: Iterable[str] | None = None,
    evidence_metric_phrases: Iterable[str] | None = None,
) -> list[MetricCandidate]:
    aggregated: dict[str, MetricCandidate] = {}
    primary_metric_phrase_set = set(primary_metric_phrases or ())
    evidence_metric_phrase_set = set(evidence_metric_phrases or ())
    for candidate in candidates:
        current = aggregated.get(candidate.canonical_name)
        topic_gate_score = _topic_gate_score(candidate, question)
        intent_structure_bonus = _intent_structure_bonus(candidate, question)
        query_focus_bonus = _query_focus_bonus(candidate, primary_metric_phrase_set)
        evidence_penalty = _evidence_context_penalty(candidate, evidence_metric_phrase_set, primary_metric_phrase_set)
        penalty = _conflict_penalty(candidate.canonical_name, question)
        adjusted_score = (
            candidate.base_score
            + topic_gate_score
            + intent_structure_bonus
            + query_focus_bonus
            + evidence_penalty
            + penalty
        )
        score_reasons = list(candidate.score_reasons)
        if topic_gate_score:
            score_reasons.append(f"topic_gate_score:+{topic_gate_score}")
        if intent_structure_bonus:
            score_reasons.append(f"intent_structure_bonus:+{intent_structure_bonus}")
        if query_focus_bonus:
            score_reasons.append(f"query_focus_bonus:+{query_focus_bonus}")
        if evidence_penalty:
            score_reasons.append(f"evidence_penalty:{evidence_penalty}")
        if penalty:
            score_reasons.append(f"conflict_penalty:{penalty}")
        updated = MetricCandidate(
            canonical_name=candidate.canonical_name,
            original_phrase=candidate.original_phrase,
            normalized_phrase=candidate.normalized_phrase,
            matched_alias=candidate.matched_alias,
            base_score=candidate.base_score,
            topic_gate_score=topic_gate_score,
            intent_structure_bonus=intent_structure_bonus,
            query_focus_bonus=query_focus_bonus,
            evidence_penalty=evidence_penalty,
            conflict_penalty=penalty,
            score=adjusted_score,
            match_type=candidate.match_type,
            score_reasons=score_reasons,
        )
        if current is None or adjusted_score > current.score or (
            adjusted_score == current.score and len(candidate.normalized_phrase) > len(current.normalized_phrase)
        ):
            aggregated[candidate.canonical_name] = updated

    ranked = sorted(
        aggregated.values(),
        key=lambda item: (item.score, len(item.normalized_phrase), len(item.matched_alias), len(item.canonical_name)),
        reverse=True,
    )
    return ranked


def _metrics_mentioned_in_question(question: str) -> list[str]:
    """Return canonical metric names whose aliases appear in ``question`` (longest alias wins per metric)."""
    found: list[str] = []
    seen: set[str] = set()
    for canonical, definition in FORMAL_METRICS.items():
        phrases = (canonical, *definition.aliases)
        phrases = tuple(p for p in phrases if p and len(p) >= 2)
        if not phrases:
            continue
        for phrase in sorted(phrases, key=len, reverse=True):
            if phrase in question:
                if canonical not in seen:
                    seen.add(canonical)
                    found.append(canonical)
                break
    return found


def resolve_metric_from_context(
    current_turn: str,
    history: SessionState | None,
    pending_question: str | None,
) -> tuple[str | None, list[str], bool, dict[str, object]]:
    anchors = extract_metric_anchors(current_turn, history)
    rewritten_phrases = rewrite_metric_phrases(anchors.metric_phrases)
    recalled_candidates = recall_metric_candidates(rewritten_phrases, FORMAL_METRICS)
    candidates = rank_metric_candidates(
        recalled_candidates,
        current_turn,
        primary_metric_phrases=anchors.primary_metric_phrases,
        evidence_metric_phrases=anchors.evidence_metric_phrases,
    )

    candidate_names = [candidate.canonical_name for candidate in candidates]
    explicit_metric = anchors.explicit_metric
    debug_payload = {
        "anchors": {
            "company": anchors.company,
            "report_period": anchors.report_period,
            "raw_period_text": anchors.raw_period_text,
            "period_range_start": anchors.period_range_start,
            "period_range_end": anchors.period_range_end,
            "period_range_report_period": anchors.period_range_report_period,
            "raw_period_range_text": anchors.raw_period_range_text,
            "primary_metric_phrases": anchors.primary_metric_phrases,
            "evidence_metric_phrases": anchors.evidence_metric_phrases,
            "metric_phrases": anchors.metric_phrases,
            "explicit_metric": anchors.explicit_metric,
        },
        "rewrites": [
            {
                "original_phrase": item.original_phrase,
                "normalized_phrase": item.normalized_phrase,
                "changed": item.changed,
            }
            for item in rewritten_phrases
        ],
        "recalled_candidates": [
            {
                "canonical_name": item.canonical_name,
                "original_phrase": item.original_phrase,
                "normalized_phrase": item.normalized_phrase,
                "matched_alias": item.matched_alias,
                "base_score": item.base_score,
                "topic_gate_score": item.topic_gate_score,
                "intent_structure_bonus": item.intent_structure_bonus,
                "query_focus_bonus": item.query_focus_bonus,
                "evidence_penalty": item.evidence_penalty,
                "conflict_penalty": item.conflict_penalty,
                "score": item.score,
                "match_type": item.match_type,
                "score_reasons": item.score_reasons,
            }
            for item in recalled_candidates
        ],
        "ranked_candidates": [
            {
                "canonical_name": item.canonical_name,
                "original_phrase": item.original_phrase,
                "normalized_phrase": item.normalized_phrase,
                "matched_alias": item.matched_alias,
                "base_score": item.base_score,
                "topic_gate_score": item.topic_gate_score,
                "intent_structure_bonus": item.intent_structure_bonus,
                "query_focus_bonus": item.query_focus_bonus,
                "evidence_penalty": item.evidence_penalty,
                "conflict_penalty": item.conflict_penalty,
                "score": item.score,
                "match_type": item.match_type,
                "score_reasons": item.score_reasons,
            }
            for item in candidates
        ],
    }
    if "还是" in current_turn:
        disjunct = _metrics_mentioned_in_question(current_turn)
        if len(disjunct) >= 2:
            debug_payload["context_resolution"] = "metric_disjunction"
            debug_payload["metric_disjunction_hits"] = disjunct
            return None, disjunct[:3], True, debug_payload

    if explicit_metric and candidates:
        if len(candidates) > 1 and candidates[0].score - candidates[1].score <= 1:
            return None, candidate_names[:2], explicit_metric, debug_payload
        return candidates[0].canonical_name, candidate_names[:3], explicit_metric, debug_payload

    if pending_question and history and history.slots.metric:
        debug_payload["context_resolution"] = "pending_question_metric"
        return history.slots.metric, candidate_names[:3], explicit_metric, debug_payload

    if _looks_like_follow_up(current_turn) and history and history.slots.metric:
        debug_payload["context_resolution"] = "follow_up_metric"
        return history.slots.metric, candidate_names[:3], explicit_metric, debug_payload

    fallback_metric = _resolve_generic_metric(current_turn)
    if fallback_metric:
        debug_payload["context_resolution"] = "generic_metric_fallback"
        return fallback_metric, candidate_names[:3], explicit_metric, debug_payload

    debug_payload["context_resolution"] = "unresolved"
    return None, candidate_names[:3], explicit_metric, debug_payload


def fallback_to_clarification(candidates: list[str]) -> str | None:
    if len(candidates) >= 2:
        return f"你是想查{candidates[0]}，还是{candidates[1]}？"
    if len(candidates) == 1:
        return f"你是想查{candidates[0]}吗？如果不是，请把指标说得更完整一些。"
    return None


class IntentClassifier:
    def __init__(self, company_aliases: list[str] | None = None) -> None:
        self.company_aliases = sorted(company_aliases or [], key=len, reverse=True)

    def classify(
        self,
        question: str,
        state: SessionState | None = None,
        debug_info: dict[str, object] | None = None,
        semantic: SemanticNormalization | None = None,
    ) -> IntentDecision:
        slots, metric_candidates, explicit_metric, metric_debug = self._extract_slots(question, state, semantic)
        if debug_info is not None:
            debug_info.update(metric_debug)
        lower_question = question.lower()
        reasons: list[str] = []

        has_research_signal = any(token in question for token in ("原因", "研报", "行业", "医保目录", "为什么", "新增"))
        has_trend_signal = any(token in question for token in ("趋势", "变化", "近几年", "近三年"))
        has_chart_signal = any(token in question for token in ("可视化", "绘图", "图表", "画图", "图片"))
        has_comparison_signal = any(token in question for token in ("同比", "环比", "同期", "相比", "对比", "增长了多少", "减少了多少"))
        has_ranking_signal = slots.top_n is not None or any(token in question.lower() for token in ("top", "前"))

        if explicit_metric and slots.metric is None:
            clarification = fallback_to_clarification(metric_candidates)
            reasons.append(f"metric_clarification:{clarification or '请补充指标'}")
            return IntentDecision(
                intent=IntentType.CLARIFICATION,
                confidence=0.66,
                needs_structured_data=False,
                needs_research=False,
                needs_chart=False,
                reasons=reasons,
                slots=slots,
            )

        if state and state.pending_question and (_has_time_context(slots) or _looks_like_follow_up(question)):
            reasons.append("检测到对上轮澄清的追答")
            return IntentDecision(
                intent=IntentType.FOLLOW_UP,
                confidence=0.93,
                needs_structured_data=True,
                needs_research=False,
                needs_chart=False,
                reasons=reasons,
                slots=slots,
            )

        likely_known_company = bool(slots.company and slots.company in self.company_aliases)
        if has_research_signal and not slots.metric and (not slots.company or not likely_known_company):
            reasons.append("问题更接近知识库问答")
            return IntentDecision(
                intent=IntentType.RESEARCH_ONLY,
                confidence=0.78,
                needs_structured_data=False,
                needs_research=True,
                needs_chart=False,
                reasons=reasons,
                slots=slots,
            )

        if has_research_signal:
            reasons.append("识别为结构化结果 + 研报证据的增强分析")
            return IntentDecision(
                intent=IntentType.HYBRID_ANALYSIS,
                confidence=0.82,
                needs_structured_data=bool(slots.company and slots.metric and _has_time_context(slots)),
                needs_research=True,
                needs_chart=False,
                reasons=reasons,
                slots=slots,
            )

        if has_ranking_signal:
            reasons.append("识别为排序/TopN 查询")
            return IntentDecision(
                intent=IntentType.RANKING_ANALYSIS,
                confidence=0.88,
                needs_structured_data=True,
                needs_research=False,
                needs_chart=True,
                reasons=reasons,
                slots=slots,
            )

        if has_comparison_signal:
            slots.comparison = "环比" if "环比" in question else "同比"
            reasons.append("识别为同比/环比比较查询")
            return IntentDecision(
                intent=IntentType.COMPARISON_ANALYSIS,
                confidence=0.87,
                needs_structured_data=True,
                needs_research=False,
                needs_chart=True,
                reasons=reasons,
                slots=slots,
            )

        if has_trend_signal:
            reasons.append("识别为趋势分析查询")
            return IntentDecision(
                intent=IntentType.TREND_ANALYSIS,
                confidence=0.84,
                needs_structured_data=True,
                needs_research=False,
                needs_chart=True,
                reasons=reasons,
                slots=slots,
            )

        if has_chart_signal or slots.chart_preference:
            reasons.append("识别为结构化可视化查询")
            return IntentDecision(
                intent=IntentType.STRUCTURED_QUERY,
                confidence=0.82,
                needs_structured_data=True,
                needs_research=False,
                needs_chart=True,
                reasons=reasons,
                slots=slots,
            )

        if "什么" in lower_question and not slots.company and not slots.metric:
            reasons.append("信息不足，需要澄清")
            return IntentDecision(
                intent=IntentType.CLARIFICATION,
                confidence=0.72,
                needs_structured_data=False,
                needs_research=False,
                needs_chart=False,
                reasons=reasons,
                slots=slots,
            )

        if not slots.metric:
            reasons.append("指标未稳定识别，需澄清")
            return IntentDecision(
                intent=IntentType.CLARIFICATION,
                confidence=0.68,
                needs_structured_data=False,
                needs_research=False,
                needs_chart=False,
                reasons=reasons,
                slots=slots,
            )

        reasons.append("按单轮结构化查询处理")
        return IntentDecision(
            intent=IntentType.STRUCTURED_QUERY,
            confidence=0.8,
            needs_structured_data=True,
            needs_research=False,
            needs_chart=False,
            reasons=reasons,
            slots=slots,
        )

    def _extract_slots(
        self,
        question: str,
        state: SessionState | None,
        semantic: SemanticNormalization | None = None,
    ) -> tuple[QuerySlots, list[str], bool, dict[str, object]]:
        anchors = extract_metric_anchors(question, state)
        prior_slots = state.slots if state else QuerySlots()
        pending_slots = state.pending_decision.slots if state and state.pending_decision else QuerySlots()
        extracted_company = self._extract_company(question, state)
        anchors.company = extracted_company or (anchors.company if _is_company_candidate(anchors.company) else None)
        metric, metric_candidates, explicit_metric, metric_debug = resolve_metric_from_context(
            current_turn=question,
            history=state,
            pending_question=state.pending_question if state else None,
        )
        if self._extract_top_n(question) and any(token in question for token in ("利润最高", "利润最大", "利润排名")):
            metric = "利润总额" if "利润总额" in question else "净利润"
            metric_debug["ranking_metric_override"] = metric
        metric_debug["anchors"]["company"] = anchors.company
        metric_debug["semantic_normalization"] = {
            "applies": bool(semantic and semantic.applies),
            "metric": getattr(semantic, "metric", None),
            "company_scope": getattr(semantic, "company_scope", None),
            "value_operator": getattr(semantic, "value_operator", None),
            "value_threshold": getattr(semantic, "value_threshold", None),
            "normalized_question": getattr(semantic, "normalized_question", None),
            "rationale": getattr(semantic, "rationale", None),
            "confidence": getattr(semantic, "confidence", None),
        }

        allow_history = bool(state and (state.pending_question or _looks_like_follow_up(question)))
        inherit_filter_history = bool(state and state.pending_decision is not None)
        company_scope = semantic.company_scope if semantic and semantic.applies else None
        company = anchors.company or (prior_slots.company if allow_history else None)
        if company_scope == "all":
            company = None
        report_period = anchors.report_period or (prior_slots.report_period if allow_history else None)
        raw_period_text = anchors.raw_period_text or (prior_slots.raw_period_text if allow_history else None)
        period_range_start = anchors.period_range_start or (prior_slots.period_range_start if allow_history else None)
        period_range_end = anchors.period_range_end or (prior_slots.period_range_end if allow_history else None)
        period_range_report_period = (
            anchors.period_range_report_period
            or (prior_slots.period_range_report_period if allow_history else None)
        )
        raw_period_range_text = (
            anchors.raw_period_range_text
            or (prior_slots.raw_period_range_text if allow_history else None)
        )
        if semantic and semantic.applies and semantic.metric and not metric:
            metric = semantic.metric

        slots = QuerySlots(
            company=company,
            metric=metric,
            report_period=report_period,
            period_range_start=period_range_start,
            period_range_end=period_range_end,
            period_range_report_period=period_range_report_period,
            company_scope=company_scope or (pending_slots.company_scope if inherit_filter_history else None),
            top_n=self._extract_top_n(question) or (prior_slots.top_n if allow_history else None),
            comparison=prior_slots.comparison if allow_history else None,
            chart_preference=self._extract_chart_preference(question)
            or (prior_slots.chart_preference if allow_history else None),
            value_operator=(
                semantic.value_operator
                if semantic and semantic.applies and semantic.value_operator
                else (pending_slots.value_operator if inherit_filter_history else None)
            ),
            value_threshold=(
                semantic.value_threshold
                if semantic and semantic.applies and semantic.value_threshold is not None
                else (pending_slots.value_threshold if inherit_filter_history else None)
            ),
            raw_period_text=raw_period_text,
            raw_period_range_text=raw_period_range_text,
        )
        metric_debug["resolved_slots"] = {
            "company": slots.company,
            "metric": slots.metric,
            "report_period": slots.report_period,
            "period_range_start": slots.period_range_start,
            "period_range_end": slots.period_range_end,
            "period_range_report_period": slots.period_range_report_period,
            "company_scope": slots.company_scope,
            "top_n": slots.top_n,
            "comparison": slots.comparison,
            "value_operator": slots.value_operator,
            "value_threshold": slots.value_threshold,
            "raw_period_text": slots.raw_period_text,
            "raw_period_range_text": slots.raw_period_range_text,
        }
        return slots, metric_candidates, explicit_metric, metric_debug

    def _extract_top_n(self, question: str) -> int | None:
        top_match = re.search(r"top\s*(\d+)|前(\d+)", question, flags=re.IGNORECASE)
        if top_match:
            return int(top_match.group(1) or top_match.group(2))
        return None

    def _extract_chart_preference(self, question: str) -> str | None:
        if any(token in question for token in ("表格", "列表", "明细", "列出", "清单")):
            return "table"
        if any(token in question for token in ("饼图", "占比", "比例", "构成", "分布", "结构", "份额")):
            return "pie"
        if any(token in question for token in ("柱状图", "柱形图", "条形图")):
            return "bar"
        if any(token in question for token in ("折线图", "趋势图")):
            return "line"
        return None

    def _extract_company(self, question: str, context: SessionState | None) -> str | None:
        for alias in self.company_aliases:
            if alias and alias in question:
                return alias
        if context and context.slots.company and _looks_like_follow_up(question):
            return context.slots.company

        match = COMPANY_PATTERN.search(question)
        if match:
            return match.group(1)
        return None


def _looks_like_follow_up(question: str) -> bool:
    return any(token in question for token in FOLLOW_UP_HINTS)


def _has_time_context(slots: QuerySlots) -> bool:
    return bool(slots.report_period or (slots.period_range_start and slots.period_range_end))


def _conflict_penalty(canonical_name: str, question: str) -> int:
    if canonical_name == "利润总额" and "净利润" in question:
        return -3
    if canonical_name == "营业总收入" and "主营业务收入" in question:
        return -2
    if canonical_name == "主营业务收入" and "营业总收入" in question:
        return -1
    return 0


def _resolve_generic_metric(question: str) -> str | None:
    for phrase, canonical_name in GENERIC_METRIC_FALLBACKS:
        if phrase in question:
            return canonical_name
    return None


def _topic_gate_score(candidate: MetricCandidate, question: str) -> int:
    if candidate.normalized_phrase and candidate.normalized_phrase in question:
        return 1
    if candidate.matched_alias and candidate.matched_alias in question:
        return 1
    return 0


def _intent_structure_bonus(candidate: MetricCandidate, question: str) -> int:
    has_structured_signal = any(token in question.lower() for token in ("top",))
    has_structured_signal = has_structured_signal or any(
        token in question for token in ("多少", "是什么", "同比", "环比", "趋势", "排名")
    )
    if not has_structured_signal:
        return 0
    if candidate.match_type == "generic_substring":
        return 0
    return 1


def _match_type_reason(match_type: str, alias: str) -> str:
    if match_type == "exact_phrase":
        return f"完整短语命中:{alias}"
    if match_type == "long_alias":
        return f"长别名命中:{alias}"
    if match_type == "generic_substring":
        return f"宽泛子串命中:{alias}"
    return f"候选命中:{alias}"


def _is_company_candidate(value: str | None) -> bool:
    if not value:
        return False
    if re.match(r"20\d{2}", value):
        return False
    if any(token in value for token in ("各企业", "同比", "环比", "收入", "利润", "费用", "毛利率", "医保目录", "新增")):
        return False
    return 2 <= len(value) <= 12


def _collect_metric_phrases(text: str) -> list[str]:
    metric_phrases: list[str] = []
    if not text:
        return metric_phrases

    for definition in FORMAL_METRICS.values():
        phrases = (definition.canonical_name, *definition.aliases)
        for phrase in phrases:
            if not phrase:
                continue
            if phrase in GENERIC_METRIC_TOKENS:
                continue
            if phrase in text and phrase not in metric_phrases:
                metric_phrases.append(phrase)

    for source, _target in METRIC_REWRITE_RULES:
        if source in text and source not in metric_phrases:
            metric_phrases.append(source)
    return metric_phrases


def _extract_metric_regions(question: str) -> tuple[str, list[str]]:
    text = question.strip()
    if not text:
        return "", []

    focus_start = max((text.rfind(token) for token in QUERY_MAIN_HINTS if token in text), default=-1)
    if focus_start < 0:
        return text, []

    focus_segment = text[focus_start:]
    focus_end = min(
        (index for token in QUERY_FOCUS_TAIL_HINTS if (index := focus_segment.find(token)) != -1),
        default=len(focus_segment),
    )
    primary_text = focus_segment[:focus_end].strip(_METRIC_CONTEXT_TRIM) or focus_segment.strip(_METRIC_CONTEXT_TRIM)
    evidence_segments: list[str] = []
    prefix = text[:focus_start].strip(_METRIC_CONTEXT_TRIM)
    suffix = focus_segment[focus_end:].strip(_METRIC_CONTEXT_TRIM)
    if prefix:
        evidence_segments.append(prefix)
    if suffix:
        evidence_segments.append(suffix)
    return primary_text or text, evidence_segments


def _query_focus_bonus(candidate: MetricCandidate, primary_metric_phrases: set[str]) -> int:
    if candidate.original_phrase in primary_metric_phrases:
        return 3
    return 0


def _evidence_context_penalty(
    candidate: MetricCandidate,
    evidence_metric_phrases: set[str],
    primary_metric_phrases: set[str],
) -> int:
    if candidate.original_phrase in evidence_metric_phrases and candidate.original_phrase not in primary_metric_phrases:
        return -2
    return 0


def _extract_company_anchor(
    question: str,
    raw_period_text: str | None,
    metric_phrases: Iterable[str],
    context: SessionState | None,
) -> str | None:
    if context and context.slots.company and context.slots.company in question:
        return context.slots.company

    match = COMPANY_PATTERN.search(question)
    if match:
        return match.group(1)

    markers = [marker for marker in metric_phrases if marker]
    if raw_period_text:
        markers.append(raw_period_text)
    markers.extend(["是多少", "多少", "什么", "排名", "变化趋势", "同比", "环比"])

    cut_positions = [question.find(marker) for marker in markers if marker in question]
    if cut_positions:
        prefix = question[: min(cut_positions)]
        prefix = re.sub(r"(在)?20\d{2}年.*$", "", prefix).strip()
        prefix = prefix.rstrip("的：:，, ")
        if 2 <= len(prefix) <= 12:
            return prefix

    fallback = re.match(r"([\u4e00-\u9fa5A-Za-z0-9]{2,12})", question.strip())
    if fallback:
        candidate = fallback.group(1).rstrip("的")
        if 2 <= len(candidate) <= 12:
            return candidate
    return None
