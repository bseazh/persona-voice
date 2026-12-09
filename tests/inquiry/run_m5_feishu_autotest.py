# /// script
# requires-python = ">=3.12"
# ///
"""M5/T5.4 真实飞书单条 [AUTOTEST] 读写删闭环（手动执行，不进 CI）。

流程：写 1 条 [AUTOTEST] 前缀记录 → records/search 读回核验字段落盘 → 删除该记录
→ 再次 search 验证零残留。finally 兜底：任何一步异常都保证删除测试行。
每步的原始 API 响应 JSON 存档到 /tmp/m5-feishu-autotest.json 并打印 stdout。

Usage:
    M5_LIVE_FEISHU=1 .venv-agent/bin/python tests/inquiry/run_m5_feishu_autotest.py
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(Path(__file__).resolve().parents[2] / ".env")

from services.delivery.compare.feishu_writer import LarkCliFeishuClient  # noqa: E402

AUTOTEST_MARKER = "[AUTOTEST]"
TASK_ID = "[AUTOTEST]-task-m5-t54"
MODEL_TEXT = "[AUTOTEST]-幂等核验型号"
EVIDENCE_TEXT = "[AUTOTEST] 原话核验：本行为自动化读写删闭环测试记录"

# calls 表合法单选值（收敛 schema 枚举，防真实写入被拒）。
RECORD_FIELDS = {
    "公司": f"{AUTOTEST_MARKER} 幂等核验公司",
    "任务编号": TASK_ID,
    "品牌及完整型号": MODEL_TEXT,
    "品类": "研发计算设备",
    "通话方式": "文字演练",
    "结果": "已沟通",
    "意向": "无意向",
    "报价阶段": "未报价",
    "通话时长（秒）": 1.0,
    "口头答复或书面资料": EVIDENCE_TEXT,
    "初步单价范围（币种、是否含税）": "999 元（待确认占位）",
    "税率": "待确认",
    "运费及其他费用": "待确认",
    "合计": "待确认",
    "现货或定制": "待确认",
    "样机到货周期": "待确认",
    "通话摘要": f"{AUTOTEST_MARKER} 自动化读写删闭环，测试结束自动删除，请勿人工处理",
}


def _print_step(step: str, body: dict, archive: dict) -> None:
    text = json.dumps(body, ensure_ascii=False, indent=2)
    archive[step] = body
    print(f"\n===== {step} =====\n{text[:1600]}")


def main() -> int:
    if os.getenv("M5_LIVE_FEISHU") != "1":
        print("跳过：设置 M5_LIVE_FEISHU=1 才执行真实飞书读写删闭环（防 CI 误触发）。")
        return 0
    if not (os.getenv("LARK_TASKS_TABLE_ID") and os.getenv("LARK_CALLS_TABLE_ID")):
        print("跳过：.env 缺 LARK_TASKS_TABLE_ID / LARK_CALLS_TABLE_ID，无法定位真实表格。")
        return 2

    client = LarkCliFeishuClient()
    archive: dict[str, dict] = {}
    record_id: str | None = None
    deleted = False
    try:
        # ---- 步骤 1：写入 1 条 [AUTOTEST] 记录 ----
        create_path = (
            f"/open-apis/bitable/v1/apps/{client.app_token}"
            f"/tables/{client.table_ids['calls']}/records/batch_create"
        )
        raw_create = client._post(
            create_path, {"records": [{"fields": RECORD_FIELDS}]}
        )
        create_body = json.loads(raw_create.stdout or "{}")
        _print_step("step1_batch_create", create_body, archive)
        if raw_create.returncode != 0 or create_body.get("code") not in (0, None):
            print(f"[FAIL] 写入失败: {create_body.get('msg') or raw_create.stderr}")
            return 1
        record_id = ((create_body.get("data") or {}).get("records") or [{}])[0].get(
            "record_id"
        )

        # ---- 步骤 2：records/search 读回核验字段落盘 ----
        search_path = (
            f"/open-apis/bitable/v1/apps/{client.app_token}"
            f"/tables/{client.table_ids['calls']}/records/search"
        )
        search_filter = {
            "field_names": [
                "公司", "任务编号", "品牌及完整型号", "品类", "通话方式",
                "结果", "意向", "报价阶段", "口头答复或书面资料", "税率",
                "合计", "样机到货周期",
            ],
            "filter": {
                "conjunction": "and",
                "conditions": [
                    {"field_name": "任务编号", "operator": "is", "value": [TASK_ID]}
                ],
            },
            "page_size": 20,
        }
        read_body = client.search_all_records("calls", filter_payload=search_filter)
        _print_step("step2_search_verify", read_body, archive)
        items = ((read_body.get("data") or {}).get("items")) or []
        if record_id is None and items:
            record_id = items[0].get("record_id")
        fields = (items[0].get("fields") or {}) if items else {}
        # bitable text 单元格读回是 [{text: ...}] 数组，统一归一后逐字比对。
        from services.delivery.compare.feishu_writer import _cell_to_text

        flat_fields = {k: _cell_to_text(v) for k, v in fields.items()}
        checks = {
            "公司": RECORD_FIELDS["公司"],
            "任务编号": TASK_ID,
            "品牌及完整型号": MODEL_TEXT,
            "口头答复或书面资料": EVIDENCE_TEXT,
            "税率": "待确认",
            "合计": "待确认",
            "样机到货周期": "待确认",
        }
        mismatched = [
            (name, expected, flat_fields.get(name))
            for name, expected in checks.items()
            if flat_fields.get(name) != expected
        ]
        if not items:
            print("[FAIL] 读回 0 条：字段落盘核验失败。")
            return 1
        if mismatched:
            print(f"[FAIL] 字段落盘核验不一致: {mismatched}")
            return 1
        print("[PASS] 读回核验：任务编号/公司/型号/原话/待确认占位全部逐字落盘。")

        # ---- 步骤 3：删除该记录 ----
        if not record_id:
            print("[FAIL] 未取到 record_id，无法删除。")
            return 1
        delete_body = client.delete_record("calls", record_id)
        deleted = True
        _print_step("step3_delete", delete_body, archive)

        # ---- 步骤 4：再次 search 验证零残留 ----
        verify_body = client.search_all_records("calls", filter_payload=search_filter)
        _print_step("step4_search_zero_residue", verify_body, archive)
        leftover = ((verify_body.get("data") or {}).get("items")) or []
        if leftover:
            print(f"[FAIL] 残留 {len(leftover)} 条 [AUTOTEST] 行，需人工清理！")
            return 1
        print("\n[PASS] 真实飞书 [AUTOTEST] 读写删闭环全通：写入→读回核验→删除→零残留。")
        return 0
    finally:
        # ---- 兜底：任何一步异常都保证删除测试行，确保零垃圾行残留 ----
        if record_id and not deleted:
            try:
                client.delete_record("calls", record_id)
                print("\n[CLEANUP] finally 兜底删除成功（异常路径也不留垃圾行）。")
                archive["finally_cleanup"] = {"deleted_record_id": record_id}
            except Exception as exc:  # noqa: BLE001
                print(f"\n[CLEANUP-FAIL] 兜底删除失败，record_id={record_id}: {exc}")
                archive["finally_cleanup"] = {
                    "deleted_record_id": record_id,
                    "error": str(exc),
                }
        out = Path("/tmp/m5-feishu-autotest.json")
        out.write_text(
            json.dumps(
                {"record_id": record_id, "steps": archive},
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        print(f"\nAPI 响应存档: {out}")


if __name__ == "__main__":
    started = time.time()
    sys.exit(main())
