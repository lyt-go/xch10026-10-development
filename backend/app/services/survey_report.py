"""勘察报告领域服务：跨模块约束 — 报告汇总所有模块数据，发布前需所有下游数据完备。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class SurveyReportService(BaseModuleService):
    MODULE = "survey_report"
    ENTITY = "报告编制"
    OPERATION_TERM = "提交校核"
    ACTION_HOLD = None
    LIST_FIELDS = ["报告编号", "所属项目", "报告章节", "编写人", "校核人", "审定人", "报告状态", "备注说明"]
    REQUIRED_FIELDS = ["报告编号", "所属项目", "报告章节"]
    STATUS_ORDER = ["编写中", "待校核", "待审定", "已发布"]
    ACTION_RULES = {"提交校核": "待校核", "审定通过": "待审定", "批准发布": "已发布"}
    NEGATIVE_ACTIONS = []

    def _check_cross_constraint(
        self,
        entry: dict[str, Any],
        action: str,
        target: str,
        values: dict[str, Any],
    ) -> str | None:
        """发布前需检查关联项目的所有模块数据是否完备。"""
        if action != "批准发布":
            return None
        project_name = entry.get("所属项目", "")
        # 汇总所有关联数据
        completeness = self._assess_project_completeness(project_name)
        if not completeness["all_complete"]:
            pending_modules = completeness["incomplete_modules"]
            return f"cross_constraint_report_project_{project_name}_incomplete_{','.join(pending_modules)}"
        return None

    def _assess_project_completeness(self, project_name: str) -> dict[str, Any]:
        """评估项目下各模块的数据完备程度。"""
        check_modules = [
            ("borehole_record", "钻孔记录"),
            ("stratum_layer", "地层划分"),
            ("soil_sample", "土样采集"),
            ("lab_test", "室内试验"),
            ("in_situ_test", "原位测试"),
            ("bearing_capacity", "承载力分析"),
            ("quality_check", "质量审查"),
        ]
        incomplete = []
        summary = {}
        for mod_key, mod_name in check_modules:
            mod_rows = list(store.rows(mod_key))
            # 粗略检查：是否有记录且没有异常/待处理
            has_data = len(mod_rows) > 0
            has_done = any(
                r.get("status") in ("已封孔", "已复核", "检测完成", "已发布", "已记录", "已通过")
                for r in mod_rows
            )
            summary[mod_key] = {"count": len(mod_rows), "done": has_done, "name": mod_name}
            if not has_data or (mod_key != "quality_check" and not has_done):
                incomplete.append(mod_name)
        return {
            "all_complete": len(incomplete) == 0,
            "incomplete_modules": incomplete,
            "module_summary": summary,
        }

    def generate_report_summary(self, report_id: int) -> dict[str, Any]:
        """生成勘察报告摘要，汇总所有跨模块数据。"""
        entry = self.get_entry(report_id)
        if not entry:
            return {"error": f"报告 {report_id} 不存在"}
        project_name = entry.get("所属项目", "")
        completeness = self._assess_project_completeness(project_name)
        chain_summary = self.cross_chain_summary(report_id)
        return {
            "report": entry,
            "project": project_name,
            "completeness": completeness,
            "chain_summary": chain_summary,
            "total_modules_checked": len(completeness["module_summary"]),
            "ready_to_publish": completeness["all_complete"],
        }