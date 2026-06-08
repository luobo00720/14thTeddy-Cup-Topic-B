#!/usr/bin/env python3
"""验证硅基流动 API 是否可用（需在项目根目录执行）。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.llm_client import chat_once


def main() -> None:
    reply = chat_once(
        "你是助手，回答极其简短。",
        "用一句话回答：1+1等于几？",
        temperature=0,
    )
    print("模型回复:", reply)


if __name__ == "__main__":
    main()

