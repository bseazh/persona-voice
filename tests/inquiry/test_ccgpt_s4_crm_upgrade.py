"""CCGPT S4 Task 1 tests: legacy migration, advanced filters, stage flow, report, batch push."""
from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from services.delivery.crm_store import CrmStore
from services.task.campaign_store import create_campaign

LEGACY_DDL = """
CREATE TABLE crm_leads (
    phone TEXT PRIMARY KEY,
    name TEXT NOT NULL DEFAULT '',
    company TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    grade TEXT NOT NULL DEFAULT '',
    tags_json TEXT NOT NULL DEFAULT '[]',
    reason_summary TEXT NOT NULL DEFAULT '',
    extracted_json TEXT NOT NULL DEFAULT '{}',
    direction TEXT NOT NULL DEFAULT 'outbound',
    duration_s REAL NOT NULL DEFAULT 0.0,
    call_count INTEGER NOT NULL DEFAULT 0,
    source TEXT NOT NULL DEFAULT 'import',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""


class TestCrmUpgrade(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = str(Path(self._tmp.name) / "s4.db")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _seed(self, store: CrmStore) -> None:
        store.import_leads(
            [
                {"phone": "13800000001", "name": "甲", "region": "深圳", "carrier": "移动", "industry": "制造"},
                {"phone": "13800000002", "name": "乙", "region": "广州", "carrier": "联通", "industry": "制造"},
                {"phone": "13800000003", "name": "丙", "region": "深圳", "carrier": "电信", "industry": "贸易"},
                {"phone": "13800000004", "name": "丁", "region": "深圳", "carrier": "移动", "industry": "制造"},
            ]
        )
        store.apply_qa_result("13800000001", grade="A", tags=["现货"], reason_summary="")
        store.apply_qa_result("13800000002", grade="E", tags=["现货"], reason_summary="")
        store.apply_qa_result("13800000003", grade="B", tags=["价高"], reason_summary="")
        store.apply_qa_result("13800000004", grade="F", tags=["现货"], reason_summary="")

    def test_migrate_legacy_crm_leads_table_preserves_existing_rows(self) -> None:
        conn = sqlite3.connect(self.db_path)
        conn.executescript(LEGACY_DDL)
        conn.execute(
            "INSERT INTO crm_leads (phone, name, company, notes, created_at, updated_at) "
            "VALUES ('13900000000', '老客户', '旧公司', '保留备注', 't', 't')"
        )
        conn.commit()
        conn.close()

        with CrmStore(db_path=self.db_path) as store:
            cols = {r[1] for r in store.conn.execute("PRAGMA table_info(crm_leads)").fetchall()}
            for col in ("stage", "owner", "follow_status", "group_id", "region", "carrier", "industry"):
                self.assertIn(col, cols)
            lead = store.get_lead("13900000000")
            assert lead is not None
            self.assertEqual(lead["notes"], "保留备注")
            self.assertEqual(lead["stage"], "pool")
        # Idempotent second open
        with CrmStore(db_path=self.db_path) as store:
            self.assertEqual(len(store.list_leads()), 1)

    def test_advanced_filter_include_and_exclude_with_saved_filter_roundtrip(self) -> None:
        with CrmStore(db_path=self.db_path) as store:
            self._seed(store)
            spec = {
                "include": {"tags": ["现货"], "region": ["深圳"]},
                "exclude": {"grade": ["E", "F"]},
            }
            hits = store.filter_leads(spec)
            self.assertEqual([h["phone"] for h in hits], ["13800000001"])

            saved = store.save_filter("深圳现货优质", spec)
            self.assertTrue(saved["filter_id"])
            listed = store.list_filters()
            self.assertEqual(listed[0]["name"], "深圳现货优质")
            replay = store.run_saved_filter(saved["filter_id"])
            self.assertEqual([h["phone"] for h in replay], ["13800000001"])

            # SQL injection attempt is treated as a literal value, not executed
            evil = store.filter_leads({"include": {"region": ["x' OR '1'='1"]}})
            self.assertEqual(evil, [])
            self.assertEqual(len(store.list_leads()), 4)

    def test_lead_stage_transition_writes_follow_log_and_updates_funnel_counts(self) -> None:
        with CrmStore(db_path=self.db_path) as store:
            self._seed(store)
            store.update_stage("13800000001", "following", owner="销售甲", note="首次跟进")
            store.update_stage("13800000001", "quoted", owner="销售甲", note="已报价")
            store.update_stage("13800000001", "signed", owner="销售甲", note="签约")
            store.update_stage("13800000003", "following", owner="销售乙")
            store.update_stage("13800000003", "return_to_pool", note="无意向")

            logs = store.list_follow_logs("13800000001")
            self.assertEqual([l["to_stage"] for l in logs], ["following", "quoted", "signed"])
            self.assertEqual(logs[0]["from_stage"], "pool")

            with self.assertRaises(ValueError) as ctx:
                store.update_stage("13800000001", "following")
            self.assertEqual(str(ctx.exception), "invalid_stage_transition")

            report = store.compute_crm_report()
            funnel = {f["stage"]: f["count"] for f in report["funnel"]}
            self.assertEqual(funnel["signed"], 1)
            self.assertEqual(funnel["pool"], 3)

    def test_crm_report_empty_db_returns_zero_funnel_without_div_by_zero(self) -> None:
        with CrmStore(db_path=self.db_path) as store:
            report = store.compute_crm_report()
            self.assertEqual(len(report["briefing"]), 8)
            for item in report["briefing"]:
                self.assertEqual(item["value"], 0)
            for f in report["funnel"]:
                self.assertEqual(f["count"], 0)
                self.assertEqual(f["rate"], 0.0)
            self.assertEqual(report["goal_progress"]["percent"], 0.0)
            self.assertEqual(report["alerts"]["pending_follow"], 0)

    def test_batch_push_leads_to_campaign_skips_blacklist(self) -> None:
        with CrmStore(db_path=self.db_path) as store:
            self._seed(store)
            store.set_blacklist("13800000002", blocked=True, reason="optout")
            camp = create_campaign(name="推送任务", agent_id="agent_x", cp=store._cp)
            res = store.push_to_campaign(
                camp["campaign_id"],
                ["13800000001", "13800000002", "13800000003", "99999999999"],
            )
            self.assertEqual(res["skipped_blacklist"], 1)
            self.assertEqual(res["added"], 2)

            from services.task.campaign_store import get_campaign

            got = get_campaign(camp["campaign_id"], cp=store._cp)
            assert got is not None
            self.assertEqual(sorted(l["phone"] for l in got["leads"]), ["13800000001", "13800000003"])

            # Re-push is deduped
            again = store.push_to_campaign(camp["campaign_id"], ["13800000001"])
            self.assertEqual(again["added"], 0)


if __name__ == "__main__":
    unittest.main()
