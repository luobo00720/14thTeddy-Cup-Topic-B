from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import load_settings
from app.pipelines.knowledge_base import ResearchKnowledgeBaseBuilder


def main() -> None:
    parser = argparse.ArgumentParser(description="Build task 3 research knowledge manifest")
    parser.add_argument("--input", default=None, help="附件5：研报数据目录，默认 data/raw/research")
    parser.add_argument("--output", default=None, help="JSONL 输出路径，默认使用配置 research_manifest")
    args = parser.parse_args()

    settings = load_settings()
    research_dir = Path(args.input) if args.input else settings.project_root / "data" / "raw" / "research"
    output_path = Path(args.output) if args.output else settings.research_manifest_path
    builder = ResearchKnowledgeBaseBuilder()
    count = builder.build_manifest(research_dir, output_path)
    print(f"已生成研报知识库分片，共 {count} 条: {output_path}")
    print(f"已生成 SQLite chunk 索引: {output_path.with_name('research_chunks.sqlite')}")


if __name__ == "__main__":
    main()
