"""物探测试领域服务：测线处理必须绑定本测次、本仪器的已生效 D6 签证。

处理数据（处理 / 提交处理 / 上报处理）前严格核验：
  1. 测线有测次绑定（test_point），否则无法对应签证；
  2. 该测次下存在本仪器（测线 equipment_no）的合格签证；
  3. 签证状态为「已签发」且 effective=True、未被取代；
  4. 别的仪器、别的测次的签证不能替用。
签证待乙复测时，回执返回原签证号和仍要做的工作。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.equipment_calib import (
    EFFECTIVE_VISA_STATUS,
    effective_visas,
    is_visa,
    pending_visa_for,
)
from app.store import store


PROCESS_ACTIONS = {"处理数据", "提交处理", "上报处理", "开始处理"}
PROCESSED_STATUS = "已处理"


class SeismicSurveyService(BaseModuleService):
    MODULE = "seismic_survey"
    ENTITY = "物探数据"
    OPERATION_TERM = "上传数据"
    ACTION_HOLD = None
    LIST_FIELDS = ["测线编号", "测试方法", "测线长度", "采集参数", "原始数据", "处理人", "测试日期", "备注说明"]
    REQUIRED_FIELDS = ["测线编号", "测试方法", "测线长度"]
    STATUS_ORDER = ["待采集", "已采集", "已处理", "异常测线"]
    ACTION_RULES = {
        "上传数据": "已采集",
        "处理数据": PROCESSED_STATUS,
        "提交处理": PROCESSED_STATUS,
        "上报处理": PROCESSED_STATUS,
        "标记异常": "异常测线",
    }
    NEGATIVE_ACTIONS = ["标记异常"]
    EXTRA_FIELDS = [
        "test_point", "测次", "equipment_no", "仪器编号", "visa_no",
        "visa_org", "processed_basis", "处理结论", "处理读数",
        "processing_status", "treatment_state",
    ]

    # ---------------- 动作前置约束 ----------------

    def _is_process(self, action: str) -> bool:
        return action in PROCESS_ACTIONS

    def _check_cross_constraint(
        self,
        entry: dict[str, Any],
        action: str,
        target: str,
        values: dict[str, Any],
    ) -> str | None:
        if not self._is_process(action):
            return None
        # 未采集完成不能处理。
        if str(entry.get("status")) not in ("已采集", PROCESSED_STATUS, "异常测线"):
            return f"cross_constraint_seismic_{entry.get('测线编号')}_not_collected"

        test_point = str(
            values.get("测次") or entry.get("test_point") or entry.get("测次") or ""
        ).strip()
        if not test_point:
            return f"cross_constraint_seismic_{entry.get('测线编号')}_test_point_required"

        instrument_no = str(
            values.get("仪器编号") or values.get("equipment_no")
            or entry.get("equipment_no") or ""
        ).strip()
        if not instrument_no:
            return f"cross_constraint_seismic_{entry.get('测线编号')}_instrument_required"

        explicit_visa = str(values.get("visa_no") or "").strip()
        if explicit_visa:
            visa = next(
                (r for r in store.rows("equipment_calib")
                 if str(r.get("visa_no")) == explicit_visa),
                None,
            )
            if visa is None:
                return f"cross_constraint_seismic_visa_not_found_{explicit_visa}"
            return self._validate_visa(
                entry, visa, test_point, instrument_no, explicit_visa
            )

        candidates = effective_visas(test_point=test_point, instrument_no=instrument_no)
        if candidates:
            return None
        # 没有生效签证时，给出具体原因：待复测、别的设备、别的测次或根本缺失。
        pending = pending_visa_for(test_point)
        if pending is not None:
            status = str(pending.get("status") or "未生效")
            return (
                f"cross_constraint_seismic_visa_not_effective_"
                f"{status}_{pending.get('visa_no')}_{test_point}"
            )
        other = self._nearest_non_matching_visa(test_point, instrument_no)
        if other is not None:
            if str(other.get("仪器编号")) != instrument_no:
                return (
                    f"cross_constraint_seismic_visa_other_equipment_"
                    f"{other.get('visa_no')}_{other.get('仪器编号')}"
                )
            return (
                f"cross_constraint_seismic_visa_other_test_point_"
                f"{other.get('visa_no')}_{other.get('test_point') or other.get('测次')}"
            )
        return f"cross_constraint_seismic_no_effective_visa_{test_point}"

    def _validate_visa(
        self,
        entry: dict[str, Any],
        visa: dict[str, Any],
        test_point: str,
        instrument_no: str,
        visa_no: str,
    ) -> str | None:
        if not is_visa(visa):
            return f"cross_constraint_seismic_visa_not_test_point_{visa_no}"
        visa_point = str(visa.get("test_point") or visa.get("测次") or "")
        if visa_point != test_point:
            return (
                f"cross_constraint_seismic_visa_other_test_point_"
                f"{visa_no}_{visa_point}"
            )
        if str(visa.get("仪器编号") or "") != instrument_no:
            return (
                f"cross_constraint_seismic_visa_other_equipment_"
                f"{visa_no}_{visa.get('仪器编号')}"
            )
        if str(visa.get("status")) != EFFECTIVE_VISA_STATUS or not visa.get("effective"):
            return f"cross_constraint_seismic_visa_not_effective_{visa_no}_{visa.get('status')}"
        if visa.get("superseded"):
            return f"cross_constraint_seismic_visa_superseded_{visa_no}"
        return None

    def _nearest_non_matching_visa(
        self, test_point: str, instrument_no: str
    ) -> dict[str, Any] | None:
        for row in store.rows("equipment_calib"):
            if not is_visa(row):
                continue
            if str(row.get("test_point") or row.get("测次")) == test_point and str(
                row.get("仪器编号")
            ) != instrument_no:
                return row
            if str(row.get("仪器编号")) == instrument_no and str(
                row.get("test_point") or row.get("测次")
            ) != test_point:
                return row
        return None

    # ---------------- 处理后登记实际使用的签证 ----------------

    def _propagate_status_change(
        self,
        entry: dict[str, Any],
        action: str,
        target: str,
        values: dict[str, Any] | None = None,
    ) -> None:
        if not self._is_process(action):
            return
        values = values or {}
        test_point = str(
            values.get("测次") or entry.get("test_point") or entry.get("测次") or ""
        ).strip()
        instrument_no = str(
            values.get("仪器编号") or values.get("equipment_no")
            or entry.get("equipment_no") or ""
        ).strip()
        visa = None
        explicit_visa = str(values.get("visa_no") or "").strip()
        if explicit_visa:
            visa = next(
                (r for r in store.rows("equipment_calib")
                 if str(r.get("visa_no")) == explicit_visa),
                None,
            )
        if visa is None:
            visa = next(
                iter(effective_visas(test_point=test_point, instrument_no=instrument_no)),
                None,
            )

        entry["test_point"] = test_point or entry.get("test_point")
        entry["测次"] = test_point or entry.get("测次")
        entry["equipment_no"] = instrument_no or entry.get("equipment_no")
        if visa is not None:
            entry["visa_no"] = visa.get("visa_no")
            entry["visa_org"] = visa.get("issued_org") or visa.get("issuing_book")
            entry["processed_basis"] = (
                "已核验并处理" if visa.get("witness_readings_verified")
                else "已处理"
            )
            entry["处理依据"] = (
                f"{visa.get('visa_no')}（{visa.get('issued_org') or visa.get('issuing_book')}签发，"
                f"设备 {visa.get('仪器编号')}，测次 {test_point}）"
            )
            entry["processing_status"] = "已处理"
        entry["处理人"] = str(
            values.get("处理人") or values.get("经办人") or entry.get("处理人") or ""
        ) or entry.get("处理人")

    # ---------------- 回执 ----------------

    def result_detail(
        self, entry: dict[str, Any] | None, action: str, values: dict[str, Any]
    ) -> dict[str, Any] | None:
        if entry is None or not self._is_process(action):
            # 处理被拒时 entry 为 None，仍旧给调用方返回待办信息。
            if action not in PROCESS_ACTIONS:
                return None
        test_point = str(
            values.get("测次") or (entry or {}).get("test_point")
            or (entry or {}).get("测次") or ""
        ).strip()
        instrument_no = str(
            values.get("仪器编号") or values.get("equipment_no")
            or (entry or {}).get("equipment_no") or ""
        ).strip()
        processed = entry is not None and str(entry.get("status")) == PROCESSED_STATUS
        if processed:
            return {
                "processed": True,
                "visa_no": entry.get("visa_no"),
                "visa_org": entry.get("visa_org"),
                "test_point": test_point,
                "line_no": entry.get("测线编号"),
                "processing_status": entry.get("processing_status") or "已处理",
                "basis": entry.get("处理依据"),
            }

        visa = pending_visa_for(test_point)
        if visa is None:
            return {
                "processed": False,
                "test_point": test_point,
                "remaining_work": "缺少本测次的有效 D6 签证，须先办理并签发签证",
            }
        return {
            "processed": False,
            "visa_no": visa.get("visa_no"),
            "test_point": test_point,
            "line_no": entry.get("测线编号") if entry else values.get("测线编号"),
            "visa_status": visa.get("status"),
            "visa_org": visa.get("issued_org") or visa.get("issuing_book"),
            "remaining_work": (
                "乙独立复测并在同一签证上补签接管复核后，方可处理原测线"
                if str(visa.get("status")) == "待复测"
                else "乙核对见证读数并签署接管复核后，方可处理原测线"
            ),
        }

    # ---------------- 兼容旧有汇总 ----------------

    def get_seismic_lines_summary(self) -> dict[str, Any]:
        rows = store.rows(self.MODULE)
        methods = {}
        for r in rows:
            method = r.get("测试方法", "未知")
            if method not in methods:
                methods[method] = {"count": 0, "total_length": 0.0}
            methods[method]["count"] += 1
            try:
                length = float(str(r.get("测线长度", "0")).replace("m", "").replace("km", "").strip())
                methods[method]["total_length"] += length
            except (ValueError, TypeError):
                continue
        return {
            "total_lines": len(rows),
            "completed": sum(1 for r in rows if r.get("status") == PROCESSED_STATUS),
            "abnormal": sum(1 for r in rows if r.get("abnormal")),
            "by_method": methods,
        }
