# Teddy Cup B Finance Assistant

本项目实现 B 题“上市公司财报智能问数助手”的三个任务：

- 任务一：财报 PDF 解析、字段规整、MySQL 四表入库与质量报告。
- 任务二：自然语言问数、多轮上下文、澄清追问、SQL 查询、图表生成和 `result_2.xlsx` 导出。
- 任务三：在任务二基础上加入研报知识库、研报证据引用、复杂问题拆解、可靠性校验和 `result_3.xlsx` 导出。

交付压缩包 `程序.zip` 只包含程序代码、配置样例和本说明，不包含真实 `.env`、日志、结果文件、缓存、数据库文件和原始附件数据。

## 1. 目录结构

```text
src/                         任务一公共解析模块
scripts/                     任务一根目录入口脚本
sql/                         MySQL 建表 SQL
问题一/                       任务一归档脚本、SQL 和质量报告模板
问题二/                       任务二 FastAPI、服务层、批处理脚本、测试
问题三/                       任务三 FastAPI、服务层、研报知识库脚本、测试
.env.example                 环境变量样例
requirements.txt             统一依赖
scripts/build_submission_zip.ps1 生成 程序.zip 的打包脚本
```

任务二和任务三各自是独立 Python 工程，运行 API 或批处理时请进入对应目录执行命令。

## 2. 环境准备

推荐 Python 3.10 或以上。

```bash
python -m pip install -r requirements.txt
```

如果使用 editable install，也可以在任务二或任务三目录执行：

```bash
cd 问题二
python -m pip install -e .
```

## 3. 配置文件

复制 `.env.example` 为 `.env`，填写 MySQL 和 LLM 配置：

```bash
copy .env.example .env
```

关键变量：

```text
MYSQL_HOST / MYSQL_PORT / MYSQL_USER / MYSQL_PASSWORD / MYSQL_DATABASE
SILICONFLOW_API_KEY / SILICONFLOW_BASE_URL / SILICONFLOW_MODEL
TAIDI_DATA_DIR
```

说明：

- `.env` 放在仓库根目录，任务一、任务二、任务三都会读取它。
- `TAIDI_DATA_DIR` 指向正式数据或示例数据目录，例如 `D:\BNBU\taidicup\Taidicup\正式数据`。
- 任务二和任务三也支持复制 `config/settings.example.yaml` 为 `config/settings.yaml` 单独配置；但提交包不会包含真实 `settings.yaml`。

## 4. 任务一：建库与入库

任务一目标是把附件 2 财报 PDF 抽取并写入 MySQL 数据库 `teddy_finance` 的四张核心表：

- `core_performance_indicators_sheet`
- `balance_sheet`
- `income_sheet`
- `cash_flow_sheet`

建库建表：

```bash
python scripts/init_mysql.py
```

批量抽取业绩指标表：

```bash
python 问题一/scripts/batch_ingest_core_performance.py
```

批量抽取资产负债表、利润表、现金流量表：

```bash
python 问题一/scripts/batch_ingest_financial_statements.py
```

入库后补齐派生指标：

```bash
python 问题一/scripts/postprocess_impute.py
```

覆盖率检查：

```bash
python 问题一/scripts/report_pdf_vs_db_coverage.py
```

## 5. 任务二：问数助手与 result_2.xlsx

进入任务二目录：

```bash
cd 问题二
```

启动前端和 API：

```bash
python -m uvicorn app.api.main:app --reload
```

浏览器访问：

```text
http://127.0.0.1:8000/
```

前端只展示用户需要看的回答、图表和推荐追问；SQL、trace、warnings、完整 payload 会写入：

```text
logs/问题二/frontend_debug/
```

批量生成任务二结果：

```bash
python scripts/run_task2_batch.py --input "..\正式数据\附件4：问题汇总.xlsx" --output "result\result_2.xlsx"
```

## 6. 任务三：研报增强与 result_3.xlsx

进入任务三目录：

```bash
cd 问题三
```

如需重新构建研报知识库：

```bash
python scripts/build_research_kb.py --input "..\正式数据\附件5：研报数据"
```

启动前端和 API：

```bash
python -m uvicorn app.api.main:app --reload
```

浏览器访问：

```text
http://127.0.0.1:8000/
```

批量生成任务三结果：

```bash
python scripts/run_task3_batch.py --input "..\正式数据\附件6：问题汇总.xlsx" --output "result\result_3.xlsx"
```

任务三回答会在 `A.references` 中保留研报证据：

```json
{
  "paper_path": "参考文献路径",
  "text": "参考文献摘要",
  "paper_image": "参考图表路径"
}
```

## 7. 推荐追问

任务二和任务三都会返回 `suggested_questions`。前端会在助手回答下方展示 3 个推荐追问按钮，点击后沿用当前 `session_id` 继续对话。

生成逻辑：

- 规则兜底：根据当前公司、指标、报告期生成趋势、同比、排名等追问。
- LLM 增强：当 LLM 配置可用时，结合上一问和回答生成更自然的追问。

## 8. 测试与自检

基础语法检查：

```bash
python -m compileall src scripts 问题一 问题二 问题三
```

任务二单元测试：

```bash
cd 问题二
python -m pytest tests
```

任务三单元测试：

```bash
cd 问题三
python -m pytest tests
```

前端脚本检查可以用 Node.js：

```bash
node -e "const fs=require('fs'); for (const f of ['问题二/app/api/static/index.html','问题三/app/api/static/index.html']) { const html=fs.readFileSync(f,'utf8'); const m=html.match(/<script>([\s\S]*)<\/script>/); new Function(m[1]); console.log('ok', f); }"
```

## 9. 一键流水线（问题一入库 → 问题二 / 问题三结果，尽量省总耗时）

在 **`TaidiCup` 根目录**，先指定数据根目录（与 `src/config.py` 的 `TAIDI_DATA_DIR` 一致），再执行脚本：

```bash
export TAIDI_DATA_DIR="/绝对路径/正式数据"   # 或 测试数据
chmod +x scripts/run_pipeline_q1_to_q3.sh
./scripts/run_pipeline_q1_to_q3.sh
```

脚本顺序：**业绩表 → 三大表 → 二次补全 → PDF/库覆盖自检 →（默认）研报 manifest → 问题二与问题三批处理并行**。日志写在 `问题一/reports/pipeline_*.log`。

- **不要**随便加 `INIT_MYSQL=1`：会 `DROP` 四张业务表再建空表，等于清空财务数据。
- 若研报 manifest 已生成过，可 `SKIP_RESEARCH_KB=1` 跳过 `build_research_kb.py`。
- 问题一两条入库依赖 **LLM + MySQL**，总耗时主要由「附件2 PDF 数量 × 调用次数」决定；问题二/三已与问题一并行以缩短墙钟时间。

## 10. 生成提交压缩包

在仓库根目录执行：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build_submission_zip.ps1
```

输出：

```text
程序.zip
```

压缩包会排除：

- `.git/`
- `.env`
- `config/settings.yaml`
- `logs/`
- `result/`
- `__pycache__/`
- `.pytest_cache/`
- `pytest-cache-files-*/`
- `*.egg-info/`
- `*.db` / `*.sqlite`
- 原始附件数据目录和 PDF/XLSX 结果文件

如需复现结果，请把正式数据放回根目录 `正式数据/`，配置 `.env` 后重新运行任务一、任务二、任务三脚本。
