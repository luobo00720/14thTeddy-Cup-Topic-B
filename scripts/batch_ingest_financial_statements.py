#!/usr/bin/env python3
"""兼容入口：转发到 问题一/scripts/batch_ingest_financial_statements.py。"""

from __future__ import annotations

import runpy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
target = ROOT / "问题一" / "scripts" / "batch_ingest_financial_statements.py"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

runpy.run_path(str(target), run_name="__main__")
