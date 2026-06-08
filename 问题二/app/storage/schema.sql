CREATE TABLE IF NOT EXISTS companies (
    stock_code TEXT PRIMARY KEY,
    stock_abbr TEXT,
    company_name TEXT,
    exchange TEXT,
    industry TEXT,
    list_date TEXT,
    metadata_json TEXT
);

CREATE TABLE IF NOT EXISTS report_documents (
    document_id TEXT PRIMARY KEY,
    source_file TEXT NOT NULL,
    stock_code TEXT,
    stock_abbr TEXT,
    report_period TEXT,
    metadata_json TEXT
);

CREATE TABLE IF NOT EXISTS core_performance_indicators_sheet (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    stock_code TEXT NOT NULL,
    stock_abbr TEXT,
    company_name TEXT,
    exchange TEXT,
    report_date TEXT,
    report_period TEXT NOT NULL,
    period_type TEXT,
    operating_revenue REAL,
    total_operating_revenue REAL,
    operating_revenue_yoy_growth REAL,
    operating_revenue_qoq_growth REAL,
    net_profit REAL,
    total_profit REAL,
    basic_eps REAL,
    eps REAL,
    net_profit_10k_yuan REAL,
    net_profit_yoy_growth REAL,
    net_profit_qoq_growth REAL,
    net_asset_per_share REAL,
    roe REAL,
    operating_cf_per_share REAL,
    net_profit_excl_non_recurring REAL,
    net_profit_excl_non_recurring_yoy REAL,
    gross_profit_margin REAL,
    net_profit_margin REAL,
    roe_weighted_excl_non_recurring REAL,
    asset_liability_ratio REAL,
    gross_margin REAL,
    metric_value REAL,
    data_json TEXT,
    source_file TEXT,
    source_page INTEGER,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS balance_sheet (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    stock_code TEXT NOT NULL,
    stock_abbr TEXT,
    company_name TEXT,
    exchange TEXT,
    report_date TEXT,
    report_period TEXT NOT NULL,
    total_assets REAL,
    total_liabilities REAL,
    shareholders_equity REAL,
    inventory REAL,
    accounts_receivable REAL,
    data_json TEXT,
    source_file TEXT,
    source_page INTEGER,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS cash_flow_sheet (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    stock_code TEXT NOT NULL,
    stock_abbr TEXT,
    company_name TEXT,
    exchange TEXT,
    report_date TEXT,
    report_period TEXT NOT NULL,
    net_cash_from_operating_activities REAL,
    net_cash_from_investing_activities REAL,
    net_cash_from_financing_activities REAL,
    net_increase_in_cash REAL,
    data_json TEXT,
    source_file TEXT,
    source_page INTEGER,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS income_sheet (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    stock_code TEXT NOT NULL,
    stock_abbr TEXT,
    company_name TEXT,
    exchange TEXT,
    report_date TEXT,
    report_period TEXT NOT NULL,
    operating_revenue REAL,
    total_operating_revenue REAL,
    operating_revenue_yoy_growth REAL,
    net_profit_yoy_growth REAL,
    operating_cost REAL,
    gross_profit REAL,
    total_profit REAL,
    net_profit REAL,
    other_income REAL,
    operating_expense_cost_of_sales REAL,
    operating_expense_selling_expenses REAL,
    operating_expense_administrative_expenses REAL,
    operating_expense_financial_expenses REAL,
    operating_expense_rnd_expenses REAL,
    operating_expense_taxes_and_surcharges REAL,
    total_operating_expenses REAL,
    operating_profit REAL,
    asset_impairment_loss REAL,
    credit_impairment_loss REAL,
    data_json TEXT,
    source_file TEXT,
    source_page INTEGER,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS research_documents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    paper_path TEXT UNIQUE,
    title TEXT,
    company_name TEXT,
    industry_name TEXT,
    publish_date TEXT,
    summary TEXT,
    paper_image TEXT,
    metadata_json TEXT
);

CREATE INDEX IF NOT EXISTS idx_income_sheet_company_period
ON income_sheet(stock_abbr, report_period);

CREATE INDEX IF NOT EXISTS idx_core_performance_company_period
ON core_performance_indicators_sheet(stock_abbr, report_period);

