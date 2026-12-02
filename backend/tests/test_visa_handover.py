"""D6 标定签证 / 机构接管 / 物探处理核验的场景回归测试。

运行：cd backend && .venv/bin/python -m unittest tests.test_visa_handover -v
每个用例使用独立的临时 sqlite 文件，互不影响。
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class VisaHandoverScenario(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.mktemp(suffix=".sqlite3")
        os.environ["WORKBENCH_DB"] = self.tmp
        # 重新加载 store / services 以指向新的库文件与初始样例数据。
        for name in list(sys.modules):
            if name == "app.store" or name.startswith("app.services"):
                del sys.modules[name]
        from app.store import store  # noqa: F401
        import app.services as services
        self.store = store
        self.calib = services.SERVICES["equipment_calib"]
        self.handover = services.SERVICES["equipment_handover"]
        self.seismic = services.SERVICES["seismic_survey"]
        self.register = services.SERVICES["calib_register"]

    def tearDown(self) -> None:
        for path in (self.tmp, self.tmp + "-journal"):
            try:
                os.remove(path)
            except FileNotFoundError:
                pass

    # ---- 基线 ----

    def test_seed_visa_is_not_effective(self):
        trace = self.calib.get_visa_trace("V-D6-01")
        self.assertEqual(trace["status"], "待接管")
        self.assertFalse(trace["effective"])
        self.assertEqual(trace["归属状态"], "接管办理中")

    # ---- 补件 ----

    def test_old_supplement_never_becomes_current_visa(self):
        entry, errors = self.calib.create_entry({
            "仪器名称": "D6 物探震源", "仪器编号": "EQUI-D6",
            "标定日期": "2026-11-20", "visa_no": "V-D6-01",
            "测次": "D6", "测线编号": "SEIS-D6",
            "标定机构": "甲机构", "旧补件": True,
        })
        self.assertEqual(errors, [])
        self.assertEqual(entry["status"], "旧补件")
        self.assertFalse(entry["effective"])
        self.assertFalse(
            any(v.get("effective") for v in self.store.rows("equipment_calib")
                if v.get("visa_no") == "V-D6-01")
        )

    def test_processing_rejected_with_original_visa_number(self):
        result, message = self.seismic.run_action(
            2, "处理数据", {"测次": "D6", "仪器编号": "EQUI-D6"})
        self.assertIsNone(result)
        detail = self.seismic.result_detail(
            None, "处理数据", {"测次": "D6", "仪器编号": "EQUI-D6"})
        self.assertEqual(detail["visa_no"], "V-D6-01")
        self.assertIn("接管复核", detail["remaining_work"])

    # ---- 权限 ----

    def test_transferor_cannot_create_visa_via_handover(self):
        entry, errors = self.calib.create_entry({
            "仪器名称": "D6", "仪器编号": "EQUI-D6", "标定日期": "2026-12-02",
            "visa_no": "V-D6-X", "测次": "D6",
            "测线编号": "SEIS-D6", "标定机构": "甲机构", "依据移交单": "HO-D6-01",
        })
        self.assertIsNone(entry)
        self.assertEqual(errors, ["visa_create_denied_transferor_via_handover_HO-D6-01"])

    def test_transferor_blocked_after_handover_effective(self):
        self.handover.run_action(1, "确认生效", {"经办机构": "乙机构"})
        entry, errors = self.calib.create_entry({
            "仪器名称": "D6", "仪器编号": "EQUI-D6", "标定日期": "2026-12-02",
            "visa_no": "V-D6-X", "测次": "D6", "测线编号": "SEIS-D6",
            "标定机构": "甲机构",
        })
        self.assertIsNone(entry)
        self.assertIn("transferor_after_handover_effective", errors[0])

    def test_receiver_can_create_and_issue_new_visa(self):
        self.handover.run_action(1, "确认生效", {"经办机构": "乙机构"})
        entry, errors = self.calib.create_entry({
            "仪器名称": "D6", "仪器编号": "EQUI-D6", "标定日期": "2026-12-02",
            "visa_no": "V-D6-乙", "测次": "D6", "测线编号": "SEIS-D6",
            "标定机构": "乙机构",
        })
        self.assertEqual(errors, [])
        result, _ = self.calib.run_action(
            entry["id"], "确认标定",
            {"经办机构": "乙机构", "经办人": "乙机构-签发员·赵"})
        self.assertTrue(result["effective"])
        self.assertEqual(result["verified_by"], "乙机构-签发员·赵")

    # ---- 时间冲突 / 接续 ----

    def test_handover_effective_records_conflict(self):
        entry, _ = self.handover.run_action(
            1, "确认生效", {"经办机构": "乙机构"})
        self.assertIn("待接管", entry["接管冲突"])
        self.assertFalse(self.calib.get_visa_trace("V-D6-01")["effective"])

    def test_continuation_uses_witness_readings(self):
        self.handover.run_action(1, "确认生效", {"经办机构": "乙机构"})
        entry, _ = self.handover.run_action(1, "发起接续", {
            "经办机构": "乙机构", "经办人": "乙机构-复核员·林",
        })
        trace = self.calib.get_visa_trace("V-D6-01")
        self.assertTrue(trace["effective"])
        self.assertTrue(trace["witness_readings_verified"])
        self.assertEqual(trace["经办人"], "乙机构-复核员·林")

    def test_continuation_retest_blocks_processing_then_resumes(self):
        self.handover.run_action(1, "确认生效", {"经办机构": "乙机构"})
        entry, _ = self.handover.run_action(1, "发起接续", {
            "经办机构": "乙机构", "经办人": "乙机构-复测组",
            "方式": "独立复测", "复测原因": "温度偏差",
        })
        self.assertEqual(self.calib.get_visa_trace("V-D6-01")["status"], "待复测")
        rejected, _ = self.seismic.run_action(
            2, "处理数据", {"测次": "D6", "仪器编号": "EQUI-D6"})
        self.assertIsNone(rejected)

        self.calib.run_action(4, "完成复测", {
            "经办机构": "乙机构", "经办人": "乙机构-复测组",
            "复测读数": "40Hz/2.2mm"})
        processed, _ = self.seismic.run_action(
            2, "处理数据", {"测次": "D6", "仪器编号": "EQUI-D6"})
        self.assertEqual(processed["status"], "已处理")
        self.assertEqual(processed["visa_no"], "V-D6-01")

    def test_continuation_can_process_line_in_same_request(self):
        self.handover.run_action(1, "确认生效", {"经办机构": "乙机构"})
        entry, _ = self.handover.run_action(1, "发起接续", {
            "经办机构": "乙机构", "经办人": "乙机构-复核员·林",
            "同时提交处理": True,
        })
        self.assertTrue(entry["处理回执"]["processed"])
        line = self.store.find("seismic_survey", 2)
        self.assertEqual(line["status"], "已处理")
        self.assertEqual(line["visa_no"], "V-D6-01")
        self.assertEqual(line["processed_basis"], "核过原见证读数后已处理")

    # ---- 签证隔离 ----

    def test_other_equipment_visa_cannot_substitute(self):
        # 先让 V-D6-01 生效，确保“未生效”不是拒绝原因。
        self.calib.run_action(4, "签署接管复核", {})
        result, message = self.seismic.run_action(
            2, "处理数据", {"测次": "D6", "仪器编号": "EQUI-0002"})
        self.assertIsNone(result)
        self.assertIn("other_equipment", message)

    def test_other_test_point_visa_cannot_substitute(self):
        self.calib.run_action(4, "签署接管复核", {})
        result, message = self.seismic.run_action(
            2, "处理数据", {"测次": "D5", "仪器编号": "EQUI-D6"})
        self.assertIsNone(result)

    # ---- 旧证回查 ----

    def test_old_visa_trace_shows_actual_operator_and_equipment(self):
        self.handover.run_action(1, "确认生效", {"经办机构": "乙机构"})
        self.handover.run_action(1, "发起接续", {
            "经办机构": "乙机构", "经办人": "乙机构-复核员·林"})
        trace = self.handover.old_visa_trace("V-D6-01")
        self.assertEqual(trace["实际经办人"], "乙机构-复核员·林")
        self.assertEqual(trace["适用设备"], "EQUI-D6")
        self.assertEqual(trace["status"], "已签发")


if __name__ == "__main__":
    unittest.main()
