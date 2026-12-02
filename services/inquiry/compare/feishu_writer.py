"""Feishu bitable publishing layer for inquiry comparison results (M2/T2.2).

Field names and select options mirror ``web/lib/feishu-schema.ts`` (read-only
reference, never modified). The write path goes through a mockable client
interface: :class:`LarkCliFeishuClient` shells out to ``lark-cli api`` (with the
军团-韧性 429 backoff), :class:`DryRunFeishuClient` just collects payloads so
0-token tests and credential-less environments stay deterministic.
"""
from __future__ import annotations

import json
import os
import subprocess
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Protocol

from services.inquiry.schemas import CallResult, GoalStatus, HangupReason, OfferQuote

# ---------------------------------------------------------------------------
# Field contract mirrored from web/lib/feishu-schema.ts (READ-ONLY reference).
# ---------------------------------------------------------------------------

FEISHU_BASE_APP_TOKEN = "RyDcb6yP6amvKEs4T7qcoq1enbh"  # ts FEISHU_BASE_URL
DEFAULT_CATEGORY = "研发计算设备"
PENDING_CONFIRM_TEXT = "待确认"  # M5/T5.4:缺字段的优雅占位值

# ts CALL_RESULTS / INTENT / QUOTE_STAGE / WECHAT / LEAD_TYPES / STD_CUSTOM
CALL_RESULT_OPTIONS = ["已沟通", "约回电", "未接", "错号", "明确拒绝", "未拨打"]
INTENT_OPTIONS = ["有意向", "待跟进", "无意向", "拒绝", "未明"]
QUOTE_STAGE_OPTIONS = ["初步单价范围", "需看图纸后详细报价", "已给完整报价", "未报价"]
CALL_CHANNEL_OPTIONS = ["电话", "语音演练", "文字演练"]

# ts CALL_SECTIONS —— 通话记录表全部字段名（按节分组，value 为该列类型）。
FEISHU_CALL_FIELD_NAMES: tuple[str, ...] = (
    "公司", "通话编号", "任务编号", "拨打号码", "联系人及岗位", "对方身份核验",
    "通话方式", "通话时间", "通话时长（秒）", "结果", "意向", "约回电 / 转接说明",
    "品类", "品牌及完整型号", "标准款 / 定制款", "数量及单位", "关键参数、单位及工况",
    "配置和缺项", "样测条件（时间、费用、押金、归还）", "报价阶段",
    "初步单价范围（币种、是否含税）", "税率", "运费及其他费用", "合计", "有效期",
    "可否借样 / 寄样测试", "可否带料到贵司场地测试", "样机到货周期", "现货或定制",
    "交期起算", "预计发货及到货", "质保主体及期限", "售后规则（联调、响应、费用）",
    "加微信约定", "对方微信号", "待发对方的材料", "口头答复或书面资料",
    "待收对方的资料及渠道", "供应商待答", "我方待补", "负责人", "具体回访时间",
    "线索类型", "已收书面报价", "通话摘要", "逐字稿", "回传报告", "工作台链接",
    "限制声明", "创建时间", "更新时间",
)

# ts TASK_SECTIONS —— 询价任务表全部字段名。
FEISHU_TASK_FIELD_NAMES: tuple[str, ...] = (
    "公司名", "任务编号", "品类", "联系人及岗位", "接听电话", "对方微信号", "号码备注",
    "首问", "数量", "参考型号", "验证目标", "背景要点", "上次记录", "资料渠道",
    "任务来源", "优先级", "负责人", "计划拨打时间", "任务状态", "拨打次数",
    "最近通话时间", "通话结果", "意向", "线索类型", "加微信", "报价阶段",
    "已收书面报价", "待发对方的材料", "下一步动作", "回访时间", "通话摘要",
    "逐字稿", "回传报告", "工作台链接", "备注", "创建时间", "更新时间",
)

# Auto/created/updated columns are system-managed and must never be written.
_FEISHU_SYSTEM_FIELDS = frozenset({
    "通话编号", "创建时间", "更新时间", "任务编号（系统）",
})

_CALL_RESULT_BY_HANGUP: dict[str, str] = {
    HangupReason.NORMAL_COMPLETION: "已沟通",
    HangupReason.TIME_LIMIT_REACHED: "已沟通",
    HangupReason.USER_STOPPED: "已沟通",
    HangupReason.SUPPLIER_REJECTED: "明确拒绝",
    HangupReason.SUPPLIER_NOT_MATCHED: "明确拒绝",
    HangupReason.WRONG_NUMBER: "错号",
    HangupReason.NO_ANSWER: "未接",
    HangupReason.VOICEMAIL: "未接",
    HangupReason.TECHNICAL_ERROR: "未接",
}

_CHANNEL_BY_VALUE = {
    "l1_text": "文字演练",
    "l2_web_voice": "语音演练",
    "l3_sip_phone": "电话",
}


