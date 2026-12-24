"""CCGPT P4 Task 1 & Task 2 tests: CRM lead pool, blacklist, QA writeback, KB review, KPIs, and D-grade redialer."""
from __future__ import annotations

import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from services.delivery.crm_store import CrmStore, normalize_phone
from services.delivery.redial_scheduler import RedialPolicy, RedialScheduler


class TestCrmStore(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = str(Path(self._tmp.name) / "test-p4-crm.db")
        self.store = CrmStore(db_path=self.db_path)

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def test_normalize_phone_strips_country_code_spaces_and_dashes(self) -> None:
        self.assertEqual(normalize_phone("+86 138-0000-0000"), "13800000000")
        self.assertEqual(normalize_phone("86-138 0000 0000"), "13800000000")
        self.assertEqual(normalize_phone("008613800000000"), "13800000000")
        self.assertEqual(normalize_phone("  13800000000 "), "13800000000")
        self.assertEqual(normalize_phone("0755-8888 9999"), "075588889999")
        self.assertEqual(normalize_phone(""), "")

    def test_import_leads_dedups_and_blocks_blacklist(self) -> None:
        self.store.set_blacklist("+86 139-1111-2222", blocked=True, reason="do_not_call")

        result = self.store.import_leads(
            [
                {"phone": "+86 138-0000-0000", "name": "张三", "company": "优易科技", "notes": "首次导入"},
                {"phone": "13800000000", "name": "张三重复", "company": "优易科技", "notes": "不应覆盖原备注"},
                {"phone": "13911112222", "name": "黑名单客户", "company": "屏蔽公司"},
            ]
        )

        self.assertEqual(result.inserted, 1)
        self.assertEqual(result.deduped, 1)
        self.assertEqual(result.blocked, 1)

        leads = self.store.list_leads()
        self.assertEqual(len(leads), 1)
        self.assertEqual(leads[0]["phone"], "13800000000")
        self.assertEqual(leads[0]["notes"], "首次导入")

    def test_apply_qa_result_preserves_existing_notes_and_updates_grade(self) -> None:
        self.store.import_leads(
            [{"phone": "13800000000", "name": "李四", "company": "华南算力", "notes": "老客户跟进"}]
        )

        updated = self.store.apply_qa_result(
            "+86 138-0000-0000",
            grade="A",
            tags=["价格明确", "可加微信"],
            reason_summary="客户愿意发报价单并约复聊",
            extracted_fields={"price": 1800, "invoice": "13%专票"},
        )

        self.assertEqual(updated["phone"], "13800000000")
        self.assertEqual(updated["grade"], "A")
        self.assertEqual(updated["notes"], "老客户跟进")
        self.assertEqual(updated["tags"], ["价格明确", "可加微信"])
        self.assertEqual(updated["reason_summary"], "客户愿意发报价单并约复聊")
        self.assertEqual(updated["extracted_fields"], {"price": 1800, "invoice": "13%专票"})

        # Re-importing the same phone must keep existing notes and A-F grade.
        reimport = self.store.import_leads([{"phone": "13800000000", "name": "李四新"}])
        self.assertEqual(reimport.inserted, 0)
        self.assertEqual(reimport.deduped, 1)
        lead = self.store.list_leads()[0]
        self.assertEqual(lead["grade"], "A")
        self.assertEqual(lead["notes"], "老客户跟进")

    def test_kb_candidate_hidden_until_approved_and_rejected_never_published(self) -> None:
        pending = self.store.add_kb_candidate(
            "你们支持异地退租吗？",
            session_id="sess-1",
            answer_draft="支持，提前7天通知即可。",
        )
        rejected = self.store.add_kb_candidate(
            "可以赊账半年吗？",
            session_id="sess-2",
            answer_draft="暂不支持。",
        )

        self.assertEqual(self.store.list_published_kb(), [])

        self.store.review_kb_candidate(rejected["candidate_id"], "reject")
        self.assertEqual(self.store.list_published_kb(), [])

        approved = self.store.review_kb_candidate(pending["candidate_id"], "approve")
        self.assertEqual(approved["status"], "approved")

        published = self.store.list_published_kb()
        self.assertEqual(len(published), 1)
        self.assertEqual(published[0]["candidate_id"], pending["candidate_id"])
        self.assertEqual(published[0]["question"], "你们支持异地退租吗？")

    def test_dashboard_kpis_empty_db_returns_zero_counts_for_a_to_f(self) -> None:
        kpi = self.store.compute_dashboard_kpis(direction="outbound")
        self.assertEqual(kpi["direction"], "outbound")
        self.assertEqual(kpi["connected_count"], 0)
        self.assertEqual(kpi["avg_duration_s"], 0.0)
        self.assertEqual(kpi["active_agents"], 0)
        for grade in ("A", "B", "C", "D", "E", "F"):
            self.assertEqual(kpi["grades"][grade], 0)


class TestRedialScheduler(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = str(Path(self._tmp.name) / "test-p4-redial.db")
        self.store = CrmStore(db_path=self.db_path)
        self.policy = RedialPolicy(
            max_retries=3,
            delay_minutes=120,
            quiet_start_hour=21,
            quiet_end_hour=9,
            dry_run=True,
        )
        self.scheduler = RedialScheduler(self.store, policy=self.policy)

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def test_redial_only_schedules_for_grade_d(self) -> None:
        now = datetime(2026, 12, 24, 10, 0, tzinfo=timezone(timedelta(hours=8)))
        for grade in ("A", "B", "C", "E", "F"):
            self.assertIsNone(self.scheduler.schedule_from_qa("13800000001", grade, now=now))
        job = self.scheduler.schedule_from_qa("13800000001", "D", now=now)
        self.assertIsNotNone(job)
        assert job is not None
        self.assertEqual(job.status, "scheduled")
        self.assertTrue(job.dry_run)
        self.assertEqual(job.attempt, 1)
        self.assertEqual(job.phone, "13800000001")

    def test_redial_defers_quiet_hours_to_next_morning_09_00(self) -> None:
        cst = timezone(timedelta(hours=8))
        # Late night 22:30 -> next day 09:00
        late = datetime(2026, 12, 24, 22, 30, tzinfo=cst)
        job_late = self.scheduler.schedule_from_qa("13800000002", "D", now=late)
        assert job_late is not None
        self.assertEqual(job_late.scheduled_at.date(), datetime(2026, 12, 25, tzinfo=cst).date())
        self.assertGreaterEqual(job_late.scheduled_at.astimezone(cst).hour, 9)

        # Early morning 07:15 -> same day 09:00
        early = datetime(2026, 12, 24, 7, 15, tzinfo=cst)
        job_early = self.scheduler.schedule_from_qa("13800000003", "D", now=early)
        assert job_early is not None
        self.assertEqual(job_early.scheduled_at.astimezone(cst).date(), early.date())
        self.assertGreaterEqual(job_early.scheduled_at.astimezone(cst).hour, 9)

        # Daytime 20:00 + 120m = 22:00 (falls into quiet hours) -> next day 09:00
        evening = datetime(2026, 12, 24, 20, 0, tzinfo=cst)
        job_evening = self.scheduler.schedule_from_qa("13800000004", "D", now=evening)
        assert job_evening is not None
        self.assertEqual(job_evening.scheduled_at.astimezone(cst).date(), datetime(2026, 12, 25, tzinfo=cst).date())
        self.assertGreaterEqual(job_evening.scheduled_at.astimezone(cst).hour, 9)

    def test_redial_blocks_blacklisted_and_max_retries_exceeded(self) -> None:
        cst = timezone(timedelta(hours=8))
        now = datetime(2026, 12, 24, 10, 0, tzinfo=cst)
        self.store.set_blacklist("13800000009", blocked=True, reason="opt_out")
        self.assertIsNone(self.scheduler.schedule_from_qa("13800000009", "D", now=now))

        # Schedule up to max_retries=3
        self.assertIsNotNone(self.scheduler.schedule_from_qa("13800000008", "D", now=now))
        self.assertIsNotNone(self.scheduler.schedule_from_qa("13800000008", "D", now=now))
        self.assertIsNotNone(self.scheduler.schedule_from_qa("13800000008", "D", now=now))
        # 4th attempt must be blocked
        self.assertIsNone(self.scheduler.schedule_from_qa("13800000008", "D", now=now))

    def test_claim_due_jobs_rechecks_blacklist_at_claim_time(self) -> None:
        cst = timezone(timedelta(hours=8))
        now = datetime(2026, 12, 24, 10, 0, tzinfo=cst)
        job_blocked = self.scheduler.schedule_from_qa("13800000010", "D", now=now)
        job_ok = self.scheduler.schedule_from_qa("13800000011", "D", now=now)
        assert job_blocked is not None and job_ok is not None

        # Blacklist after scheduling, before claim time
        self.store.set_blacklist("13800000010", blocked=True, reason="late_opt_out")

        later = now + timedelta(hours=3)
        claimed = self.scheduler.claim_due_jobs(later)
        claimed_phones = [j.phone for j in claimed]
        self.assertEqual(claimed_phones, ["13800000011"])

        # Verify blocked job was marked blocked in DB
        jobs = self.store.list_redial_jobs()
        by_phone = {j["phone"]: j for j in jobs}
        self.assertEqual(by_phone["13800000010"]["status"], "blocked")
        self.assertEqual(by_phone["13800000011"]["status"], "claimed_dry_run")


if __name__ == "__main__":
    unittest.main()
