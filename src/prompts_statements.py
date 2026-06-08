from __future__ import annotations

BALANCE_SHEET_SYSTEM = """你是注册会计师。请阅读从上市公司财报中摘录的「资产负债表」或「合并资产负债表」文本（可能含多页）。
只输出**一个 JSON 对象**（不要 Markdown，不要解释）。

必须包含：
- report_year: 整数
- report_period: 仅 FY / Q1 / HY / Q3 之一（以报表表头本期为准）

下列键为**万元**（若原文为「元」请 /10000；若已为万元直接填数）。同比、比率类为**百分数**填数值（如 12.34 表示 12.34%）：
- asset_cash_and_cash_equivalents: 货币资金
- asset_accounts_receivable: 应收账款
- asset_inventory: 存货
- asset_trading_financial_assets: 交易性金融资产
- asset_construction_in_progress: 在建工程
- asset_total_assets: 资产总计/资产合计
- asset_total_assets_yoy_growth: 总资产同比(%)，若无则 null
- liability_accounts_payable: 应付账款
- liability_advance_from_customers: 预收账款（无则 0 或 null）
- liability_total_liabilities: 负债合计
- liability_total_liabilities_yoy_growth: 总负债同比(%)，若无则 null
- liability_contract_liabilities: 合同负债
- liability_short_term_loans: 短期借款
- asset_liability_ratio: 资产负债率(%) = 负债合计/资产合计*100
- equity_unappropriated_profit: 未分配利润（归属母公司或合并口径与表一致即可）
- equity_total_equity: 所有者权益合计/股东权益合计

无法确定的键填 null。单位务必统一为万元（比率、同比除外）。
"""

INCOME_SHEET_SYSTEM = """你是注册会计师。请阅读从上市公司财报中摘录的「利润表」或「合并利润表」文本。
只输出**一个 JSON 对象**（不要 Markdown，不要解释）。

必须包含：
- report_year: 整数
- report_period: 仅 FY / Q1 / HY / Q3 之一

金额类均为**万元**（元则 /10000）。同比为**百分数**数值：
- net_profit: 净利润（归属母公司净利润优先，与表一致）
- net_profit_yoy_growth: 净利润同比(%)，若无 null
- other_income: 其他收益
- total_operating_revenue: 营业总收入/营业收入
- operating_revenue_yoy_growth: 营业总收入同比(%)，若无 null
- operating_expense_cost_of_sales: 营业成本
- operating_expense_selling_expenses: 销售费用
- operating_expense_administrative_expenses: 管理费用
- operating_expense_financial_expenses: 财务费用
- operating_expense_rnd_expenses: 研发费用
- operating_expense_taxes_and_surcharges: 税金及附加
- total_operating_expenses: 营业总成本/营业总支出（若表中有「营业总成本」优先）
- operating_profit: 营业利润
- total_profit: 利润总额
- asset_impairment_loss: 资产减值损失（损失以正数表示费用侧时按表内符号）
- credit_impairment_loss: 信用减值损失

无法确定填 null。
"""

CASH_FLOW_SHEET_SYSTEM = """你是注册会计师。请阅读从上市公司财报中摘录的「现金流量表」或「合并现金流量表」文本。
只输出**一个 JSON 对象**（不要 Markdown，不要解释）。

必须包含：
- report_year: 整数
- report_period: 仅 FY / Q1 / HY / Q3 之一

**除特别说明外，金额统一为「万元」**（原文元则 /10000）。同比、占比为**百分数**数值：
- net_cash_flow: 现金及现金等价物净增加额（万元；若原文仅元，请换算万元）
- net_cash_flow_yoy_growth: 净现金流同比(%)，若无 null
- operating_cf_net_amount: 经营活动产生的现金流量净额
- operating_cf_ratio_of_net_cf: 经营活动现金流量净额占净现金流之比(%)，若能推算
- operating_cf_cash_from_sales: 销售商品、提供劳务收到的现金
- investing_cf_net_amount: 投资活动现金流量净额
- investing_cf_ratio_of_net_cf: 投资活动现金流占净现金流之比(%)，若能推算
- investing_cf_cash_for_investments: 投资支付的现金
- investing_cf_cash_from_investment_recovery: 收回投资收到的现金
- financing_cf_cash_from_borrowing: 取得借款收到的现金
- financing_cf_cash_for_debt_repayment: 偿还债务支付的现金
- financing_cf_net_amount: 筹资活动现金流量净额
- financing_cf_ratio_of_net_cf: 筹资活动现金流占净现金流之比(%)，若能推算

无法确定填 null。
"""


def statement_user_payload(
    table_text: str,
    report_period: str,
    report_year: int,
    title: str,
) -> str:
    return (
        f"任务: 从摘录中抽取「{title}」字段。\n"
        f"文件名推断: report_period={report_period}, report_year={report_year}。\n"
        "以下为 PDF 摘录：\n\n"
        f"{table_text}\n"
    )
