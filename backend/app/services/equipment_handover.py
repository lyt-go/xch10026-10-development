"""仪器移交领域服务：登记一支仪器的经办机构变化与移交范围，接续原签证。

流程要点：
  待交接 --确认生效--> 已生效
  已生效 --发起接续(沿用见证读数)--> 乙在原签证上签署接管复核（签证生效）
  已生效 --发起接续(独立复测)----> 原签证标记待复测（处理须等乙复测完成）

移交生效时原签证可能仍是「待接管」（时间冲突），这是允许的：
生效只改变经办机构，不代表原签证已生效；签证生效只由乙的接管复核决定。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.equipment_calib import (
    EFFECTIVE_VISA_STATUS,
    EquipmentCalibService,
    _truthy,
    handover_for_instrument,
    is_visa,
)
from app.store import store


class EquipmentHandoverService(BaseModuleService):
    MODULE = "equipment_handover"
    ENTITY = "移交单"
    OPERATION_TERM = "确认生效"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "移交单号", "仪器名称", "仪器编号", "移交范围", "测次", "测线编号",
        "转出机构", "接收机构", "经办机构", "接管人", "移交日期", "生效日期",
        "签证编号", "签发簿", "备注说明",
    ]
    REQUIRED_FIELDS = ["移交单号", "仪器名称", "仪器编号", "移交范围"]
    STATUS_ORDER = ["待交接", "已生效", "已退回"]
    ACTION_RULES = {
        "确认生效": "已生效",
        "发起接续": "已生效",
        "接续原签证": "已生效",
        "退回移交": "已退回",
    }
    # 移交单只表达“待交接 / 已生效 / 已退回”三种事实。
    NEGATIVE_ACTIONS = ["退回移交"]
    EXTRA_FIELDS = [
        "签证编号", "签发簿", "接管人", "生效日期", "接管复核约因",
        "见证读数", "见证读数已核", "旧证回查", "测次", "测线编号",
    ]

    # ---------------- 动作 ----------------

    def _run_action(
        self,
        entry_id: int,
        action: str,
        values: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        values = values or {}
        if action in ("发起接续", "接续原签证"):
            return self._start_continuation(entry_id, values)
        return super()._run_action(entry_id, action, values)

    def _check_cross_constraint(
        self,
        entry: dict[str, Any],
        action: str,
        target: str,
        values: dict[str, Any],
    ) -> str | None:
        if action in ("确认生效", "发起接续", "接续原签证"):
            if str(entry.get("status")) == "已退回":
                return f"handover_{action}_denied_returned_{entry.get('移交单号')}"
            actor = str(values.get("经办机构") or entry.get("经办机构") or "").strip()
            receiver = str(entry.get("接收机构") or "").strip()
            # 交接生效须由接收机构确认；若请求没带机构信息（后台动作），不强行拦截。
            if values.get("经办机构") and receiver and actor != receiver:
                return (
                    f"handover_{action}_denied_receiver_only_"
                    f"{entry.get('移交单号')}"
                )
        return None

    def _propagate_status_change(
        self,
        entry: dict[str, Any],
        action: str,
        target: str,
        values: dict[str, Any] | None = None,
    ) -> None:
        if action in ("确认生效",):
            entry["生效日期"] = str(
                (values or {}).get("生效日期") or entry.get("生效日期") or "2026-12-02"
            )
            entry["经办机构"] = str(entry.get("接收机构") or entry.get("经办机构") or "")
            # 移交生效时若原签证尚未生效，记录这处时间冲突的事实，但不擅自改签证。
            visa = self._find_visa(entry)
            if visa is not None and not visa.get("effective"):
                entry["接管冲突"] = (
                    f"移交已生效时原签证 {visa.get('visa_no')} 仍为"
                    f"「{visa.get('status')}」，待乙接管复核或独立复测后生效"
                )

    # ---------------- 接续 ----------------

    def _find_visa(self, handover: dict[str, Any]) -> dict[str, Any] | None:
        visa_no = str(handover.get("签证编号") or "").strip()
        if visa_no:
            found = next(
                (
                    r for r in store.rows("equipment_calib")
                    if is_visa(r) and str(r.get("visa_no")) == visa_no
                ),
                None,
            )
            if found is not None:
                return found
        instrument_no = str(handover.get("仪器编号") or "")
        test_point = str(handover.get("测次") or "")
        return next(
            (
                r for r in store.rows("equipment_calib")
                if is_visa(r)
                and str(r.get("仪器编号")) == instrument_no
                and str(r.get("test_point") or r.get("测次")) == test_point
            ),
            None,
        )

    @staticmethod
    def _continuation_method(values: dict[str, Any]) -> str:
        raw = " ".join(
            str(values.get(key) or "")
            for key in ("方式", "接管方式", "接续方式", "method")
        ).strip()
        if not raw:
            # 默认沿用见证读数；只有明确要求复测时才走复测。
            return "沿用见证读数"
        if any(word in raw for word in ("独立复测", "复测", "重测", "retest")):
            return "独立复测"
        return "沿用见证读数"

    def _start_continuation(
        self, handover_id: int, values: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, handover_id)
        if entry is None:
            return None, f"移交单 {handover_id} 不存在或已归档"
        if str(entry.get("status")) == "已退回":
            return None, f"移交单 {entry.get('移交单号')} 已退回，不能发起接续"
        actor = str(
            values.get("经办机构") or entry.get("接收机构") or entry.get("经办机构") or ""
        ).strip()
        receiver = str(entry.get("接收机构") or "").strip()
        if actor and receiver and actor != receiver:
            return None, (
                f"handover_continuation_denied_receiver_only_"
                f"{entry.get('移交单号')}"
            )
        method = self._continuation_method(values)

        visa = self._find_visa(entry)
        if visa is None:
            return None, (
                f"handover_continuation_visa_not_found_"
                f"{entry.get('签证编号') or entry.get('仪器编号')}"
            )

        calib = EquipmentCalibService()
        if method == "独立复测":
            reason = str(
                values.get("复测原因") or values.get("原因") or values.get("reason")
                or "乙要求独立复测，不沿用甲现场检定读数"
            ).strip()
            action_values = {
                "经办机构": str(entry.get("接收机构") or ""),
                "经办人": str(values.get("经办人") or ""),
                "原因": reason,
            }
            visa_result, message = calib.run_action(
                int(visa["id"]), "标记待复测", values=action_values
            )
        else:
            action_values = {
                "经办机构": str(entry.get("接收机构") or ""),
                "经办人": str(values.get("经办人") or ""),
                "核对见证读数": True,
            }
            visa_result, message = calib.run_action(
                int(visa["id"]), "签署接管复核", values=action_values
            )

        if visa_result is None:
            return None, message

        entry["status"] = "已生效"
        entry["pending"] = False
        entry["abnormal"] = False
        entry["经办机构"] = str(entry.get("接收机构") or entry.get("经办机构") or "")
        entry["生效日期"] = str(values.get("生效日期") or entry.get("生效日期") or "2026-12-02")
        entry["接管复核约因"] = (
            "沿用原见证读数" if method == "沿用见证读数"
            else str(visa_result.get("recalib_reason") or "独立复测")
        )
        entry["接管方式"] = method
        entry["签证状态"] = str(visa_result.get("status"))
        entry["见证读数已核"] = bool(visa_result.get("witness_readings_verified"))

        # 同一请求里带着 D6 原测线的处理：只纳入同一事务，回执里说明结果。
        line_result = self._process_line_together(entry, visa_result, values)
        if line_result is not None:
            entry["处理回执"] = line_result
        return entry, message

    def _process_line_together(
        self,
        handover: dict[str, Any],
        visa: dict[str, Any],
        values: dict[str, Any],
    ) -> dict[str, Any] | None:
        line_no = str(
            values.get("测线编号") or handover.get("测线编号") or ""
        ).strip()
        line = next(
            (
                row for row in store.rows("seismic_survey")
                if str(row.get("测线编号")) == line_no
            ),
            None,
        ) if line_no else None
        if line is None or not _truthy(values.get("同时提交处理")):
            return None

        from app.services.seismic_survey import SeismicSurveyService

        method = self._continuation_method(values)
        seismic = SeismicSurveyService()
        result, message = seismic.run_action(
            int(line["id"]),
            "处理数据",
            {
                "测次": str(handover.get("测次") or ""),
                "仪器编号": str(handover.get("仪器编号") or ""),
                "处理人": str(handover.get("接收机构") or ""),
            },
        )
        if result is not None:
            line["processing_status"] = "已处理"
            line["processed_basis"] = (
                "核过原见证读数后已处理"
                if method == "沿用见证读数"
                else "乙独立复测后已处理"
            )
            return {
                "processed": True,
                "line_no": line_no,
                "visa_no": result.get("visa_no"),
                "basis": line["processed_basis"],
                "message": message,
            }
        # 尚未生效：把原测线登记为等乙复测/接管复核，方便后续从原测线继续。
        line["processing_status"] = (
            "待乙复测" if str(visa.get("status")) == "待复测" else "待接管复核"
        )
        pending_visa = visa
        return {
            "processed": False,
            "line_no": line_no,
            "visa_no": pending_visa.get("visa_no"),
            "visa_status": visa.get("status"),
            "processing_status": line["processing_status"],
            "remaining_work": (
                "乙独立复测并在同一签证上补签接管复核后，方可处理原测线"
                if str(visa.get("status")) == "待复测"
                else "接管复核签发后，方可处理原测线"
            ),
            "message": message,
        }

    # ---------------- 查询 ----------------

    def result_detail(
        self, entry: dict[str, Any] | None, action: str, values: dict[str, Any]
    ) -> dict[str, Any] | None:
        if entry is None:
            return None
        if action not in ("发起接续", "接续原签证", "确认生效"):
            return None
        visa = self._find_visa(entry)
        detail: dict[str, Any] = {
            "handover_no": entry.get("移交单号"),
            "status": entry.get("status"),
            "test_point": entry.get("测次"),
            "line_no": entry.get("测线编号"),
            "continuation": entry.get("接管方式"),
        }
        if visa is not None:
            detail.update(
                {
                    "visa_no": visa.get("visa_no"),
                    "visa_status": visa.get("status"),
                    "visa_effective": bool(visa.get("effective")),
                    "visa_org": visa.get("issued_org") or visa.get("issuing_book"),
                    "visa_detail": EquipmentCalibService().visa_trace(visa),
                    "remaining_work": (
                        "乙独立复测并在同一签证上补签接管复核"
                        if str(visa.get("status")) == "待复测"
                        else (
                            None if visa.get("effective")
                            else "乙核对见证读数或自行复测后签署接管复核"
                        )
                    ),
                }
            )
        if entry.get("处理回执"):
            detail["processing"] = entry["处理回执"]
        return detail

    def old_visa_trace(self, visa_no: str) -> dict[str, Any] | None:
        """已办结旧证回查：实际经办人、适用设备。"""
        if not visa_no:
            return None
        visa = next(
            (
                r for r in store.rows("equipment_calib")
                if str(r.get("visa_no")) == visa_no
            ),
            None,
        )
        if visa is None:
            return None
        return {
            "visa_no": visa.get("visa_no"),
            "status": visa.get("status"),
            "effective": bool(visa.get("effective")),
            "superseded": bool(visa.get("superseded")),
            "superseded_by": visa.get("superseded_by"),
            "实际经办人": visa.get("verified_by"),
            "经办机构": visa.get("issued_org") or visa.get("issuing_book"),
            "适用设备": visa.get("仪器编号"),
            "测次": visa.get("test_point") or visa.get("测次"),
            "测线编号": visa.get("测线编号"),
            "签发簿": visa.get("issuing_book"),
            "签发日期": visa.get("sign_date"),
            "witness_readings": visa.get("witness_readings"),
        }
