#!/usr/bin/env bash
# 一键：问题一入库 → 问题二 result_2.xlsx + 问题三 result_3.xlsx（问题二/三并行以省总耗时）。
#
# 用法（在 TaidiCup 根目录）:
#   chmod +x scripts/run_pipeline_q1_to_q3.sh
#   export TAIDI_DATA_DIR="/绝对路径/正式数据"   # 或 测试数据
#   ./scripts/run_pipeline_q1_to_q3.sh
#
# 可选环境变量:
#   INIT_MYSQL=1          执行 init_mysql（会 DROP 四张业务表，慎用）
#   SKIP_RESEARCH_KB=1    跳过 build_research_kb（仅当你已生成过 manifest）
#   TAIDI_LLM_BACKEND=mock  若只赶交付可先 mock（默认沿用 .env）
#
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

if [[ -z "${TAIDI_DATA_DIR:-}" ]]; then
  echo "请先 export TAIDI_DATA_DIR=... 指向含附件1/2/4/5/6 的数据目录" >&2
  exit 1
fi

if [[ ! -d "$TAIDI_DATA_DIR" ]]; then
  echo "TAIDI_DATA_DIR 不是目录: $TAIDI_DATA_DIR" >&2
  exit 1
fi

export PYTHONPATH="$ROOT"
export TAIDI_DATA_DIR="$(cd "$TAIDI_DATA_DIR" && pwd)"

# 兼容 CRLF 的 .env
if [[ -f "$ROOT/.env" ]]; then
  set -a
  # shellcheck disable=SC1090
  source <(sed $'s/\r$//' "$ROOT/.env")
  set +a
fi

PY="$ROOT/.venv/bin/python"
if [[ ! -x "$PY" ]]; then
  PY="python3"
fi

LOG_DIR="$ROOT/问题一/reports"
mkdir -p "$LOG_DIR"

echo "== DATA_DIR: $TAIDI_DATA_DIR"
echo "== Python: $PY"

if [[ "${INIT_MYSQL:-}" == "1" ]]; then
  echo "== INIT_MYSQL=1：重建四表（DROP + CREATE）"
  "$PY" "$ROOT/问题一/scripts/init_mysql.py" | tee "$LOG_DIR/pipeline_00_init_mysql.log"
fi

echo "== 问题一：业绩指标表"
"$PY" "$ROOT/问题一/scripts/batch_ingest_core_performance.py" 2>&1 | tee "$LOG_DIR/pipeline_01_core_performance.log"

echo "== 问题一：三大表"
"$PY" "$ROOT/问题一/scripts/batch_ingest_financial_statements.py" 2>&1 | tee "$LOG_DIR/pipeline_02_financial_statements.log"

echo "== 问题一：二次补全"
"$PY" "$ROOT/问题一/scripts/postprocess_impute.py" 2>&1 | tee "$LOG_DIR/pipeline_03_postprocess.log"

echo "== 问题一：PDF 与库覆盖自检"
"$PY" "$ROOT/问题一/scripts/report_pdf_vs_db_coverage.py" 2>&1 | tee "$LOG_DIR/pipeline_04_pdf_vs_db.log"

ATT4="$TAIDI_DATA_DIR/附件4：问题汇总.xlsx"
ATT6="$TAIDI_DATA_DIR/附件6：问题汇总.xlsx"
ATT5="$TAIDI_DATA_DIR/附件5：研报数据"

if [[ ! -f "$ATT4" || ! -f "$ATT6" ]]; then
  echo "缺少附件4或附件6: $ATT4 / $ATT6" >&2
  exit 1
fi

if [[ "${SKIP_RESEARCH_KB:-}" != "1" ]]; then
  if [[ ! -d "$ATT5" ]]; then
    echo "未找到研报目录，跳过 build_research_kb: $ATT5" >&2
  else
    echo "== 问题三：构建研报 manifest"
    (cd "$ROOT/问题三" && "$PY" scripts/build_research_kb.py --input "$ATT5") 2>&1 | tee "$LOG_DIR/pipeline_05_research_kb.log"
  fi
else
  echo "== SKIP_RESEARCH_KB=1，跳过 build_research_kb"
fi

OUT2="$ROOT/问题二/result/result_2.xlsx"
OUT3="$ROOT/问题三/result/result_3.xlsx"

echo "== 问题二 + 问题三：并行批处理"
(
  cd "$ROOT/问题二"
  "$PY" scripts/run_task2_batch.py --input "$ATT4" --output "$OUT2" --save-every 15
) 2>&1 | tee "$LOG_DIR/pipeline_06_task2.log" &
PID2=$!

(
  cd "$ROOT/问题三"
  "$PY" scripts/run_task3_batch.py --input "$ATT6" --output "$OUT3"
) 2>&1 | tee "$LOG_DIR/pipeline_07_task3.log" &
PID3=$!

wait "$PID2" "$PID3"

echo "== 完成"
echo "  问题二: $OUT2"
echo "  问题三: $OUT3"
echo "  日志目录: $LOG_DIR"
