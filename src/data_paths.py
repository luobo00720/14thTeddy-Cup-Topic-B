"""赛题数据目录内常用文件路径解析（兼容「正式数据 / 测试数据」下附件命名差异）。"""

from __future__ import annotations

from pathlib import Path


def resolve_attachment1_xlsx(data_dir: Path) -> Path:
    """返回附件 1 Excel 路径。

    优先使用比赛/仓库默认文件名；否则取 ``data_dir`` 下第一个 ``附件1*.xlsx``（排除临时文件 ``~$``）。
    """
    preferred = data_dir / "附件1：中药上市公司基本信息（截至到2025年12月22日）.xlsx"
    if preferred.is_file():
        return preferred

    candidates = sorted(
        p
        for p in data_dir.glob("附件1*.xlsx")
        if p.is_file() and not p.name.startswith("~$")
    )
    if not candidates:
        raise FileNotFoundError(f"在 {data_dir} 下未找到附件1（期望 附件1*.xlsx）")
    return candidates[0]
