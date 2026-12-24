"""CCGPT S2 Task 1 tests: campaign_store, 5 SQLite tables, risk control, 14-outcome stats, QA templates."""
from __future__ import annotations

import unittest

from services.task.agent_store import AgentStore
from services.task.campaign_store import (
    CALL_OUTCOME_14_KEYS,
    aggregate_workbench_stats,
    check_risk_preflight,
    create_campaign,
    get_call_time_rule,
    list_campaigns,
    list_qa_templates,
    list_risk_rules,
    record_campaign_call_outcome,
    save_call_time_rule,
    save_qa_template,
    save_risk_rule,
    update_campaign_status,
)
from services.task.runtime.checkpointer import SQLiteCheckpointer


class TestCampaignStoreAndWorkbench(unittest.TestCase):
    def test_create_campaign_binds_agent_and_rejects_draft_on_start(self) -> None:
        with AgentStore(":memory:") as store:
            cp = store._cp
            draft_agent = store.create_agent(
                name="草稿外呼助手",
                direction="outbound",
                opening_template="您好，请问贵司有现货吗？",
                system_prompt="你是采购专员，询问现货和含税价格。",
            )
            # Creating a campaign defaults to status="draft"
            camp = create_campaign(
                name="华东工作站首轮外呼",
                agent_id=draft_agent.agent_id,
                leads=[
                    {"phone": "19221659824", "name": "优易测试"},
                ],
                is_test=True,
                cp=cp,
            )
            self.assertEqual(camp["status"], "draft")
            self.assertEqual(camp["agent_id"], draft_agent.agent_id)
            self.assertTrue(camp["dry_run"])

            # Starting a campaign bound to a draft agent must be rejected
            res_err = update_campaign_status(camp["campaign_id"], "running", cp=cp)
            self.assertFalse(res_err["ok"])
            self.assertEqual(res_err["error"], "agent_not_published")

            # Starting a campaign bound to a non-existent agent must also return agent_not_published
            missing_camp = create_campaign(
                name="缺失智能体任务",
                agent_id="agent_missing_xyz",
                leads=[],
                cp=cp,
            )
            res_missing = update_campaign_status(missing_camp["campaign_id"], "running", cp=cp)
            self.assertFalse(res_missing["ok"])
            self.assertEqual(res_missing["error"], "agent_not_published")

            # Publishing the agent allows campaign start
            published_agent = store.publish_agent(draft_agent.agent_id)
            self.assertEqual(published_agent.status, "published")
            res_ok = update_campaign_status(camp["campaign_id"], "running", cp=cp)
            self.assertTrue(res_ok["ok"])
            self.assertEqual(res_ok["campaign"]["status"], "running")

            items = list_campaigns(cp=cp)
            self.assertEqual(len(items), 2)

    def test_risk_control_blocks_frequency_cap_and_outside_call_hours(self) -> None:
        with SQLiteCheckpointer(":memory:") as cp:
            save_risk_rule(
                {
                    "rule_id": "freq_7d_cap2",
                    "name": "7天内单号最多2次",
                    "enabled": True,
                    "window_days": 7,
                    "max_calls_per_number": 2,
                },
                cp=cp,
            )
            save_call_time_rule(
                {
                    "rule_id": "default",
                    "name": "工作日时段",
                    "enabled": True,
                    "windows": ["09:00-12:00", "14:00-20:00"],
                },
                cp=cp,
            )

            rules = list_risk_rules(cp=cp)
            self.assertEqual(len(rules), 1)
            ct = get_call_time_rule("default", cp=cp)
            self.assertEqual(ct["windows"], ["09:00-12:00", "14:00-20:00"])

            # Inside call window and below cap -> allowed
            ok_res = check_risk_preflight(
                phone="19221659824",
                recent_calls_count=1,
                current_hhmm="10:30",
                cp=cp,
            )
            self.assertTrue(ok_res["allowed"])

            # Outside call window (12:30 lunch break or 21:15 evening) -> blocked
            lunch_res = check_risk_preflight(
                phone="19221659824",
                recent_calls_count=0,
                current_hhmm="12:30",
                cp=cp,
            )
            self.assertFalse(lunch_res["allowed"])
            self.assertEqual(lunch_res["reason"], "outside_call_hours")

            night_res = check_risk_preflight(
                phone="19221659824",
                recent_calls_count=0,
                current_hhmm="21:15",
                cp=cp,
            )
            self.assertFalse(night_res["allowed"])
            self.assertEqual(night_res["reason"], "outside_call_hours")

            # Exceeding 7-day frequency cap -> blocked
            freq_res = check_risk_preflight(
                phone="19221659824",
                recent_calls_count=2,
                current_hhmm="15:00",
                cp=cp,
            )
            self.assertFalse(freq_res["allowed"])
            self.assertEqual(freq_res["reason"], "frequency_cap_exceeded")

    def test_stats_14_outcomes_sum_equals_total_and_respects_include_test_flag(self) -> None:
        self.assertEqual(len(CALL_OUTCOME_14_KEYS), 14)

        with SQLiteCheckpointer(":memory:") as cp:
            # Empty DB returns all 0 with no NaN
            empty = aggregate_workbench_stats(granularity="day", include_test=True, cp=cp)
            self.assertEqual(empty["total_calls"], 0)
            self.assertEqual(len(empty["outcomes"]), 14)
            self.assertEqual(sum(empty["outcomes"].values()), 0)

            prod_camp = create_campaign(
                name="正式外呼任务",
                agent_id="ag_prod",
                is_test=False,
                cp=cp,
            )
            test_camp = create_campaign(
                name="内部测试任务",
                agent_id="ag_test",
                is_test=True,
                cp=cp,
            )

            record_campaign_call_outcome(prod_camp["campaign_id"], "connected", duration_s=45.0, cp=cp)
            record_campaign_call_outcome(prod_camp["campaign_id"], "no_answer", duration_s=0.0, cp=cp)
            record_campaign_call_outcome(prod_camp["campaign_id"], "assistant", duration_s=4.0, cp=cp)
            record_campaign_call_outcome(test_camp["campaign_id"], "connected", duration_s=30.0, cp=cp)
            record_campaign_call_outcome(test_camp["campaign_id"], "blacklist", duration_s=0.0, cp=cp)

            with_test = aggregate_workbench_stats(granularity="day", include_test=True, cp=cp)
            self.assertEqual(with_test["total_calls"], 5)
            self.assertEqual(sum(with_test["outcomes"].values()), 5)
            self.assertEqual(with_test["outcomes"]["connected"], 2)
            self.assertEqual(with_test["outcomes"]["blacklist"], 1)

            without_test = aggregate_workbench_stats(granularity="day", include_test=False, cp=cp)
            self.assertEqual(without_test["total_calls"], 3)
            self.assertEqual(sum(without_test["outcomes"].values()), 3)
            self.assertEqual(without_test["outcomes"]["connected"], 1)
            self.assertEqual(without_test["outcomes"]["blacklist"], 0)

    def test_qa_template_crud_preserves_customer_only_default(self) -> None:
        with SQLiteCheckpointer(":memory:") as cp:
            saved = save_qa_template(
                {
                    "template_id": "qa_b2b_quote",
                    "name": "B2B 询价质检模板",
                    "description": "仅依据客户原话判级",
                    "criteria": [
                        {"grade": "A", "rule": "明确有现货且给出含税单价"},
                        {"grade": "E", "rule": "强拒绝或明确不合作"},
                    ],
                },
                cp=cp,
            )
            self.assertTrue(saved["customer_only"])
            self.assertEqual(saved["template_id"], "qa_b2b_quote")

            templates = list_qa_templates(cp=cp)
            self.assertEqual(len(templates), 1)
            self.assertTrue(templates[0]["customer_only"])


if __name__ == "__main__":
    unittest.main()
