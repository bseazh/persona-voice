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
import os
import sys
import time
from dataclasses import dataclass, field
from typing import Any, Sequence

from services.inquiry.compare.feishu_writer import (
    DEFAULT_CATEGORY,
    DryRunFeishuClient,
    FEISHU_BASE_APP_TOKEN,
    FeishuWriteClient,
    build_call_records,
    build_followup_items,
    build_memo_markdown,
    build_task_update,
    make_default_client,
    make_default_docx_client,
    save_memo_local,
)
from services.inquiry.compare.rental_compare import compare_rental_results
from services.inquiry.schemas import CallResult, InquiryTaskSpec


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


FEISHU_BASE_URL_TEMPLATE = "https://zhihui-ai.feishu.cn/base/{app_token}"

# M5/T5.4 幂等复合键：同一 (任务编号, 公司, 型号) 通话行 / (任务编号, 公司名) 任务行只落一次。
CALLS_IDEMPOTENCY_FIELDS: tuple[str, ...] = ("任务编号", "公司", "品牌及完整型号")
TASKS_IDEMPOTENCY_FIELDS: tuple[str, ...] = ("任务编号", "公司名")


def _idempotency_key(record: dict[str, Any], fields: Sequence[str]) -> tuple[str, ...]:
    return tuple(str(record.get(f, "") if record.get(f) is not None else "") for f in fields)


def _filter_duplicate_rows(
    write_client: FeishuWriteClient,
    table: str,
    records: list[dict[str, Any]],
    key_fields: tuple[str, ...],
) -> tuple[list[dict[str, Any]], int, str | None]:
    """Drop rows already present in the table (same composite key); query failure = write through."""
    if not records:
        return [], 0, None
    field_values = {
        field: sorted({str(r.get(field) or "") for r in records})
        for field in key_fields
    }
    try:
        existing = write_client.find_existing_rows(table, field_values, key_fields)
    except Exception as exc:  # noqa: BLE001 - 幂等是护栏不是门闩：查询失败放行写入，防丢数据
        return records, 0, f"幂等查询失败（已放行写入，不阻塞交付）: {exc}"
    seen = {_idempotency_key(row, key_fields) for row in existing}
    fresh = [r for r in records if _idempotency_key(r, key_fields) not in seen]
    return fresh, len(records) - len(fresh), None


def _category_from_spec(inquiry_spec: InquiryTaskSpec | None) -> str:
    """品类列默认「研发计算设备」；spec 显式给出且非 workstation 时透传。"""
    if inquiry_spec is None:
        return DEFAULT_CATEGORY
    explicit = inquiry_spec.constraints.get("category")
    return str(explicit) if explicit else DEFAULT_CATEGORY


def _wiki_url(environment: dict[str, str]) -> str | None:
    calls_table_id = environment.get("LARK_CALLS_TABLE_ID")
    if not calls_table_id:
        return None
    return (
        FEISHU_BASE_URL_TEMPLATE.format(app_token=FEISHU_BASE_APP_TOKEN)
        + f"?table={calls_table_id}"
    )