def map_channel(channel: str) -> str:
    """CallResult.channel -> ts「通话方式」单选值."""
    return _CHANNEL_BY_VALUE.get(channel, "电话")


_OUTCOME_TAGS: dict[str, str] = {
    "pending_callback": "待回电",
    "pending_written_quote": "待书面报价",
    "contact_only": "仅留联系方式",
}


def outcome_tag(result: CallResult) -> str:
    """M9-B: short outcome status prefix for summary columns."""
    outcome = getattr(result, "call_outcome", "completed")
    return _OUTCOME_TAGS.get(outcome, "")


def map_call_result(result: CallResult) -> str:
    """HangupReason/business_match -> ts「结果」单选值 (CALL_RESULTS)."""
    if result.business_match == "not_matched":
        return "明确拒绝"
    if getattr(result, "call_outcome", "") == "pending_callback":
        return "约回电"
    if getattr(result, "call_outcome", "") == "pending_written_quote":
        return "约回电"
    mapped = _CALL_RESULT_BY_HANGUP.get(result.hangup_reason, "已沟通")
    if result.followup_required and mapped == "已沟通":
        return "约回电"
    return mapped


def map_intent(result: CallResult) -> str:
    """Business outcome -> ts「意向」单选值 (INTENT_OPTIONS)."""
    if result.business_match == "not_matched":
        return "无意向"
    if result.hangup_reason in (HangupReason.SUPPLIER_REJECTED, HangupReason.SUPPLIER_NOT_MATCHED):
        return "拒绝"
    if result.followup_required:
        return "待跟进"
    if result.offers:
        return "有意向"
    return "未明"


def map_quote_stage(offer: OfferQuote) -> str:
    """OfferQuote -> ts「报价阶段」单选值 (QUOTE_STAGE_OPTIONS)."""
    if offer.total_tax_included or offer.monthly_rent:
        return "初步单价范围"
    return "未报价"


def map_tax_rate(invoice_type: str | None) -> str:
    """'增值税专用发票(13%)' -> ts「税率」文本列值."""
    if not invoice_type:
        return ""
    if "(" in invoice_type and invoice_type.endswith(")"):
        label, rate = invoice_type[:-1].split("(", 1)
        return f"{rate}（{label.replace('增值税', '')}）"
    return invoice_type


def _price_text(offer: OfferQuote) -> str:
    if offer.monthly_rent is not None and offer.term_months:
        tax = "含税" if offer.tax_included else ("未税" if offer.tax_included is False else "")
        return f"{offer.monthly_rent:.0f} 元/月 × {offer.term_months} 个月{tax}"
    if offer.total_tax_included is not None:
        tax = "含税" if offer.tax_included else ("未税" if offer.tax_included is False else "")
        return f"{offer.total_tax_included:.0f} 元{tax}".strip()
    return ""


def _delivery_text(offer: OfferQuote) -> str:
    parts = []
    if offer.earliest_ship_date:
        parts.append(f"最早 {offer.earliest_ship_date} 发货")
    if offer.lead_time_days is not None:
        parts.append(f"{offer.lead_time_days} 天到现场")
    return "；".join(parts)


def _stock_text(offer: OfferQuote) -> str:
    if offer.stock_quantity is not None:
        return f"现货 {offer.stock_quantity} 台"
    return offer.stock_status or ""


def _evidence_text(offer: OfferQuote) -> str:
    """原话溯源列：逐字透传 grounded evidence，不加工不意译."""
    return " / ".join(offer.evidence_quotes)


def _status_in(statuses: tuple[GoalStatus, ...]) -> frozenset[GoalStatus]:
    return frozenset(statuses)


def build_followup_items(result: CallResult) -> list[dict[str, str]]:
    """待跟进清单：未解决目标（deferred/partial/declined/pending）逐项展开."""
    hot = _status_in((GoalStatus.DEFERRED, GoalStatus.PARTIAL, GoalStatus.DECLINED))
    items = []
    for goal in result.unresolved_goals:
        if goal.status not in hot:
            continue
        items.append({
            "offer_id": goal.offer_id,
            "field_id": goal.field_id,
            "dimension_key": goal.dimension_key or "",
            "status": goal.status.value,
            "reason": goal.reason,
        })
    return items


def _followup_text_for_offer(result: CallResult, offer_id: str) -> str:
    reasons = [
        f"{g.field_id}：{g.reason}" if g.reason else g.field_id
        for g in result.unresolved_goals
        if g.offer_id == offer_id and g.status in _status_in((GoalStatus.DEFERRED, GoalStatus.DECLINED))
        and g.reason
    ]
    return "；".join(dict.fromkeys(reasons))


