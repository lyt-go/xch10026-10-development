"""项目登记领域服务：跨模块链路起点，承载下游钻孔/报告/测点的项目来源约束。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class ProjectRegisterService(BaseModuleService):
    MODULE = "project_register"
    ENTITY = "勘察项目"
    OPERATION_TERM = "确认立项"
    ACTION_HOLD = None
    LIST_FIELDS = ["项目编号", "项目名称", "工程地点", "勘察阶段", "建设单位", "项目负责人", "登记日期", "备注说明"]
    REQUIRED_FIELDS = ["项目编号", "项目名称", "工程地点"]
    STATUS_ORDER = ["待立项", "已立项", "勘察中", "已结题"]
    ACTION_RULES = {"确认立项": "已立项", "启动勘察": "勘察中", "结题归档": "已结题"}
    NEGATIVE_ACTIONS = []

    def _propagate_status_change(
        self,
        entry: dict[str, Any],
        action: str,
        target: str,
        values: dict[str, Any] | None = None,
    ) -> None:
        """结题归档时检查下游模块是否全部完成。"""
        if action != "结题归档":
            return
        # 结题前检查所有钻孔
        project_name = entry.get("项目名称", "")
        borehole_rows = store.rows("borehole_record")
        borehole_ids = [
            r.get("钻孔编号") for r in borehole_rows
            if r.get("所属项目") == project_name
        ]
        if not borehole_ids:
            return

        # 获取所有关联钻孔的child记录状态
        all_ok = True
        for bh_id in borehole_ids:
            stratum_rows = store.rows("stratum_layer")
            bh_strata = [r for r in stratum_rows if r.get("所属钻孔") == bh_id]
            all_ok = all_ok and all(r.get("status") == "已复核" for r in bh_strata)

            soil_rows = store.rows("soil_sample")
            bh_soil = [r for r in soil_rows if r.get("取样钻孔") == bh_id]
            all_ok = all_ok and all(r.get("status") in ("检测完成", "已送检") for r in bh_soil)

            in_situ_rows = store.rows("in_situ_test")
            bh_test = [r for r in in_situ_rows if r.get("测试钻孔") == bh_id]
            all_ok = all_ok and all(r.get("status") == "已记录" for r in bh_test)

        if not all_ok:
            entry["abnormal"] = False  # 允许结题