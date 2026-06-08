from __future__ import annotations

import json
import re
from dataclasses import asdict, is_dataclass
from datetime import datetime
from pathlib import Path
from typing import Any


def _json_safe(value: Any) -> Any:
    if is_dataclass(value):
        return {key: _json_safe(item) for key, item in asdict(value).items()}
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_json_safe(item) for item in value]
    if isinstance(value, tuple):
        return [_json_safe(item) for item in value]
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    try:
        json.dumps(value)
        return value
    except TypeError:
        return str(value)


class DebugLogSession:
    def __init__(self, log_path: Path, metadata: dict[str, Any]) -> None:
        self.log_path = log_path
        self.payload: dict[str, Any] = {
            "metadata": _json_safe(metadata),
            "steps": [],
            "result": None,
            "error": None,
        }

    def step(self, stage: str, **payload: Any) -> None:
        self.payload["steps"].append(
            {
                "time": datetime.now().isoformat(timespec="seconds"),
                "stage": stage,
                "payload": _json_safe(payload),
            }
        )

    def success(self, result: Any) -> None:
        self.payload["result"] = _json_safe(result)
        self._flush()

    def failure(self, error: BaseException) -> None:
        self.payload["error"] = {
            "type": type(error).__name__,
            "message": str(error),
        }
        self._flush()

    def _flush(self) -> None:
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self.log_path.write_text(
            json.dumps(self.payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )


class DebugLogger:
    def __init__(self, log_dir: Path) -> None:
        self.log_dir = log_dir

    def start(self, question_id: str, session_id: str, question: str) -> DebugLogSession:
        self.log_dir.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        slug = self._slugify(question)[:40]
        filename = f"{timestamp}_{question_id}_{session_id}_{slug}.json"
        return DebugLogSession(
            log_path=self.log_dir / filename,
            metadata={
                "question_id": question_id,
                "session_id": session_id,
                "question": question,
                "created_at": datetime.now().isoformat(timespec="seconds"),
            },
        )

    @staticmethod
    def _slugify(text: str) -> str:
        normalized = re.sub(r"\s+", "_", text.strip())
        normalized = re.sub(r'[<>:"/\\\\|?*]+', "_", normalized)
        return normalized or "question"
