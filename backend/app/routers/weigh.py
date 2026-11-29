"""离线称重交班与过滤领料接口。

这些不是通用的“一张表一个模块”资源，而是一条跨对象办理链，因此单独放在
本路由里，并注册在通用 /api/{module} 之前：

* 交班文件导入 / 续传
* 桶级称重凭据、冲突单、补证材料查询
* 可领桶清单与领料资格查询
* 过滤领料单开立、领料、核销、撤回
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request

from app.schemas import ActionResult, EntryPayload, PageResult
from app.services.weigh_handover import (
    AVAILABLE,
    CONFLICT,
    EVIDENCE,
    HANDOVER,
    LINE,
    RECORD,
    REQ_ITEM,
    REQUISITION,
    weigh_service,
)
from app.store import store

router = APIRouter(prefix="/api", tags=["离线称重交班"])

LIST_MODULES = {
    HANDOVER: "队长交班单",
    LINE: "交班明细",
    RECORD: "称重凭据",
    CONFLICT: "称重冲突单",
    EVIDENCE: "补证材料",
    AVAILABLE: "可领桶清单",
    REQUISITION: "过滤领料单",
    REQ_ITEM: "领用明细",
}

LIST_FIELDS = {
    HANDOVER: ["交班单号", "队长", "交班日期", "文件名", "上传状态", "备注说明"],
    LINE: ["交班单号", "桶号", "采收日期", "行状态", "称重来源", "缺件说明"],
    RECORD: ["桶号", "采收日期", "称重来源", "来源交班单号", "使用状态", "当前有效"],
    CONFLICT: ["冲突单号", "桶号", "采收日期", "原来源交班单", "新来源交班单", "处理状态"],
    EVIDENCE: ["桶号", "采收日期", "材料说明", "提交人"],
    AVAILABLE: ["清单编号", "桶号", "采收日期", "状态"],
    REQUISITION: ["领料单号", "班次", "领料日期", "过滤工段", "状态"],
    REQ_ITEM: ["桶号", "采收日期", "状态"],
}


def _payload_values(payload: EntryPayload) -> dict[str, Any]:
    return dict(payload.values or {})


def _list(module: str, request: Request, page: int, size: int) -> PageResult[dict]:
    rows = list(store.rows(module))
    keyword = request.query_params.get("keyword", "").strip()
    status = request.query_params.get("status", "").strip()
    for field in LIST_FIELDS[module]:
        expected = request.query_params.get(field, "").strip()
        if expected:
            rows = [
                row for row in rows
                if expected.casefold() in str(row.get(field, "")).casefold()
            ]
    if status:
        rows = [row for row in rows if str(row.get("status", "")) == status]
    if keyword:
        fields = LIST_FIELDS[module]
        rows = [
            row for row in rows
            if any(keyword.casefold() in str(row.get(field, "")).casefold() for field in fields)
        ]
    total = len(rows)
    start = (page - 1) * size
    return PageResult(items=rows[start:start + size], total=total, page=page, size=size)


# ---------------------------------------------------------------------------
# 列表
# ---------------------------------------------------------------------------
@router.get("/weigh_handover", response_model=PageResult[dict])
def list_handovers(
    request: Request,
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=200),
) -> PageResult[dict]:
    return _list(HANDOVER, request, page, size)


@router.get("/weigh_handover/{handover_id}", response_model=dict)
def get_handover(handover_id: int) -> dict[str, Any]:
    handover = store.find(HANDOVER, handover_id)
    if handover is None:
        raise HTTPException(status_code=404, detail=f"队长交班单 {handover_id} 不存在")
    lines = [row for row in store.rows(LINE) if int(row.get("交班单ID", 0)) == handover_id]
    return {**handover, "明细": lines}


@router.get("/weigh_line", response_model=PageResult[dict])
def list_lines(
    request: Request,
    page: int = Query(default=1, ge=1),
    size: int = Query(default=100, ge=1, le=500),
) -> PageResult[dict]:
    return _list(LINE, request, page, size)


@router.get("/weigh_record", response_model=PageResult[dict])
def list_records(
    request: Request,
    page: int = Query(default=1, ge=1),
    size: int = Query(default=100, ge=1, le=500),
) -> PageResult[dict]:
    return _list(RECORD, request, page, size)


@router.get("/weigh_conflict", response_model=PageResult[dict])
def list_conflicts(
    request: Request,
    page: int = Query(default=1, ge=1),
    size: int = Query(default=100, ge=1, le=500),
) -> PageResult[dict]:
    return _list(CONFLICT, request, page, size)


@router.get("/weigh_evidence", response_model=PageResult[dict])
def list_evidence(
    request: Request,
    page: int = Query(default=1, ge=1),
    size: int = Query(default=100, ge=1, le=500),
) -> PageResult[dict]:
    return _list(EVIDENCE, request, page, size)


@router.get("/bucket_available", response_model=PageResult[dict])
def list_available(
    request: Request,
    page: int = Query(default=1, ge=1),
    size: int = Query(default=100, ge=1, le=500),
) -> PageResult[dict]:
    return _list(AVAILABLE, request, page, size)


@router.get("/filter_requisition", response_model=PageResult[dict])
def list_requisitions(
    request: Request,
    page: int = Query(default=1, ge=1),
    size: int = Query(default=100, ge=1, le=500),
) -> PageResult[dict]:
    return _list(REQUISITION, request, page, size)


@router.get("/filter_requisition/{requisition_id}", response_model=dict)
def get_requisition(requisition_id: int) -> dict[str, Any]:
    requisition = store.find(REQUISITION, requisition_id)
    if requisition is None:
        raise HTTPException(status_code=404, detail=f"过滤领料单 {requisition_id} 不存在")
    items = [
        row for row in store.rows(REQ_ITEM)
        if int(row.get("领料单ID", 0)) == requisition_id
    ]
    return {**requisition, "明细": items}


@router.get("/requisition_item", response_model=PageResult[dict])
def list_requisition_items(
    request: Request,
    page: int = Query(default=1, ge=1),
    size: int = Query(default=100, ge=1, le=500),
) -> PageResult[dict]:
    return _list(REQ_ITEM, request, page, size)


# ---------------------------------------------------------------------------
# 交班导入 / 续传
# ---------------------------------------------------------------------------
def _import_result(handover: dict[str, Any] | None, errors: list[str], default_message: str) -> ActionResult:
    if handover is None:
        return ActionResult(ok=False, message="；".join(errors) or default_message)
    message = default_message
    if errors:
        message += f"；未接收明细：{'；'.join(errors)}"
    return ActionResult(ok=True, message=message, entry=handover)


@router.post("/weigh_handover/import", response_model=ActionResult)
def import_handover(payload: EntryPayload) -> ActionResult:
    handover, errors = weigh_service.import_handover(_payload_values(payload))
    if handover is None:
        return ActionResult(ok=False, message="；".join(errors) or "交班文件导入失败")
    message = (
        f"队长交班单 {handover['交班单号']} 已导入："
        f"收到 {handover['收到明细数']} 桶，完整 {handover['完整明细数']} 桶，"
        f"缺件/异常 {handover['缺件明细数']} 桶"
    )
    if errors:
        message += f"；未接收明细：{'；'.join(errors)}"
    return ActionResult(ok=True, message=message, entry=handover)


@router.post("/weigh_handover/{handover_id}/resume", response_model=ActionResult)
def resume_handover(handover_id: int, payload: EntryPayload) -> ActionResult:
    handover, errors = weigh_service.resume_handover(handover_id, _payload_values(payload))
    if handover is None:
        return ActionResult(ok=False, message="；".join(errors) or "续传失败")
    message = (
        f"交班单 {handover['交班单号']} 续传完成："
        f"收到 {handover['收到明细数']} 桶，完整 {handover['完整明细数']} 桶，"
        f"缺件/异常 {handover['缺件明细数']} 桶"
    )
    if errors:
        message += f"；未接收明细：{'；'.join(errors)}"
    return ActionResult(ok=True, message=message, entry=handover)


@router.post("/weigh_handover/{handover_id}/actions", response_model=ActionResult)
def handover_action(handover_id: int, payload: dict[str, Any]) -> ActionResult:
    handover = store.find(HANDOVER, handover_id)
    if handover is None:
        return ActionResult(ok=False, message=f"队长交班单 {handover_id} 不存在")
    action = str(payload.get("action") or "").strip()
    if action == "提交确认":
        if handover.get("缺件明细数"):
            return ActionResult(ok=False, message="交班单仍有缺件或异常桶，请先补录")
        handover["status"] = "已接收"
        handover["pending"] = False
        return ActionResult(ok=True, message="队长交班单已接收", entry=handover)
    if action == "撤回记录":
        handover["status"] = "已撤回"
        handover["pending"] = False
        return ActionResult(ok=True, message="队长交班单已撤回", entry=handover)
    return ActionResult(ok=False, message=f"动作「{action}」不属于队长交班单可执行范围")


# ---------------------------------------------------------------------------
# 可领清单与资格
# ---------------------------------------------------------------------------
@router.get("/bucket_available/eligibility", response_model=dict)
def bucket_eligibility(
    bucket: str = Query(..., description="桶号，例如 07"),
    harvest_date: str = Query(..., description="采收日期 YYYY-MM-DD"),
) -> dict[str, Any]:
    return weigh_service.bucket_eligibility(bucket, harvest_date)


@router.get("/bucket_available/eligible", response_model=list[dict])
def eligible_buckets(
    harvest_date: str | None = Query(default=None),
) -> list[dict[str, Any]]:
    return weigh_service.available_buckets(harvest_date)


# ---------------------------------------------------------------------------
# 冲突补证
# ---------------------------------------------------------------------------
@router.post("/weigh_conflict/{conflict_id}/evidence", response_model=ActionResult)
def add_evidence(conflict_id: int, payload: EntryPayload) -> ActionResult:
    evidence, message = weigh_service.add_evidence(conflict_id, _payload_values(payload))
    if evidence is None:
        return ActionResult(ok=False, message=message)
    return ActionResult(ok=True, message=message, entry=evidence)


# ---------------------------------------------------------------------------
# 过滤领料单
# ---------------------------------------------------------------------------
@router.post("/filter_requisition", response_model=ActionResult)
def create_requisition(payload: EntryPayload) -> ActionResult:
    requisition, message = weigh_service.create_requisition(_payload_values(payload))
    if requisition is None:
        return ActionResult(ok=False, message=message)
    return ActionResult(ok=True, message=message, entry=requisition)


@router.post("/filter_requisition/{requisition_id}/actions", response_model=ActionResult)
def requisition_action(requisition_id: int, payload: dict[str, Any]) -> ActionResult:
    action = str(payload.get("action") or "").strip()
    values = payload.get("values") if isinstance(payload.get("values"), dict) else payload
    requisition, message = weigh_service.requisition_action(
        requisition_id, action, values)
    return ActionResult(
        ok=requisition is not None, message=message, entry=requisition)
