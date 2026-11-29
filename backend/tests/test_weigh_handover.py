"""离线称重交班 / 可领桶清单 / 过滤领料全流程测试。

直接驱动领域服务（不起 HTTP），覆盖：缺件与毛重小于皮重、上传中断后零重复
开立、续传补录、同文件重投幂等、已领净重冻结、冲突补证与按实际重量核销。
"""
from __future__ import annotations

import pytest

from app.services.weigh_handover import (
    AVAILABLE,
    CONFLICT,
    EVIDENCE,
    LINE,
    RECORD,
    REQ_ITEM,
    REQUISITION,
    normalize_bucket,
    weigh_service,
)
from app.store import store

DATE = "2026-11-20"

CLEARED = (LINE, RECORD, CONFLICT, EVIDENCE, AVAILABLE, REQUISITION, REQ_ITEM)


@pytest.fixture(autouse=True)
def clean_tables():
    for module in CLEARED:
        store.rows(module).clear()
    # 种子交班单只保留原始单，其中明细也清掉，让用例从空桶开始。
    handovers = store.rows("weigh_handover")
    for row in list(handovers):
        if row.get("交班单号") == "CH-2026-1118":
            handovers.remove(row)
    yield


def first_handover(number="CH-001"):
    return weigh_service.import_handover({
        "交班单号": number,
        "队长": "刘队长",
        "交班日期": DATE,
        "文件名": "队长交班_1120.csv",
        "明细": [
            {"桶号": "07", "采收日期": DATE, "毛重": 26,
             "称重来源": "队长手抄单（仅毛重）"},
            {"桶号": "08", "采收日期": DATE, "毛重": 17, "皮重": 2, "净重": 15,
             "称重来源": "电子秤"},
        ],
    })


def second_handover(number="CH-002", upload="上传中断"):
    return weigh_service.import_handover({
        "交班单号": number,
        "队长": "刘队长",
        "交班日期": DATE,
        "文件名": "队长交班_1120_更正.csv",
        "上传状态": upload,
        "明细": [
            {"桶号": "07", "采收日期": DATE, "毛重": 26,
             "称重来源": "更正单（补皮重）"},
        ],
    })


def resume_with_tare(handover_id: int):
    return weigh_service.resume_handover(handover_id, {
        "文件名": "队长交班_1120_更正.csv",
        "明细": [
            {"桶号": "07", "采收日期": DATE, "毛重": 26, "皮重": 2,
             "称重来源": "更正单（补皮重）"},
        ],
    })


def pick_requisition(number="RQ-001"):
    requisition, message = weigh_service.create_requisition({
        "领料单号": number, "领料日期": DATE, "班次": "当班",
    })
    assert requisition is not None, message
    picked, message = weigh_service.requisition_action(requisition["id"], "领料")
    assert picked is not None, message
    return requisition["id"]


def items_by_bucket():
    return {item["桶号"]: item for item in store.rows(REQ_ITEM)}


def current_record(bucket):
    rows = [
        row for row in store.rows(RECORD)
        if row["桶号"] == bucket and row["当前有效"] == "是"
    ]
    assert len(rows) == 1, f"桶 {bucket} 应只有一份当前有效净重，实际 {len(rows)}"
    return rows[0]


class TestNormalization:
    def test_bucket_number_normalized(self):
        assert normalize_bucket("7") == "07"
        assert normalize_bucket("07") == "07"
        assert normalize_bucket("桶07") == "07"


