"""仪器标定领域服务：标定记录 + 实际标定签证 + 机构接管复核。

普通标定记录沿用「待标定/已标定/已过期/不合格」四个状态；
仪器移交涉及的 D6 测次使用签证记录，额外状态：

  待接管  甲现场检定已完成、草稿已占甲签发簿，乙尚未签字 → 不是生效签证
  待复测  乙拒绝沿用见证读数、标明原因，等乙独立复测        → 不是生效签证
  已签发  乙（或授权机构）已在原签证上签字/完成复测           → 生效签证
  旧补件  甲从先前页面重送的旧补件，只登记不生效              → 不是生效签证

物探处理只认「已签发 + effective=True + 本仪器 + 本测次」的签证。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


VISA_STATUSES = ("待接管", "待复测", "已签发", "旧补件")
EFFECTIVE_VISA_STATUS = "已签发"


def _truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    return str(value).strip().lower() in {"1", "true", "yes", "y", "是", "对", "同意", "已核对"}


def _actor_org(entry: dict[str, Any], values: dict[str, Any]) -> str:
    """动作/登记的实际经办机构：优先取请求值，其次取记录上的标定机构/经办机构。"""
    for key in ("经办机构", "签发机构", "标定机构", "actor_org", "org"):
        candidate = str(values.get(key) or "").strip()
        if candidate:
            return candidate
    for key in ("经办机构", "签发机构", "标定机构", "issuing_book", "issued_org"):
        candidate = str(entry.get(key) or "").strip()
        if candidate:
            return candidate
    return ""


def _actor_name(entry: dict[str, Any], values: dict[str, Any]) -> str:
    for key in ("经办人", "标定人", "复核人", "签署人", "actor", "verified_by"):
        candidate = str(values.get(key) or "").strip()
        if candidate:
            return candidate
    return str(entry.get("verified_by") or entry.get("标定人") or "").strip()


def _receiver_operator(
    entry: dict[str, Any], values: dict[str, Any], receiver: str, role: str
) -> str:
    """接管/复测的实际经办人：只认请求里显式给的经办人，否则落到接收机构经办角色。

    不能回落到记录上的旧 verified_by/标定人，否则会把甲机构的历史经办人记成乙的。
    """
    for key in ("经办人", "复核人", "复测人", "签署人", "actor"):
        candidate = str(values.get(key) or "").strip()
        if candidate:
            return candidate
    return f"{receiver or '接收机构'}-{role}"


def is_visa(entry: dict[str, Any]) -> bool:
    """带测次绑定的标定记录才是签证；普通设备标定记录不参与物探核验。"""
    return bool(entry.get("test_point") or entry.get("测次") or entry.get("visa_no"))


def handover_for_instrument(instrument_no: str) -> dict[str, Any] | None:
    if not instrument_no:
        return None
    rows = store.rows("equipment_handover")
    return next(
        (r for r in rows if str(r.get("仪器编号", "")) == str(instrument_no)),
        None,
    )


def effective_visas(
    *, test_point: str | None = None, instrument_no: str | None = None
) -> list[dict[str, Any]]:
    rows = store.rows("equipment_calib")
    matches = []
    for row in rows:
        if not is_visa(row):
            continue
        if not row.get("effective"):
            continue
        if str(row.get("status")) != EFFECTIVE_VISA_STATUS:
            continue
        if row.get("superseded"):
            continue
        if test_point is not None and str(row.get("test_point") or row.get("测次")) != str(test_point):
            continue
        if instrument_no is not None and str(row.get("仪器编号")) != str(instrument_no):
            continue
        matches.append(row)
    return matches


def pending_visa_for(test_point: str) -> dict[str, Any] | None:
    """找一个尚未生效、但已在某机构待办的签证（用于回执里返回原签证号）。"""
    rows = store.rows("equipment_calib")
    for row in rows:
        if not is_visa(row):
            continue
        if str(row.get("test_point") or row.get("测次")) != str(test_point):
            continue
        if row.get("effective"):
            continue
        if str(row.get("status")) in ("待接管", "待复测", "旧补件"):
            if str(row.get("status")) != "旧补件":
                return row
    return None


def register_entry(
    *,
    book: str,
    instrument_no: str,
    test_point: str,
    line_no: str,
    visa_no: str,
    operator: str,
    entry_type: str,
    effective: bool,
    remark: str = "",
) -> dict[str, Any]:
    """在标定机构的签发簿里落一条签发/补件记录。"""
    entry = {
        "id": store.next_id("calib_register"),
        "status": "已生效" if effective else "未生效",
        "pending": not effective,
        "abnormal": False,
        "登记号": f"REG-{book[:1] or 'X'}-{store.next_id('calib_register'):02d}",
        "签发簿": book,
        "机构": book,
        "仪器编号": instrument_no,
        "适用设备": instrument_no,
        "测次": test_point,
        "测线编号": line_no,
        "签证编号": visa_no,
        "经办人": operator,
        "登记类型": entry_type,
        "生效": bool(effective),
        "备注说明": remark,
    }
    store.append("calib_register", entry)
    return entry


class EquipmentCalibService(BaseModuleService):
    MODULE = "equipment_calib"
    ENTITY = "标定记录"
    OPERATION_TERM = "确认标定"
    ACTION_HOLD = None
    LIST_FIELDS = ["仪器名称", "仪器编号", "标定日期", "标定结果", "有效期至", "标定人", "标定机构", "备注说明"]
    REQUIRED_FIELDS = ["仪器名称", "仪器编号", "标定日期"]
    STATUS_ORDER = ["待标定", "已标定", "已过期", "不合格", "待接管", "待复测", "已签发", "旧补件"]
    ACTION_RULES = {
        "确认标定": "已标定",
        "标记过期": "已过期",
        "停用设备": "不合格",
        "签署接管复核": EFFECTIVE_VISA_STATUS,
        "接管复核签署": EFFECTIVE_VISA_STATUS,
        "确认接管复核": EFFECTIVE_VISA_STATUS,
        "标记待复测": "待复测",
        "标明待复测": "待复测",
        "完成复测": EFFECTIVE_VISA_STATUS,
        "复测完成": EFFECTIVE_VISA_STATUS,
    }
    NEGATIVE_ACTIONS = ["停用设备"]
    EXTRA_FIELDS = [
        "visa_no", "is_d6", "test_point", "测次", "测线编号", "equipment_no",
        "issuing_book", "签发簿", "owner_org", "issued_org", "经办机构",
        "verified_by", "witness", "witness_readings", "witness_readings_verified",
        "recalib_required", "recalib_reason", "recalib_readings", "naming_stale",
        "handover", "依据移交单", "superseded", "supersedes", "effective",
        "takeover_review", "sign_date", "旧补件", "补件", "stale_supplement",
        "resend", "来源", "used_for", "接入测线", "原读数核对",
    ]

    # ---------------- 登记：新签证 / 旧补件 ----------------

    def _is_supplement(self, values: dict[str, Any]) -> bool:
        if _truthy(values.get("旧补件")) or _truthy(values.get("补件")):
            return True
        if _truthy(values.get("stale_supplement")) or _truthy(values.get("resend")):
            return True
        return str(values.get("来源") or "").strip() in ("旧补件", "补件", "旧补件重送")

    def _validate_create_values(self, values: dict[str, Any]) -> str | None:
        """新签证的经办权限；旧补件只登记、不按新证拦截。"""
        if self._is_supplement(values):
            # 甲可以从先前页面重送旧补件，但它不会成为现时签证。
            return None

        instrument_no = str(values.get("仪器编号") or "").strip()
        handover = handover_for_instrument(instrument_no)
        actor = _actor_org(values, values)
        transferor = str((handover or {}).get("转出机构") or "").strip()
        handover_ref = str(
            values.get("handover") or values.get("依据移交单") or ""
        ).strip()

        # 甲不能用移交单发起新证：只要借道移交单且动作方是转出机构，直接拒绝。
        if handover_ref and transferor and actor == transferor:
            return (
                f"visa_create_denied_transferor_via_handover_"
                f"{handover_ref or instrument_no}"
            )
        # 移交生效后，甲不能再发起当月的新签证。
        if (
            handover
            and str(handover.get("status")) == "已生效"
            and transferor
            and actor == transferor
        ):
            return (
                f"visa_create_denied_transferor_after_handover_effective_"
                f"{instrument_no}"
            )
        return None

    def _after_create(self, entry: dict[str, Any], values: dict[str, Any]) -> None:
        instrument_no = str(entry.get("仪器编号") or "")
        test_point = str(entry.get("test_point") or entry.get("测次") or values.get("测次") or "").strip()
        line_no = str(entry.get("测线编号") or values.get("测线编号") or "").strip()
        visa_no = str(entry.get("visa_no") or values.get("visa_no") or "").strip()
        if not visa_no and test_point:
            visa_no = f"V-{test_point}-NEW-{entry['id']}"
        book = str(entry.get("标定机构") or entry.get("经办机构") or values.get("签发簿") or "").strip()

        if self._is_supplement(values):
            entry["status"] = "旧补件"
            entry["pending"] = False
            entry["abnormal"] = False
            entry["effective"] = False
            entry["superseded"] = False
            entry["visa_no"] = visa_no or str(values.get("visa_no") or "")
            entry["test_point"] = test_point or None
            entry["测次"] = test_point or None
            entry["issuing_book"] = str(values.get("签发簿") or book or "甲机构")
            entry["经办机构"] = str(values.get("经办机构") or book or "甲机构")
            entry["旧补件"] = True
            entry["备注说明"] = (
                f"旧补件重送：{values.get('备注说明') or ''}"
                "（仅登记，不构成现时签证）"
            )
            register_entry(
                book=entry["issuing_book"],
                instrument_no=instrument_no,
                test_point=test_point,
                line_no=line_no,
                visa_no=entry["visa_no"],
                operator=str(entry.get("标定人") or entry.get("经办机构") or ""),
                entry_type="旧补件重送",
                effective=False,
                remark="甲从先前页面重送旧补件，不转为现时签证",
            )
            return

        # 正常新签证：登记后是待签草稿，需「确认标定」才生效。
        entry["status"] = "待标定"
        entry["pending"] = True
        entry["effective"] = False
        entry["superseded"] = False
        entry["visa_no"] = visa_no or None
        entry["test_point"] = test_point or None
        entry["测次"] = test_point or None
        entry["测线编号"] = line_no or None
        entry["is_d6"] = test_point == "D6"
        entry["issuing_book"] = book
        entry["owner_org"] = book
        entry["issued_org"] = None
        entry["经办机构"] = book
        if entry.get("handover") or entry.get("依据移交单"):
            entry["handover"] = entry.get("handover") or entry.get("依据移交单")

    # ---------------- 动作 ----------------

    def _run_action(
        self,
        entry_id: int,
        action: str,
        values: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        values = values or {}
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"

        if is_visa(entry):
            if action in ("签署接管复核", "接管复核签署", "确认接管复核"):
                return self._sign_takeover_review(entry, values)
            if action in ("标记待复测", "标明待复测"):
                return self._mark_retest(entry, values)
            if action in ("完成复测", "复测完成"):
                return self._complete_retest(entry, values)
            if action == "确认标定":
                return self._issue_new_visa(entry, values)
            if action == "标记过期":
                entry["effective"] = False
                entry["naming_stale"] = True
                return super()._run_action(entry_id, action, values)

        return super()._run_action(entry_id, action, values)

    def _sign_takeover_review(
        self, entry: dict[str, Any], values: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str]:
        """乙核对已交付的见证读数，并在原签证上签署接管复核。"""
        if str(entry.get("status")) != "待接管":
            return None, f"visa_takeover_review_invalid_status_{entry.get('status')}"
        handover = handover_for_instrument(str(entry.get("仪器编号") or ""))
        receiver = str((handover or {}).get("接收机构") or "").strip()
        explicit = str(values.get("经办机构") or "").strip()
        if not receiver:
            return None, "visa_takeover_review_handover_missing_receiver"
        # 只有接收机构可签；未显式给机构时按接收机构经办（记录上残留的甲机构不算现职）。
        if explicit and explicit != receiver:
            return None, (
                f"visa_takeover_review_denied_actor_{explicit}_"
                f"receiver_{receiver}"
            )
        if not _truthy(values.get("核对见证读数", True)):
            return None, "visa_takeover_review_witness_not_checked"

        witness = str(
            (handover or {}).get("见证读数")
            or entry.get("witness_readings")
            or ""
        ).strip()
        if not witness:
            return None, "visa_takeover_review_witness_readings_missing"

        operator = _receiver_operator(entry, values, receiver, "接管复核员")
        entry["status"] = EFFECTIVE_VISA_STATUS
        entry["pending"] = False
        entry["abnormal"] = False
        entry["effective"] = True
        entry["superseded"] = False
        entry["naming_stale"] = False
        entry["recalib_required"] = False
        entry["witness_readings_verified"] = True
        entry["issued_org"] = receiver
        entry["owner_org"] = receiver
        entry["issuing_book"] = receiver
        entry["经办机构"] = receiver
        entry["归属机构"] = receiver
        entry["归属状态"] = "已生效"
        entry["verified_by"] = operator
        entry["takeover_review"] = "已核对原见证读数并签署接管复核"
        entry["sign_date"] = str(values.get("签署日期") or "2026-12-02")
        entry["handover"] = str((handover or {}).get("移交单号") or entry.get("handover") or "")
        self._supersede_other_visas(entry)

        if handover is not None:
            handover["见证读数已核"] = True
            handover["接管人"] = operator
            handover["接管复核约因"] = "沿用原见证读数"
            if str(handover.get("status")) == "待交接":
                # 接管动作先于交接生效时，不擅自把移交单判成已生效；
                # 只记录接管人，生效仍走「确认生效」。
                handover["接管人"] = operator
            register_entry(
                book=receiver,
                instrument_no=str(entry.get("仪器编号") or ""),
                test_point=str(entry.get("test_point") or ""),
                line_no=str(entry.get("测线编号") or ""),
                visa_no=str(entry.get("visa_no") or ""),
                operator=operator,
                entry_type="接管复核签发",
                effective=True,
                remark="乙核对见证读数后在原签证上签署接管复核",
            )
        return entry, f"签证 {entry.get('visa_no')} 已由{receiver}签署接管复核并生效"

    def _mark_retest(
        self, entry: dict[str, Any], values: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str]:
        """乙不沿用见证读数，标明原因，等自己复测后再完成同一签证。"""
        if str(entry.get("status")) not in ("待接管", "待复测"):
            return None, f"visa_mark_retest_invalid_status_{entry.get('status')}"
        handover = handover_for_instrument(str(entry.get("仪器编号") or ""))
        receiver = str((handover or {}).get("接收机构") or "").strip()
        explicit = str(values.get("经办机构") or "").strip()
        if receiver and explicit and explicit != receiver:
            return None, (
                f"visa_mark_retest_denied_actor_{explicit}_receiver_{receiver}"
            )
        reason = str(
            values.get("原因") or values.get("复测原因") or values.get("reason") or ""
        ).strip()
        if not reason:
            return None, "visa_mark_retest_reason_required"

        operator = _receiver_operator(entry, values, receiver, "接管复核员")
        entry["status"] = "待复测"
        entry["pending"] = True
        entry["abnormal"] = False
        entry["effective"] = False
        entry["naming_stale"] = True
        entry["recalib_required"] = True
        entry["recalib_reason"] = reason
        entry["takeover_review"] = "待乙独立复测后完成同一签证"
        entry["issued_org"] = receiver or entry.get("issued_org")
        entry["owner_org"] = receiver or entry.get("owner_org")
        entry["经办机构"] = receiver or entry.get("经办机构")
        entry["verified_by"] = None
        if handover is not None:
            handover["接管复核约因"] = reason
            handover["见证读数已核"] = False
        register_entry(
            book=receiver or str(entry.get("issuing_book") or ""),
            instrument_no=str(entry.get("仪器编号") or ""),
            test_point=str(entry.get("test_point") or ""),
            line_no=str(entry.get("测线编号") or ""),
            visa_no=str(entry.get("visa_no") or ""),
            operator=operator,
            entry_type="接管待复测",
            effective=False,
            remark=f"乙要求独立复测：{reason}",
        )
        return entry, f"签证 {entry.get('visa_no')} 已标记待乙复测：{reason}"

    def _complete_retest(
        self, entry: dict[str, Any], values: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str]:
        """乙完成独立复测，在同一签证上补签生效。"""
        if str(entry.get("status")) != "待复测":
            return None, f"visa_complete_retest_invalid_status_{entry.get('status')}"
        handover = handover_for_instrument(str(entry.get("仪器编号") or ""))
        receiver = str((handover or {}).get("接收机构") or "").strip()
        explicit = str(values.get("经办机构") or "").strip()
        if receiver and explicit and explicit != receiver:
            return None, (
                f"visa_complete_retest_denied_actor_{explicit}_receiver_{receiver}"
            )
        readings = str(
            values.get("复测读数") or values.get("复测结果") or values.get("readings") or ""
        ).strip()
        if not readings:
            return None, "visa_complete_retest_readings_required"

        operator = _receiver_operator(entry, values, receiver, "复测员")
        entry["status"] = EFFECTIVE_VISA_STATUS
        entry["pending"] = False
        entry["abnormal"] = False
        entry["effective"] = True
        entry["superseded"] = False
        entry["naming_stale"] = False
        entry["recalib_required"] = False
        entry["witness_readings_verified"] = True
        entry["recalib_readings"] = readings
        entry["issued_org"] = receiver or entry.get("issued_org")
        entry["owner_org"] = receiver or entry.get("owner_org")
        entry["issuing_book"] = receiver or entry.get("issuing_book")
        entry["经办机构"] = receiver or entry.get("经办机构")
        entry["归属机构"] = receiver or entry.get("归属机构")
        entry["归属状态"] = "已生效"
        entry["verified_by"] = operator
        entry["takeover_review"] = "乙独立复测完成后补签接管复核"
        entry["sign_date"] = str(values.get("签署日期") or "2026-12-02")
        self._supersede_other_visas(entry)

        if handover is not None:
            handover["见证读数已核"] = True
            handover["接管人"] = operator
        register_entry(
            book=receiver or str(entry.get("issuing_book") or ""),
            instrument_no=str(entry.get("仪器编号") or ""),
            test_point=str(entry.get("test_point") or ""),
            line_no=str(entry.get("测线编号") or ""),
            visa_no=str(entry.get("visa_no") or ""),
            operator=operator,
            entry_type="接管复测签发",
            effective=True,
            remark=f"乙独立复测读数：{readings}",
        )
        return entry, f"签证 {entry.get('visa_no')} 已完成乙独立复测并生效"

    def _issue_new_visa(
        self, entry: dict[str, Any], values: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str]:
        """正常新签证的「确认标定」：权限校验后签发并登记到签发簿。"""
        if str(entry.get("status")) not in ("待标定", "待接管", "待复测"):
            return None, f"visa_issue_invalid_status_{entry.get('status')}"
        instrument_no = str(entry.get("仪器编号") or "")
        handover = handover_for_instrument(instrument_no)
        actor = _actor_org(entry, values)
        transferor = str((handover or {}).get("转出机构") or "").strip()
        if (
            handover
            and str(handover.get("status")) == "已生效"
            and transferor
            and actor == transferor
        ):
            return None, (
                f"visa_issue_denied_transferor_after_handover_effective_{instrument_no}"
            )

        book = actor or str(entry.get("issuing_book") or "").strip()
        operator = _actor_name(entry, values) or str(entry.get("标定人") or "")
        if not book:
            return None, "visa_issue_issuing_book_required"
        if not operator:
            return None, "visa_issue_operator_required"

        entry["status"] = EFFECTIVE_VISA_STATUS
        entry["pending"] = False
        entry["abnormal"] = False
        entry["effective"] = True
        entry["superseded"] = False
        entry["naming_stale"] = False
        entry["issued_org"] = book
        entry["owner_org"] = book
        entry["issuing_book"] = book
        entry["经办机构"] = book
        entry["归属机构"] = book
        entry["归属状态"] = "已生效"
        entry["verified_by"] = operator
        entry["sign_date"] = str(values.get("签署日期") or entry.get("标定日期") or "2026-12-02")
        entry["takeover_review"] = str(values.get("接管复核结论") or "新签证签发")
        self._supersede_other_visas(entry)
        register_entry(
            book=book,
            instrument_no=instrument_no,
            test_point=str(entry.get("test_point") or ""),
            line_no=str(entry.get("测线编号") or ""),
            visa_no=str(entry.get("visa_no") or ""),
            operator=operator,
            entry_type="新签证签发",
            effective=True,
            remark=str(values.get("remark") or "经办机构签发新签证"),
        )
        return entry, f"签证 {entry.get('visa_no')} 已由{book}签发并生效"

    def _supersede_other_visas(self, current: dict[str, Any]) -> None:
        """同一仪器 + 同一测次只保留一份当前合格签证，旧证保留可回查。"""
        instrument_no = str(current.get("仪器编号") or "")
        test_point = str(current.get("test_point") or current.get("测次") or "")
        if not test_point:
            return
        for row in store.rows(self.MODULE):
            if row is current or not is_visa(row):
                continue
            if str(row.get("仪器编号")) != instrument_no:
                continue
            if str(row.get("test_point") or row.get("测次")) != test_point:
                continue
            if row.get("effective") and not row.get("superseded"):
                row["superseded"] = True
                row["superseded_by"] = current.get("visa_no")
                current.setdefault("supersedes", row.get("visa_no"))

    # ---------------- 回执：签证详情关联移交单与签发簿 ----------------

    def result_detail(
        self, entry: dict[str, Any] | None, action: str, values: dict[str, Any]
    ) -> dict[str, Any] | None:
        if entry is None or not is_visa(entry):
            return None
        detail = self.visa_trace(entry)
        detail["action"] = action
        return detail

    def visa_trace(self, entry: dict[str, Any]) -> dict[str, Any]:
        """签证详情：生效状态、实际经办人、关联移交单、签发簿记录。"""
        visa_no = str(entry.get("visa_no") or "")
        handover_no = str(entry.get("handover") or entry.get("依据移交单") or "")
        handovers = [
            h for h in store.rows("equipment_handover")
            if str(h.get("移交单号")) == handover_no
            or (
                not handover_no
                and str(h.get("仪器编号")) == str(entry.get("仪器编号"))
            )
        ]
        related_handover = handovers[0] if handovers else None
        register_traces = [
            r for r in store.rows("calib_register")
            if str(r.get("签证编号")) == visa_no
        ]
        return {
            "visa_no": visa_no,
            "status": entry.get("status"),
            "effective": bool(entry.get("effective")),
            "superseded": bool(entry.get("superseded")),
            "superseded_by": entry.get("superseded_by"),
            "issuing_book": entry.get("issuing_book"),
            "issued_org": entry.get("issued_org"),
            "经办人": entry.get("verified_by"),
            "归属机构": entry.get("归属机构") or (related_handover or {}).get("接收机构"),
            "归属状态": (
                "已生效" if entry.get("effective")
                else str(entry.get("归属状态") or "接管办理中")
            ),
            "witness": entry.get("witness"),
            "witness_readings_verified": bool(entry.get("witness_readings_verified")),
            "recalib_required": bool(entry.get("recalib_required")),
            "recalib_reason": entry.get("recalib_reason"),
            "test_point": entry.get("test_point") or entry.get("测次"),
            "测线编号": entry.get("测线编号"),
            "适用设备": entry.get("仪器编号"),
            "handover_no": handover_no or (related_handover or {}).get("移交单号"),
            "handover_status": (related_handover or {}).get("status"),
            "handover_range": (related_handover or {}).get("移交范围"),
            "register_traces": register_traces,
        }

    def get_visa_trace(self, visa_no: str) -> dict[str, Any] | None:
        entry = next(
            (
                r for r in store.rows(self.MODULE)
                if str(r.get("visa_no")) == str(visa_no)
            ),
            None,
        )
        return self.visa_trace(entry) if entry is not None else None

    # ---------------- 兼容旧有设备检查 ----------------

    def _propagate_status_change(
        self,
        entry: dict[str, Any],
        action: str,
        target: str,
        values: dict[str, Any] | None = None,
    ) -> None:
        """设备停用时，联动所有依赖该设备的模块标记异常。"""
        if action != "停用设备":
            return
        affected_modules = ["in_situ_test", "lab_test", "drilling_log"]
        for mod_key in affected_modules:
            with store.edit(mod_key):
                for row in store.rows(mod_key):
                    if row.get("pending"):
                        row["abnormal"] = True

    def get_valid_equipment(self) -> list[dict[str, Any]]:
        """获取所有有效标定的设备（供其他模块检查）。"""
        rows = store.rows(self.MODULE)
        return [
            r for r in rows
            if (
                (r.get("status") == "已标定" or r.get("effective"))
                and not r.get("abnormal")
                and not r.get("superseded")
            )
        ]

    def check_equipment_readiness(self) -> dict[str, Any]:
        """检查设备就绪状态，供工作台看板展示。"""
        rows = store.rows(self.MODULE)
        total = len(rows)
        valid = sum(
            1 for r in rows
            if (r.get("status") == "已标定" or r.get("effective"))
            and not r.get("abnormal")
            and not r.get("superseded")
        )
        expired = sum(1 for r in rows if r.get("status") == "已过期")
        abnormal = sum(1 for r in rows if r.get("abnormal"))
        return {
            "total_equipment": total,
            "valid": valid,
            "expired": expired,
            "abnormal": abnormal,
            "readiness_pct": round(valid / total * 100, 1) if total else 0,
            "can_operate": valid > 0,
        }
