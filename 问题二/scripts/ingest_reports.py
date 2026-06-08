from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import load_settings
from app.pipelines.report_ingestion import ReportIngestionPipeline


def main() -> None:
    settings = load_settings()
    reports_dir = settings.project_root / "data" / "raw" / "reports"
    pipeline = ReportIngestionPipeline(settings.database_path)
    parsed = pipeline.run(Path(reports_dir))

    print(f"发现并处理 {len(parsed)} 份报告。")
    for item in parsed[:5]:
        print(f"- {item.source_file}")
        for message in item.validation_messages:
            print(f"  * {message}")


if __name__ == "__main__":
    main()