class TestHandoverParsing:
    def test_first_handover_bucket08_complete_bucket07_missing_tare(self):
        handover, errors = first_handover()
        assert errors == []
        assert handover["收到明细数"] == 2
        assert handover["完整明细数"] == 1
        assert handover["缺件明细数"] == 1
        lines = {row["桶号"]: row for row in store.rows(LINE)}
        assert lines["07"]["毛重"] == 26.0
        assert lines["07"]["皮重"] is None
        assert lines["07"]["净重"] is None
        assert lines["07"]["行状态"] == "缺件"
        assert lines["08"]["净重"] == 15.0
        assert lines["08"]["行状态"] == "完整"

    def test_bucket07_not_eligible_without_tare(self):
        first_handover()
        result = weigh_service.bucket_eligibility("07", DATE)
        assert result["有领料资格"] is False
        assert result["当前有效净重"] is None
        assert weigh_service.bucket_eligibility("08", DATE)["有领料资格"] is True

    def test_gross_less_than_tare_never_enters_available_list(self):
        weigh_service.import_handover({
            "交班单号": "CH-BAD", "交班日期": DATE,
            "明细": [{"桶号": "09", "采收日期": DATE, "毛重": 1, "皮重": 2}],
        })
        line = next(row for row in store.rows(LINE) if row["桶号"] == "09")
        assert line["行状态"] == "异常"
        assert "小于皮重" in line["缺件说明"]
        assert weigh_service.bucket_eligibility("09", DATE)["有领料资格"] is False
        assert not [row for row in store.rows(AVAILABLE) if row["桶号"] == "09"]

    def test_declared_net_must_match_gross_minus_tare(self):
        weigh_service.import_handover({
            "交班单号": "CH-MISMATCH", "交班日期": DATE,
            "明细": [{"桶号": "10", "采收日期": DATE,
                      "毛重": 17, "皮重": 2, "净重": 20}],
        })
        line = next(row for row in store.rows(LINE) if row["桶号"] == "10")
        assert line["行状态"] == "异常"
        assert "不一致" in line["缺件说明"]


class TestInterruptedUploadAndResume:
    def test_no_duplicate_issue_during_interrupted_upload(self):
        first_handover()
        second_handover()  # 上传中断，桶 07 只有毛重

        assert weigh_service.bucket_eligibility("07", DATE)["有领料资格"] is False
        pick_requisition()
        items = items_by_bucket()
        assert list(items) == ["08"]
        assert items["08"]["实际领用净重"] == 15.0
        assert items["08"]["状态"] == "已领用"

    def test_resume_completes_tare_and_bucket07_becomes_eligible(self):
        first_handover()
        handover, _ = second_handover()
        pick_requisition()
        assert "07" not in items_by_bucket()

        resumed, errors = resume_with_tare(handover["id"])
        assert errors == []
        assert resumed["上传状态"] == "已传完"
        assert resumed["status"] == "已接收"
        assert current_record("07")["净重"] == 24.0
        assert weigh_service.bucket_eligibility("07", DATE)["有领料资格"] is True

    def test_resubmit_requisition_adds_bucket07_without_duplicating_08(self):
        first_handover()
        handover, _ = second_handover()
        requisition_id = pick_requisition()
        resume_with_tare(handover["id"])

        again, message = weigh_service.create_requisition({
            "领料单号": "RQ-001", "领料日期": DATE, "班次": "当班",
        })
        assert again is not None, message
        items = items_by_bucket()
        assert sorted(items) == ["07", "08"]
        assert len({(item["桶号"], item["采收日期"]) for item in store.rows(REQ_ITEM)}) == 2
        # 桶 07 补入后显示待领，重投后办理领料才产生实际领用。
        assert items["07"]["状态"] == "待领"

        stamped, _ = weigh_service.requisition_action(requisition_id, "领料")
        items = items_by_bucket()
        assert items["07"]["实际领用净重"] == 24.0
        assert items["07"]["状态"] == "已领用"
        assert items["08"]["实际领用净重"] == 15.0
        assert items["08"]["状态"] == "已领用"

    def test_same_file_reupload_is_idempotent(self):
        first_handover()
        handover, _ = first_handover()
        assert handover["收到明细数"] == 2
        assert len(store.rows(LINE)) == 2
        assert len([row for row in store.rows(RECORD) if row["桶号"] == "08"]) == 1

    def test_interrupted_then_resume_creates_one_conflict_with_original_intact(self):
        first_handover()
        handover, _ = second_handover()
        resume_with_tare(handover["id"])
        conflicts = [row for row in store.rows(CONFLICT) if row["桶号"] == "07"]
        assert len(conflicts) == 1
        conflict = conflicts[0]
        assert conflict["原来源交班单"] == "CH-001"
        assert conflict["新来源交班单"] == "CH-002"
        assert "皮重" in conflict["差异说明"]
        # 原交班单那行缺件凭据原样可查。
        original = next(
            row for row in store.rows(LINE)
            if row["交班单号"] == "CH-001" and row["桶号"] == "07")
        assert original["皮重"] is None
        assert original["净重"] is None