def _pending_on_our_side(result: CallResult) -> str:
    pending = [
        f"{g.offer_id}·{g.field_id}" + (f"({g.dimension_key})" if g.dimension_key else "")
        for g in result.unresolved_goals
        if g.status in _status_in((GoalStatus.PENDING,))
    ]
    return "；".join(pending)


def _offer_is_placeholder(offer: OfferQuote) -> bool:
    """Zero-evidence placeholder rows (verifier keeps them) must not pollute the table."""
    return all(
        value is None
        for value in (
            offer.monthly_rent,
            offer.total_tax_included,
            offer.stock_status,
            offer.stock_quantity,
            offer.lead_time_days,
            offer.earliest_ship_date,
            offer.invoice_type,
            offer.payment_terms,
            offer.after_sales,
            offer.actual_configuration,
        )
    )


def build_call_records(
    result: CallResult,
    *,
    compare_rows: Sequence[Any] | None = None,
    supplier_phone: str | None = None,
    quantity_text: str | None = None,
    category: str | None = None,
    call_time_ms: int | None = None,
    workbench_url: str | None = None,
) -> list[dict[str, Any]]:
    """Build 通话记录表 records: one row per offer, skeleton row when nothing was quoted.

    compare_rows (RankedQuoteRow) win over offer fields when provided, so the
    Feishu records stay consistent with the CSV/Markdown comparison exports.
    """
    rows_by_key: dict[tuple[str, int | None], Any] = {}
    for row in compare_rows or []:
        rows_by_key.setdefault((row.offer_id, row.term_months), row)

    records: list[dict[str, Any]] = []
    common: dict[str, Any] = {
        "公司": result.supplier_name,
        "任务编号": result.parent_task_id,
        "品类": category or DEFAULT_CATEGORY,
    }
    if supplier_phone:
        common["拨打号码"] = supplier_phone
    if result.contact_person:
        common["联系人及岗位"] = result.contact_person
    if call_time_ms is not None:
        common["通话时间"] = call_time_ms  # bitable datetime: epoch milliseconds
    common["通话方式"] = map_channel(result.channel)
    common["通话时长（秒）"] = round(float(result.duration_seconds), 1)
    common["结果"] = map_call_result(result)
    common["意向"] = map_intent(result)
    if result.reply_channel:
        common["约回电 / 转接说明"] = result.reply_channel
    if workbench_url:
        common["工作台链接"] = workbench_url

    if not result.offers:
        # ts 注释：没聊到型号也是一行 —— 输出骨架行保留通话本体信息。
        records.append(_skeleton_record(common, result))
        return records

    for offer in result.offers:
        followup = _followup_text_for_offer(result, offer.offer_id)
        if _offer_is_placeholder(offer) and not followup:
            # 零证据占位行不入表，但带待跟进事项的占位档保留以便回访。
            continue
        row = rows_by_key.get((offer.offer_id, offer.term_months))
        record = dict(common)
        if offer.is_alternative:
            record["品牌及完整型号"] = f"{offer.subject_label}（替代推荐）"
        elif offer.term_months:
            record["品牌及完整型号"] = f"{offer.subject_label}（{offer.term_months} 个月）"
        else:
            record["品牌及完整型号"] = offer.subject_label
        record["数量及单位"] = quantity_text or ""
        config_bits = [bit for bit in (offer.actual_configuration, offer.config_diff) if bit]
        if config_bits:
            record["配置和缺项"] = "；".join(config_bits)
        record["报价阶段"] = map_quote_stage(offer)
        # M5/T5.4:缺字段不再静默缺列,统一优雅填「待确认」,飞书人工复核一眼可见。
        price = _price_text(offer)
        record["初步单价范围（币种、是否含税）"] = price or PENDING_CONFIRM_TEXT
        tax = map_tax_rate(offer.invoice_type)
        record["税率"] = tax or PENDING_CONFIRM_TEXT
        payment = offer.payment_terms or ""
        shipping = _delivery_text(offer)
        fees_bits = [bit for bit in (payment, shipping) if bit]
        record["运费及其他费用"] = (
            "；".join(fees_bits) if fees_bits else PENDING_CONFIRM_TEXT
        )
        total = _total_text(offer, row)
        record["合计"] = total or PENDING_CONFIRM_TEXT
        stock = _stock_text(offer)
        record["现货或定制"] = stock or PENDING_CONFIRM_TEXT
        record["样机到货周期"] = (
            f"{offer.lead_time_days} 天"
            if offer.lead_time_days is not None
            else PENDING_CONFIRM_TEXT
        )
        if offer.after_sales:
            record["售后规则（联调、响应、费用）"] = offer.after_sales
        evidence = _evidence_text(offer)
        if evidence:
            # 原话溯源：supplier 原话逐字入列，供人工复核比对。
            record["口头答复或书面资料"] = evidence
        if followup:
            record["供应商待答"] = followup
        pending = _pending_on_our_side(result)
        if pending:
            record["我方待补"] = pending
        record["通话摘要"] = _call_summary_text(result)
        if result.transcript:
            record["逐字稿"] = _transcript_text(result)
        records.append(record)

    if not records:
        # 全部 offer 行都是零证据占位 → 兜底骨架行，保证「没聊到型号也是一行」。
        records.append(_skeleton_record(common, result))
    return records


