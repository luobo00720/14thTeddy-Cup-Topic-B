# 问题二开发文档

本文档面向继续开发 `问题二` 代码的同学，说明项目如何启动、核心链路如何工作，以及后续接入真实附件数据时应该改哪些位置。

## 1. 项目定位

`问题二` 实现的是上市公司财报“智能问数”助手的在线问答部分，核心目标是把用户自然语言问题转换为结构化查询、图表和比赛要求的回答格式。

当前代码不是独立前端工程，而是一个 FastAPI 应用：

- 后端入口：`app/api/main.py`
- 页面入口：`app/api/static/index.html`
- 问答主链路：`app/services/orchestrator.py`
- 数据访问层：`app/repositories/financial_repository.py`
- 批量生成结果：`scripts/run_task2_batch.py`

## 2. 环境准备

建议使用 Python 3.10 及以上版本。

```powershell
cd D:\BNBU\taidicup\Taidicup\问题二
python -m pip install -e .
```

如果要接入研报检索增强能力，可以额外安装 RAG 依赖：

```powershell
python -m pip install -e ".[rag]"
```

开发测试依赖：

```powershell
python -m pip install -e ".[dev]"
```

## 3. 配置说明

配置文件位于：

```text
config/settings.yaml
```

示例文件位于：

```text
config/settings.example.yaml
```

主要配置项：

| 配置段 | 字段 | 说明 |
| --- | --- | --- |
| `database` | `backend` | 数据库类型，支持 `sqlite` 和 `mysql` |
| `database` | `path` | SQLite 数据库文件路径 |
| `database` | `host` / `port` / `name` / `user` / `password` | MySQL 连接信息 |
| `knowledge_base` | `research_manifest` | 研报知识库 JSONL 索引路径 |
| `outputs` | `result_dir` | 图表和结果文件输出目录 |
| `outputs` | `log_dir` | 前端调试日志输出目录 |
| `outputs` | `task2_excel` | 问题二批量导出 Excel 路径 |

也可以用环境变量覆盖数据库配置：

```text
TAIDI_DB_BACKEND
TAIDI_DB_PATH
TAIDI_DB_HOST
TAIDI_DB_PORT
TAIDI_DB_NAME
TAIDI_DB_USER
TAIDI_DB_PASSWORD
TAIDI_DB_CHARSET
```

配置加载逻辑在 `app/core/config.py`。默认优先读取 `config/settings.yaml`，不存在时回退到 `config/settings.example.yaml`。

## 4. 启动方式

### 4.1 启动 Web 页面和 API

```powershell
cd D:\BNBU\taidicup\Taidicup\问题二
python -m uvicorn app.api.main:app --reload
```

浏览器访问：

```text
http://127.0.0.1:8000/
```

健康检查：

```text
http://127.0.0.1:8000/health
```

问答接口：

```http
POST /ask
Content-Type: application/json

{
  "question_id": "B0001",
  "session_id": "default",
  "question": "金花股份2025年第三季度利润总额是多少"
}
```

接口返回中重点字段：

| 字段 | 说明 |
| --- | --- |
| `answer` | 完整 `Task2Answer` 序列化结果 |
| `task2_payload` | 比赛要求的多轮问答 JSON 载荷 |
| `debug_log_path` | 本次请求的调试日志文件路径 |

### 4.2 命令行单问演示

```powershell
python scripts/demo_chat.py --question "金花股份2025年第三季度利润总额是多少"
```

输出包括回答内容、最终 SQL、图表路径、告警和执行 trace。

### 4.3 批量生成问题二结果

```powershell
python scripts/run_task2_batch.py --input 附件4问题汇总.xlsx --output result/result_2.xlsx
```

脚本会读取 Excel 第一张表，从每行中解析问题编号和多轮问题 JSON，调用 `orchestrator.answer()`，最后导出比赛格式 Excel。

## 5. 目录结构

```text
app/
  api/                 FastAPI 接口和静态页面
  core/                配置加载
  models/              数据契约和核心 dataclass
  pipelines/           离线财报入库、研报知识库构建
  repositories/        数据库访问和指标映射
  services/            在线问答链路的业务服务
  storage/             SQLite 初始化 SQL
  utils/               周期解析等通用工具
config/
  schemas/             任务二/任务三输出 JSON Schema
data/
  raw/                 原始附件数据
  structured/          SQLite 数据库默认位置
  kb/                  研报知识库索引
result/                图表和结果文件
scripts/               初始化、演示、批处理脚本
tests/                 单元测试
```

