from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, is_dataclass
from decimal import Decimal
from typing import Any

try:
    from openai import OpenAI
except ImportError:  # pragma: no cover - optional runtime dependency
    OpenAI = None

from app.core.config import Settings, load_settings
from app.services.semantic_normalizer import SemanticNormalization


@dataclass(slots=True)
class AgentDecision:
    intent: str  # "clarify" | "sql"
    message: str | None = None
    sql: str | None = None


_SQL_DANGEROUS = re.compile(r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|TRUNCATE|CREATE)\b", re.IGNORECASE)


def _is_safe_select(sql: str) -> bool:
    s = (sql or "").strip().strip(";")
    if not s:
        return False
    if _SQL_DANGEROUS.search(s):
        return False
    return s.lower().startswith("select ")


class FinancialLLMAgent:
    """
    Text2SQL + 槽位澄清 Agent。

    - 输出严格 JSON：{"intent":"clarify"|"sql","message":...,"sql":...}
    - 槽位规则：确切数值查询必须具备【股票简称、年份、报告期】（Q1/HY/Q3/FY）
    - SQL 安全：只允许 SELECT
    """

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or load_settings()
        llm = self.settings.llm
        if OpenAI is None:
            raise RuntimeError("启用 LLM 后端需要先安装 openai：python -m pip install openai")
        self.client = OpenAI(api_key=llm.api_key, base_url=llm.base_url)

        # 这里注入问题一真实表结构（四张表 + 核心字段），让模型可直接生成 MySQL SQL
        self.system_prompt = """你是一个专业的上市公司财务数据“智能问数”助手。
你的任务：根据用户提问，判断是否信息足够，如果足够就生成可执行的 MySQL SELECT 语句；否则必须反问澄清。

【数据库】MySQL，数据库名一般为 teddy_finance（无需在 SQL 中写库名，直接写表名即可）。

【表结构（核心字段）】
1) core_performance_indicators_sheet（业绩指标表）
- stock_abbr, stock_code, report_year, report_period(Q1/HY/Q3/FY)
- total_operating_revenue(营业总收入, 万元)
- net_profit_10k_yuan(归母净利润, 万元)
- eps(每股收益, 元/股)
- net_asset_per_share(每股净资产, 元/股)
- operating_cf_per_share(每股经营现金流, 元/股)
- roe, gross_profit_margin, net_profit_margin

2) balance_sheet（资产负债表）
- stock_abbr, stock_code, report_year, report_period
- asset_total_assets(总资产, 万元)
- liability_total_liabilities(总负债, 万元)
- equity_total_equity(股东权益合计, 万元)
- asset_liability_ratio(资产负债率, %)

3) income_sheet（利润表）
- stock_abbr, stock_code, report_year, report_period
- total_operating_revenue(营业总收入, 万元)
- operating_expense_cost_of_sales(营业成本, 万元)
- net_profit(净利润, 万元), total_profit(利润总额, 万元)

4) cash_flow_sheet（现金流量表）
- stock_abbr, stock_code, report_year, report_period
- operating_cf_net_amount(经营活动现金流量净额, 万元)
- net_cash_flow(现金及现金等价物净增加额/净现金流, 万元)

【槽位校验规则（必须执行）】
查询任何“确切财务数值”（例如某公司某期的营业总收入/净利润/总资产等），必须同时具备三个槽位：
- 股票简称（stock_abbr）
- 年份（report_year，例如 2022）
- 报告期（report_period ∈ {Q1, HY, Q3, FY}）
如果缺失任何一个槽位，intent 必须为 clarify，并给出一句自然中文反问，明确缺哪个槽位并给出示例。

【SQL 约束（必须执行）】
- 只允许输出 SELECT 语句，禁止任何写操作（INSERT/UPDATE/DELETE/DDL）。
- 默认返回 1 行/1 值的查询用 LIMIT 1（如合适）。
- 字符串过滤统一用 stock_abbr = 'xxx'。

【输出格式】
必须输出纯 JSON（不要 Markdown，不要额外解释），严格为：
{
  "intent": "clarify" 或 "sql",
  "message": "intent=clarify 时填写反问；intent=sql 时可为空字符串",
  "sql": "intent=sql 时填写 MySQL SELECT；intent=clarify 时为空字符串"
}
"""

    def process_query(
        self,
        session_history: list[dict[str, str]] | None,
        current_question: str,
        rule_slots: Any | None = None,
        rule_clarification: str | None = None,
    ) -> AgentDecision:
        history = session_history or []
        messages: list[dict[str, str]] = [{"role": "system", "content": self.system_prompt}]
        messages.extend(history)
        if rule_slots is not None:
            slot_context = {
                "company": getattr(rule_slots, "company", None),
                "metric": getattr(rule_slots, "metric", None),
                "report_period": getattr(rule_slots, "report_period", None),
                "period_range_start": getattr(rule_slots, "period_range_start", None),
                "period_range_end": getattr(rule_slots, "period_range_end", None),
                "period_range_report_period": getattr(rule_slots, "period_range_report_period", None),
                "raw_period_text": getattr(rule_slots, "raw_period_text", None),
                "raw_period_range_text": getattr(rule_slots, "raw_period_range_text", None),
                "rule_clarification": rule_clarification,
            }
            messages.append(
                {
                    "role": "system",
                    "content": (
                        "规则解析器已经抽取到以下槽位，请优先信任这些槽位，不要要求用户重复已识别的信息。"
                        "如果 report_period 或 period_range_start/period_range_end 已存在，就不要再追问年份或报告期；"
                        "只允许补缺失的指标、公司或比较维度。"
                        f"规则上下文: {json.dumps(slot_context, ensure_ascii=False)}"
                    ),
                }
            )
        messages.append({"role": "user", "content": current_question})

        resp = self.client.chat.completions.create(
            model=self.settings.llm.sql_model,
            messages=messages,
            response_format={"type": "json_object"},
            temperature=0.1,
        )

        content = (resp.choices[0].message.content or "").strip()
        try:
            payload = json.loads(content)
        except json.JSONDecodeError:
            return AgentDecision(intent="clarify", message="我没解析到有效 JSON。请再问一次，并补充股票简称、年份、报告期。", sql=None)

        intent = str(payload.get("intent") or "").strip().lower()
        message = payload.get("message")
        sql = payload.get("sql")

        if intent == "sql":
            sql_str = str(sql or "").strip()
            if not _is_safe_select(sql_str):
                return AgentDecision(
                    intent="clarify",
                    message="为保证安全，我只能执行 SELECT 查询。请把问题改成只查询财务数值的提问（并提供股票简称、年份、报告期）。",
                    sql=None,
                )
            return AgentDecision(intent="sql", message=str(message or ""), sql=sql_str.rstrip(";") + ";")

        # 默认走澄清
        msg = str(message or "").strip() or "请补充股票简称、年份与报告期（Q1/HY/Q3/FY），我才能查询。"
        return AgentDecision(intent="clarify", message=msg, sql=None)

    def normalize_semantics(self, question: str, state: Any | None = None) -> SemanticNormalization:
        slot_context = {}
        if state is not None and getattr(state, "slots", None) is not None:
            slots = state.slots
            slot_context = {
                "company": getattr(slots, "company", None),
                "metric": getattr(slots, "metric", None),
                "report_period": getattr(slots, "report_period", None),
                "company_scope": getattr(slots, "company_scope", None),
                "period_range_report_period": getattr(slots, "period_range_report_period", None),
            }

        messages = [
            {
                "role": "system",
                "content": (
                    "你是财务问数系统里的语义归一化器，只负责把口语化业务表达转换成结构化语义，不负责生成 SQL。"
                    "只输出 JSON，不要解释。"
                    "输出格式为"
                    '{"applies":true|false,"metric":"","company_scope":"all"|null,"value_operator":"<"|">"|"<="|">="|"="|null,'
                    '"value_threshold":number|null,"normalized_question":"","rationale":"","confidence":0-1}。'
                    "不要臆造公司、年份或报告期。"
                    "只有在语义足够明确时才 applies=true。"
                    "“亏钱/亏损/赔钱”优先归一化为 metric=净利润, value_operator=<, value_threshold=0。"
                    "“赚钱/盈利”优先归一化为 metric=净利润, value_operator=>, value_threshold=0。"
                    "如果是在问哪些企业/哪些公司/哪些股票，company_scope 设为 all。"
                    "如果只是普通显式指标问句，返回 applies=false。"
                ),
            },
            {
                "role": "user",
                "content": json.dumps(
                    {"question": question, "state_slots": slot_context},
                    ensure_ascii=False,
                ),
            },
        ]

        resp = self.client.chat.completions.create(
            model=self.settings.llm.analysis_model or self.settings.llm.sql_model,
            messages=messages,
            response_format={"type": "json_object"},
            temperature=0.0,
        )
        content = (resp.choices[0].message.content or "").strip()
        try:
            payload = json.loads(content)
        except json.JSONDecodeError:
            return SemanticNormalization()

        applies = bool(payload.get("applies"))
        metric = str(payload.get("metric") or "").strip() or None
        company_scope = str(payload.get("company_scope") or "").strip() or None
        value_operator = str(payload.get("value_operator") or "").strip() or None
        normalized_question = str(payload.get("normalized_question") or "").strip() or None
        rationale = str(payload.get("rationale") or "").strip() or None

        raw_threshold = payload.get("value_threshold")
        try:
            value_threshold = float(raw_threshold) if raw_threshold is not None else None
        except (TypeError, ValueError):
            value_threshold = None

        try:
            confidence = float(payload.get("confidence") or 0.0)
        except (TypeError, ValueError):
            confidence = 0.0

        if value_operator not in {"<", ">", "<=", ">=", "="}:
            value_operator = None
        if company_scope not in {"all"}:
            company_scope = None
        if not applies:
            return SemanticNormalization()
        if not metric and value_operator is None and value_threshold is None and company_scope is None:
            return SemanticNormalization()

        return SemanticNormalization(
            applies=True,
            metric=metric,
            company_scope=company_scope,
            value_operator=value_operator,
            value_threshold=value_threshold,
            normalized_question=normalized_question,
            rationale=rationale,
            source="llm",
            confidence=confidence,
        )

    def format_answer(self, question: str, db_result: list[dict[str, Any]]) -> str:
        # 先提供一个稳定可用的规则化回答；后续可再接入 analysis_model 让 LLM 复述
        if not db_result:
            return "未查询到结果。请确认股票简称、年份与报告期是否存在于数据库中。"

        if len(db_result) == 1 and len(db_result[0]) == 1:
            key = next(iter(db_result[0].keys()))
            return f"{key} = {db_result[0][key]}"

        # 多列/多行：做一个简洁摘要
        preview = db_result[:5]
        return "查询到结果（展示前 5 行）：" + "\n" + "\n".join(str(row) for row in preview)

    def enhance_answer(
        self,
        question: str,
        draft_answer: str,
        decision: Any,
        execution: Any,
        evidence: list[Any],
    ) -> str:
        """Use the LLM to rewrite an answer without changing facts."""
        context = {
            "question": question,
            "draft_answer": draft_answer,
            "intent": _jsonable(decision),
            "execution": {
                "rows": _jsonable(getattr(execution, "rows", [])[:8]),
                "summary": _jsonable(getattr(execution, "summary", {})),
                "error": getattr(execution, "error", None),
            },
            "evidence": _jsonable(evidence[:5]),
        }
        messages = [
            {
                "role": "system",
                "content": (
                    "你是财报智能问数助手的答案改写层。只允许依据输入的结构化查询结果、"
                    "研报证据和草稿答案作答，禁止编造数据库中没有的数值、年份、公司或来源。"
                    "禁止使用模型训练知识或常识补充事实；所有数值和公司判断必须来自 rows、summary、"
                    "evidence 或 draft_answer。若证据不足以解释原因，必须直接说明证据不足。"
                    "如果结构化数据为空，必须明确说明没有查到。"
                    "用简洁中文回答；有研报证据时，归纳原因并说明可回溯到 references。"
                    "输出 JSON：{\"answer\":\"...\"}。"
                ),
            },
            {"role": "user", "content": json.dumps(context, ensure_ascii=False, default=str)},
        ]
        resp = self.client.chat.completions.create(
            model=self.settings.llm.analysis_model or self.settings.llm.sql_model,
            messages=messages,
            response_format={"type": "json_object"},
            temperature=0.2,
        )
        content = (resp.choices[0].message.content or "").strip()
        payload = json.loads(content)
        answer = str(payload.get("answer") or "").strip()
        return answer or draft_answer

    def plan_subtasks(self, question: str) -> list[str]:
        """Return LLM-proposed subtask descriptions for complex questions."""
        messages = [
            {
                "role": "system",
                "content": (
                    "你是财报问数系统的任务规划器。把复杂用户问题拆成可执行子任务，"
                    "只输出 JSON：{\"subtasks\":[\"...\"]}。子任务应短句、可执行，最多 5 个。"
                ),
            },
            {"role": "user", "content": question},
        ]
        resp = self.client.chat.completions.create(
            model=self.settings.llm.analysis_model or self.settings.llm.sql_model,
            messages=messages,
            response_format={"type": "json_object"},
            temperature=0.1,
        )
        content = (resp.choices[0].message.content or "").strip()
        payload = json.loads(content)
        raw_subtasks = payload.get("subtasks") or []
        if not isinstance(raw_subtasks, list):
            return []
        return [str(item).strip() for item in raw_subtasks[:5] if str(item).strip()]

    def suggest_questions(
        self,
        question: str,
        answer: str,
        final_sql: str | None,
        trace: list[str],
        warnings: list[str],
    ) -> list[str]:
        context = {
            "question": question,
            "answer": answer,
            "final_sql": final_sql,
            "trace": trace[-8:],
            "warnings": warnings,
        }
        messages = [
            {
                "role": "system",
                "content": (
                    "你是财报问数助手的追问推荐器。根据用户上一问和系统回答，生成 3 个最适合继续点击的中文问题。"
                    "问题可以是自然追问、相似问法或下一步分析，但必须适合当前财报/研报问数系统执行。"
                    "如果问题依赖上一问上下文，必须显式写出公司、指标和期间，不能生成省略主语的问题。"
                    "每个问题不超过 35 个汉字，避免重复上一问，不要编号。"
                    "输出 JSON：{\"questions\":[\"...\",\"...\",\"...\"]}。"
                ),
            },
            {"role": "user", "content": json.dumps(context, ensure_ascii=False, default=str)},
        ]
        resp = self.client.chat.completions.create(
            model=self.settings.llm.analysis_model or self.settings.llm.sql_model,
            messages=messages,
            response_format={"type": "json_object"},
            temperature=0.4,
        )
        content = (resp.choices[0].message.content or "").strip()
        payload = json.loads(content)
        raw_questions = payload.get("questions") or []
        if not isinstance(raw_questions, list):
            return []
        return _dedupe_questions(str(item).strip() for item in raw_questions)[:3]


def _jsonable(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if is_dataclass(value):
        return _jsonable(asdict(value))
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    return value


def _dedupe_questions(questions: Any) -> list[str]:
    deduped: list[str] = []
    seen: set[str] = set()
    for question in questions:
        normalized = re.sub(r"\s+", "", str(question))
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        deduped.append(str(question).strip(" ？?") + "？")
    return deduped

