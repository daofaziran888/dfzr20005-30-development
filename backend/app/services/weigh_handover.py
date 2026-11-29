"""野外离线称重交班领域服务。

野外称重结束后，采蜜队长把离线称重单（队长交班文件）带回场部。采收页面通过
本服务导入交班文件，逐桶核对桶号、采收日期和毛重/皮重/净重，并形成：

* 队长交班单（weigh_handover）与交班明细（weigh_line）
* 桶级称重凭据（weigh_record）——同一桶同一采收日只保留一份当前有效净重
* 称重冲突单（weigh_conflict）与补证材料（weigh_evidence）
* 可领桶清单（bucket_available）——只有净重确定的桶才发给过滤工段
* 过滤领料单（filter_requisition）与领用明细（requisition_item）

关键约束：
* 已领用的称重凭据按领用当时的净重原样保留，后续更正不覆盖；
* 交班文件上传中断可以续传补录缺件，同一文件重投不会重复登记或重复开立领用；
* 毛重小于皮重、缺毛重或皮重时净重不确定，不进入可领桶清单。
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
from datetime import datetime
from typing import Any

from app.store import store

HANDOVER = "weigh_handover"
LINE = "weigh_line"
RECORD = "weigh_record"
CONFLICT = "weigh_conflict"
EVIDENCE = "weigh_evidence"
AVAILABLE = "bucket_available"
REQUISITION = "filter_requisition"
REQ_ITEM = "requisition_item"

SCALE = Decimal("0.001")


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------
def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _next_id(module: str) -> int:
    rows = store.rows(module)
    return max((int(row.get("id", 0)) for row in rows), default=0) + 1


def _find_all(module: str, **conditions: Any) -> list[dict[str, Any]]:
    return [
        row for row in store.rows(module)
        if all(str(row.get(key, "")) == str(value) for key, value in conditions.items())
    ]


def _find_one(module: str, **conditions: Any) -> dict[str, Any] | None:
    matches = _find_all(module, **conditions)
    return matches[0] if matches else None


def _weight(value: Any, label: str, *, required: bool = False) -> float | None:
    if value is None or str(value).strip() == "":
        if required:
            raise ValueError(f"{label}不能为空")
        return None
    try:
        number = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        raise ValueError(f"{label}不是有效数字：{value}")
    if number < 0:
        raise ValueError(f"{label}不能为负数：{value}")
    return float(number.quantize(SCALE))


def _net_of(gross: float | None, tare: float | None) -> float | None:
    if gross is None or tare is None:
        return None
    return float((Decimal(str(gross)) - Decimal(str(tare))).quantize(SCALE))


def normalize_bucket(value: Any) -> str:
    """把桶号统一成两位数字（7 / "7" / "07" / "桶07" 都归一为 07）。"""
    text = str(value or "").strip()
    if not text:
        raise ValueError("桶号不能为空")
    digits = "".join(ch for ch in text if ch.isdigit())
    if digits:
        return digits.zfill(2)
    return text.upper()


def _normalize_date(value: Any, label: str = "采收日期") -> str:
    text = str(value or "").strip()
    if not text:
        raise ValueError(f"{label}不能为空")
    try:
        return datetime.strptime(text, "%Y-%m-%d").strftime("%Y-%m-%d")
    except ValueError:
        raise ValueError(f"{label}格式应为 YYYY-MM-DD：{value}")


# ---------------------------------------------------------------------------
# 交班明细解析
# ---------------------------------------------------------------------------
def _parse_line(raw: dict[str, Any], handover_date: str) -> dict[str, Any]:
    """解析一条交班明细，返回统一结构；单个字段错误以异常抛出。

    净重可显式载明，也可由毛重-皮重核定（更正单补上皮重即可算出净重）。
    只有毛重或只有皮重时净重仍不确定，按缺件处理，绝不猜测。
    """
    bucket = normalize_bucket(raw.get("桶号"))
    harvest_date = _normalize_date(raw.get("采收日期") or handover_date)
    gross = _weight(raw.get("毛重"), "毛重")
    tare = _weight(raw.get("皮重"), "皮重")
    net = _weight(raw.get("净重"), "净重")

    status = "完整"
    reason = ""
    if gross is not None and tare is not None:
        if gross < tare:
            status = "异常"
            reason = f"毛重 {gross:g}kg 小于皮重 {tare:g}kg，净重无法成立"
            net = None
        elif net is None:
            # 更正单补齐皮重后，按毛重-皮重核定净重。
            net = _net_of(gross, tare)
        elif abs(net - _net_of(gross, tare)) > 0.001:
            status = "异常"
            reason = (
                f"净重 {net:g}kg 与毛重-皮重 "
                f"{_net_of(gross, tare):g}kg 不一致"
            )
            net = None
    elif net is None:
        status = "缺件"
        if gross is None and tare is None:
            reason = "毛重、皮重、净重均未收到"
        elif gross is None:
            reason = "缺毛重，净重未确定"
        else:
            reason = "缺皮重，净重未确定"

    if status == "完整" and (net is None or net <= 0):
        status = "异常"
        reason = "净重为 0，不能进入可领桶清单"
        net = None

    return {
        "桶号": bucket,
        "采收日期": harvest_date,
        "毛重": gross,
        "皮重": tare,
        "净重": net,
        "称重来源": str(raw.get("称重来源") or "").strip(),
        "行状态": status,
        "缺件说明": reason,
        "备注说明": str(raw.get("备注") or raw.get("备注说明") or "").strip(),
    }


def _line_key(line: dict[str, Any]) -> tuple[str, str]:
    return str(line["桶号"]), str(line["采收日期"])


def _fmt(value: Any) -> str:
    if value is None or value == "":
        return "—"
    return f"{value:g}" if isinstance(value, (int, float)) else str(value)


def _same_weights(left: dict[str, Any], right: dict[str, Any]) -> bool:
    for field in ("毛重", "皮重", "净重"):
        a, b = left.get(field), right.get(field)
        if a is None and b is None:
            continue
        if a is None or b is None:
            return False
        if abs(float(a) - float(b)) > 0.001:
            return False
    return True


class WeighHandoverService:
    """离线称重交班：导入、续传、可领清单、过滤领料与核销。"""

    MODULE = HANDOVER
    ENTITY = "队长交班单"
    OPERATION_TERM = "导入交班"
    LIST_FIELDS = [
        "交班单号", "队长", "交班日期", "文件名", "上传状态",
        "收到明细数", "完整明细数", "缺件明细数", "备注说明",
    ]
    REQUIRED_FIELDS = ["交班单号", "交班日期"]
    STATUS_ORDER = ["接收中断", "待补录", "已接收", "已撤回"]
    ACTION_RULES = {"提交确认": "已接收", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    # ------------------------------------------------------------------
    # 导入 / 续传
    # ------------------------------------------------------------------
    def import_handover(
        self, payload: dict[str, Any], *, resumed: bool = False
    ) -> tuple[dict[str, Any] | None, list[str]]:
        number = str(payload.get("交班单号") or "").strip()
        if not number:
            return None, ["交班单号不能为空"]
        try:
            handover_date = _normalize_date(
                payload.get("交班日期"), "交班日期")
        except ValueError as exc:
            return None, [str(exc)]

        raw_lines = payload.get("明细") or []
        if not isinstance(raw_lines, list):
            return None, ["明细必须是逐桶记录列表"]

        parsed: list[dict[str, Any]] = []
        errors: list[str] = []
        for index, raw in enumerate(raw_lines, start=1):
            if not isinstance(raw, dict):
                errors.append(f"第 {index} 条明细格式无效")
                continue
            try:
                parsed.append(_parse_line(raw, handover_date))
            except ValueError as exc:
                errors.append(f"第 {index} 条明细：{exc}")

        handover = _find_one(HANDOVER, 交班单号=number)
        created = handover is None
        if created:
            handover = {
                "id": _next_id(HANDOVER),
                "交班单号": number,
                "队长": str(payload.get("队长") or payload.get("负责人") or "").strip(),
                "关联蜂场": payload.get("关联蜂场"),
                "交班日期": handover_date,
                "文件名": str(payload.get("文件名") or "").strip(),
                "上传状态": "已传完" if resumed else str(
                    payload.get("上传状态") or "已传完").strip(),
                "备注说明": str(payload.get("备注说明") or "").strip(),
                "收到明细数": 0,
                "完整明细数": 0,
                "缺件明细数": 0,
                "冲突单数": 0,
                "status": "待补录",
                "pending": True,
                "abnormal": False,
                "创建时间": _now(),
                "更新时间": _now(),
            }
            store.rows(HANDOVER).append(handover)
        else:
            if resumed:
                handover["上传状态"] = "已传完"
            elif str(payload.get("上传状态") or "").strip():
                handover["上传状态"] = str(payload["上传状态"]).strip()
            handover["更新时间"] = _now()

        # 同一文件内按桶号+采收日去重：完整行优先，其次取后到的完整行。
        by_key: dict[tuple[str, str], dict[str, Any]] = {}
        for line in parsed:
            key = _line_key(line)
            previous = by_key.get(key)
            if previous is None or (previous["行状态"] != "完整" and line["行状态"] == "完整"):
                by_key[key] = line
            elif previous["行状态"] != "完整" and line["行状态"] != "完整":
                by_key[key] = line

        added_lines = 0
        for line in by_key.values():
            existing = _find_one(
                LINE, 交班单ID=handover["id"],
                桶号=line["桶号"], 采收日期=line["采收日期"])
            if existing is not None:
                if existing.get("行状态") != "完整" and line["行状态"] == "完整":
                    # 补录缺件：保留原始明细，补全字段后重新参与净重核定。
                    existing["原始明细"] = existing.get("原始明细") or existing.get("明细快照")
                    existing.update({
                        "毛重": line["毛重"],
                        "皮重": line["皮重"],
                        "净重": line["净重"],
                        "称重来源": line["称重来源"] or existing.get("称重来源", ""),
                        "行状态": line["行状态"],
                        "缺件说明": line["缺件说明"],
                        "补录时间": _now(),
                    })
                    existing["明细快照"] = _snapshot_text(existing)
                    self._apply_line(handover, existing)
                continue
            line_row = {
                "id": _next_id(LINE),
                "交班单ID": handover["id"],
                "交班单号": number,
                "桶号": line["桶号"],
                "采收日期": line["采收日期"],
                "毛重": line["毛重"],
                "皮重": line["皮重"],
                "净重": line["净重"],
                "称重来源": line["称重来源"],
                "行状态": line["行状态"],
                "缺件说明": line["缺件说明"],
                "备注说明": line["备注说明"],
                "原始明细": "",
                "明细快照": "",
                "status": "已接收",
                "pending": line["行状态"] != "完整",
                "abnormal": line["行状态"] == "异常",
                "创建时间": _now(),
            }
            line_row["明细快照"] = _snapshot_text(line_row)
            store.rows(LINE).append(line_row)
            added_lines += 1
            self._apply_line(handover, line_row)

        # 补录时也要处理本次文件中已存在的完整行（可能上次中断只建了缺件行）。
        self._refresh_handover(handover)
        message = "交班单已导入" if created else "交班文件已重投，按缺件补齐处理"
        if errors:
            message += f"；{len(errors)} 条明细未接收：" + "；".join(errors)
        return handover, errors

    def resume_handover(
        self, handover_id: int, payload: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, list[str]]:
        handover = store.find(HANDOVER, handover_id)
        if handover is None:
            return None, [f"队长交班单 {handover_id} 不存在"]
        merged = dict(handover)
        merged.update(payload)
        merged["交班单号"] = handover["交班单号"]
        merged["交班日期"] = handover["交班日期"]
        return self.import_handover(merged, resumed=True)

    def _refresh_handover(self, handover: dict[str, Any]) -> None:
        lines = _find_all(LINE, 交班单ID=handover["id"])
        complete = [line for line in lines if line.get("行状态") == "完整"]
        missing = [line for line in lines if line.get("行状态") == "缺件"]
        abnormal = [line for line in lines if line.get("行状态") == "异常"]
        handover["收到明细数"] = len(lines)
        handover["完整明细数"] = len(complete)
        handover["缺件明细数"] = len(missing) + len(abnormal)
        handover["冲突单数"] = len(_find_all(CONFLICT, 新来源交班单=handover["交班单号"]))
        upload_state = handover.get("上传状态")
        if handover.get("status") == "已撤回":
            return
        if upload_state == "上传中断":
            handover["status"] = "接收中断"
            handover["pending"] = True
        elif missing or abnormal:
            handover["status"] = "待补录"
            handover["pending"] = True
        else:
            handover["status"] = "已接收"
            handover["pending"] = False
        handover["abnormal"] = bool(missing or abnormal or handover["冲突单数"])

    # ------------------------------------------------------------------
    # 桶级净重凭据
    # ------------------------------------------------------------------
    def _current_record(self, bucket: str, harvest_date: str) -> dict[str, Any] | None:
        matches = _find_all(
            RECORD, 桶号=bucket, 采收日期=harvest_date, 当前有效="是")
        return matches[0] if matches else None

    def _apply_line(self, handover: dict[str, Any], line: dict[str, Any]) -> None:
        bucket = str(line["桶号"])
        harvest_date = str(line["采收日期"])
        current = self._current_record(bucket, harvest_date)
        prior_line = self._latest_other_line(line)

        # 来自不同交班单、内容不一致的交班明细先形成冲突单（只留痕，不改旧单）。
        if prior_line is not None and not _same_weights(prior_line, line):
            reason = self._difference_reason(prior_line, line)
            self._create_conflict(handover, line, prior_line, reason)

        if line.get("行状态") != "完整":
            if line.get("行状态") == "异常":
                self._from_line_abnormal(handover, line, current)
            return

        net = line.get("净重")
        if net is None:
            return

        if current is None:
            self._create_record(handover, line)
            # 补录后桶级净重已核定：把对应缺件单的冲突标为已裁定。
            self._settle_conflict(
                bucket, harvest_date, handover["交班单号"],
                f"补录后净重核定为 {_fmt(net)}kg，以该凭据为当前有效净重")
            return

        if abs(float(current["净重"]) - float(net)) <= 0.001:
            # 净重一致：仅补记凭据来源，不另立有效净重。
            sources = str(current.get("称重来源") or "")
            if line.get("称重来源") and line["称重来源"] not in sources:
                current["称重来源"] = (
                    f"{sources}；{line['称重来源']}" if sources else line["称重来源"])
            self._ensure_availability(current)
            self._settle_conflict(
                bucket, harvest_date, handover["交班单号"],
                f"后到来源净重一致，维持 {_fmt(net)}kg 凭据")
            return

        if current.get("使用状态") in ("已领用", "已核销"):
            # 已领桶的凭据原样保留：更正只进冲突单，不产生第二份有效净重，
            # 也不覆盖领用当时的净重。
            current["锁定说明"] = (
                "该桶已领用，后到称重来源只登记冲突，不覆盖领用净重")
            self._settle_conflict(
                bucket, harvest_date, handover["交班单号"],
                f"该桶已按 {_fmt(current.get('领用净重'))}kg 领用，"
                f"后到净重 {_fmt(net)}kg 不覆盖原凭据")
            return

        # 未领用：旧凭据转为历史版本，新净重成为唯一当前有效净重。
        current["当前有效"] = "否"
        current["status"] = "已替代"
        current["替代凭据ID"] = None
        self._revoke_availability(current, "已被新凭据替代")
        new_record = self._create_record(handover, line)
        if new_record is not None:
            current["替代凭据ID"] = new_record["id"]
            new_record["替代凭据ID"] = current["id"]
            self._settle_conflict(
                bucket, harvest_date, handover["交班单号"],
                f"以后件净重 {_fmt(net)}kg 作为当前有效凭据")

    def _from_line_abnormal(
        self, handover: dict[str, Any], line: dict[str, Any],
        current: dict[str, Any] | None,
    ) -> None:
        """异常来件（毛重小于皮重等）不产生可领清单，也不改写既有有效凭据。

        若已有有效凭据，冲突单保持待补证，由人工继续补证或裁定。
        """
        if current is None:
            return
        current["锁定说明"] = (
            f"来件异常（{line.get('缺件说明')}），原凭据 "
            f"{_fmt(current.get('净重'))}kg 保留，未发出新的可领清单")

    def _latest_other_line(self, line: dict[str, Any]) -> dict[str, Any] | None:
        candidates = [
            row for row in _find_all(
                LINE, 桶号=line["桶号"], 采收日期=line["采收日期"])
            if row.get("交班单ID") != line.get("交班单ID")
        ]
        if not candidates:
            return None
        return sorted(
            candidates,
            key=lambda row: (row.get("补录时间") or row.get("创建时间") or "",
                             int(row.get("id", 0))),
        )[-1]

    def _create_record(
        self, handover: dict[str, Any], line: dict[str, Any]
    ) -> dict[str, Any]:
        bucket = str(line["桶号"])
        harvest_date = str(line["采收日期"])
        existing_versions = _find_all(RECORD, 桶号=bucket, 采收日期=harvest_date)
        record = {
            "id": _next_id(RECORD),
            "桶号": bucket,
            "采收日期": harvest_date,
            "毛重": line.get("毛重"),
            "皮重": line.get("皮重"),
            "净重": line.get("净重"),
            "称重来源": line.get("称重来源") or "",
            "来源交班单ID": handover["id"],
            "来源交班单号": handover["交班单号"],
            "来源明细ID": line["id"],
            "版本": len(existing_versions) + 1,
            "当前有效": "是",
            "替代凭据ID": None,
            "使用状态": "未领用",
            "领用净重": None,
            "领料单ID": None,
            "核销净重": None,
            "状态": "有效",
            "pending": False,
            "abnormal": False,
            "创建时间": _now(),
        }
        store.rows(RECORD).append(record)
        self._ensure_availability(record)
        return record

    def _ensure_availability(self, record: dict[str, Any]) -> dict[str, Any] | None:
        if record.get("当前有效") != "是":
            return None
        if record.get("使用状态") in ("已领用", "已核销"):
            return None
        existing = _find_one(AVAILABLE, 称重凭据ID=record["id"])
        if existing is not None:
            if existing.get("状态") == "可领":
                return existing
            return None
        if record.get("净重") is None or float(record["净重"]) <= 0:
            return None
        if record.get("毛重") is not None and record.get("皮重") is not None \
                and float(record["毛重"]) < float(record["皮重"]):
            return None
        available = {
            "id": _next_id(AVAILABLE),
            "清单编号": f"AVL-{record['桶号']}-{record['采收日期']}-{record['id']}",
            "桶号": record["桶号"],
            "采收日期": record["采收日期"],
            "净重": record["净重"],
            "称重凭据ID": record["id"],
            "来源交班单号": record.get("来源交班单号", ""),
            "状态": "可领",
            "领料单ID": None,
            "生成时间": _now(),
            "status": "可领",
            "pending": True,
            "abnormal": False,
        }
        store.rows(AVAILABLE).append(available)
        return available

    def _revoke_availability(self, record: dict[str, Any], reason: str) -> None:
        for row in _find_all(AVAILABLE, 称重凭据ID=record["id"]):
            if row.get("状态") in ("已领用", "已核销"):
                continue
            row["状态"] = "已失效"
            row["status"] = "已失效"
            row["失效原因"] = reason
            row["pending"] = False

    # ------------------------------------------------------------------
    # 冲突单 / 补证
    # ------------------------------------------------------------------
    def _difference_reason(
        self, prior: dict[str, Any], line: dict[str, Any]
    ) -> str:
        parts = []
        if prior.get("行状态") != line.get("行状态"):
            parts.append(
                f"原单为{prior.get('行状态')}，新单为{line.get('行状态')}")
        for field in ("毛重", "皮重", "净重"):
            if not _same_weights(
                {field: prior.get(field)}, {field: line.get(field)}
            ):
                parts.append(
                    f"{field}由 {_fmt(prior.get(field))}kg 变为 {_fmt(line.get(field))}kg")
        if line.get("缺件说明"):
            parts.append(str(line["缺件说明"]))
        if not parts:
            parts.append("同一桶同一采收日出现不同称重来源")
        return "；".join(parts)

    def _create_conflict(
        self,
        handover: dict[str, Any],
        line: dict[str, Any],
        prior: dict[str, Any],
        reason: str,
    ) -> dict[str, Any]:
        already = _find_one(
            CONFLICT, 桶号=line["桶号"], 采收日期=line["采收日期"],
            新来源交班单=handover["交班单号"])
        if already is not None:
            return already
        conflict = {
            "id": _next_id(CONFLICT),
            "冲突单号": f"CFL-{line['桶号']}-{line['采收日期']}-{_next_id(CONFLICT)}",
            "桶号": line["桶号"],
            "采收日期": line["采收日期"],
            "原来源交班单": prior.get("交班单号", ""),
            "新来源交班单": handover["交班单号"],
            "原毛重": prior.get("毛重"),
            "原皮重": prior.get("皮重"),
            "原净重": prior.get("净重"),
            "原行状态": prior.get("行状态"),
            "新毛重": line.get("毛重"),
            "新皮重": line.get("皮重"),
            "新净重": line.get("净重"),
            "新行状态": line.get("行状态"),
            "差异说明": reason,
            "处理状态": "待补证",
            "裁定结果": "",
            "补证次数": 0,
            "关联凭据ID": None,
            "status": "待补证",
            "pending": True,
            "abnormal": True,
            "创建时间": _now(),
        }
        store.rows(CONFLICT).append(conflict)
        return conflict

    def _settle_conflict(
        self, bucket: str, harvest_date: str, handover_number: str, result: str
    ) -> None:
        for conflict in _find_all(
            CONFLICT, 桶号=bucket, 采收日期=harvest_date,
            新来源交班单=handover_number,
        ):
            if conflict.get("处理状态") == "待补证":
                conflict["处理状态"] = "已裁定"
                conflict["status"] = "已裁定"
                conflict["裁定结果"] = result
                conflict["pending"] = False

    def add_evidence(
        self, conflict_id: int, payload: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str]:
        conflict = store.find(CONFLICT, conflict_id)
        if conflict is None:
            return None, f"称重冲突单 {conflict_id} 不存在"
        explanation = str(
            payload.get("材料说明") or payload.get("说明") or "").strip()
        if not explanation:
            return None, "补证材料说明不能为空"
        evidence = {
            "id": _next_id(EVIDENCE),
            "冲突ID": conflict_id,
            "桶号": conflict["桶号"],
            "采收日期": conflict["采收日期"],
            "材料说明": explanation,
            "提交人": str(payload.get("提交人") or "").strip(),
            "依据文件": str(payload.get("依据文件") or payload.get("文件名") or "").strip(),
            "主张净重": _weight(payload.get("主张净重"), "主张净重"),
            "提交时间": _now(),
            "status": "已补证",
            "pending": False,
            "abnormal": False,
        }
        store.rows(EVIDENCE).append(evidence)
        conflict["补证次数"] = int(conflict.get("补证次数", 0)) + 1
        if conflict.get("处理状态") == "待补证":
            conflict["处理状态"] = "已补证"
            conflict["status"] = "已补证"
            conflict["pending"] = False
        conflict["最后补证时间"] = evidence["提交时间"]
        return evidence, "补证材料已收讫，争议可继续补证"

    # ------------------------------------------------------------------
    # 可领桶清单
    # ------------------------------------------------------------------
    def available_buckets(
        self, harvest_date: str | None = None, *, include_closed: bool = False
    ) -> list[dict[str, Any]]:
        rows = list(store.rows(AVAILABLE))
        if harvest_date:
            rows = [row for row in rows if row.get("采收日期") == harvest_date]
        if not include_closed:
            rows = [row for row in rows if row.get("状态") == "可领"]
        # 防御：毛重小于皮重或净重不可用的凭据绝不外发。
        result = []
        for row in rows:
            record = store.find(RECORD, int(row.get("称重凭据ID", 0)))
            if record is None:
                continue
            if record.get("当前有效") != "是":
                continue
            if record.get("净重") is None or float(record["净重"]) <= 0:
                continue
            if record.get("毛重") is not None and record.get("皮重") is not None \
                    and float(record["毛重"]) < float(record["皮重"]):
                continue
            result.append(row)
        return sorted(result, key=lambda row: (row["采收日期"], row["桶号"]))

    # ------------------------------------------------------------------
    # 过滤领料单
    # ------------------------------------------------------------------
    def create_requisition(
        self, payload: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str]:
        number = str(payload.get("领料单号") or "").strip()
        if not number:
            return None, "领料单号不能为空"
        try:
            pick_date = _normalize_date(
                payload.get("领料日期") or payload.get("采收日期"), "领料日期")
        except ValueError as exc:
            return None, str(exc)

        requested = payload.get("可领桶") or payload.get("明细") or []
        candidates: list[dict[str, Any]] = []
        if requested:
            for item in requested:
                if isinstance(item, dict):
                    bucket = normalize_bucket(item.get("桶号"))
                    date = _normalize_date(
                        item.get("采收日期") or pick_date, "采收日期")
                    match = _find_one(
                        AVAILABLE, 桶号=bucket, 采收日期=date, 状态="可领")
                else:
                    match = store.find(AVAILABLE, int(item))
                    if match is not None and match.get("状态") != "可领":
                        match = None
                if match is not None:
                    candidates.append(match)
        else:
            candidates = [
                row for row in self.available_buckets(pick_date) if row["状态"] == "可领"
            ]

        requisition = _find_one(REQUISITION, 领料单号=number)
        created = requisition is None
        if created:
            requisition = {
                "id": _next_id(REQUISITION),
                "领料单号": number,
                "班次": str(payload.get("班次") or "当班").strip(),
                "领料日期": pick_date,
                "过滤工段": str(payload.get("过滤工段") or "过滤工段").strip(),
                "负责人": str(payload.get("负责人") or "").strip(),
                "关联可领桶清单": "",
                "明细数": 0,
                "应领总净重": 0.0,
                "实际领用总净重": 0.0,
                "核销总净重": 0.0,
                "备注说明": str(payload.get("备注说明") or "").strip(),
                "状态": "待领",
                "status": "待领",
                "pending": True,
                "abnormal": False,
                "创建时间": _now(),
            }
            store.rows(REQUISITION).append(requisition)

        added = 0
        skipped: list[str] = []
        existing_items = _find_all(REQ_ITEM, 领料单ID=requisition["id"])
        existing_keys = {
            (item["桶号"], item["采收日期"]) for item in existing_items
        }
        existing_record_ids = {
            int(item["称重凭据ID"]) for item in existing_items
            if item.get("称重凭据ID") is not None
        }
        for available in candidates:
            key = (available["桶号"], available["采收日期"])
            record_id = int(available["称重凭据ID"])
            if key in existing_keys or record_id in existing_record_ids:
                skipped.append(available["桶号"])
                continue
            # 已由别的领料单领走的桶不再重复开立。
            taken = _find_one(AVAILABLE, 称重凭据ID=record_id)
            if taken is not None and taken.get("状态") != "可领":
                skipped.append(available["桶号"])
                continue
            item = {
                "id": _next_id(REQ_ITEM),
                "领料单ID": requisition["id"],
                "可领桶清单ID": available["id"],
                "桶号": available["桶号"],
                "采收日期": available["采收日期"],
                "称重凭据ID": record_id,
                "应领净重": available["净重"],
                "实际领用净重": None,
                "核销净重": None,
                "状态": "待领",
                "status": "待领",
                "pending": True,
                "abnormal": False,
            }
            store.rows(REQ_ITEM).append(item)
            existing_keys.add(key)
            existing_record_ids.add(record_id)
            added += 1

        if created and added == 0:
            store.rows(REQUISITION).remove(requisition)
            return None, "当前没有可领桶，不能开立当班领料单"
        self._refresh_requisition(requisition)
        message = (
            f"当班领料单已开立，新增 {added} 个可领桶"
            if created else f"领料单已存在，重投未重复开立，新增 {added} 个可领桶"
        )
        if skipped:
            message += f"；已领或重复桶未再开立：{'、'.join(sorted(set(skipped)))}"
        return requisition, message

    def add_eligible_to_requisition(
        self, requisition: dict[str, Any], available: dict[str, Any]
    ) -> dict[str, Any] | None:
        """后续核对出可领桶时，补入同一张当班领料单（不重复开桶）。"""
        if requisition.get("状态") not in ("待领", "已领料"):
            return None
        existing = [
            item for item in _find_all(REQ_ITEM, 领料单ID=requisition["id"])
            if item.get("状态") != "已撤回"
        ]
        for item in existing:
            if item.get("桶号") == available.get("桶号") \
                    and item.get("采收日期") == available.get("采收日期"):
                return None
        if available.get("状态") != "可领":
            return None
        item = {
            "id": _next_id(REQ_ITEM),
            "领料单ID": requisition["id"],
            "可领桶清单ID": available["id"],
            "桶号": available["桶号"],
            "采收日期": available["采收日期"],
            "称重凭据ID": int(available["称重凭据ID"]),
            "应领净重": available["净重"],
            "实际领用净重": None,
            "核销净重": None,
            "状态": "待领",
            "status": "待领",
            "pending": True,
            "abnormal": False,
            "补入时间": _now(),
        }
        store.rows(REQ_ITEM).append(item)
        self._refresh_requisition(requisition)
        return item

    def requisition_action(
        self, requisition_id: int, action: str, payload: dict[str, Any] | None = None
    ) -> tuple[dict[str, Any] | None, str]:
        payload = payload or {}
        requisition = store.find(REQUISITION, requisition_id)
        if requisition is None:
            return None, f"过滤领料单 {requisition_id} 不存在"
        if requisition.get("状态") == "已撤回":
            return None, "领料单已撤回，不能再办理"
        items = _find_all(REQ_ITEM, 领料单ID=requisition_id)

        if action in ("领料", "确认领料"):
            if requisition.get("状态") == "已核销":
                return None, "领料单已核销，不能再领料"
            picked = 0
            for item in items:
                if item.get("状态") != "待领":
                    continue
                available = store.find(AVAILABLE, int(item["可领桶清单ID"]))
                record = store.find(RECORD, int(item["称重凭据ID"]))
                if available is None or record is None:
                    continue
                if available.get("状态") != "可领":
                    continue
                weight = float(item["应领净重"])
                # 冻结领用当时的净重：后续任何更正都不覆盖。
                item["实际领用净重"] = weight
                item["状态"] = "已领用"
                item["status"] = "已领用"
                item["pending"] = False
                item["领用时间"] = _now()
                available["状态"] = "已领用"
                available["status"] = "已领用"
                available["领料单ID"] = requisition_id
                available["pending"] = False
                record["使用状态"] = "已领用"
                record["领用净重"] = weight
                record["领料单ID"] = requisition_id
                record["status"] = "已领用"
                record["领用时间"] = _now()
                picked += 1
            self._refresh_requisition(requisition)
            if picked == 0 and int(requisition.get("明细数", 0)) == 0:
                return None, "领料单没有可领明细"
            return requisition, f"当班领料已办理 {picked} 个桶，领用净重已冻结"

        if action in ("核销", "核销重量"):
            actuals = payload.get("实际领用") or payload.get("核销明细") or []
            actual_map: dict[str, float] = {}
            if isinstance(actuals, list):
                for raw in actuals:
                    if isinstance(raw, dict):
                        try:
                            bucket = normalize_bucket(raw.get("桶号"))
                        except ValueError:
                            continue
                        value = _weight(
                            raw.get("核销净重", raw.get("实际领用净重")),
                            f"桶 {bucket} 核销净重")
                        if value is not None:
                            actual_map[bucket] = value
            written = 0
            for item in items:
                if item.get("状态") == "已核销":
                    continue
                if item.get("实际领用净重") is None:
                    item["实际领用净重"] = item["应领净重"]
                # 恢复后按过滤实际办成的重量核销，不用后续更正净重覆盖。
                weight = actual_map.get(item["桶号"], item["实际领用净重"])
                item["核销净重"] = float(weight)
                item["状态"] = "已核销"
                item["status"] = "已核销"
                item["pending"] = False
                item["核销时间"] = _now()
                available = store.find(AVAILABLE, int(item["可领桶清单ID"]))
                if available is not None:
                    available["状态"] = "已核销"
                    available["status"] = "已核销"
                    available["pending"] = False
                record = store.find(RECORD, int(item["称重凭据ID"]))
                if record is not None:
                    record["使用状态"] = "已核销"
                    record["核销净重"] = float(weight)
                    record["status"] = "已核销"
                    record["核销时间"] = _now()
                written += 1
            self._refresh_requisition(requisition)
            return requisition, f"已核销 {written} 个桶的实际领用重量"

        if action == "撤回记录":
            for item in items:
                if item.get("状态") == "已核销":
                    return None, "领料单已核销，不能整单撤回"
                if item.get("状态") == "已领用":
                    record = store.find(RECORD, int(item["称重凭据ID"]))
                    available = store.find(AVAILABLE, int(item["可领桶清单ID"]))
                    if record is not None:
                        record["使用状态"] = "未领用"
                        record["领用净重"] = None
                        record["领料单ID"] = None
                        record["status"] = "有效"
                    if available is not None:
                        available["状态"] = "可领"
                        available["status"] = "可领"
                        available["领料单ID"] = None
                        available["pending"] = True
                    item["实际领用净重"] = None
                item["状态"] = "已撤回"
                item["status"] = "已撤回"
                item["pending"] = False
            requisition["状态"] = "已撤回"
            requisition["status"] = "已撤回"
            requisition["pending"] = False
            return requisition, "领料单已撤回，可领状态已释放"

        return None, f"动作「{action}」不属于过滤领料单可执行范围"

    def _refresh_requisition(self, requisition: dict[str, Any]) -> None:
        items = _find_all(REQ_ITEM, 领料单ID=requisition["id"])
        active = [item for item in items if item.get("状态") != "已撤回"]
        requisition["明细数"] = len(active)
        requisition["关联可领桶清单"] = "、".join(
            str(item["可领桶清单ID"]) for item in active)
        requisition["应领总净重"] = round(
            sum(float(item["应领净重"]) for item in active), 3)
        requisition["实际领用总净重"] = round(
            sum(float(item["实际领用净重"] or 0) for item in active), 3)
        requisition["核销总净重"] = round(
            sum(float(item["核销净重"] or 0) for item in active), 3)
        if requisition.get("状态") == "已撤回":
            return
        if active and all(item.get("状态") == "已核销" for item in active):
            requisition["状态"] = "已核销"
            requisition["status"] = "已核销"
            requisition["pending"] = False
        elif any(item.get("状态") == "已领用" for item in active):
            requisition["状态"] = "已领料"
            requisition["status"] = "已领料"
            requisition["pending"] = True
        else:
            requisition["状态"] = "待领"
            requisition["status"] = "待领"
            requisition["pending"] = True

    # ------------------------------------------------------------------
    # 查询与资格判断
    # ------------------------------------------------------------------
    def bucket_eligibility(self, bucket: Any, harvest_date: Any) -> dict[str, Any]:
        try:
            normalized = normalize_bucket(bucket)
        except ValueError as exc:
            return {"桶号": str(bucket), "有领料资格": False, "说明": str(exc)}
        try:
            date_text = _normalize_date(harvest_date)
        except ValueError as exc:
            return {"桶号": normalized, "有领料资格": False, "说明": str(exc)}
        record = self._current_record(normalized, date_text)
        available = _find_one(
            AVAILABLE, 桶号=normalized, 采收日期=date_text, 状态="可领")
        used = [
            row for row in _find_all(
                REQ_ITEM, 桶号=normalized, 采收日期=date_text)
            if row.get("状态") in ("已领用", "已核销")
        ]
        if available is not None:
            return {
                "桶号": normalized,
                "采收日期": date_text,
                "有领料资格": True,
                "当前有效净重": record["净重"] if record else None,
                "称重凭据ID": record["id"] if record else None,
                "可领桶清单ID": available["id"],
                "已领用净重": None,
                "说明": "净重确定，已列入可领桶清单",
            }
        if used:
            item = used[-1]
            return {
                "桶号": normalized,
                "采收日期": date_text,
                "有领料资格": False,
                "当前有效净重": record["净重"] if record else None,
                "称重凭据ID": record["id"] if record else None,
                "可领桶清单ID": item.get("可领桶清单ID"),
                "已领用净重": item.get("实际领用净重"),
                "核销净重": item.get("核销净重"),
                "说明": "该桶已领用，不能重复开立领用",
            }
        reason = "尚未形成有效净重"
        if record is not None:
            reason = "有效净重已产生但未列入可领清单"
        return {
            "桶号": normalized,
            "采收日期": date_text,
            "有领料资格": False,
            "当前有效净重": record["净重"] if record else None,
            "称重凭据ID": record["id"] if record else None,
            "可领桶清单ID": None,
            "已领用净重": None,
            "说明": reason,
        }


def _snapshot_text(row: dict[str, Any]) -> str:
    return (
        f"桶{row.get('桶号')} {row.get('采收日期')} "
        f"毛重{_fmt(row.get('毛重'))} 皮重{_fmt(row.get('皮重'))} "
        f"净重{_fmt(row.get('净重'))} "
        f"来源{row.get('称重来源') or '—'}"
    )


weigh_service = WeighHandoverService()
