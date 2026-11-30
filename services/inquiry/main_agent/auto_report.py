"""One-command publish pipeline: finished CallResult -> Feishu bitable (M2/T2.2).

链路：verify_and_build_call_result 产出的完整 CallResult（含 followup_required 判定）
→ 60/40 比价 → feishu_writer 记录构建 → client 写入（凭证缺失自动降级 dry-run）。

Usage:
    python -m services.inquiry.main_agent.auto_report --input call_result.json
    python -m services.inquiry.main_agent.auto_report --demo --dry-run
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import dataclass, field
from typing import Any, Sequence

from services.inquiry.compare.feishu_writer import (
    DryRunFeishuClient,
    FeishuWriteClient,
    build_call_records,
    build_followup_items,
    build_task_update,
    make_default_client,
)
from services.inquiry.compare.rental_compare import compare_rental_results
from services.inquiry.schemas import CallResult


@dataclass
class PublishOutcome:
    """Summary of one publish run; serialisable for logs and the demo report."""

    mode: str                      # "lark-cli" | "dry-run"
    calls_written: int = 0
    tasks_written: int = 0
    followup_items: list[dict[str, str]] = field(default_factory=list)
    client_payload: dict[str, Any] = field(default_factory=dict)

    def to_payload(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "calls_written": self.calls_written,
            "tasks_written": self.tasks_written,
            "followup_items": self.followup_items,
            "records": self.client_payload,
        }

    def to_json(self, *, indent: int = 2, ensure_ascii: bool = False) -> str:
        return json.dumps(self.to_payload(), indent=indent, ensure_ascii=ensure_ascii)


def publish_call_result(
    result: CallResult,
    *,
    client: FeishuWriteClient | None = None,
    call_time_ms: int | None = None,
    supplier_phone: str | None = None,
    quantity_text: str | None = None,
    category: str | None = None,
    workbench_url: str | None = None,
    run_compare: bool = True,
) -> PublishOutcome:
    """自动出表入口：通话结束拿到 CallResult 后调用一次即可。

    ``client=None`` 时按凭证实况选择：有 LARK 表 ID → lark-cli 真写；缺失 →
    DryRunFeishuClient（分级验收 B：不因凭证阻塞交付）。``run_compare=True``
    会把比价引擎产物一并传给记录构建，保证与 CSV 导出一致。
    """
    write_client = client if client is not None else make_default_client()
    compare_rows = compare_rental_results([result]) if run_compare else None
    followup_items = build_followup_items(result)

    call_records = build_call_records(
        result,
        compare_rows=compare_rows,
        supplier_phone=supplier_phone,
        quantity_text=quantity_text,
        category=category,
        call_time_ms=call_time_ms,
        workbench_url=workbench_url,
    )
    task_record = build_task_update(
        result,
        compare_rows=compare_rows,
        call_time_ms=call_time_ms,
        supplier_phone=supplier_phone,
        category=category,
        followup_items=followup_items,
    )

    mode = "dry-run" if isinstance(write_client, DryRunFeishuClient) else "lark-cli"
    write_client.batch_create_records("calls", call_records)
    write_client.batch_create_records("tasks", [task_record])

    payload: dict[str, Any] = {}
    to_payload = getattr(write_client, "to_payload", None)
    if callable(to_payload):
        payload = to_payload()

    return PublishOutcome(
        mode=mode,
        calls_written=len(call_records),
        tasks_written=1,
        followup_items=followup_items,
        client_payload=payload,
    )


def _demo_call_result() -> CallResult:
    """Deterministic sample CallResult for the credential-less smoke command."""
    from services.inquiry.goal_manager import GoalLedger, StateReducer
    from services.inquiry.schemas import (
        CallTaskSpec,
        GoalEvent,
        GoalEventType,
        InquiryTaskSpec,
        SupplierRef,
    )
    from pathlib import Path

    profiles = Path(__file__).resolve().parents[1] / "profiles"
    raw = json.loads((profiles / "workstation_rental.json").read_text(encoding="utf-8"))
    inquiry = InquiryTaskSpec.model_validate(raw)
    supplier = SupplierRef(
        supplier_id="sup_demo",
        name="优易电脑租赁（深圳）有限公司",
        phone="0755-25518069",
    )
    call_task = CallTaskSpec.from_inquiry_task(inquiry, supplier, call_task_id="demo_call_001")
    ledger = GoalLedger.from_call_task(call_task)
    StateReducer.apply_batch(
        ledger,
        [
            GoalEvent(
                event_type=GoalEventType.FIELD_OBSERVED,
                turn_id=1,
                offer_id="supplier",
                field_id="rental_available",
                value=True,
                evidence="可以，我们做深圳企业实体工作站租赁",
            ),
            GoalEvent(
                event_type=GoalEventType.FIELD_OBSERVED,
                turn_id=2,
                offer_id="low_4070",
                field_id="stock_status",
                value="2台整机现货",
                evidence="4070现在有2台整机现货",
            ),
            GoalEvent(
                event_type=GoalEventType.FIELD_OBSERVED,
                turn_id=3,
                offer_id="low_4070",
                field_id="rental_price",
                dimension_key="term_months=6",
                value=800,
                unit="CNY/月",
                evidence="4070半年租800一个月含税，开13个点专票，支持月付",
            ),
            GoalEvent(
                event_type=GoalEventType.FIELD_OBSERVED,
                turn_id=4,
                offer_id="low_4070",
                field_id="rental_price",
                dimension_key="term_months=12",
                value=700,
                unit="CNY/月",
                evidence="一年租700一个月含税",
            ),
            GoalEvent(
                event_type=GoalEventType.FIELD_OBSERVED,
                turn_id=5,
                offer_id="low_4070",
                field_id="delivery_time",
                value="3个工作日到深圳",
                evidence="下单后3个工作日到深圳，明天就能发货",
            ),
            GoalEvent(
                event_type=GoalEventType.FIELD_DEFERRED,
                turn_id=6,
                offer_id="high_4090",
                field_id="delivery_time",
                missing_detail="需查库房，下午两点回复",
                evidence="4090调货多久得问库房，下午给你答复",
            ),
        ],
    )
    transcript = [
        {"speaker": "supplier", "text": "可以，我们做深圳企业实体工作站租赁"},
        {"speaker": "supplier", "text": "4070现在有2台整机现货"},
        {"speaker": "supplier", "text": "4070半年租800一个月含税，开13个点专票，支持月付"},
        {"speaker": "supplier", "text": "一年租700一个月含税"},
        {"speaker": "supplier", "text": "下单后3个工作日到深圳，明天就能发货"},
        {"speaker": "supplier", "text": "4090调货多久得问库房，下午给你答复"},
    ]
    from services.inquiry.verifier import verify_and_build_call_result

    return verify_and_build_call_result(
        ledger, transcript, channel="l1_text", duration_seconds=128.4
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="auto_report", description="通话结束 → 飞书多维表格 一条命令出表"
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--input", help="CallResult JSON 文件路径（verify 产物 model_dump_json）")
    source.add_argument("--demo", action="store_true", help="用内置确定性样例通话跑通链路")
    parser.add_argument(
        "--dry-run", action="store_true", help="强制 dry-run（默认凭证缺失时已自动 dry-run）"
    )
    parser.add_argument("--pretty", action="store_true", help="JSON 缩进输出")
    args = parser.parse_args(argv)

    if args.demo:
        result = _demo_call_result()
    else:
        raw = json.loads(open(args.input, encoding="utf-8").read())
        result = CallResult.model_validate(raw)

    client: FeishuWriteClient | None = DryRunFeishuClient() if args.dry_run else None
    outcome = publish_call_result(
        result, client=client, call_time_ms=int(time.time() * 1000)
    )
    print(outcome.to_json(indent=2 if args.pretty else None))
    return 0


if __name__ == "__main__":
    sys.exit(main())