## 6. 核心数据契约

核心契约定义在 `app/models/contracts.py`。

常用类型：

| 类型 | 作用 |
| --- | --- |
| `QuerySlots` | 从自然语言中抽取出的公司、指标、报告期、TopN、比较方式等槽位 |
| `IntentDecision` | 意图识别结果，包括是否需要结构化数据、研报、图表 |
| `SQLPlan` | SQL、参数、目标表、展示列、图表类型等查询计划 |
| `ExecutionResult` | SQL 查询结果、列名、摘要、错误信息 |
| `ResearchEvidence` | 研报检索证据 |
| `ConversationTurn` | 单轮问答内容、图片、引用 |
| `SessionState` | 多轮会话状态 |
| `Task2Answer` | 问题二最终回答对象 |

这些 dataclass 是服务之间传递数据的边界，新增能力时优先复用或扩展这里的契约。

## 7. 在线问答调用链

入口文件 `app/api/main.py` 在模块加载时完成服务装配：

```text
load_settings()
  -> FinancialRepository
  -> IntentClassifier
  -> ClarificationService
  -> TaskPlanner
  -> FinancialQueryService
  -> ResearchRetriever
  -> ChartService
  -> AnalysisWriter
  -> Verifier
  -> AttributionService
  -> SessionStore
  -> ResultExporter
  -> FinanceAssistantOrchestrator
```

用户请求 `/ask` 后，主流程在 `FinanceAssistantOrchestrator.answer()` 中执行：

```text
1. 读取 session 状态
2. 合并上一轮待澄清问题和本轮输入
3. IntentClassifier 识别意图和槽位
4. ClarificationService 判断是否需要追问
5. TaskPlanner 生成任务步骤
6. FinancialQueryService 生成 SQLPlan
7. FinancialRepository 执行 SQL
8. ResearchRetriever 检索研报证据
9. ChartService 按需生成图表
10. AnalysisWriter 生成自然语言答案
11. Verifier 生成检查告警
12. AttributionService 生成 trace
13. ResultExporter 转成比赛要求 JSON
14. 保存 session 状态并返回 Task2Answer
```

## 8. 主要模块说明

### 8.1 `app/api/main.py`

职责：

- 创建 FastAPI 应用。
- 挂载 `/static` 和 `/result` 静态目录。
- 提供 `/`、`/health`、`/ask` 接口。
- 为每次 `/ask` 请求生成调试日志。

开发注意：

- 页面文件是 `app/api/static/index.html`。
- 图表通过 `/result/...` 暴露。
- `/ask` 的请求模型是 `AskRequest`。

### 8.2 `app/services/intent_classifier.py`

职责：

- 从问题中抽取公司、指标、报告期、TopN 等槽位。
- 判断问题类型：单值查询、趋势、排名、同比/环比、追问、研报问答、澄清。
- 对指标短语做重写、召回、打分和排序。

常见扩展点：

- 新增指标别名：优先改 `app/repositories/financial_repository.py` 中的 `FORMAL_METRICS`。
- 新增意图触发词：修改 `classify()` 中的信号词判断。
- 优化多轮追问：修改 `_looks_like_follow_up()` 和上下文继承逻辑。

### 8.3 `app/repositories/financial_repository.py`

职责：

- 维护正式指标字典 `FORMAL_METRICS`。
- 根据指标映射表名和字段名。
- 兼容 SQLite / MySQL 参数占位符。
- 根据数据库实际字段做列名解析和降级。
- 执行 SQL 并构造 `ExecutionResult`。

关键结构：

- `FORMAL_METRICS`：指标到表、字段、同比/环比字段、别名的映射。
- `LEGACY_COLUMN_FALLBACKS`：字段兼容映射。
- `build_period_filter()`：报告期过滤条件。
- `build_period_projection()`：报告期展示字段。
- `build_period_order()`：报告期排序表达式。

新增财务指标时，通常需要同时确认：

1. 数据库表里是否有对应字段。
2. `FORMAL_METRICS` 是否加入指标定义。
3. 是否需要补同比、环比字段。
4. 是否需要在 `LEGACY_COLUMN_FALLBACKS` 加兼容字段名。

### 8.4 `app/services/financial_query_service.py`

职责：

- 根据 `IntentDecision` 生成 `SQLPlan`。
- 支持单值查询、TopN 排名、趋势分析、同比/环比分析。
- 调用 repository 执行查询。