class TestIssuedWeightFrozen:
    def test_correction_after_issue_does_not_overwrite_issued_net(self):
        first_handover()
        pick_requisition()
        issued = items_by_bucket()["08"]
        record = current_record("08")
        assert record["领用净重"] == 15.0
        assert record["使用状态"] == "已领用"

        weigh_service.import_handover({
            "交班单号": "CH-003", "交班日期": DATE,
            "明细": [{"桶号": "08", "采收日期": DATE, "毛重": 16, "皮重": 2,
                      "净重": 14, "称重来源": "复核单"}],
        })
        # 已领桶仍只有原凭据一份有效净重，领用净重不被覆盖。
        record_after = current_record("08")
        assert record_after["id"] == record["id"]
        assert record_after["净重"] == 15.0
        assert record_after["领用净重"] == 15.0
        assert items_by_bucket()["08"]["实际领用净重"] == 15.0
        # 更正只进入冲突单，且有裁定留痕。
        conflicts = [row for row in store.rows(CONFLICT) if row["桶号"] == "08"]
        assert conflicts and "15" in conflicts[-1]["裁定结果"]

    def test_unissued_correction_supersedes_but_keeps_history(self):
        first_handover()
        weigh_service.import_handover({
            "交班单号": "CH-004", "交班日期": DATE,
            "明细": [{"桶号": "08", "采收日期": DATE, "毛重": 16, "皮重": 2,
                      "净重": 14, "称重来源": "复核单"}],
        })
        records = [row for row in store.rows(RECORD) if row["桶号"] == "08"]
        assert len(records) == 2
        current = [row for row in records if row["当前有效"] == "是"]
        assert len(current) == 1 and current[0]["净重"] == 14.0
        history = [row for row in records if row["当前有效"] == "否"]
        assert history and history[0]["净重"] == 15.0  # 历史凭据原样保留
        assert weigh_service.bucket_eligibility("08", DATE)["当前有效净重"] == 14.0

    def test_bucket_used_by_one_sheet_cannot_be_opened_again(self):
        first_handover()
        first_id = pick_requisition("RQ-001")
        second, message = weigh_service.create_requisition({
            "领料单号": "RQ-002", "领料日期": DATE, "班次": "当班",
        })
        assert second is None
        assert "没有可领桶" in message
        assert len(store.rows(REQUISITION)) == 1
        detail = [item for item in store.rows(REQ_ITEM) if item["领料单ID"] == first_id]
        assert [item["桶号"] for item in detail] == ["08"]


class TestEvidenceAndWriteOff:
    def test_conflict_can_continue_evidence_then_write_off_actual(self):
        first_handover()
        handover, _ = second_handover()
        resume_with_tare(handover["id"])
        conflict = next(row for row in store.rows(CONFLICT) if row["桶号"] == "07")

        evidence, message = weigh_service.add_evidence(conflict["id"], {
            "材料说明": "队长补传原始称重照片", "提交人": "品控员-王工",
            "依据文件": "photo-07.jpg", "主张净重": 24,
        })
        assert evidence is not None, message
        again, _ = weigh_service.add_evidence(conflict["id"], {
            "材料说明": "再补一张桶身编号照片", "提交人": "队长-刘",
        })
        assert again is not None
        assert store.find(CONFLICT, conflict["id"])["补证次数"] == 2

        requisition_id = pick_requisition()
        weigh_service.create_requisition({
            "领料单号": "RQ-001", "领料日期": DATE, "班次": "当班",
        })
        weigh_service.requisition_action(requisition_id, "领料")

        written, message = weigh_service.requisition_action(
            requisition_id, "核销", {"实际领用": [{"桶号": "07", "核销净重": 24}]})
        assert written is not None, message
        assert written["状态"] == "已核销"
        assert written["核销总净重"] == 39.0

        item07 = items_by_bucket()["07"]
        assert item07["实际领用净重"] == 24.0
        assert item07["核销净重"] == 24.0
        record07 = current_record("07")
        assert record07["领用净重"] == 24.0
        assert record07["核销净重"] == 24.0
        assert weigh_service.bucket_eligibility("07", DATE)["有领料资格"] is False

    def test_requisition_links_available_list(self):
        first_handover()
        requisition_id = pick_requisition()
        requisition = store.find(REQUISITION, requisition_id)
        assert requisition["关联可领桶清单"]
        for item in store.rows(REQ_ITEM):
            available = store.find(AVAILABLE, int(item["可领桶清单ID"]))
            assert available is not None
            assert available["净重"] == item["应领净重"]
