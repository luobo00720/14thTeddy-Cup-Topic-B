from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

_ROOT = Path(__file__).resolve().parents[1]
load_dotenv(_ROOT / ".env")


def _get(name: str, default: str | None = None) -> str | None:
    v = os.environ.get(name, default)
    return v if v not in ("", None) else default


SILICONFLOW_API_KEY = _get("SILICONFLOW_API_KEY")
SILICONFLOW_BASE_URL = _get("SILICONFLOW_BASE_URL", "https://api.siliconflow.com/v1")
SILICONFLOW_MODEL = _get("SILICONFLOW_MODEL", "deepseek-ai/DeepSeek-V3")

MYSQL_HOST = _get("MYSQL_HOST", "127.0.0.1")
MYSQL_PORT = int(_get("MYSQL_PORT", "3306") or "3306")
MYSQL_USER = _get("MYSQL_USER", "root")
MYSQL_PASSWORD = _get("MYSQL_PASSWORD", "")
MYSQL_DATABASE = _get("MYSQL_DATABASE", "teddy_finance")

_DATA_DIR_ENV = _get("TAIDI_DATA_DIR")
DATA_DIR = (Path(_DATA_DIR_ENV) if _DATA_DIR_ENV else (_ROOT / "示例数据")).resolve()