def _skeleton_record(common: dict[str, Any], result: CallResult) -> dict[str, Any]:
    skeleton = dict(common)
    skeleton["品牌及完整型号"] = ""
    skeleton["报价阶段"] = "未报价"
    skeleton["通话摘要"] = _call_summary_text(result)
    if result.transcript:
        skeleton["逐字稿"] = _transcript_text(result)
    return skeleton


def _total_text(offer: OfferQuote, row: Any | None) -> str:
    total = None
    if row is not None and getattr(row, "total_cost", None) is not None:
        total = float(row.total_cost)
    elif offer.total_tax_included is not None:
        total = float(offer.total_tax_included) + float(offer.mandatory_extra_fees or 0.0)
    if total is None:
        return ""
    deposit = row.refundable_deposit if row is not None else offer.refundable_deposit
    text = f"{total:.0f} 元"
    if deposit is not None:
        text += f"（押金 {deposit:.0f} 元可退）"
    return text


def _call_summary_text(result: CallResult) -> str:
    quoted = [
        f"{o.subject_label} {_price_text(o)}".strip()
        for o in result.offers
        if _price_text(o)
    ]
    tag = outcome_tag(result)
    tag_prefix = f"【{tag}】" if tag else ""
    head = f"{tag_prefix}{map_call_result(result)}（{map_intent(result)}）"
    if result.business_match == "not_matched":
        return f"{head}：业务不匹配，未获取报价"
    if not quoted:
        return f"{head}：本通未获取到有效报价"
    return f"{head}：获取 {len(quoted)} 项报价（{'；'.join(quoted)}）"


def _transcript_text(result: CallResult, max_turns: int = 40) -> str:
    lines = []
    for turn in result.transcript[:max_turns]:
        speaker = "客服" if turn.get("speaker") == "supplier" else "我方"
        lines.append(f"{speaker}: {turn.get('text', '')}")
    return "\n".join(lines)


def build_task_update(
    result: CallResult,
    *,
    compare_rows: Sequence[Any] | None = None,
    call_time_ms: int | None = None,
    supplier_phone: str | None = None,
    category: str | None = None,
    followup_items: Sequence[dict[str, str]] | None = None,
) -> dict[str, Any]:
    """Build 询价任务表 progress-section record (取最近一通电话汇总)."""
    items = list(followup_items) if followup_items is not None else build_followup_items(result)
    task: dict[str, Any] = {
        "公司名": result.supplier_name,
        "品类": category or DEFAULT_CATEGORY,
        "通话结果": map_call_result(result),
        "意向": map_intent(result),
    }
    if call_time_ms is not None:
        task["最近通话时间"] = call_time_ms
    stages = [map_quote_stage(o) for o in result.offers] or ["未报价"]
    if "初步单价范围" in stages:
        task["报价阶段"] = "初步单价范围"
    elif "已给完整报价" in stages:
        task["报价阶段"] = "已给完整报价"
    else:
        task["报价阶段"] = "未报价"
    if supplier_phone:
        task["接听电话"] = supplier_phone
    if items:
        # 待跟进清单进「下一步动作」，供排期回访。
        task["下一步动作"] = "待跟进：" + "；".join(
            f"{i['offer_id']}·{i['field_id']}"
            + (f"({i['dimension_key']})" if i["dimension_key"] else "")
            + (f" {i['reason']}" if i["reason"] else "")
            for i in items
        )
        if call_time_ms is not None:
            task["回访时间"] = call_time_ms
    task["通话摘要"] = _call_summary_text(result)
    if result.offers:
        task["上次记录"] = "；".join(
            filter(None, (_price_text(o) for o in result.offers))
        )
    return task


# ---------------------------------------------------------------------------
# Mockable write clients.
# ---------------------------------------------------------------------------

