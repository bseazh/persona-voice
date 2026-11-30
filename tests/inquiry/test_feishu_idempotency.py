"""Deterministic 0-token idempotency tests for the Feishu publishing layer (M5/T5.4).

验收：同一 call_task_id 重复 publish 2 次不产生重复脏行；缺字段优雅填「待确认」；
缺凭证优雅降级。真实飞书 [AUTOTEST] 读写删闭环见 run_m5_feishu_autotest.py（手动
执行，不进 CI）。
"""
from __future__ import annotations

import json
import unittest

from services.inquiry.compare import DryRunFeishuClient, LarkCliFeishuClient, PENDING_CONFIRM_TEXT
from services.inquiry.compare.rental_compare import compare_rental_results
from services.inquiry.main_agent import publish_call_results_to_feishu
from services.inquiry.schemas import CallResult, HangupReason, OfferQuote


def _spec(task_id: str = "workstation_rental_sz_001"):
    from services.inquiry.main_agent import parse_requirement

    return parse_requirement("深圳4070和4090工作站租赁半年").spec


def _call_result(
    call_task_id: str = "call_ut_001",
    supplier_name: str = "优易电脑租赁（深圳）有限公司",
    monthly_6m: int = 800,
    with_partial_offer: bool = False,
) -> CallResult:
    if with_partial_offer:
        # 只有库存与证据、价格/税率/交期全缺 → 触发「待确认」填充路径。
        offers = [
            OfferQuote(
                offer_id="low_4070",
                subject_label="低配 · RTX 4070 12GB",
                stock_status="3天内到货",
                evidence_quotes=["4070机器我们3天内可以调到"],
            )
        ]
    else:
        offers = [
            OfferQuote(
                offer_id="low_4070",
                subject_label="低配 · RTX 4070 12GB",
                term_months=6,
                monthly_rent=float(monthly_6m),
                total_tax_included=float(monthly_6m * 6),
                tax_included=True,
                invoice_type="增值税专用发票(13%)",
                payment_terms="月付",
                stock_quantity=2,
                lead_time_days=3,
                earliest_ship_date="明天",
                evidence_quotes=[
                    f"4070半年租{monthly_6m}一个月含税，开13个点专票，支持月付",
                    "4070现在有2台整机现货",
                ],
            )
        ]
    return CallResult(
        call_task_id=call_task_id,
        parent_task_id="workstation_rental_sz_001",
        supplier_id="sup_ut_001",
        supplier_name=supplier_name,
        channel="l1_text",
        business_match="matched",
        hangup_reason=HangupReason.NORMAL_COMPLETION,
        duration_seconds=120.0,
        offers=offers,
        transcript=[
            {"speaker": "supplier", "text": offers[0].evidence_quotes[0]},
        ],
    )


