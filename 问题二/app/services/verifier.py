from __future__ import annotations

from app.models.contracts import ExecutionResult, IntentDecision, VerificationResult


class Verifier:
    def verify(
        self,
        decision: IntentDecision,
        execution: ExecutionResult,
        image_count: int,
        evidence_count: int,
    ) -> VerificationResult:
        warnings: list[str] = []
        checks: list[str] = ["已完成意图识别"]

        if decision.needs_structured_data:
            checks.append("已检查结构化数据库查询链路")
            if execution.error:
                warnings.append("结构化查询未返回真实结果，需先完成数据库初始化和数据入库。")
            elif not execution.rows:
                warnings.append("结构化查询已执行，但没有命中记录，需要补充入库数据或调整字段映射。")
            else:
                checks.append(f"结构化查询返回 {len(execution.rows)} 条记录")

        if decision.needs_chart and image_count == 0:
            warnings.append("问题需要图表，但当前没有生成图像文件。")
        elif decision.needs_chart:
            checks.append(f"已生成 {image_count} 个图表文件")

        if decision.needs_research:
            checks.append("已检查非结构化研报引用链路")
            if evidence_count == 0:
                warnings.append("问题涉及研报增强，但当前未命中知识库证据。")
            else:
                checks.append(f"已命中 {evidence_count} 条研报证据")

        if decision.intent.value in {"research_only", "hybrid_analysis"} and not decision.needs_research:
            warnings.append("任务三分析意图未启用研报检索链路。")

        return VerificationResult(
            passed=not warnings,
            warnings=warnings,
            checks=checks,
        )