class FeishuWriteClient(Protocol):
    """Minimal write surface; every implementation must be offline-testable."""

    def batch_create_records(self, table: str, records: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
        ...

    def find_existing_rows(
        self,
        table: str,
        field_values: dict[str, list[str]],
        return_fields: Sequence[str],
    ) -> list[dict[str, Any]]:
        """Return existing rows whose fields match ANY of the given values (M5/T5.4 idempotency)."""
        ...


def _cell_to_text(value: Any) -> Any:
    """Normalise one bitable cell: text cells arrive as [{text: ...}, ...] arrays."""
    if isinstance(value, list):
        return "".join(
            part.get("text", "") if isinstance(part, dict) else str(part)
            for part in value
        )
    return value


def _rows_match_field_values(row: dict[str, Any], field_values: dict[str, list[str]]) -> bool:
    for field, values in field_values.items():
        cell = _cell_to_text(row.get(field))
        if str(cell if cell is not None else "") not in {str(v) for v in values}:
            return False
    return True


class DryRunFeishuClient:
    """Collects payloads instead of hitting the API — credential-less default."""

    def __init__(self) -> None:
        self.published: dict[str, list[dict[str, Any]]] = {}

    def batch_create_records(
        self, table: str, records: Sequence[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        self.published.setdefault(table, []).extend(records)
        return [{"ok": True, "table": table} for _ in records]

    def find_existing_rows(
        self,
        table: str,
        field_values: dict[str, list[str]],
        return_fields: Sequence[str],
    ) -> list[dict[str, Any]]:
        rows = self.published.get(table, [])
        return [
            {field: _cell_to_text(row.get(field)) for field in return_fields}
            for row in rows
            if _rows_match_field_values(row, field_values)
        ]

    def to_payload(self) -> dict[str, Any]:
        return {"mode": "dry-run", "tables": {k: list(v) for k, v in self.published.items()}}

    def to_json(self, *, indent: int = 2, ensure_ascii: bool = False) -> str:
        return json.dumps(self.to_payload(), indent=indent, ensure_ascii=ensure_ascii)


class MockFeishuClient(DryRunFeishuClient):
    """Alias kept for tests that assert call counting behaviour."""


class LarkCliFeishuClient:
    """Shells out to `lark-cli api` against the bitable batch_create endpoint.

    凭证与表 ID 全部来自环境变量，缺失时在构造期即报错，避免半配置静默写失败。
    军团韧性：bitable 429 限流时等待 ≥60s 后重试一次，不连续烧配额。
    """

    BATCH_PATH_TEMPLATE = (
        "/open-apis/bitable/v1/apps/{app_token}/tables/{table_id}/records/batch_create"
    )
    SEARCH_PATH_TEMPLATE = (
        "/open-apis/bitable/v1/apps/{app_token}/tables/{table_id}/records/search"
    )
    DELETE_PATH_TEMPLATE = (
        "/open-apis/bitable/v1/apps/{app_token}/tables/{table_id}/records/{record_id}"
    )
    RATE_LIMIT_WAIT_SECONDS = 60

    def __init__(
        self,
        *,
        cli_path: str | None = None,
        app_token: str | None = None,
        tasks_table_id: str | None = None,
        calls_table_id: str | None = None,
        env: dict[str, str] | None = None,
        runner: Any | None = None,
        identity: str | None = None,
    ) -> None:
        environment = env if env is not None else os.environ
        self.cli_path = cli_path or environment.get("LARK_CLI_PATH", "lark-cli")
        # M5/T5.4：bot 应用身份写读删全通（应用已获 bitable scope + 表协作者）；
        # user 设备授权缺 bitable:app:readonly 读权限，默认走 bot，可 env 覆盖。
        self.identity = identity or environment.get("LARK_IDENTITY", "bot")
        self.app_token = app_token or environment.get("LARK_APP_TOKEN", FEISHU_BASE_APP_TOKEN)
        self.table_ids = {
            "tasks": tasks_table_id or environment.get("LARK_TASKS_TABLE_ID", ""),
            "calls": calls_table_id or environment.get("LARK_CALLS_TABLE_ID", ""),
        }
        self._runner = runner or subprocess.run
        missing = [k for k, v in self.table_ids.items() if not v]
        if missing:
            raise ValueError(
                "Feishu bitable table id missing for: "
                + ", ".join(missing)
                + " — set LARK_TASKS_TABLE_ID / LARK_CALLS_TABLE_ID"
            )

    def batch_create_records(
        self, table: str, records: Sequence[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        if table not in self.table_ids:
            raise ValueError(f"Unknown Feishu table key: {table}")
        if not records:
            return []
        payload = {"records": [{"fields": record} for record in records]}
        result = self._post(
            self.BATCH_PATH_TEMPLATE.format(
                app_token=self.app_token, table_id=self.table_ids[table]
            ),
            payload,
        )
        if result.returncode != 0:
            raise RuntimeError(
                f"lark-cli batch_create failed for table '{table}': {result.stderr or result.stdout}"
            )
        return [{"ok": True, "table": table} for _ in records]

    def find_existing_rows(
        self,
        table: str,
        field_values: dict[str, list[str]],
        return_fields: Sequence[str],
    ) -> list[dict[str, Any]]:
        """POST records/search with AND filters; used by the M5/T5.4 idempotency gate."""
        if table not in self.table_ids:
            raise ValueError(f"Unknown Feishu table key: {table}")
        conditions = [
            {"field_name": field, "operator": "is", "value": values}
            for field, values in field_values.items()
            if values
        ]
        payload: dict[str, Any] = {
            "field_names": list(return_fields),
            "filter": {"conjunction": "and", "conditions": conditions},
            "page_size": 500,
        }
        result = self._post(
            self.SEARCH_PATH_TEMPLATE.format(
                app_token=self.app_token, table_id=self.table_ids[table]
            ),
            payload,
        )
        if result.returncode != 0:
            raise RuntimeError(
                f"lark-cli records/search failed for table '{table}': "
                f"{result.stderr or result.stdout}"
            )
        body = json.loads(result.stdout or "{}")
        items = ((body.get("data") or {}).get("items")) or []
        return [
            {
                field: _cell_to_text((item.get("fields") or {}).get(field))
                for field in return_fields
            }
            for item in items
        ]

    def delete_record(self, table: str, record_id: str) -> dict[str, Any]:
        """DELETE one record by id — the [AUTOTEST] zero-residue cleanup path."""
        if table not in self.table_ids:
            raise ValueError(f"Unknown Feishu table key: {table}")
        path = self.DELETE_PATH_TEMPLATE.format(
            app_token=self.app_token,
            table_id=self.table_ids[table],
            record_id=record_id,
        )
        result = self._post(path, None, method="DELETE")
        if result.returncode != 0:
            raise RuntimeError(
                f"lark-cli delete_record failed for table '{table}': "
                f"{result.stderr or result.stdout}"
            )
        return json.loads(result.stdout or "{}")

    def search_all_records(
        self, table: str, *, filter_payload: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Raw records/search passthrough returning the full API body (AUTOTEST evidence)."""
        if table not in self.table_ids:
            raise ValueError(f"Unknown Feishu table key: {table}")
        payload = filter_payload if filter_payload is not None else {"page_size": 20}
        result = self._post(
            self.SEARCH_PATH_TEMPLATE.format(
                app_token=self.app_token, table_id=self.table_ids[table]
            ),
            payload,
        )
        if result.returncode != 0:
            raise RuntimeError(
                f"lark-cli records/search failed for table '{table}': "
                f"{result.stderr or result.stdout}"
            )
        return json.loads(result.stdout or "{}")

    def _post(self, path: str, payload: dict[str, Any] | None, *, method: str = "POST"):
        cmd = [self.cli_path, "api", method, path, "--as", self.identity]
        if payload is not None:
            cmd += ["--data", json.dumps(payload, ensure_ascii=False)]
        result = self._runner(cmd, capture_output=True, text=True, timeout=120)
        if result.returncode != 0 and "TooManyRequests" in (result.stderr or ""):
            # 军团韧性：限流退避 ≥60s，仅重试一次。
            time.sleep(self.RATE_LIMIT_WAIT_SECONDS)
            result = self._runner(
                cmd, capture_output=True, text=True, timeout=120
            )
        return result


def make_default_client(env: dict[str, str] | None = None) -> FeishuWriteClient:
    """凭证在 → 真实 lark-cli 客户端；缺失 → dry-run（不得因凭证阻塞交付）."""
    environment = env if env is not None else os.environ
    if environment.get("LARK_CALLS_TABLE_ID") and environment.get("LARK_TASKS_TABLE_ID"):
        try:
            return LarkCliFeishuClient(env=environment)
        except ValueError:
            pass
    return DryRunFeishuClient()


# ---------------------------------------------------------------------------
# M8.5 · 飞书云文档（Docx）询价纪要：双写留痕 + 权限/文件夹缺失优雅降级。
# ---------------------------------------------------------------------------

MEMO_DIR_ENV = "INQUIRY_MEMO_DIR"
MEMO_DEFAULT_DIR = "data/feishu-memos"


def _fmt_price_line(offer: OfferQuote) -> str:
    return _price_text(offer) or "（未报价）"


def build_memo_markdown(
    inquiry_spec: Any | None,
    call_results: Sequence[CallResult],
    ranked_rows: Sequence[Any] | None = None,
    followup_items: Sequence[dict[str, str]] | None = None,
) -> str:
    """结构化询价纪要 Markdown：需求摘要 + 60/40 比价表（含原话证据）+ 隐性条款/风险 + 逐字稿."""
    lines: list[str] = []
    title_suffix = ""
    if inquiry_spec is not None:
        title_suffix = f"{getattr(inquiry_spec, 'task_id', '')} · v{getattr(inquiry_spec, 'task_revision', 1)}"
    lines.append(f"# 询价纪要 {title_suffix}".rstrip())
    lines.append("")

    lines.append("## 一、需求摘要")
    lines.append("")
    if inquiry_spec is not None:
        lines.append(f"- 目标：{getattr(inquiry_spec, 'objective', '')}")
        subjects = getattr(inquiry_spec, "subjects", []) or []
        for subj in subjects:
            req = "，".join(f"{k}:{v}" for k, v in (getattr(subj, "requirements", {}) or {}).items())
            lines.append(f"- 标的：{getattr(subj, 'label', '')}（{req}）")
        constraints = getattr(inquiry_spec, "constraints", {}) or {}
        if constraints:
            lines.append(f"- 条件：{'；'.join(f'{k}={v}' for k, v in constraints.items())}")
    else:
        lines.append("- （无任务规格）")
    lines.append(f"- 本次汇总：{len(call_results)} 通通话 · {sum(len(r.offers) for r in call_results)} 条报价")
    lines.append("")

    lines.append("## 二、60/40 证据比价表")
    lines.append("")
    if ranked_rows:
        lines.append("| 排名 | 供应商 | 标的 | 租期 | 价格得分 | 交付得分 | 总分 | 合计 | 原话证据 |")
        lines.append("|---|---|---|---|---|---|---|---|---|")
        for idx, row in enumerate(ranked_rows, start=1):
            evidence = (getattr(row, "evidence_quote", "") or "").replace("|", "/")
            lines.append(
                f"| {idx} | {getattr(row, 'supplier_name', '')} | {getattr(row, 'subject_label', '')}"
                f" | {getattr(row, 'term_months', '')}个月 | {getattr(row, 'price_score', '')}"
                f" | {getattr(row, 'delivery_score', '')} | {getattr(row, 'score', '')}"
                f" | {getattr(row, 'total_cost', '')} | {evidence} |"
            )
    else:
        for result in call_results:
            for offer in result.offers:
                lines.append(
                    f"- {result.supplier_name} · {offer.subject_label}：{_fmt_price_line(offer)}"
                    f"（证据：{_evidence_text(offer) or '无'}）"
                )
        if not any(r.offers for r in call_results):
            lines.append("- 本次无有效报价行")
    lines.append("")

    lines.append("## 三、隐性条款 / 风险提示")
    lines.append("")
    risk_items = list(followup_items) if followup_items is not None else []
    if not risk_items:
        for result in call_results:
            risk_items.extend(build_followup_items(result))
    if risk_items:
        for item in risk_items:
            reason = f"（{item['reason']}）" if item.get("reason") else ""
            lines.append(f"- {item.get('offer_id', '')} · {item.get('field_id', '')}{reason}")
    else:
        lines.append("- 本轮未发现待跟进隐性条款")
    hidden = [t.get("text", "") for r in call_results for t in r.transcript
              if any(kw in t.get("text", "") for kw in ("管理费", "押金", "加点", "制版费", "到付", "最低"))]
    for quote in dict.fromkeys(hidden):
        lines.append(f"- ⚠ 对方原话提及潜在隐性条款：「{quote[:80]}」")
    lines.append("")

    lines.append("## 四、逐字稿（每通完整原话）")
    lines.append("")
    for result in call_results:
        lines.append(f"### {result.supplier_name}（{map_channel(result.channel)} · {map_call_result(result)}）")
        lines.append("")
        if result.transcript:
            for turn in result.transcript:
                speaker = "客服" if turn.get("speaker") == "supplier" else "我方"
                lines.append(f"- **{speaker}**：{turn.get('text', '')}")
        else:
            lines.append("- （无逐字稿）")
        lines.append("")
    return "\n".join(lines).strip() + "\n"


def markdown_to_docx_blocks(markdown: str) -> list[dict[str, Any]]:
    """Convert our memo Markdown subset into Feishu docx block dicts.

    Supported: #/##/### headings (block_type 3/4/5), bullets (12), plain text (2).
    Table rows stay as plain text lines (pipes preserved) — readability over fidelity.
    """
    blocks: list[dict[str, Any]] = []
    for raw_line in markdown.splitlines():
        line = raw_line.rstrip()
        if not line.strip():
            continue
        block_type = 2
        content = line
        if line.startswith("### "):
            block_type, content = 5, line[4:]
        elif line.startswith("## "):
            block_type, content = 4, line[3:]
        elif line.startswith("# "):
            block_type, content = 3, line[2:]
        elif line.startswith("- "):
            block_type, content = 12, line[2:]
        blocks.append({
            "block_type": block_type,
            "text": {"elements": [{"text_run": {"content": content}}]},
        })
    return blocks


class DocxMemoClient(Protocol):
    """Minimal docx write surface; offline-testable like FeishuWriteClient."""

    def create_memo(self, title: str, markdown: str) -> dict[str, Any]:
        """Return {ok, url, document_id, message?} — never raises on permission errors."""
        ...


class HttpDocxClient:
    """Feishu open-API docx client: tenant_access_token → create doc → append blocks.

    ``transport(method, url, payload) -> (status, body_dict)`` is injectable so
    0-token tests can drive success / permission-denied paths deterministically.
    """

    TOKEN_PATH = "/open-apis/auth/v3/tenant_access_token/internal"
    CREATE_DOC_PATH = "/open-apis/docx/v1/documents"
    ADD_BLOCKS_TEMPLATE = "/open-apis/docx/v1/documents/{document_id}/blocks/{document_id}/children"
    MAX_BLOCKS_PER_REQUEST = 50

    def __init__(
        self,
        *,
        app_id: str,
        app_secret: str,
        folder_token: str | None = None,
        base_url: str = "https://open.feishu.cn",
        transport: Any | None = None,
    ) -> None:
        self.app_id = app_id
        self.app_secret = app_secret
        self.folder_token = folder_token
        self.base_url = base_url.rstrip("/")
        self._transport = transport or self._default_transport
        self._token: str | None = None

    def _default_transport(self, method: str, url: str, payload: dict[str, Any] | None, headers: dict[str, str] | None = None):
        import urllib.request

        merged_headers = {"Content-Type": "application/json", **(headers or {})}
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8") if payload is not None else None,
            method=method,
            headers=merged_headers,
        )
        with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310 - fixed feishu host
            return resp.status, json.loads(resp.read().decode("utf-8"))

    def _ensure_token(self) -> str:
        if self._token:
            return self._token
        status, body = self._transport(
            "POST",
            f"{self.base_url}{self.TOKEN_PATH}",
            {"app_id": self.app_id, "app_secret": self.app_secret},
        )
        token = (body or {}).get("tenant_access_token")
        if status != 200 or not token:
            raise PermissionError(f"feishu token denied (status={status})")
        self._token = str(token)
        return self._token

    def create_memo(self, title: str, markdown: str) -> dict[str, Any]:
        try:
            auth_headers = {"Authorization": f"Bearer {self._ensure_token()}"}
        except Exception as exc:  # noqa: BLE001 - degrade with clear message
            return {"ok": False, "message": f"获取飞书 tenant_access_token 失败（检查 LARK_APP_ID/LARK_APP_SECRET 与 docx 权限）：{exc}"}

        try:
            create_payload: dict[str, Any] = {"title": title}
            if self.folder_token:
                create_payload["folder_token"] = self.folder_token
            status, body = self._transport(
                "POST",
                f"{self.base_url}{self.CREATE_DOC_PATH}",
                create_payload,
                headers=auth_headers,
            )
            doc = ((body or {}).get("data") or {}).get("document") or {}
            document_id = doc.get("document_id")
            url = doc.get("url")
            if status != 200 or not document_id:
                return {
                    "ok": False,
                    "message": f"创建飞书文档失败（status={status}，可能缺少 docx 权限或文件夹不可写）：{(body or {}).get('msg', '')}",
                }

            blocks = markdown_to_docx_blocks(markdown)
            for start in range(0, len(blocks), self.MAX_BLOCKS_PER_REQUEST):
                chunk = blocks[start : start + self.MAX_BLOCKS_PER_REQUEST]
                status, body = self._transport(
                    "POST",
                    f"{self.base_url}{self.ADD_BLOCKS_TEMPLATE.format(document_id=document_id)}",
                    {"index": 0, "children": chunk},
                    headers=auth_headers,
                )
                if status != 200:
                    return {
                        "ok": False,
                        "document_id": document_id,
                        "url": url,
                        "message": f"纪要内容写入失败（status={status}）：{(body or {}).get('msg', '')}",
                    }
            return {"ok": True, "document_id": document_id, "url": url, "blocks": len(blocks)}
        except Exception as exc:  # noqa: BLE001 - degrade with clear message
            return {"ok": False, "message": f"飞书文档写入异常：{exc}"}


def make_default_docx_client(env: dict[str, str] | None = None) -> HttpDocxClient | None:
    """LARK_APP_ID/LARK_APP_SECRET/LARK_DOC_FOLDER_TOKEN 齐全 → 真实客户端；否则 None（降级）."""
    environment = env if env is not None else os.environ
    app_id = environment.get("LARK_APP_ID")
    app_secret = environment.get("LARK_APP_SECRET")
    folder_token = environment.get("LARK_DOC_FOLDER_TOKEN")
    if not (app_id and app_secret and folder_token):
        return None
    return HttpDocxClient(app_id=app_id, app_secret=app_secret, folder_token=folder_token)


def save_memo_local(task_id: str, markdown: str, *, env: dict[str, str] | None = None) -> str:
    """把纪要 Markdown 落到本地（降级时的交付物，也是成功时的留档）."""
    import datetime as _dt

    environment = env if env is not None else os.environ
    memo_dir = Path(environment.get(MEMO_DIR_ENV) or MEMO_DEFAULT_DIR)
    memo_dir.mkdir(parents=True, exist_ok=True)
    stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    safe_task = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in task_id) or "memo"
    path = memo_dir / f"{safe_task}_{stamp}.md"
    path.write_text(markdown, encoding="utf-8")
    return str(path)
