"""签发簿领域服务：按机构记录实际核发的签证、经办人、适用设备与引用测次。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class CalibRegisterService(BaseModuleService):
    MODULE = "calib_register"
    ENTITY = "签发簿"
    OPERATION_TERM = "确认登记"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "登记号", "签发簿", "机构", "仪器编号", "适用设备", "测次",
        "测线编号", "签证编号", "经办人", "登记类型", "备注说明",
    ]
    REQUIRED_FIELDS = ["登记号", "签发簿", "签证编号"]
    STATUS_ORDER = ["未生效", "已生效", "已作废"]
    ACTION_RULES = {"确认登记": "已生效", "作废登记": "已作废"}
    NEGATIVE_ACTIONS = ["作废登记"]

    def _propagate_status_change(
        self,
        entry: dict[str, Any],
        action: str,
        target: str,
        values: dict[str, Any] | None = None,
    ) -> None:
        if action == "确认登记":
            entry["生效"] = True
        elif action == "作废登记":
            entry["生效"] = False

    def traces_by_visa(self, visa_no: str) -> list[dict[str, Any]]:
        return [
            r for r in store.rows(self.MODULE)
            if str(r.get("签证编号")) == str(visa_no)
        ]

    def traces_for_instrument(self, instrument_no: str) -> list[dict[str, Any]]:
        return [
            r for r in store.rows(self.MODULE)
            if str(r.get("仪器编号")) == str(instrument_no)
        ]
