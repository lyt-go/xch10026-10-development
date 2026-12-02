"""测绘布点领域服务：跨模块约束 — 布点以项目为前提，坐标数据联动钻孔定位。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class SurveyPointService(BaseModuleService):
    MODULE = "survey_point"
    ENTITY = "测点档案"
    OPERATION_TERM = "确认测点"
    ACTION_HOLD = None
    LIST_FIELDS = ["测点编号", "所属项目", "坐标X", "坐标Y", "高程", "测点类型", "布设人", "备注说明"]
    REQUIRED_FIELDS = ["测点编号", "所属项目", "坐标X"]
    STATUS_ORDER = ["待布设", "已布设", "已复测", "已废弃"]
    ACTION_RULES = {"确认测点": "已布设", "复测坐标": "已复测", "废弃测点": "已废弃"}
    NEGATIVE_ACTIONS = []

    def _check_cross_constraint(
        self,
        entry: dict[str, Any],
        action: str,
        target: str,
        values: dict[str, Any],
    ) -> str | None:
        """确认测点前需所属项目已立项。"""
        if action == "确认测点":
            project_name = entry.get("所属项目", "")
            proj_rows = store.rows("project_register")
            proj = next((r for r in proj_rows if r.get("项目名称") == project_name), None)
            if not proj:
                return f"cross_constraint_survey_point_{project_name}_project_not_found"
            if proj.get("status") == "待立项":
                return f"cross_constraint_survey_point_{project_name}_project_not_approved"
        return None

    def compute_survey_network(self, project_name: str) -> dict[str, Any]:
        """计算测绘点网数据，供看板可视化。"""
        rows = store.rows(self.MODULE)
        points = [
            {"id": r.get("测点编号"), "x": r.get("坐标X"), "y": r.get("坐标Y"),
             "elevation": r.get("高程"), "type": r.get("测点类型"), "status": r.get("status")}
            for r in rows if r.get("所属项目") == project_name
        ]
        return {
            "project": project_name,
            "total_points": len(points),
            "active_points": sum(1 for p in points if p["status"] not in ("已废弃",)),
            "points": points,
        }