目前 SQL 生成是模板式的，不依赖大模型。这样可控性较高，也便于比赛场景稳定输出 SQL。

### 8.5 `app/services/clarification.py`

职责：

- 当公司、指标、报告期缺失或指标歧义时生成追问。
- 对 `IntentType.CLARIFICATION` 直接返回澄清话术。
- 对结构化查询、排名、同比/环比等场景检查必要槽位。

### 8.6 `app/services/task_planner.py`

职责：

- 将意图结果转换为任务步骤。
- 主要用于 trace 和后续多意图拆解扩展。

### 8.7 `app/services/research_retriever.py`

职责：

- 从 `data/kb/research_manifest.jsonl` 中检索研报证据。
- 当前实现是轻量关键词匹配。

后续可扩展为：

- embedding 检索。
- rerank 重排。
- 按公司、行业、时间过滤。

### 8.8 `app/services/chart_service.py`

职责：

- 使用 matplotlib 根据查询结果生成图表。
- 图表输出到 `result/`。
- 返回形如 `./result/B0001_1.jpg` 的相对路径。

当前规则：

- `chart_type == "line"`：折线图。
- `chart_type == "bar"`：柱状图。
- `chart_type == "pie"`：饼图。
- 未指定时，如果 x 轴字段名包含 `period`，默认折线图，否则柱状图。

### 8.9 `app/services/analysis_writer.py`

职责：

- 根据意图、查询结果和研报证据生成中文回答。
- 处理单值、排名、趋势、同比/环比、无数据、SQL 错误等场景。

当前实现是规则模板，后续如接大模型，可以在这里替换或增加 LLM 生成分支。

### 8.10 `app/services/verifier.py`

职责：

- 对结果完整性做轻量检查。
- 输出 `VerificationResult`，其中 `warnings` 会进入最终答案。

### 8.11 `app/services/result_exporter.py`

职责：

- 将多轮回答转成比赛要求的 JSON 格式。
- 生成 `result_2.xlsx` 的单行数据。
- 导出 Excel。

比赛输出格式调整时优先修改这里。

### 8.12 `app/services/session_store.py`

职责：

- 保存多轮会话状态。
- 当前是内存实现，服务重启后状态丢失。

如果需要持久化会话，可以替换为 SQLite、Redis 或文件存储实现。

### 8.13 `app/services/debug_logger.py`

职责：

- 记录前端/API 调用的调试链路。
- `/ask` 每次请求会写入一份日志。
- 返回路径在接口字段 `debug_log_path` 中。

## 9. 数据库和表结构

默认 SQLite 初始化 SQL：

```text
app/storage/schema.sql
```

初始化命令：

```powershell
python scripts/init_db.py
```

如果 `settings.yaml` 配置为 MySQL，`init_db.py` 会提示跳过，因为当前 `schema.sql` 主要用于 SQLite 开发骨架。

线上查询主要依赖这些表名：

```text
income_sheet
core_performance_indicators_sheet
balance_sheet
cash_flow_sheet
companies
```

代码会通过 `FinancialRepository._load_capabilities()` 自动读取表和字段能力，再决定字段是否存在。

## 10. 报告期处理

报告期解析工具位于：

```text
app/utils/periods.py
```

意图识别阶段会把自然语言中的“2025年第三季度”“2024年年报”等表达标准化为类似：

```text
2025Q3
2024FY
```

如果数据表包含 `report_year` 和 `report_period` 两列，查询会拆分为：

```text
report_year = 2025
report_period = Q3
```

否则会直接使用 `report_period = '2025Q3'`。

## 11. 离线数据管线

### 11.1 财报入库

脚本：

```text
scripts/ingest_reports.py
```

管线：

```text
app/pipelines/report_ingestion.py
```

预期用途：

- 扫描 `data/raw/reports/`。
- 解析财报文件。
- 标准化字段。
- 校验后写入结构化数据库。

当前仍是骨架实现，后续接附件 2/3 时，主要补：

- PDF/Excel 表格解析。
- 附件 3 字段映射。
- 单位换算和异常值校验。
- 写入四张财务表的逻辑。

### 11.2 研报知识库

脚本：

```text
scripts/build_research_kb.py
```

管线：

```text
app/pipelines/knowledge_base.py
```

默认索引输出：

```text
data/kb/research_manifest.jsonl
```

当前在线检索读取的就是这个 JSONL 文件。

## 12. 前端页面

前端页面是单文件静态页面：

