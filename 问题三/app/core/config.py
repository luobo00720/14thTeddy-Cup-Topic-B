from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

try:  # 复用问题一的 .env（项目根目录）
    from dotenv import load_dotenv  # type: ignore
except ImportError:  # pragma: no cover
    load_dotenv = None  # type: ignore


@dataclass(slots=True)
class DatabaseSettings:
    backend: str
    path: Path
    host: str | None = None
    port: int | None = None
    name: str | None = None
    user: str | None = None
    password: str | None = None
    charset: str = "utf8mb4"


@dataclass(slots=True)
class Settings:
    project_root: Path
    database: DatabaseSettings
    research_manifest_path: Path
    result_dir: Path
    log_dir: Path
    task2_excel_path: Path
    task3_excel_path: Path
    llm_backend: str = "mock"
    llm: "LLMSettings" | None = None

    @property
    def database_path(self) -> Path:
        return self.database.path


@dataclass(slots=True)
class LLMSettings:
    api_key: str
    base_url: str
    sql_model: str
    analysis_model: str | None = None


def _get_env(primary: str, fallbacks: tuple[str, ...] = (), default: str = "") -> str:
    value = os.getenv(primary, "")
    if value:
        return value
    for key in fallbacks:
        value = os.getenv(key, "")
        if value:
            return value
    return default


def _load_yaml(path: Path) -> dict[str, Any]:
    try:
        import yaml
    except ImportError:  # pragma: no cover
        return {}

    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise ValueError(f"配置文件格式不正确: {path}")
    return raw


def _load_raw_config(config_path: Path) -> dict[str, Any]:
    if config_path.exists():
        return _load_yaml(config_path)

    example_path = config_path.with_name("settings.example.yaml")
    if example_path.exists():
        return _load_yaml(example_path)
    return {}


def load_settings(config_path: Path | None = None) -> Settings:
    project_root = Path(__file__).resolve().parents[2]
    # 优先加载项目根目录 .env，复用问题一的参数（SILICONFLOW_* / MYSQL_*）
    repo_root = project_root.parent
    if load_dotenv is not None:
        load_dotenv(repo_root / ".env")

    config_path = config_path or project_root / "config" / "settings.yaml"
    raw = _load_raw_config(config_path)

    db_raw = raw.get("database", {})
    backend_env = os.getenv("TAIDI_DB_BACKEND", "").lower()
    if not backend_env:
        # 若问题一已配置 MYSQL_*，默认认为问题二也走 mysql（除非 settings.yaml 显式指定）
        if os.getenv("MYSQL_HOST") or os.getenv("MYSQL_DATABASE"):
            backend_env = "mysql"
    backend = (backend_env or str(db_raw.get("backend", "sqlite"))).lower()

    db_path = project_root / os.getenv("TAIDI_DB_PATH", str(db_raw.get("path", "data/structured/financial.db")))

    database = DatabaseSettings(
        backend=backend,
        path=db_path,
        host=_get_env("TAIDI_DB_HOST", ("MYSQL_HOST",), str(db_raw.get("host") or "")) or None,
        port=int(_get_env("TAIDI_DB_PORT", ("MYSQL_PORT",), str(db_raw.get("port", 3306))))
        if backend == "mysql"
        else None,
        name=_get_env("TAIDI_DB_NAME", ("MYSQL_DATABASE",), str(db_raw.get("name") or "")) or None,
        user=_get_env("TAIDI_DB_USER", ("MYSQL_USER",), str(db_raw.get("user") or "")) or None,
        password=_get_env("TAIDI_DB_PASSWORD", ("MYSQL_PASSWORD",), str(db_raw.get("password") or "")) or None,
        charset=_get_env("TAIDI_DB_CHARSET", ("MYSQL_CHARSET",), str(db_raw.get("charset", "utf8mb4"))) or "utf8mb4",
    )

    research_path = project_root / raw.get("knowledge_base", {}).get(
        "research_manifest",
        "data/kb/research_manifest.jsonl",
    )
    result_dir = project_root / raw.get("outputs", {}).get("result_dir", "result")
    log_dir = project_root / raw.get("outputs", {}).get("log_dir", "logs")
    task2_excel = project_root / raw.get("outputs", {}).get("task2_excel", "result/result_2.xlsx")
    task3_excel = project_root / raw.get("outputs", {}).get("task3_excel", "result/result_3.xlsx")

    llm_raw = raw.get("llm", {}) if isinstance(raw.get("llm", {}), dict) else {}
    llm_backend = _get_env("TAIDI_LLM_BACKEND", (), str(llm_raw.get("backend", raw.get("llm_backend", "mock"))))
    if not llm_backend or llm_backend == "mock":
        # 若问题一已配置 SILICONFLOW_*，默认启用 openai 兼容调用
        if os.getenv("SILICONFLOW_API_KEY"):
            llm_backend = "openai"

    api_key = _get_env("TAIDI_LLM_API_KEY", ("SILICONFLOW_API_KEY",), str(llm_raw.get("api_key", "")))
    base_url = _get_env("TAIDI_LLM_BASE_URL", ("SILICONFLOW_BASE_URL",), str(llm_raw.get("base_url", "")))
    sql_model = _get_env(
        "TAIDI_LLM_SQL_MODEL",
        ("SILICONFLOW_MODEL",),
        str(llm_raw.get("sql_model", llm_raw.get("model", ""))),
    )
    analysis_model = _get_env("TAIDI_LLM_ANALYSIS_MODEL", (), str(llm_raw.get("analysis_model", ""))) or None
    llm_settings = None
    if llm_backend.lower() != "mock":
        if not api_key or not base_url or not sql_model:
            raise ValueError("llm.backend 非 mock 时，必须配置 llm.api_key / llm.base_url / llm.sql_model（可用环境变量覆盖）")
        llm_settings = LLMSettings(api_key=api_key, base_url=base_url, sql_model=sql_model, analysis_model=analysis_model)

    return Settings(
        project_root=project_root,
        database=database,
        research_manifest_path=research_path,
        result_dir=result_dir,
        log_dir=log_dir,
        task2_excel_path=task2_excel,
        task3_excel_path=task3_excel,
        llm_backend=llm_backend,
        llm=llm_settings,
    )