class FeishuIdempotencyTests(unittest.TestCase):
    """M5/T5.4: re-publishing the same call must never create duplicate dirty rows."""

    def test_same_call_task_published_twice_writes_zero_new_rows(self) -> None:
        spec = _spec()
        result = _call_result()
        rows = compare_rental_results([result])
        client = DryRunFeishuClient()
        first = publish_call_results_to_feishu(spec, [result], rows, client=client, env={})
        self.assertTrue(first["ok"])
        self.assertEqual(first["calls_written"], len(client.published["calls"]))
        rows_after_first = len(client.published["calls"])

        second = publish_call_results_to_feishu(spec, [result], rows, client=client, env={})
        self.assertTrue(second["ok"])
        self.assertEqual(second["calls_written"], 0)
        self.assertEqual(second["tasks_written"], 0)
        self.assertEqual(second["calls_skipped"], first["calls_written"])
        self.assertEqual(second["tasks_skipped"], 1)
        self.assertEqual(len(client.published["calls"]), rows_after_first)
        self.assertEqual(len(client.published["tasks"]), 1)

    def test_second_call_same_task_only_appends_new_rows(self) -> None:
        spec = _spec()
        client = DryRunFeishuClient()
        first_result = _call_result(call_task_id="call_ut_001")
        publish_call_results_to_feishu(
            spec, [first_result], compare_rental_results([first_result]),
            client=client, env={},
        )
        rows_after_first = len(client.published["calls"])

        # 同任务换一家供应商 → 新 (任务编号, 公司) 复合键 → 只追加新行。
        second_result = _call_result(
            call_task_id="call_ut_002", supplier_name="快达工作站租赁有限公司", monthly_6m=850
        )
        second = publish_call_results_to_feishu(
            spec, [second_result], compare_rental_results([second_result]),
            client=client, env={},
        )
        self.assertEqual(second["calls_skipped"], 0)
        self.assertGreater(second["calls_written"], 0)
        self.assertEqual(len(client.published["calls"]), rows_after_first + second["calls_written"])

        # 键集合无重复：每一行 (任务编号, 公司, 型号) 唯一。
        keys = [
            (r.get("任务编号"), r.get("公司"), r.get("品牌及完整型号"))
            for r in client.published["calls"]
        ]
        self.assertEqual(len(keys), len(set(keys)))

    def test_idempotency_survives_different_call_time(self) -> None:
        """真实重发场景：同通电话不同 call_time_ms 也必须被复合键拦住。"""
        spec = _spec()
        result = _call_result()
        rows = compare_rental_results([result])
        client = DryRunFeishuClient()
        publish_call_results_to_feishu(
            spec, [result], rows, client=client, env={}, call_time_ms=1700000000000
        )
        republish = publish_call_results_to_feishu(
            spec, [result], rows, client=client, env={}, call_time_ms=1700000900000
        )
        self.assertEqual(republish["calls_written"], 0)
        self.assertEqual(republish["tasks_written"], 0)

    def test_missing_fields_filled_with_pending_confirm(self) -> None:
        spec = _spec()
        result = _call_result(with_partial_offer=True)
        client = DryRunFeishuClient()
        outcome = publish_call_results_to_feishu(
            spec, [result], None, client=client, env={}
        )
        self.assertTrue(outcome["ok"])
        record = client.published["calls"][0]
        for column in (
            "初步单价范围（币种、是否含税）",
            "税率",
            "运费及其他费用",
            "合计",
            "样机到货周期",
        ):
            self.assertEqual(record[column], PENDING_CONFIRM_TEXT, column)
        # 已知字段照常落盘：库存有值、原话透传。
        self.assertEqual(record["现货或定制"], "3天内到货")
        self.assertIn("3天内可以调到", record["口头答复或书面资料"])

    def test_idempotent_dry_run_without_credentials_still_degrades(self) -> None:
        spec = _spec()
        result = _call_result()
        outcome = publish_call_results_to_feishu(spec, [result], None, env={})
        self.assertFalse(outcome["ok"])
        self.assertIn("未配置飞书凭证", outcome["message"] or "")
        self.assertEqual(outcome["mode"], "dry-run")
        self.assertEqual(outcome["calls_skipped"], 0)
        self.assertTrue(outcome["records"]["tables"]["calls"])

    def test_lark_cli_search_sends_and_filter_payload(self) -> None:
        """find_existing_rows 必须构造合法 records/search AND 过滤命令。"""
        captured: list[list[str]] = []

        def fake_runner(cmd, **kwargs):
            captured.append(cmd)

            class R:
                returncode = 0
                stdout = '{"code": 0, "data": {"items": [{"record_id": "rec1", "fields": {"任务编号": [{"text": "t1"}], "公司": "优易", "品牌及完整型号": "4070"}}]}}'
                stderr = ""

            return R()

        client = LarkCliFeishuClient(
            env={"LARK_TASKS_TABLE_ID": "tblT", "LARK_CALLS_TABLE_ID": "tblC"},
            runner=fake_runner,
        )
        rows = client.find_existing_rows(
            "calls",
            {"任务编号": ["t1", "t2"], "公司": ["优易"]},
            ("任务编号", "公司", "品牌及完整型号"),
        )
        cmd = captured[0]
        self.assertIn("records/search", cmd[3])
        payload_start = cmd.index("--data")
        body = json.loads(cmd[payload_start + 1])
        self.assertEqual(body["filter"]["conjunction"], "and")
        self.assertEqual(len(body["filter"]["conditions"]), 2)
        # text 单元格从 [{text: ...}] 数组归一为字符串。
        self.assertEqual(rows[0]["任务编号"], "t1")
        self.assertEqual(rows[0]["公司"], "优易")


if __name__ == "__main__":
    unittest.main()
