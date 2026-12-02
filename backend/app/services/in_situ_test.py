"""原位测试领域服务：跨模块约束 — 测试以钻孔为操作场地，测试数据联动承载力分析。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class InSituTestService(BaseModuleService):
    MODULE = "in_situ_test"
    ENTITY = "测试记录"
    OPERATION_TERM = "开始测试"
    ACTION_HOLD = None
    LIST_FIELDS = ["测试编号", "测试钻孔", "测试类型", "测试深度", "测试结果", "操作人", "测试日期", "备注说明"]
    REQUIRED_FIELDS = ["测试编号", "测试钻孔", "测试类型"]
    STATUS_ORDER = ["待测试", "已测试", "已记录", "异常数据"]
    ACTION_RULES = {"开始测试": "已测试", "记录数据": "已记录", "标记异常": "异常数据"}
    NEGATIVE_ACTIONS = []

    def _check_cross_constraint(
        self,
        entry: dict[str, Any],
        action: str,
        target: str,
        values: dict[str, Any],
    ) -> str | None:
        """开始测试前钻孔须已钻进；记录数据前设备须已标定。"""
        if action == "开始测试":
            bh_id = entry.get("测试钻孔", "")
            bh_rows = store.rows("borehole_record")
            bh = next((r for r in bh_rows if r.get("钻孔编号") == bh_id), None)
            if not bh:
                return f"cross_constraint_in_situ_{bh_id}_borehole_not_found"
            if bh.get("status") == "待开孔":
                return f"cross_constraint_in_situ_{bh_id}_borehole_not_started"
        if action == "记录数据":
            equip_rows = store.rows("equipment_calib")
            valid_equip = any(
                r.get("status") == "已标定" and not r.get("abnormal")
                for r in equip_rows
            )
            if not valid_equip and equip_rows:
                return f"cross_constraint_in_situ_no_valid_equipment"
        return None

    def _propagate_status_change(
        self,
        entry: dict[str, Any],
        action: str,
        target: str,
        values: dict[str, Any] | None = None,
    ) -> None:
        """标记异常时，联动将钻孔标记为异常。"""
        if action == "标记异常":
            bh_id = entry.get("测试钻孔", "")
            with store.edit("borehole_record"):
                bh_rows = store.rows("borehole_record")
                for bh in bh_rows:
                    if bh.get("钻孔编号") == bh_id:
                        bh["abnormal"] = True
                        break

    def get_tests_for_bearing_capacity(self, borehole_id: str) -> list[dict[str, Any]]:
        """获取可用于承载力分析的测试数据。"""
        rows = store.rows(self.MODULE)
        return [
            r for r in rows
            if r.get("测试钻孔") == borehole_id and r.get("status") == "已记录"
        ]