def publish_call_results_to_feishu(
    inquiry_spec: InquiryTaskSpec | None,
    call_results: Sequence[CallResult],
    ranked_rows: Sequence[Any] | None = None,
    *,
    client: FeishuWriteClient | None = None,
    env: dict[str, str] | None = None,
    category: str | None = None,
    call_time_ms: int | None = None,
    supplier_phones: dict[str, str] | None = None,
    workbench_url: str | None = None,
    run_compare: bool = False,
    idempotent: bool = True,
    write_docx_memo: bool = True,
    docx_client: Any | None = None,
) -> dict[str, Any]:
    """M4/T4.1 一键写表入口：一次活对话的多通 CallResult → 飞书两张表。

    - ``ranked_rows`` 是本次对话合并后的比价行（供所有通话共享配对）；
      ``run_compare=True`` 时按每通 CallResult 现场重算（单通场景更省事）。
    - ``idempotent=True``（默认）写入前按复合键查询已有行，同一通电话/任务重发
      不产生重复脏行（M5/T5.4）；查询失败放行写入并注明。
    - 凭证缺失（``LARK_CALLS_TABLE_ID``/``LARK_TASKS_TABLE_ID``）时优雅降级：
      dry-run 收集记录、``ok=False`` + 明确 ``message``，绝不抛未捕获异常。
    - M8.5 双写：``write_docx_memo=True``（默认）在写表之外再生成飞书云文档纪要
      （需求摘要 + 60/40 比价表 + 隐性条款 + 逐字稿）；docx 失败/未配置一律降级为
      本地 Markdown 纪要，绝不阻断多维表格写入。返回额外含 ``docx``（含文档链接）、
      ``memo_markdown``（截断预览）与 ``memo_path``（本地留档路径）。
    - 返回 ``{ok, tasks_written, calls_written, calls_skipped, tasks_skipped,
      wiki_url, mode, message, followup_items, records}``；``wiki_url`` 直达通话记录表视图。
    """
    environment = dict(env) if env is not None else dict(os.environ)
    has_credentials = bool(
        environment.get("LARK_CALLS_TABLE_ID") and environment.get("LARK_TASKS_TABLE_ID")
    )
    degraded = client is None and not has_credentials
    write_client = client if client is not None else make_default_client(env=environment)

    resolved_category = category or _category_from_spec(inquiry_spec)
    phones = supplier_phones or {}

    call_records: list[dict[str, Any]] = []
    task_records: list[dict[str, Any]] = []
    followup_items: list[dict[str, str]] = []
    for result in call_results:
        compare_rows: Sequence[Any] | None = ranked_rows
        if run_compare:
            compare_rows = compare_rental_results([result])
        followups = build_followup_items(result)
        followup_items.extend(followups)
        call_records.extend(
            build_call_records(
                result,
                compare_rows=compare_rows,
                supplier_phone=phones.get(result.supplier_id),
                category=resolved_category,
                call_time_ms=call_time_ms,
                workbench_url=workbench_url,
            )
        )
        task_records.append(
            build_task_update(
                result,
                compare_rows=compare_rows,
                call_time_ms=call_time_ms,
                supplier_phone=phones.get(result.supplier_id),
                category=resolved_category,
                followup_items=followups,
            )
        )

    payload: dict[str, Any] = {}
    message: str | None = None
    ok = True
    calls_to_write, calls_skipped, idem_note = call_records, 0, None
    tasks_to_write, tasks_skipped = task_records, 0
    if idempotent:
        calls_to_write, calls_skipped, idem_note = _filter_duplicate_rows(
            write_client, "calls", call_records, CALLS_IDEMPOTENCY_FIELDS
        )
        tasks_to_write, tasks_skipped, note2 = _filter_duplicate_rows(
            write_client, "tasks", task_records, TASKS_IDEMPOTENCY_FIELDS
        )
        if idem_note is None:
            idem_note = note2
    try:
        write_client.batch_create_records("calls", calls_to_write)
        write_client.batch_create_records("tasks", tasks_to_write)
        to_payload = getattr(write_client, "to_payload", None)
        if callable(to_payload):
            payload = to_payload()
    except Exception as exc:  # noqa: BLE001 - 写表失败必须降级为明确提示
        ok = False
        message = f"飞书写入失败: {exc}"

    if degraded:
        ok = False
        message = (
            "未配置飞书凭证（LARK_APP_TOKEN/LARK_CALLS_TABLE_ID/LARK_TASKS_TABLE_ID），"
            f"已降级 dry-run 预览 {len(call_records)} 条通话记录、"
            f"{len(task_records)} 条任务记录；配置后可一键真实写入。"
        )

    mode = "dry-run" if isinstance(write_client, DryRunFeishuClient) else "lark-cli"
    final_message = message or idem_note  # 写入失败优先于幂等备注

    # ---- M8.5 双写留痕：飞书云文档纪要（失败/未配置优雅降级，不阻断写表结果） ----
    docx_out: dict[str, Any]
    memo_markdown: str | None = None
    memo_path: str | None = None
    if write_docx_memo:
        memo_markdown = build_memo_markdown(inquiry_spec, call_results, ranked_rows, followup_items)
        memo_path = save_memo_local(
            getattr(inquiry_spec, "task_id", "memo") if inquiry_spec is not None else "memo",
            memo_markdown,
            env=environment,
        )
        memo_client = docx_client
        if memo_client is None:
            memo_client = make_default_docx_client(environment)
        if memo_client is None:
            docx_out = {
                "ok": False,
                "skipped": True,
                "message": (
                    "未配置 LARK_APP_ID / LARK_APP_SECRET / LARK_DOC_FOLDER_TOKEN，"
                    "云文档纪要已降级为本地 Markdown（多维表格写入不受影响）。"
                ),
            }
        else:
            try:
                docx_out = memo_client.create_memo(
                    f"询价纪要 · {getattr(inquiry_spec, 'task_id', 'memo')}"
                    f" · v{getattr(inquiry_spec, 'task_revision', 1)}",
                    memo_markdown,
                )
            except Exception as exc:  # noqa: BLE001 - 云文档任何异常只降级，不阻断写表
                docx_out = {"ok": False, "message": f"飞书云文档纪要写入异常（已降级为本地 Markdown）：{exc}"}

    return {
        "ok": ok,
        "tasks_written": len(tasks_to_write),
        "calls_written": len(calls_to_write),
        "calls_skipped": calls_skipped,
        "tasks_skipped": tasks_skipped,
        "wiki_url": _wiki_url(environment),
        "mode": mode,
        "message": final_message,
        "followup_items": followup_items,
        "records": payload,
        "docx": docx_out if write_docx_memo else {"ok": False, "skipped": True, "message": "未启用云文档纪要"},
        "memo_markdown": (memo_markdown[:1500] + "…（截断预览，完整见本地文件）") if memo_markdown else None,
        "memo_path": memo_path,
    }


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