```text
app/api/static/index.html
```

页面通过 `fetch("/ask")` 调用后端接口。因为它由 FastAPI 根路径 `/` 返回，所以不需要单独启动 Vite、React 或 Vue 服务。

修改页面后，刷新浏览器即可看到变化；如果浏览器缓存较强，可以强制刷新。

## 13. 调试方法

### 13.1 查看接口调试日志

每次 `/ask` 请求都会返回：

```json
{
  "debug_log_path": "logs/frontend_debug/..."
}
```

日志中包含：

- 原始问题和有效问题。
- 槽位抽取过程。
- 指标候选召回和打分。
- 意图识别结果。
- SQLPlan。
- SQL 执行结果摘要。
- 研报检索结果。
- 图表路径。
- 最终回答和校验结果。

### 13.2 单独验证意图识别

可以在 Python 里直接实例化：

```python
from app.services.intent_classifier import IntentClassifier

clf = IntentClassifier()
decision = clf.classify("金花股份2025年第三季度利润总额是多少")
print(decision)
```

### 13.3 单独验证 SQL 执行

```python
from app.core.config import load_settings
from app.repositories.financial_repository import FinancialRepository

settings = load_settings()
repo = FinancialRepository(settings.database)
```

然后通过 `FinancialQueryService` 构造 `SQLPlan` 并执行。

## 14. 测试

测试文件：

```text
tests/test_orchestrator.py
```

运行：

```powershell
python -m pytest
```

建议新增能力时至少覆盖：

- 新指标是否能识别到正确 `metric`。
- 报告期是否标准化正确。
- 缺公司/缺报告期是否会触发澄清。
- SQL 是否使用了正确表和字段。
- 批量导出是否符合比赛字段格式。

## 15. 常见开发任务

### 15.1 新增一个财务指标

修改：

```text
app/repositories/financial_repository.py
```

在 `FORMAL_METRICS` 中新增：

```python
"指标中文名": MetricDefinition(
    canonical_name="指标中文名",
    table="income_sheet",
    value_column="database_column",
    label="指标中文名",
    yoy_column="optional_yoy_column",
    qoq_column="optional_qoq_column",
    aliases=("别名1", "别名2"),
)
```

然后补测试，确认自然语言问题能命中该指标。

### 15.2 新增一种问题类型

通常需要改：

```text
app/models/contracts.py
app/services/intent_classifier.py
app/services/task_planner.py
app/services/financial_query_service.py
app/services/analysis_writer.py
```

步骤：

1. 在 `IntentType` 中新增枚举。
2. 在 `IntentClassifier.classify()` 中识别该意图。
3. 在 `TaskPlanner.build()` 中补任务步骤。
4. 在 `FinancialQueryService.build_plan()` 中生成对应 SQL。
5. 在 `AnalysisWriter.compose()` 中补回答模板。

### 15.3 接入真实 MySQL 表

检查：

1. `config/settings.yaml` 的 MySQL 连接参数。
2. MySQL 中是否存在四张财务表。
3. 表字段是否与 `FORMAL_METRICS` 的 `value_column` 对齐。
4. 如果字段名不同，在 `LEGACY_COLUMN_FALLBACKS` 中加兼容映射。
5. 用 `demo_chat.py` 验证单问。

### 15.4 调整比赛输出 Excel

修改：

```text
app/services/result_exporter.py
scripts/run_task2_batch.py
```

`ResultExporter.build_task2_row()` 决定导出列和值，`export_excel_rows()` 决定 Excel 写入方式。

## 16. 当前限制

- 意图识别、答案生成、SQL 生成主要是规则模板，不是大模型。
- 研报检索当前是 JSONL 关键词匹配，不是向量检索。
- 会话状态保存在内存中，服务重启后丢失。
- 财报入库和研报构建管线保留了扩展接口，但真实附件解析仍需补齐。
- 图表样式较基础，只满足当前可视化输出需求。

## 17. 推荐开发顺序

1. 先确认 `config/settings.yaml` 能连上目标数据库。
2. 用 `python scripts/demo_chat.py --question "..."` 验证单问闭环。
3. 如果指标识别错误，先改 `FORMAL_METRICS` 和别名。
4. 如果 SQL 字段错误，检查数据库字段和 `LEGACY_COLUMN_FALLBACKS`。
5. 如果回答格式不符合比赛要求，改 `ResultExporter`。
6. 最后用 `scripts/run_task2_batch.py` 批量生成 `result/result_2.xlsx`。

