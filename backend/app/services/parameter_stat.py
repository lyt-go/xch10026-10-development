"""参数统计领域服务：跨模块约束 — 统计基于地层和试验数据，复核后禁用修改。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class ParameterStatService(BaseModuleService):
    MODULE = "parameter_stat"
    ENTITY = "统计成果"
    OPERATION_TERM = "提交统计"
    ACTION_HOLD = None
    LIST_FIELDS = ["统计范围", "参数名称", "样本数量", "最大值", "最小值", "标准差", "统计人", "备注说明"]
    REQUIRED_FIELDS = ["统计范围", "参数名称", "样本数量"]
    STATUS_ORDER = ["待统计", "已统计", "已复核", "需修正"]
    ACTION_RULES = {"提交统计": "已统计", "复核通过": "已复核", "申请修正": "需修正"}
    NEGATIVE_ACTIONS = []

    def _check_cross_constraint(
        self,
        entry: dict[str, Any],
        action: str,
        target: str,
        values: dict[str, Any],
    ) -> str | None:
        """提交统计前必须确保有试验数据或地层数据可统计。"""
        if action == "提交统计":
            scope = entry.get("统计范围", "")
            lab_rows = store.rows("lab_test")
            if not lab_rows:
                stratum_rows = store.rows("stratum_layer")
                if not stratum_rows:
                    return f"cross_constraint_param_stat_no_source_data"
        return None

    def compute_parameter_distribution(
        self, borehole_id: str, param_name: str
    ) -> dict[str, Any]:
        """对指定钻孔的试验参数进行分布统计。"""
        lab_rows = store.rows("lab_test")
        values: list[float] = []
        for lab in lab_rows:
            result = str(lab.get("试验结果", ""))
            if param_name in result or not result:
                continue
            try:
                val = float(result.replace(param_name, "").replace("=", "").strip())
                values.append(val)
            except (ValueError, TypeError):
                continue
        if not values:
            return {"borehole_id": borehole_id, "param_name": param_name, "error": "无有效数据"}
        values.sort()
        n = len(values)
        avg = sum(values) / n
        variance = sum((v - avg) ** 2 for v in values) / (n - 1) if n > 1 else 0
        return {
            "borehole_id": borehole_id,
            "param_name": param_name,
            "sample_count": n,
            "min": values[0],
            "max": values[-1],
            "mean": round(avg, 3),
            "stdev": round(variance ** 0.5, 3),
            "cv_percent": round(variance ** 0.5 / avg * 100, 1) if avg else 0,
            "sorted_values": values,
        }